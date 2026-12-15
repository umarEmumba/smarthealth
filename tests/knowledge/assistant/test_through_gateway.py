"""The 10-01 tracer path through the real gateway app (Phase 10, 10-02).

The real assistant app (auth and search overridden as in 10-01, fake provider) is mounted behind
the real gateway app: `httpx.ASGITransport(app=assistant_app)` is the gateway's internal client.
No container, no network. Incremental delivery through the gateway is proven separately with a
held-open upstream in tests/gateway/test_streaming.py (`httpx.ASGITransport` buffers a body, so
this module compares the finished event lists).
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from libs.auth.roles import Role
from services.gateway import app as gateway_app_module
from services.gateway.app import create_app as create_gateway
from services.gateway.config import GatewaySettings
from services.gateway.ratelimit import RateLimitDecision
from services.knowledge.assistant.providers import FakeProvider, ProviderUnavailable
from tests.asgi_stream import open_asgi_stream, parse_sse
from tests.knowledge.assistant.conftest import (
    RecordingTransport,
    StubSearchService,
    build_test_app,
    make_hit,
    make_user,
)
from tests.knowledge.assistant.test_drafts_api import build_draft_app
from tests.knowledge.assistant.test_reports_api import build_report_app

CLINIC = "2f6c1c2e-3b9a-4d51-9d3e-0a1b2c3d4e5f"
BODY = json.dumps({"message": "What are the visiting hours?"}).encode()
JSON_HEADERS = {"content-type": "application/json", "authorization": "Bearer ignored-by-override"}
WAIT = 5


@pytest.fixture(autouse=True)
def _no_redis(monkeypatch: pytest.MonkeyPatch) -> None:
    async def allowed(*args: Any, **kwargs: Any) -> RateLimitDecision:
        return RateLimitDecision(allowed=True, retry_after_seconds=0)

    monkeypatch.setattr(gateway_app_module, "check_rate_limit", allowed)


def _hits() -> list:
    return [make_hit(), make_hit(text="Check in at the front desk.", document_id="doc-checkin", ordinal="faq-004")]


def _gateway_over(assistant_app: Any) -> tuple[Any, httpx.AsyncClient]:
    gateway = create_gateway(GatewaySettings(_env_file=None))
    internal = httpx.AsyncClient(transport=httpx.ASGITransport(app=assistant_app, client=("10.0.0.2", 1)))
    gateway.state.internal_http_client = internal
    return gateway, internal


async def _direct(assistant_app: Any, path: str = "/api/assistant/chat", body: bytes = BODY) -> httpx.Response:
    transport = httpx.ASGITransport(app=assistant_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://assistant") as client:
        return await client.post(path, headers=JSON_HEADERS, content=body)


async def _through(
    assistant_app: Any,
    headers: dict[str, str] | None = None,
    path: str = "/api/assistant/chat",
    body: bytes = BODY,
) -> tuple[int, list[tuple[str, str]], bytes]:
    gateway, internal = _gateway_over(assistant_app)
    stream = await asyncio.wait_for(
        open_asgi_stream(
            gateway,
            path=path,
            headers=JSON_HEADERS if headers is None else headers,
            body=body,
        ),
        WAIT,
    )
    try:
        received = await asyncio.wait_for(stream.read_all(), WAIT)
        return stream.status, stream.headers, received
    finally:
        await stream.aclose()
        await internal.aclose()


async def test_the_chat_stream_through_the_gateway_equals_the_direct_stream() -> None:
    app = build_test_app(
        FakeProvider(), user=make_user(Role.PATIENT, CLINIC), search_service=StubSearchService(_hits())
    )

    direct = await _direct(app)
    status, headers, body = await _through(app)

    assert direct.status_code == 200 and status == 200
    header_map = {k.lower(): v for k, v in headers}
    assert header_map["content-type"].startswith("text/event-stream")
    assert header_map["cache-control"] == "no-cache"
    assert header_map["x-accel-buffering"] == "no"
    events = parse_sse(body)
    assert events == parse_sse(direct.content)
    names = [name for name, _ in events]
    assert names[-1] == "final" and names.count("final") == 1 and "error" not in names
    assert body == direct.content  # nothing added on a normal end


async def test_a_request_without_a_token_is_a_401_json_not_a_stream() -> None:
    app = build_test_app(FakeProvider(), user=None, search_service=StubSearchService(_hits()))

    status, headers, body = await _through(app, headers={"content-type": "application/json"})

    assert status == 401
    header_map = {k.lower(): v for k, v in headers}
    assert header_map["content-type"].startswith("application/json")
    assert "x-accel-buffering" not in header_map
    assert "detail" in json.loads(body)
    assert b"visiting hours" not in body  # the request body is never echoed


async def test_a_provider_failure_after_one_token_arrives_as_token_then_one_error() -> None:
    # The gate releases the first sentence once the second one starts, so the failure comes after two deltas.
    provider = FakeProvider(
        chunks=("Visiting hours are 9 to 5 [1]. ", "Parking is free [1]. "), fail_after=2, fail_with=ProviderUnavailable()
    )
    app = build_test_app(
        provider, user=make_user(Role.PATIENT, CLINIC), search_service=StubSearchService(_hits())
    )

    status, _, body = await _through(app)

    assert status == 200
    events = parse_sse(body)
    assert [name for name, _ in events] == ["token", "error"]
    assert events[-1][1] == {"code": "provider_unavailable", "retryable": True}
    # The assistant's own error was the terminal event: the gateway added no frame of its own.
    assert b"upstream_interrupted" not in body


# --- Phase 11 (11-05): drafts and reports are streaming routes next to chat (OD-11-4) ------------------------

DRAFTS = "/api/assistant/drafts"
REPORTS = "/api/assistant/reports"
DRAFT_BODY = json.dumps({"kind": "reminder"}).encode()
REPORT_BODY = json.dumps({"kind": "daily_summary", "day": "2026-12-14"}).encode()


def _assert_sse_headers(headers: list[tuple[str, str]]) -> None:
    header_map = {k.lower(): v for k, v in headers}
    assert header_map["content-type"].startswith("text/event-stream")
    assert header_map["cache-control"] == "no-cache"
    assert header_map["x-accel-buffering"] == "no"


def _assert_one_final_last(body: bytes) -> list[tuple[str, dict[str, Any]]]:
    events = parse_sse(body)
    names = [name for name, _ in events]
    assert names[-1] == "final" and names.count("final") == 1 and "error" not in names
    assert b"upstream_interrupted" not in body
    return events


async def test_a_front_desk_reminder_draft_through_the_gateway_equals_the_direct_stream() -> None:
    provider = FakeProvider(chunks=("Visiting hours are 9 to 5 [1]. ",))
    app = build_draft_app(
        provider, user=make_user(Role.FRONT_DESK, CLINIC), search_service=StubSearchService(_hits())
    )

    direct = await _direct(app, DRAFTS, DRAFT_BODY)
    status, headers, body = await _through(app, path=DRAFTS, body=DRAFT_BODY)

    assert direct.status_code == 200 and status == 200
    _assert_sse_headers(headers)
    events = _assert_one_final_last(body)
    assert events == parse_sse(direct.content)
    assert events[-1][1]["kind"] == "draft" and events[-1][1]["draft"]["sent"] is False
    assert body == direct.content  # nothing added on a normal end


async def test_a_front_desk_daily_summary_through_the_gateway_equals_the_direct_stream() -> None:
    provider = FakeProvider(chunks=("Staff booked 48 appointments and completed 40 visits [1].",))
    recording = RecordingTransport()
    app = build_report_app(provider, user=make_user(Role.FRONT_DESK, CLINIC), http_client=recording.client())

    direct = await _direct(app, REPORTS, REPORT_BODY)
    status, headers, body = await _through(app, path=REPORTS, body=REPORT_BODY)

    assert direct.status_code == 200 and status == 200
    _assert_sse_headers(headers)
    events = _assert_one_final_last(body)
    assert events == parse_sse(direct.content)
    assert events[-1][1]["kind"] == "report"
    assert body == direct.content
    assert recording.paths() == ["/api/analytics/summary"] * 2  # one read per run (direct, then through)


async def test_a_patient_drafts_request_is_a_403_json_not_a_stream() -> None:
    provider = FakeProvider()
    search = StubSearchService(_hits())
    app = build_draft_app(provider, user=make_user(Role.PATIENT, CLINIC), search_service=search)

    status, headers, body = await _through(app, path=DRAFTS, body=DRAFT_BODY)

    assert status == 403
    header_map = {k.lower(): v for k, v in headers}
    assert header_map["content-type"].startswith("application/json")
    assert "x-accel-buffering" not in header_map
    assert "detail" in json.loads(body)
    assert not search.calls and provider.calls == 0


async def test_a_provider_reports_request_is_a_403_json_not_a_stream() -> None:
    provider = FakeProvider()
    recording = RecordingTransport()
    app = build_report_app(provider, user=make_user(Role.PROVIDER, CLINIC), http_client=recording.client())

    status, headers, body = await _through(app, path=REPORTS, body=REPORT_BODY)

    assert status == 403
    header_map = {k.lower(): v for k, v in headers}
    assert header_map["content-type"].startswith("application/json")
    assert "x-accel-buffering" not in header_map
    assert "detail" in json.loads(body)
    assert recording.requests == [] and provider.calls == 0
