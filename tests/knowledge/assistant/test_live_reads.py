"""Live reads: the tracer through the real chat route, then the reader's failure table (Phase 11, 11-01).

The tracer proves one slice end to end: a chat request reaches `GET /api/slots` on a recording Part A
stand-in with the caller's own token, through the real route and the real reader, and nothing leaks.
Later sections cover the allow-list, routing, headers, the status table, redaction and the settings.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
import structlog

from libs.auth.roles import Role
from services.knowledge.assistant.config import AssistantSettings
from services.knowledge.assistant.live_reads import (
    ANALYTICS_SUMMARY_PATH,
    ANALYTICS_TIMESERIES_PATH,
    SLOTS_PATH,
    LiveDataUnavailable,
    LiveReader,
    ReadOnlyViolation,
    reader_for,
)
from services.knowledge.assistant.providers import FakeProvider
from tests.asgi_stream import parse_sse
from tests.knowledge.search.test_query_canary import CANARY_PREFIX, find_canary, make_canary
from tests.knowledge.assistant.conftest import (
    CANNED_SUMMARY,
    RecordingTransport,
    StubSearchService,
    build_test_app,
    make_slot,
    make_user,
)

CLINIC_A = "2f6c1c2e-3b9a-4d51-9d3e-0a1b2c3d4e5f"
PROVIDER = "6d4f1b52-7a3e-4c80-9f21-5b8e0c7d9a11"
AUTH = {"content-type": "application/json", "authorization": "Bearer ignored-by-override"}
START = "2026-12-16T00:00:00+00:00"
END = "2026-12-22T00:00:00+00:00"
QUERY = {"provider_id": PROVIDER, "start": START, "end": END}


class ProbeGraph:
    """A graph stand-in whose single node makes one live read through `state["reader"]`."""

    async def astream(self, state: dict[str, Any], stream_mode: str) -> Any:
        slots = await state["reader"].get_json(SLOTS_PATH, QUERY)
        yield {"event": "token", "data": {"text": f"slots: {len(slots)}"}}
        yield {
            "event": "final",
            "data": {"kind": "answer", "reason": None, "citations": [], "usage": {}, "disclaimer": ""},
            "stats": {},
        }


def _reader(transport: RecordingTransport, token: str = "tok-live", **overrides: Any) -> LiveReader:
    from pydantic import SecretStr

    values: dict[str, Any] = {
        "client": transport.client(),
        "scheduling_url": "http://scheduling:8000",
        "analytics_url": "http://analytics:8000",
        "timeout_seconds": 4.0,
        "max_bytes": 262144,
        "token": SecretStr(token),
    }
    values.update(overrides)
    return LiveReader(**values)


async def test_tracer_chat_route_reads_slots_with_the_callers_own_token() -> None:
    canary = f"tok-{uuid.uuid4().hex}"
    recording = RecordingTransport(slots={PROVIDER: [make_slot(PROVIDER, _dt(2026, 12, 17, 9))]})
    user = make_user(Role.PATIENT, CLINIC_A, raw_token=canary)
    app = build_test_app(
        FakeProvider(), user=user, search_service=StubSearchService([]), http_client=recording.client()
    )
    app.state.assistant_graph = ProbeGraph()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://assistant") as client:
        response = await client.post("/api/assistant/chat", headers=AUTH, json={"message": "any free slots?"})

    events = parse_sse(response.content)
    assert [name for name, _ in events] == ["token", "final"]
    assert events[0][1] == {"text": "slots: 1"}
    assert len(recording.requests) == 1
    request = recording.requests[0]
    assert request.method == "GET"
    assert str(request.url).split("?")[0] == "http://scheduling:8000/api/slots"
    assert dict(request.url.params) == QUERY
    assert request.headers["authorization"] == f"Bearer {canary}"
    assert [name for name, value in request.headers.items() if canary in value] == ["authorization"]
    assert canary not in str(request.url)
    assert canary not in response.text


async def test_the_token_comes_from_the_verified_user_never_from_the_body() -> None:
    recording = RecordingTransport()
    user = make_user(Role.PATIENT, CLINIC_A, raw_token="tok-verified")
    app = build_test_app(
        FakeProvider(), user=user, search_service=StubSearchService([]), http_client=recording.client()
    )
    app.state.assistant_graph = ProbeGraph()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://assistant") as client:
        # `extra="forbid"` rejects a token in the body; the reader still holds the verified one.
        rejected = await client.post(
            "/api/assistant/chat", headers=AUTH, json={"message": "hi", "raw_token": "tok-from-body"}
        )
    assert rejected.status_code == 422
    assert recording.requests == []


async def test_an_off_list_path_raises_before_any_request() -> None:
    recording = RecordingTransport()
    reader = _reader(recording)
    with pytest.raises(ReadOnlyViolation):
        await reader.get_json("/api/appointments", {})
    assert recording.requests == []


async def test_reader_for_builds_a_reader_from_the_injected_client_and_settings() -> None:
    from types import SimpleNamespace

    recording = RecordingTransport()
    client = recording.client()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(internal_http_client=client)))
    reader = await reader_for(request, "tok-x", AssistantSettings(_env_file=None))  # type: ignore[arg-type]
    assert reader.client is client
    assert reader.scheduling_url == "http://scheduling:8000"
    assert reader.analytics_url == "http://analytics:8000"
    assert reader.timeout_seconds == 4.0


def _dt(year: int, month: int, day: int, hour: int) -> datetime:
    return datetime(year, month, day, hour, tzinfo=UTC)


# --- the path allow-list -----------------------------------------------------------------------------------

OFF_LIST_PATHS = [
    "/api/appointments",
    "/api/slots/generate",
    f"/api/slots/{uuid.uuid4()}/cancel",
    "/internal/providers/catalog",
    "/api/slots/../appointments",
    "/API/SLOTS",
    "api/slots",
    "/api/slots/",
    "/api/slots?x=1",
    "/api/visits",
    "/api/waitlist",
    "",
]


@pytest.mark.parametrize("path", OFF_LIST_PATHS)
async def test_every_off_list_path_raises_and_sends_nothing(path: str) -> None:
    recording = RecordingTransport()
    with pytest.raises(ReadOnlyViolation):
        await _reader(recording).get_json(path, {})
    assert recording.requests == []


# --- routing, method, headers ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "base"),
    [
        (SLOTS_PATH, "http://scheduling:8000"),
        (ANALYTICS_SUMMARY_PATH, "http://analytics:8000"),
        (ANALYTICS_TIMESERIES_PATH, "http://analytics:8000"),
    ],
)
async def test_each_path_goes_to_its_own_service_with_get_and_the_given_params(path: str, base: str) -> None:
    recording = RecordingTransport()
    params = {"a": "1", "metric": "appointments_booked"}
    await _reader(recording).get_json(path, params)
    assert len(recording.requests) == 1
    request = recording.requests[0]
    assert request.method == "GET"
    assert str(request.url).split("?")[0] == f"{base}{path}"
    assert dict(request.url.params) == params


async def test_the_authorization_header_is_the_only_place_the_token_travels() -> None:
    canary = f"tok-{uuid.uuid4().hex}"
    recording = RecordingTransport()
    await _reader(recording, canary).get_json(SLOTS_PATH, QUERY)
    request = recording.requests[0]
    assert request.headers["authorization"] == f"Bearer {canary}"
    assert "cookie" not in request.headers
    assert [name for name, value in request.headers.items() if canary in value] == ["authorization"]
    assert canary not in str(request.url)
    assert canary not in request.url.query.decode()


async def test_the_per_call_timeout_is_the_configured_one() -> None:
    recording = RecordingTransport()
    await _reader(recording, timeout_seconds=2.5).get_json(SLOTS_PATH, QUERY)
    timeout = recording.timeouts[0]
    assert {timeout["connect"], timeout["read"], timeout["write"], timeout["pool"]} == {2.5}


# --- the status table --------------------------------------------------------------------------------------


async def test_a_200_returns_the_parsed_list_or_object() -> None:
    slot = make_slot(PROVIDER, _dt(2026, 12, 17, 9))
    recording = RecordingTransport(slots={PROVIDER: [slot]})
    reader = _reader(recording)
    assert await reader.get_json(SLOTS_PATH, QUERY) == [slot]
    assert await reader.get_json(ANALYTICS_SUMMARY_PATH, {}) == CANNED_SUMMARY


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, "live_denied"),
        (403, "live_denied"),
        (302, "live_unavailable"),
        (404, "live_unavailable"),
        (422, "live_unavailable"),
        (500, "live_unavailable"),
        (503, "live_unavailable"),
    ],
)
async def test_a_failing_status_maps_to_one_fixed_code_without_a_retry_or_redirect(status: int, code: str) -> None:
    recording = RecordingTransport()
    recording.status[SLOTS_PATH] = status
    recording.headers[SLOTS_PATH] = {"location": "http://scheduling:8000/api/appointments"}
    with pytest.raises(LiveDataUnavailable) as excinfo:
        await _reader(recording).get_json(SLOTS_PATH, QUERY)
    assert excinfo.value.code == code
    assert recording.paths() == [SLOTS_PATH]  # exactly one request: no retry, redirect not followed


@pytest.mark.parametrize("exc_type", [httpx.ConnectTimeout, httpx.ReadTimeout])
async def test_a_timeout_maps_to_live_timeout(exc_type: type[Exception]) -> None:
    recording = RecordingTransport()
    recording.raises[SLOTS_PATH] = exc_type("slow")
    with pytest.raises(LiveDataUnavailable) as excinfo:
        await _reader(recording).get_json(SLOTS_PATH, QUERY)
    assert excinfo.value.code == "live_timeout"
    assert recording.paths() == [SLOTS_PATH]


async def test_a_connect_error_maps_to_live_unavailable() -> None:
    recording = RecordingTransport()
    recording.raises[SLOTS_PATH] = httpx.ConnectError("refused")
    with pytest.raises(LiveDataUnavailable) as excinfo:
        await _reader(recording).get_json(SLOTS_PATH, QUERY)
    assert excinfo.value.code == "live_unavailable"
    assert recording.paths() == [SLOTS_PATH]


@pytest.mark.parametrize(
    "body",
    [b"x" * 5000, b"{not json", b'"a scalar"', b"42", b"null"],
    ids=["oversized", "invalid-json", "string-scalar", "number-scalar", "null"],
)
async def test_a_malformed_body_maps_to_live_malformed(body: bytes) -> None:
    recording = RecordingTransport()
    recording.body[SLOTS_PATH] = body
    reader = _reader(recording, max_bytes=4096)
    with pytest.raises(LiveDataUnavailable) as excinfo:
        await reader.get_json(SLOTS_PATH, QUERY)
    assert excinfo.value.code == "live_malformed"
    assert recording.paths() == [SLOTS_PATH]


async def test_a_body_exactly_at_the_cap_is_accepted() -> None:
    recording = RecordingTransport()
    body = b"[" + b" " * 4000 + b"]"
    recording.body[SLOTS_PATH] = body
    assert await _reader(recording, max_bytes=len(body)).get_json(SLOTS_PATH, QUERY) == []


# --- redaction ---------------------------------------------------------------------------------------------


def _event_text(events: list[dict[str, Any]]) -> str:
    return "\n".join(json.dumps(event, default=str, sort_keys=True) for event in events)


async def test_the_token_never_reaches_a_repr_exception_or_log_event(caplog: pytest.LogCaptureFixture) -> None:
    canary = make_canary()
    caplog.set_level(logging.DEBUG)
    failures: list[BaseException] = []
    with structlog.testing.capture_logs() as captured:
        for status in (401, 500, 302):
            recording = RecordingTransport()
            recording.status[SLOTS_PATH] = status
            reader = _reader(recording, canary)
            try:
                await reader.get_json(SLOTS_PATH, QUERY)
            except LiveDataUnavailable as exc:
                failures.append(exc)
        recording = RecordingTransport()
        recording.raises[SLOTS_PATH] = httpx.ReadTimeout(f"timed out for {canary}")
        try:
            await _reader(recording, canary).get_json(SLOTS_PATH, QUERY)
        except LiveDataUnavailable as exc:
            failures.append(exc)
        try:
            await _reader(recording, canary).get_json("/api/appointments", {})
        except ReadOnlyViolation as exc:
            failures.append(exc)

    reader = _reader(RecordingTransport(), canary)
    sinks = {
        "repr": repr(reader),
        "str": str(reader),
        "exceptions": "\n".join(f"{exc!s}|{exc!r}|{exc.args!r}" for exc in failures),
        "causes": "\n".join(repr(exc.__cause__) + repr(exc.__context__) for exc in failures),
        "structlog": _event_text(captured),
        "caplog": caplog.text,
    }
    assert len(failures) == 5
    assert find_canary(sinks, canary) == []


async def test_a_response_body_never_reaches_an_exception_or_log_event(caplog: pytest.LogCaptureFixture) -> None:
    canary = CANARY_PREFIX + uuid.uuid4().hex
    recording = RecordingTransport()
    recording.status[SLOTS_PATH] = 500
    recording.body[SLOTS_PATH] = json.dumps({"detail": f"database said {canary}"}).encode()
    caplog.set_level(logging.DEBUG)
    with structlog.testing.capture_logs() as captured:
        with pytest.raises(LiveDataUnavailable) as excinfo:
            await _reader(recording).get_json(SLOTS_PATH, QUERY)
    sinks = {
        "exception": f"{excinfo.value!s}|{excinfo.value!r}|{excinfo.value.args!r}",
        "structlog": _event_text(captured),
        "caplog": caplog.text,
    }
    assert find_canary(sinks, canary) == []


async def test_each_failure_logs_one_event_with_only_resource_and_code() -> None:
    capture_added = {"event", "log_level", "level", "timestamp"}
    for status, resource, code in ((500, "slots", "live_unavailable"), (403, "slots", "live_denied")):
        recording = RecordingTransport()
        recording.status[SLOTS_PATH] = status
        with structlog.testing.capture_logs() as captured:
            with pytest.raises(LiveDataUnavailable):
                await _reader(recording).get_json(SLOTS_PATH, QUERY)
        assert len(captured) == 1
        assert captured[0]["event"] == "assistant.live_read.failed"
        assert set(captured[0]) - capture_added == {"resource", "code"}
        assert (captured[0]["resource"], captured[0]["code"]) == (resource, code)


async def test_the_analytics_resources_have_their_own_labels() -> None:
    labels = {}
    for path in (ANALYTICS_SUMMARY_PATH, ANALYTICS_TIMESERIES_PATH):
        recording = RecordingTransport()
        recording.status[path] = 500
        with structlog.testing.capture_logs() as captured:
            with pytest.raises(LiveDataUnavailable):
                await _reader(recording).get_json(path, {})
        labels[path] = captured[0]["resource"]
    assert labels == {
        ANALYTICS_SUMMARY_PATH: "analytics_summary",
        ANALYTICS_TIMESERIES_PATH: "analytics_timeseries",
    }


# --- settings bounds ---------------------------------------------------------------------------------------


def test_the_phase_11_settings_load_with_their_defaults() -> None:
    cfg = AssistantSettings(_env_file=None)
    assert (cfg.scheduling_service_url, cfg.analytics_service_url) == ("http://scheduling:8000", "http://analytics:8000")
    assert (cfg.live_read_timeout_seconds, cfg.live_read_total_seconds, cfg.live_read_max_bytes) == (4.0, 6.0, 262144)
    assert (cfg.booking_retrieval_k, cfg.booking_max_providers, cfg.booking_slots_per_provider) == (10, 3, 5)
    assert (cfg.booking_window_max_days, cfg.booking_horizon_days) == (7, 14)
    assert (cfg.draft_max_facts, cfg.draft_max_output_tokens, cfg.draft_topic_max_chars) == (4, 400, 200)
    assert (cfg.report_window_max_days, cfg.report_default_window_days, cfg.report_max_output_tokens) == (31, 7, 300)


@pytest.mark.parametrize(
    "overrides",
    [
        {"ASSISTANT_LIVE_READ_TIMEOUT_SECONDS": 7.0, "ASSISTANT_LIVE_READ_TOTAL_SECONDS": 6.0},
        {"ASSISTANT_BOOKING_RETRIEVAL_K": 30},
        {"ASSISTANT_BOOKING_WINDOW_MAX_DAYS": 7, "ASSISTANT_BOOKING_HORIZON_DAYS": 5},
        {"ASSISTANT_REPORT_DEFAULT_WINDOW_DAYS": 20, "ASSISTANT_REPORT_WINDOW_MAX_DAYS": 10},
    ],
    ids=["live-timeout-over-total", "retrieval-k-over-search-max", "window-over-horizon", "report-default-over-max"],
)
def test_inconsistent_phase_11_bounds_are_rejected(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        AssistantSettings(_env_file=None, **overrides)


@pytest.mark.parametrize(
    "overrides",
    [
        {"ASSISTANT_LIVE_READ_TIMEOUT_SECONDS": 0.1},
        {"ASSISTANT_LIVE_READ_MAX_BYTES": 10},
        {"ASSISTANT_BOOKING_WINDOW_MAX_DAYS": 8},
        {"ASSISTANT_BOOKING_HORIZON_DAYS": 29},
        {"ASSISTANT_REPORT_WINDOW_MAX_DAYS": 32},
    ],
)
def test_out_of_range_phase_11_knobs_are_rejected(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        AssistantSettings(_env_file=None, **overrides)
