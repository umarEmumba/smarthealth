"""Assistant app factory: `POST /api/assistant/chat` as a Server-Sent Events stream (Phase 10, 10-01, 10-06).

Mirrors services/knowledge/app.py (health, a 422 handler that never echoes input, a body cap,
tracing, HTTP metrics). Every bearer token is verified LOCALLY with the shared `JwksClient`; the
retrieval scope (role, clinic) comes from the verified token only, and a request cannot name a role
or a scope (C-3). A `clinic_id` in the body can only narrow an admin or repeat the caller's own clinic.

Route order, all before any stream starts: authentication (401), body validation (422, no input
echoed), scope pre-check (403, the same fixed body as the search route), bounded history, admission
(503 with Retry-After). Only then does the response stream.

Stream contract (OD-10-7): three event names, `token`, `final`, `error`; exactly one terminal event
(`final` or `error`) ends every stream and nothing follows it. Frames are `event: <name>` newline
`data: <one-line JSON>` blank line, written by `encode_sse` (no third-party SSE library). The stream
has a wall-clock cap that ends it with a `stream_timeout` error event; a client disconnect cancels
the graph, closes the provider stream and frees the admission ticket.

Conversation context is stateless and client-held (OD-10-2): the request carries `history`, the
server bounds it and stores nothing.

Hygiene (C-2): one `assistant.chat` log event and one `assistant.chat` span per stream, both with
role, kind or error code, reason, counts, token counts and duration only, never the message, history,
chunks or answer. The span is not made the current span: an async generator that yields must not
hold a context token across suspension (linking it into the gateway trace is Phase 12, AIOBS-02).
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, Literal

import anyio
from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from opentelemetry import trace
from pydantic import BaseModel, ConfigDict, Field, field_validator

from libs.auth.current_user import AuthenticatedUser, get_current_user
from libs.auth.jwks_client import JwksClient
from libs.body_limit import BodyLimitMiddleware
from libs.health import build_health_router
from libs.observability.http_metrics import instrument_http
from libs.observability.logging import configure_logging, get_logger
from libs.observability.otel import setup_tracing
from services.knowledge.assistant.config import settings
from services.knowledge.assistant.graph import STAT_KEYS, GraphDeps, build_graph, tracing_is_on
from services.knowledge.assistant.guards import normalize_history
from services.knowledge.assistant.live_reads import reader_for
from services.knowledge.assistant.resilience import Ticket, build_runtime
from services.knowledge.scope import Principal, ScopeDenied, resolve_scope
from services.knowledge.search.service import SearchService, build_search_service

log = get_logger(__name__)

SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
SSE_MEDIA_TYPE = "text/event-stream; charset=utf-8"
TERMINAL_EVENTS = frozenset({"final", "error"})
HISTORY_MAX_ITEMS = 40  # request-level cap; the prompt gets far fewer (see `normalize_history`)

_RETRY_AFTER = {"Retry-After": "5"}
_BUSY_BODY = {"detail": "assistant busy"}
_SCOPE_BODY = {"detail": "clinic not in scope"}

router = APIRouter(prefix="/api/assistant", tags=["assistant"])


def _not_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("text is blank")
    return value


class HistoryMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=settings.history_item_max_chars)

    _content_not_blank = field_validator("content")(_not_blank)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=settings.chat_message_max_chars)
    history: list[HistoryMessage] = Field(default_factory=list, max_length=HISTORY_MAX_ITEMS)
    clinic_id: uuid.UUID | None = None

    _message_not_blank = field_validator("message")(_not_blank)

    @field_validator("clinic_id", mode="before")
    @classmethod
    def _clinic_is_a_uuid(cls, value: Any) -> Any:
        # A fixed message: pydantic's own UUID error quotes a character of the offending input.
        if value is None or isinstance(value, uuid.UUID):
            return value
        if isinstance(value, str):
            try:
                return uuid.UUID(value)
            except ValueError:
                pass
        raise ValueError("clinic_id is malformed")


def encode_sse(event: str, data: dict[str, Any]) -> str:
    """One SSE frame. Compact JSON escapes every newline, so `data` is always a single line."""
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


async def get_search_service(request: Request) -> SearchService:
    """The process's search service, composed once on the first request and reused (same pattern as knowledge)."""
    service = getattr(request.app.state, "search_service", None)
    if service is None:
        service = build_search_service(settings)
        request.app.state.search_service = service
    return service


class _Outcome:
    """What one stream ended in. Holds counts and fixed labels only, never text."""

    def __init__(self, role: str) -> None:
        self.role = role
        self.kind: str = "disconnect"
        self.reason: str | None = None
        self.code: str | None = None
        self.stats: dict[str, int] = {}
        self.input_tokens = 0
        self.output_tokens = 0

    def from_terminal(self, event: str, data: dict[str, Any], stats: dict[str, int] | None) -> None:
        self.stats = dict(stats or {})
        if event == "final":
            self.kind = str(data.get("kind", "answer"))
            self.reason = data.get("reason")
            usage = data.get("usage") or {}
            self.input_tokens = int(usage.get("input_tokens", 0))
            self.output_tokens = int(usage.get("output_tokens", 0))
        else:
            self.kind = "error"
            self.code = str(data.get("code", "internal"))

    def fields(self, duration_ms: int) -> dict[str, Any]:
        counts = {key: int(self.stats.get(key, 0)) for key in STAT_KEYS}
        fields: dict[str, Any] = {"role": self.role, "kind": self.kind, **counts}
        if self.reason is not None:
            fields["reason"] = self.reason
        if self.code is not None:
            fields["code"] = self.code
        fields["input_tokens"] = self.input_tokens
        fields["output_tokens"] = self.output_tokens
        fields["duration_ms"] = duration_ms
        return fields


def _record(span: Any, outcome: _Outcome, started: float) -> None:
    fields = outcome.fields(int((time.monotonic() - started) * 1000))
    log.info("assistant.chat", **fields)
    # Literal keys only (tests/knowledge/test_metric_labels.py pins them): role, kind, reason, code,
    # counts, token counts and duration. Never the message, history, chunks or answer.
    try:
        span.set_attribute("assistant.role", fields["role"])
        span.set_attribute("assistant.kind", fields["kind"])
        if "reason" in fields:
            span.set_attribute("assistant.reason", fields["reason"])
        if "code" in fields:
            span.set_attribute("assistant.code", fields["code"])
        span.set_attribute("assistant.retrieved", fields["retrieved"])
        span.set_attribute("assistant.included", fields["included"])
        span.set_attribute("assistant.released", fields["released"])
        span.set_attribute("assistant.dropped", fields["dropped"])
        span.set_attribute("assistant.blocked", fields["blocked"])
        span.set_attribute("assistant.cited", fields["cited"])
        span.set_attribute("assistant.input_tokens", fields["input_tokens"])
        span.set_attribute("assistant.output_tokens", fields["output_tokens"])
        span.set_attribute("assistant.duration_ms", fields["duration_ms"])
        span.end()
    except Exception:  # noqa: BLE001, S110 - telemetry must never break a response
        pass


async def _pump(events: Any, queue: "asyncio.Queue[tuple[str, Any]]") -> None:
    """Move graph items into a one-slot queue (backpressure) as a plain task of its own.

    The graph runs in this task, not in the request task: Starlette cancels the request task through
    a level-triggered cancel scope when the client goes away, and that cancellation would also
    interrupt LangGraph's own clean-up awaits, leaving the generate node (and so the provider
    stream and its slot) running. A task of its own is cancelled once, unwinds fully, and the
    provider stream is closed by the node's `aclosing`.
    """
    try:
        async for item in events:
            await queue.put(("item", item))
        await queue.put(("end", None))
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - reported as a fixed code; the class name only is logged
        log.warning("assistant.chat.failed", error=type(exc).__name__)
        await queue.put(("failed", None))


async def _stop_graph(events: Any, pump: "asyncio.Future[None] | None") -> None:
    """Cancel the graph task and wait for it to unwind, shielded from a disconnect cancellation."""
    with anyio.CancelScope(shield=True):
        if pump is not None:
            if not pump.done():
                pump.cancel()
            await asyncio.wait({pump})
            if not pump.cancelled():
                pump.exception()  # retrieved, so it is never reported as "never retrieved"
        aclose = getattr(events, "aclose", None)
        if aclose is not None:
            try:
                await aclose()
            except Exception as exc:  # noqa: BLE001 - best effort; only the class name is logged
                log.warning("assistant.chat.close_failed", error=type(exc).__name__)


async def _event_stream(
    app: FastAPI, graph: Any, state: dict[str, Any], ticket: Ticket, role: str
) -> AsyncIterator[str]:
    started = time.monotonic()
    span = app.state.tracer.start_span("assistant.chat")
    outcome = _Outcome(role)
    events: Any = None
    pump: asyncio.Future[None] | None = None
    terminal: tuple[str, dict[str, Any]] | None = None
    failure_code: str | None = None
    try:
        if tracing_is_on():
            # LangGraph would hand the run, question included, to a tracer before any node ran.
            failure_code = "internal"
        else:
            events = graph.astream(state, stream_mode="custom")
            queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue(maxsize=1)
            pump = asyncio.ensure_future(_pump(events, queue))
            loop = asyncio.get_running_loop()
            deadline = loop.time() + settings.stream_total_timeout_seconds
            while terminal is None:
                try:
                    async with asyncio.timeout(max(deadline - loop.time(), 0.0)):
                        kind, payload = await queue.get()
                except TimeoutError:
                    failure_code = "stream_timeout"
                    break
                if kind == "end":
                    break
                if kind == "failed":
                    failure_code = "internal"
                    break
                event, data = payload["event"], payload["data"]
                if event in TERMINAL_EVENTS:
                    terminal = (event, data)
                    outcome.from_terminal(event, data, payload.get("stats"))
                yield encode_sse(event, data)
        if terminal is None:
            code = failure_code or "internal"
            data = {"code": code, "retryable": code == "stream_timeout"}
            terminal = ("error", data)
            outcome.from_terminal("error", data, None)
            yield encode_sse("error", data)
    finally:
        try:
            await _stop_graph(events, pump)
        finally:
            ticket.release()
            _record(span, outcome, started)


class _ChatResponse(StreamingResponse):
    """A streaming response that always closes its body iterator and frees the admission ticket.

    A client disconnect cancels `stream_response`; if that lands while the generator is suspended at
    a `yield` the generator is not unwound by the cancellation, so it is closed explicitly here, and
    the ticket is released even when the generator never started.
    """

    def __init__(self, content: AsyncIterator[str], *, ticket: Ticket, **kwargs: Any) -> None:
        super().__init__(content, **kwargs)
        self._ticket = ticket

    async def stream_response(self, send: Any) -> None:
        try:
            await super().stream_response(send)
        finally:
            with anyio.CancelScope(shield=True):
                aclose = getattr(self.body_iterator, "aclose", None)
                if aclose is not None:
                    try:
                        await aclose()
                    except Exception as exc:  # noqa: BLE001 - best effort; only the class name is logged
                        log.warning("assistant.chat.close_failed", error=type(exc).__name__)
            self._ticket.release()


async def _stream(
    request: Request, user: AuthenticatedUser, graph: Any, state: dict[str, Any]
) -> StreamingResponse | JSONResponse:
    """Admission, then the SSE stream of `graph` over `state`: shared by every assistant route (11-01).

    Admission (the bulkhead ticket and its 503) stays after validation and before the graph, as in
    Phase 10; the carried-over review items about this order (WR-01, IN-01) are deliberately untouched.
    """
    ticket = request.app.state.bulkhead.admit(user.sub)
    if ticket is None:
        return JSONResponse(status_code=503, content=_BUSY_BODY, headers=_RETRY_AFTER)
    return _ChatResponse(
        _event_stream(request.app, graph, state, ticket, user.role.value),
        ticket=ticket,
        media_type=SSE_MEDIA_TYPE,
        headers=SSE_HEADERS,
    )


@router.post("/chat", response_model=None)
async def chat(
    body: ChatRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    search_service: SearchService = Depends(get_search_service),
) -> StreamingResponse | JSONResponse:
    principal = Principal(role=user.role, clinic_id=user.clinic_id)
    try:
        resolve_scope(principal, body.clinic_id)
    except ScopeDenied:
        return JSONResponse(status_code=403, content=_SCOPE_BODY)

    history = normalize_history(
        body.history,
        max_messages=min(settings.history_max_messages, 2 * settings.history_max_turns),
        max_chars=settings.history_max_chars,
        item_max_chars=settings.history_item_max_chars,
    )
    state = {
        "message": body.message,
        "history": history,
        "principal": principal,
        "clinic_id": body.clinic_id,
        "search_service": search_service,
        # Live Part A reads run with the caller's own verified token, never one from the body (11-01).
        "reader": await reader_for(request, user.raw_token, settings),
    }
    return await _stream(request, user, request.app.state.assistant_graph, state)


async def _close_quietly(resource: Any, name: str) -> None:
    """Await `resource.aclose()`; a failing closer is logged by class name only and never raised (WR-04)."""
    if resource is None:
        return
    try:
        await resource.aclose()
    except Exception as exc:  # noqa: BLE001 - shutdown must finish; only the class name is logged
        log.warning("assistant.shutdown.close_failed", resource=name, error=type(exc).__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    try:
        yield
    finally:
        # The search embedder's HTTP client and the provider's SDK client (Phase 6 review WR-04,
        # for this process). Each closer is independent: one failing does not skip the other.
        await _close_quietly(getattr(app.state, "search_service", None), "search_service")
        await _close_quietly(getattr(app.state, "llm_provider", None), "llm_provider")


def create_app() -> FastAPI:
    app = FastAPI(title="SmartHealth Assistant Service", lifespan=lifespan)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        # FastAPI's default 422 body echoes the offending input, and the input here is a patient
        # question; only location, message and type are returned (T-10-02).
        errors = [
            {"loc": list(error["loc"]), "msg": error["msg"], "type": error["type"]} for error in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": errors})

    # No database getter: the container stays healthy when the database is slow; retrieval
    # failures surface per request as an `error` event.
    app.include_router(build_health_router("assistant"))
    app.include_router(router)

    app.state.key_resolver = JwksClient.from_settings(settings)
    app.state.internal_http_client = None
    runtime = build_runtime(settings)
    app.state.llm_provider = runtime.provider
    app.state.bulkhead = runtime.bulkhead
    app.state.assistant_graph = build_graph(GraphDeps(provider=runtime.provider, settings=settings))
    # A seam so the hygiene tests can substitute an in-memory tracer.
    app.state.tracer = trace.get_tracer("services.knowledge.assistant")

    app.add_middleware(BodyLimitMiddleware, max_bytes=lambda: settings.chat_max_body_bytes)

    setup_tracing(app, service_name="smarthealth-assistant")
    instrument_http(app).expose(app)
    return app


app = create_app()
