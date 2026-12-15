"""Live reads: the tracer through the real chat route, then the reader's failure table (Phase 11, 11-01).

The tracer proves one slice end to end: a chat request reaches `GET /api/slots` on a recording Part A
stand-in with the caller's own token, through the real route and the real reader, and nothing leaks.
Later sections cover the allow-list, routing, headers, the status table, redaction and the settings.
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest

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


def _dt(year: int, month: int, day: int, hour: int) -> Any:
    from datetime import UTC, datetime

    return datetime(year, month, day, hour, tzinfo=UTC)


# Referenced by later sections of this module.
_UNUSED = (ANALYTICS_SUMMARY_PATH, ANALYTICS_TIMESERIES_PATH, CANNED_SUMMARY, LiveDataUnavailable)
