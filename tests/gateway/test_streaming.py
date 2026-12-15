"""Gateway streaming relay tests (Phase 10, 10-02; OD-10-7, STRIDE T-10-06..T-10-11).

Pure unit tests. The gateway app is driven through the raw ASGI driver (`tests/asgi_stream.py`)
so every body frame is observed at the moment the gateway sends it (`httpx.ASGITransport` would
buffer the whole body and hide a buffering regression). The upstream is an `httpx.MockTransport`
whose responses carry a scripted `GatedStream`: it holds a response open, breaks it, stalls it or
trickles it, and records that its cleanup ran.

Every read is wrapped in `asyncio.wait_for(..., 5)`, so a regression that buffers the stream
fails fast instead of hanging.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from opentelemetry.sdk.trace import TracerProvider

from services.gateway import app as gateway_app_module
from services.gateway.app import create_app
from services.gateway.config import GatewaySettings
from services.gateway.proxy import HOP_BY_HOP_HEADERS
from services.gateway.ratelimit import RateLimitDecision
from services.knowledge.assistant.config import AssistantSettings
from tests.asgi_stream import AsgiStream, open_asgi_stream, parse_sse

CLIENT_HOST = "203.0.113.7"
CHAT = "/api/assistant/chat"
WAIT = 5


def frame(event: str, data: dict[str, Any]) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n".encode()


TOKEN_A = frame("token", {"text": "Visiting "})
TOKEN_B = frame("token", {"text": "hours"})
FINAL = frame("final", {"kind": "answer", "citations": [], "usage": None, "disclaimer": "x"})
ERROR = frame("error", {"code": "provider_unavailable", "retryable": True})


def gateway_error_frame(code: str) -> bytes:
    return f'event: error\ndata: {{"code":"{code}","retryable":true}}\n\n'.encode()


class _Stall:
    """Script item: block forever (until the stream is closed)."""


class _Sleep:
    def __init__(self, seconds: float) -> None:
        self.seconds = seconds


STALL = _Stall()


class GatedStream(httpx.AsyncByteStream):
    """Scripted upstream body.

    Items: `bytes` (yield), `asyncio.Event` (wait until set), an exception instance (raise),
    `STALL` (block forever) or `_Sleep` (pause). Records that its cleanup ran."""

    def __init__(self, script: list[Any]) -> None:
        self.script = script
        self.finalized = asyncio.Event()
        self.closed = asyncio.Event()
        self.yielded = 0

    @property
    def cleaned_up(self) -> bool:
        return self.finalized.is_set() or self.closed.is_set()

    async def __aiter__(self) -> AsyncIterator[bytes]:
        try:
            for item in self.script:
                if isinstance(item, bytes):
                    self.yielded += 1
                    yield item
                elif isinstance(item, asyncio.Event):
                    await item.wait()
                elif isinstance(item, BaseException):
                    raise item
                elif isinstance(item, _Sleep):
                    await asyncio.sleep(item.seconds)
                elif isinstance(item, _Stall):
                    await asyncio.Event().wait()
        finally:
            self.finalized.set()

    async def aclose(self) -> None:
        self.closed.set()


async def wait_cleanup(stream: GatedStream, timeout: float = 1.0) -> None:
    async def _wait() -> None:
        while not stream.cleaned_up:
            await asyncio.sleep(0.01)

    await asyncio.wait_for(_wait(), timeout)


class Upstream:
    """MockTransport handler: records requests, answers with the next scripted response."""

    def __init__(self, *responses: httpx.Response | BaseException) -> None:
        self.requests: list[httpx.Request] = []
        self._responses = list(responses)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        item = self._responses.pop(0) if len(self._responses) > 1 else self._responses[0]
        if isinstance(item, BaseException):
            raise item
        return item


def sse_response(stream: GatedStream, **extra_headers: str) -> httpx.Response:
    headers = {"content-type": "text/event-stream; charset=utf-8", **extra_headers}
    return httpx.Response(200, headers=headers, stream=stream)


@dataclass
class Gateway:
    app: Any
    upstream: Upstream
    http: httpx.AsyncClient
    opened: list[AsgiStream]

    async def open(
        self,
        *,
        method: str = "POST",
        path: str = CHAT,
        headers: dict[str, str] | list[tuple[str, str]] | None = None,
        body: bytes = b'{"message":"hi"}',
    ) -> AsgiStream:
        stream = await asyncio.wait_for(
            open_asgi_stream(
                self.app,
                method=method,
                path=path,
                headers=headers if headers is not None else {"authorization": "Bearer t"},
                body=body,
                client=(CLIENT_HOST, 5000),
            ),
            WAIT,
        )
        self.opened.append(stream)
        return stream

    async def read_all(self, stream: AsgiStream) -> bytes:
        return await asyncio.wait_for(stream.read_all(), WAIT)


@pytest.fixture
def stub_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    async def allowed(*args: Any, **kwargs: Any) -> RateLimitDecision:
        return RateLimitDecision(allowed=True, retry_after_seconds=0)

    monkeypatch.setattr(gateway_app_module, "check_rate_limit", allowed)


@pytest.fixture
def gateway_factory(stub_rate_limit: None) -> Callable[..., Any]:
    @asynccontextmanager
    async def make(
        *responses: httpx.Response | BaseException, **settings: Any
    ) -> AsyncIterator[Gateway]:
        upstream = Upstream(*responses)
        app = create_app(GatewaySettings(_env_file=None, **settings))
        http = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
        app.state.internal_http_client = http
        gateway = Gateway(app=app, upstream=upstream, http=http, opened=[])
        try:
            yield gateway
        finally:
            for stream in gateway.opened:
                await stream.aclose()
            await http.aclose()

    return make


# --- incremental delivery -----------------------------------------------------


async def test_first_frame_arrives_while_the_upstream_is_still_blocked(gateway_factory) -> None:
    gate = asyncio.Event()
    upstream_stream = GatedStream([TOKEN_A, gate, TOKEN_B, FINAL])
    async with gateway_factory(sse_response(upstream_stream)) as gateway:
        stream = await gateway.open()
        assert stream.status == 200
        chunks = stream.chunks()

        first = await asyncio.wait_for(chunks.__anext__(), WAIT)

        assert first == TOKEN_A
        assert not gate.is_set()  # the upstream has not been released: nothing was buffered
        gate.set()
        rest = b"".join([chunk async for chunk in chunks])
        assert first + rest == TOKEN_A + TOKEN_B + FINAL  # exact upstream bytes, nothing added
        await wait_cleanup(upstream_stream)


async def test_headers_of_a_relayed_stream(gateway_factory) -> None:
    upstream_stream = GatedStream([TOKEN_A, FINAL])
    response = sse_response(
        upstream_stream, **{"x-request-id": "abc", "connection": "keep-alive", "content-length": "99"}
    )
    async with gateway_factory(response) as gateway:
        stream = await gateway.open()
        await gateway.read_all(stream)

        assert stream.status == 200
        assert stream.header("content-type") == "text/event-stream; charset=utf-8"
        assert stream.header("cache-control") == "no-cache"
        assert stream.header("x-accel-buffering") == "no"
        assert stream.header("x-request-id") == "abc"
        names = {name.lower() for name, _ in stream.headers}
        assert not (names & HOP_BY_HOP_HEADERS)
        assert "content-encoding" not in names


async def test_upstream_cache_headers_are_kept_when_present(gateway_factory) -> None:
    upstream_stream = GatedStream([FINAL])
    response = sse_response(
        upstream_stream, **{"cache-control": "no-store", "x-accel-buffering": "yes"}
    )
    async with gateway_factory(response) as gateway:
        stream = await gateway.open()
        await gateway.read_all(stream)
        assert stream.header("cache-control") == "no-store"
        assert stream.header("x-accel-buffering") == "yes"


# --- upstream answers that are not a stream ----------------------------------


@pytest.mark.parametrize(
    ("status", "content_type", "body", "extra"),
    [
        (401, "application/json", b'{"detail":"not authenticated"}', {"www-authenticate": "Bearer"}),
        (422, "application/json", b'{"detail":[{"loc":["body","message"],"msg":"x","type":"y"}]}', {}),
        (403, "application/json", b'{"detail":"forbidden"}', {"x-reason": "role"}),
        (503, "application/json", b'{"detail":"busy"}', {"retry-after": "3"}),
        (200, "application/json", b'{"ok":true}', {}),
        (200, "text/plain", b"plain", {}),
    ],
)
async def test_a_non_stream_upstream_answer_is_relayed_buffered(
    gateway_factory, status: int, content_type: str, body: bytes, extra: dict[str, str]
) -> None:
    upstream_stream = GatedStream([body])
    response = httpx.Response(
        status, headers={"content-type": content_type, **extra}, stream=upstream_stream
    )
    async with gateway_factory(response) as gateway:
        stream = await gateway.open()
        got = await gateway.read_all(stream)

        assert stream.status == status
        assert got == body
        assert stream.header("content-type") == content_type
        for name, value in extra.items():
            assert stream.header(name) == value
        assert upstream_stream.cleaned_up  # the upstream response was closed


async def test_a_200_event_stream_status_is_required_for_streaming(gateway_factory) -> None:
    upstream_stream = GatedStream([b"data: x\n\n"])
    response = httpx.Response(
        202, headers={"content-type": "text/event-stream"}, stream=upstream_stream
    )
    async with gateway_factory(response) as gateway:
        stream = await gateway.open()
        got = await gateway.read_all(stream)
        assert stream.status == 202
        assert got == b"data: x\n\n"  # no appended frame: not treated as a stream


# --- terminal guarantee -------------------------------------------------------


async def test_a_transport_error_after_one_frame_appends_one_interrupted_frame(
    gateway_factory,
) -> None:
    upstream_stream = GatedStream([TOKEN_A, httpx.ReadError("boom")])
    async with gateway_factory(sse_response(upstream_stream)) as gateway:
        stream = await gateway.open()
        got = await gateway.read_all(stream)
        assert got == TOKEN_A + gateway_error_frame("upstream_interrupted")
        await wait_cleanup(upstream_stream)


async def test_a_clean_end_without_a_terminal_event_appends_one_interrupted_frame(
    gateway_factory,
) -> None:
    upstream_stream = GatedStream([TOKEN_A, TOKEN_B])
    async with gateway_factory(sse_response(upstream_stream)) as gateway:
        stream = await gateway.open()
        got = await gateway.read_all(stream)
        assert got == TOKEN_A + TOKEN_B + gateway_error_frame("upstream_interrupted")
        assert parse_sse(got)[-1] == ("error", {"code": "upstream_interrupted", "retryable": True})


@pytest.mark.parametrize("terminal", [FINAL, ERROR], ids=["final", "error"])
async def test_a_clean_end_after_a_terminal_event_adds_nothing(gateway_factory, terminal: bytes) -> None:
    upstream_stream = GatedStream([TOKEN_A, terminal])
    async with gateway_factory(sse_response(upstream_stream)) as gateway:
        stream = await gateway.open()
        assert await gateway.read_all(stream) == TOKEN_A + terminal


async def test_a_terminal_marker_split_across_two_chunks_is_detected(gateway_factory) -> None:
    cut = FINAL.index(b"final") + 2  # "...event: fi" | "nal\ndata: ..."
    upstream_stream = GatedStream([TOKEN_A + FINAL[:cut], FINAL[cut:]])
    async with gateway_factory(sse_response(upstream_stream)) as gateway:
        stream = await gateway.open()
        assert await gateway.read_all(stream) == TOKEN_A + FINAL


async def test_token_text_that_mentions_a_terminal_event_is_not_a_terminal_event(
    gateway_factory,
) -> None:
    lookalike = frame("token", {"text": "event: final"})
    upstream_stream = GatedStream([lookalike])
    async with gateway_factory(sse_response(upstream_stream)) as gateway:
        stream = await gateway.open()
        assert await gateway.read_all(stream) == lookalike + gateway_error_frame("upstream_interrupted")


async def test_a_failure_after_a_terminal_event_adds_no_second_terminal_event(
    gateway_factory,
) -> None:
    upstream_stream = GatedStream([TOKEN_A, FINAL, httpx.ReadError("late")])
    async with gateway_factory(sse_response(upstream_stream)) as gateway:
        stream = await gateway.open()
        assert await gateway.read_all(stream) == TOKEN_A + FINAL
        await wait_cleanup(upstream_stream)


# --- bounds -------------------------------------------------------------------


async def test_a_stalled_upstream_is_ended_with_an_idle_frame_and_closed(gateway_factory) -> None:
    upstream_stream = GatedStream([TOKEN_A, STALL])
    async with gateway_factory(
        sse_response(upstream_stream), gateway_stream_idle_timeout_seconds=0.1
    ) as gateway:
        stream = await gateway.open()
        got = await gateway.read_all(stream)
        assert got == TOKEN_A + gateway_error_frame("upstream_idle")
        await wait_cleanup(upstream_stream)


async def test_a_trickling_upstream_is_ended_at_the_maximum_with_a_timeout_frame(
    gateway_factory,
) -> None:
    script: list[Any] = []
    for _ in range(100):
        script += [TOKEN_A, _Sleep(0.05)]
    upstream_stream = GatedStream(script)
    async with gateway_factory(
        sse_response(upstream_stream),
        gateway_stream_idle_timeout_seconds=0.5,
        gateway_stream_max_seconds=0.3,
    ) as gateway:
        stream = await gateway.open()
        got = await gateway.read_all(stream)
        assert got.endswith(gateway_error_frame("stream_timeout"))
        assert got.count(b"event: error") == 1
        assert upstream_stream.yielded < 100
        await wait_cleanup(upstream_stream)


async def test_a_stalled_upstream_after_a_terminal_event_is_closed_without_an_added_frame(
    gateway_factory,
) -> None:
    upstream_stream = GatedStream([FINAL, STALL])
    async with gateway_factory(
        sse_response(upstream_stream), gateway_stream_idle_timeout_seconds=0.1
    ) as gateway:
        stream = await gateway.open()
        assert await gateway.read_all(stream) == FINAL
        await wait_cleanup(upstream_stream)


# --- disconnect ---------------------------------------------------------------


async def test_a_client_disconnect_closes_the_upstream_stream_promptly(gateway_factory) -> None:
    upstream_stream = GatedStream([TOKEN_A, STALL])
    async with gateway_factory(sse_response(upstream_stream)) as gateway:
        stream = await gateway.open()
        chunks = stream.chunks()
        assert await asyncio.wait_for(chunks.__anext__(), WAIT) == TOKEN_A
        assert not upstream_stream.cleaned_up

        await stream.disconnect()

        await wait_cleanup(upstream_stream, timeout=1.0)


# --- routes that must not stream ----------------------------------------------


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/knowledge/status"),
        ("POST", "/api/assistant/other"),
        ("GET", "/api/assistant/chat"),
        ("POST", "/api/assistant/chat/"),
    ],
)
async def test_every_other_route_and_method_keeps_the_buffered_forward(
    gateway_factory, monkeypatch: pytest.MonkeyPatch, method: str, path: str
) -> None:
    async def not_expected(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("forward_stream must not run for this route")

    monkeypatch.setattr(gateway_app_module, "forward_stream", not_expected)
    upstream = httpx.Response(200, json={"ok": True}, headers={"x-upstream": "1"})
    async with gateway_factory(upstream) as gateway:
        stream = await gateway.open(method=method, path=path, body=b"")
        got = await gateway.read_all(stream)

        assert len(gateway.upstream.requests) == 1
        assert stream.status == 200
        assert json.loads(got) == {"ok": True}
        assert stream.header("x-upstream") == "1"
        assert stream.header("x-accel-buffering") is None  # no streaming headers were added


# --- header hygiene and trace -------------------------------------------------


async def test_the_streaming_path_rewrites_forwarding_and_trace_headers(
    gateway_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OTEL_SDK_DISABLED", "false")
    tracer = TracerProvider().get_tracer("test-gateway-streaming")
    spoofed = "00-" + "a" * 32 + "-" + "b" * 16 + "-01"
    upstream_stream = GatedStream([FINAL])
    async with gateway_factory(sse_response(upstream_stream)) as gateway:
        with tracer.start_as_current_span("gateway") as span:
            expected_trace_id = format(span.get_span_context().trace_id, "032x")
            stream = await gateway.open(
                headers={
                    "authorization": "Bearer t",
                    "content-type": "application/json",
                    "x-forwarded-for": "198.51.100.99",
                    "x-forwarded-proto": "https",
                    "traceparent": spoofed,
                    "tracestate": "evil=1",
                    "connection": "keep-alive, x-secret",
                    "x-secret": "drop-me",
                }
            )
            await gateway.read_all(stream)

        (request,) = gateway.upstream.requests
        assert request.method == "POST"
        assert str(request.url) == f"http://assistant:8000{CHAT}"
        assert request.headers["authorization"] == "Bearer t"
        assert request.headers["x-forwarded-for"] == CLIENT_HOST
        assert request.headers["x-forwarded-proto"] == "http"
        assert "x-secret" not in request.headers
        assert "tracestate" not in request.headers
        assert request.headers["traceparent"] != spoofed
        assert re.fullmatch(
            rf"00-{expected_trace_id}-[0-9a-f]{{16}}-[0-9a-f]{{2}}", request.headers["traceparent"]
        )
        assert request.content == b'{"message":"hi"}'


# --- failures before the response head ----------------------------------------


async def test_a_connect_error_gives_the_fixed_503(gateway_factory) -> None:
    async with gateway_factory(httpx.ConnectError("refused")) as gateway:
        stream = await gateway.open()
        got = await gateway.read_all(stream)
        assert stream.status == 503
        assert json.loads(got) == {"detail": "upstream service unavailable"}


async def test_a_connect_timeout_gives_the_fixed_504(gateway_factory) -> None:
    async with gateway_factory(httpx.ConnectTimeout("slow")) as gateway:
        stream = await gateway.open()
        got = await gateway.read_all(stream)
        assert stream.status == 504
        assert json.loads(got) == {"detail": "upstream service timed out"}


# --- no start-up dependency on the assistant ----------------------------------


def test_the_gateway_has_no_start_up_dependency_on_the_assistant() -> None:
    import pathlib

    compose = pathlib.Path(__file__).resolve().parents[2] / "infra" / "docker-compose.yml"
    assert compose.exists()
    text = compose.read_text()
    match = re.search(r"^  gateway:\n(.*?)(?=^  \S)", text, re.S | re.M)
    assert match is not None
    assert "assistant" not in match.group(1)


# --- bounds consistency (A-10-6) ----------------------------------------------


def test_the_assistant_bounds_sit_under_the_gateway_bounds() -> None:
    assistant = AssistantSettings(_env_file=None)
    gateway = GatewaySettings(_env_file=None)
    database_seconds = 3.0  # the retrieval database bound (plan 10-02, A-10-6)
    worst_silent_gap = (
        assistant.search_embed_timeout_seconds
        + database_seconds
        + assistant.max_attempts * assistant.first_token_timeout_seconds
        + (assistant.max_attempts - 1) * assistant.retry_backoff_seconds
    )
    assert worst_silent_gap == pytest.approx(35.5)
    assert worst_silent_gap < gateway.gateway_stream_idle_timeout_seconds
    assert assistant.stream_total_timeout_seconds < gateway.gateway_stream_max_seconds
    assert gateway.gateway_stream_idle_timeout_seconds < gateway.gateway_stream_max_seconds



def test_the_live_read_bounds_keep_every_assistant_stream_under_the_gateway_bounds() -> None:
    """Phase 11 (11-01): a live Part A read adds `live_read_total_seconds` before the first answer text."""
    assistant = AssistantSettings(_env_file=None)
    gateway = GatewaySettings(_env_file=None)
    database_seconds = 3.0  # the retrieval database bound (plan 10-02, A-10-6)
    retrieval = assistant.search_embed_timeout_seconds + database_seconds
    provider_gap = (
        assistant.max_attempts * assistant.first_token_timeout_seconds
        + (assistant.max_attempts - 1) * assistant.retry_backoff_seconds
    )

    # First byte after a live read: embed + database + live reads.
    first_byte_gap = retrieval + assistant.live_read_total_seconds
    assert first_byte_gap < gateway.gateway_stream_idle_timeout_seconds

    # The silent gap after rendered live text (draft and report routes stream the live lines first).
    assert provider_gap < gateway.gateway_stream_idle_timeout_seconds

    # Worst total: retrieval, live reads, then the full provider budget.
    worst_total = retrieval + assistant.live_read_total_seconds + assistant.total_timeout_seconds
    assert worst_total <= assistant.stream_total_timeout_seconds
    assert assistant.stream_total_timeout_seconds < gateway.gateway_stream_max_seconds

    # Availability plus preparation: the second, normal retrieval runs after the live lines are streamed.
    gap_after_live_tokens = retrieval + provider_gap
    assert gap_after_live_tokens < gateway.gateway_stream_idle_timeout_seconds
    combined_total = 2 * retrieval + assistant.live_read_total_seconds + assistant.total_timeout_seconds
    assert combined_total <= assistant.stream_total_timeout_seconds
    assert combined_total == pytest.approx(76.0)
