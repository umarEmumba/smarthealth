"""Analytics reports through the real route and the real report graph (Phase 11, 11-04; COMM-03).

The real compiled report graph runs in every test; Part A analytics (a recording transport) and the model
are stubs. The tracer proves one slice end to end: a front desk user asks for a daily summary, the figures
are read from the analytics summary with the caller's own token, rendered by code, and a narrative held to
those figures follows; the stream ends with one `final` event of kind `report`.
"""

from __future__ import annotations

import asyncio
import datetime
import json
import re
import time
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from libs.auth.current_user import AuthenticatedUser
from libs.auth.roles import Role
from services.knowledge.assistant.answers import DISCLAIMER
from services.knowledge.assistant.comm_graph import build_report_graph
from services.knowledge.assistant.config import settings
from services.knowledge.assistant.graph import GraphDeps
from services.knowledge.assistant.live_reads import LiveReader
from services.knowledge.assistant.providers import FakeProvider
from services.knowledge.assistant.reports import (
    DEPARTMENT_LIMITATION,
    REPORT_SYSTEM_PROMPT,
    parse_summary,
    render_daily,
)
from services.knowledge.assistant.resilience import Bulkhead
from services.knowledge.phi_guard import find_patient_shaped
from tests.asgi_stream import parse_sse
from tests.knowledge.assistant.conftest import (
    CANNED_SUMMARY,
    RecordingTransport,
    build_test_app,
    make_user,
    terminal_of,
)

CLINIC_A = "2f6c1c2e-3b9a-4d51-9d3e-0a1b2c3d4e5f"
CLINIC_B = "9c8b7a6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d"
AUTH = {"content-type": "application/json", "authorization": "Bearer ignored-by-override"}
DAY = "2026-12-14"
SUMMARY_URL = "http://analytics:8000/api/analytics/summary"
UUID_SHAPED = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def build_report_app(provider: Any, *, user: AuthenticatedUser | None, http_client: Any = None, bulkhead: Any = None) -> Any:
    """`build_test_app(...)` plus `app.state.report_graph` rebuilt over `provider` (11-05 imports it)."""
    app = build_test_app(provider, user=user, http_client=http_client, bulkhead=bulkhead)
    app.state.report_graph = build_report_graph(GraphDeps(provider=provider, settings=settings))
    return app


async def post_report(
    app: Any, body: dict[str, Any] | bytes, headers: dict[str, str] | None = None
) -> tuple[httpx.Response, list[tuple[str, dict[str, Any]]]]:
    """POST /api/assistant/reports; the parsed SSE events are empty unless the response is a stream."""
    content = body if isinstance(body, bytes) else json.dumps(body).encode()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://assistant") as client:
        response = await client.post("/api/assistant/reports", headers=headers or AUTH, content=content)
    streamed = response.headers.get("content-type", "").startswith("text/event-stream")
    return response, parse_sse(response.content) if streamed else []


# --- tracer ---------------------------------------------------------------------------------------------------


async def test_tracer_front_desk_daily_summary_streams_code_rendered_figures_then_a_gated_narrative() -> None:
    canary = "CANARY-TOKEN-0f3a9c"
    provider = FakeProvider(chunks=("Staff booked 48 appointments and completed 40 visits [1].",))
    recording = RecordingTransport()
    app = build_report_app(
        provider,
        user=make_user(Role.FRONT_DESK, CLINIC_A, raw_token=canary),
        http_client=recording.client(),
    )

    response, events = await post_report(app, {"kind": "daily_summary", "day": DAY})

    assert response.status_code == 200
    names = [name for name, _ in events]
    assert names[-1] == "final" and names.count("final") == 1 and "error" not in names
    assert set(names[:-1]) == {"token"}

    lines = render_daily(parse_summary(CANNED_SUMMARY), datetime.date.fromisoformat(DAY), "your clinic")
    tokens = [data["text"] for name, data in events if name == "token"]
    assert tokens[: len(lines)] == [line + "\n" for line in lines]
    assert tokens[len(lines) :] == ["\nStaff booked 48 appointments and completed 40 visits.\n"]  # marker stripped

    final = events[-1][1]
    assert final["kind"] == "report" and final["reason"] is None and final["citations"] == []
    report = final["report"]
    assert report["kind"] == "daily_summary"
    assert report["window"] == {"start": DAY, "end": DAY}
    assert report["scope"] == "clinic"
    assert report["figures"] == {
        "total_patients": 120,
        "appointments_booked": 48,
        "completed_visits": 40,
        "cancellation_rate": 0.125,
        "average_wait_seconds": 540.0,
    }
    assert report["series"] == [] and report["limitations"] == [] and report["narrative"] is True

    # Exactly one analytics read, with the caller's own token, scoped to the caller's clinic and the day.
    assert len(recording.requests) == 1
    sent = recording.requests[0]
    assert str(sent.url).split("?")[0] == SUMMARY_URL
    assert sent.method == "GET"
    assert sent.url.params["from"] == DAY and sent.url.params["to"] == DAY
    assert sent.url.params["clinic_id"] == CLINIC_A
    assert sent.headers["authorization"] == f"Bearer {canary}"
    assert canary not in str(sent.url) and canary not in response.text

    # The model saw the rendered figures and the kind only: no id, no clinic, no token.
    assert provider.calls == 1
    request = provider.last_request
    assert request is not None and request.system == REPORT_SYSTEM_PROMPT
    prompt = request.messages[0].content
    for line in lines:
        assert line.replace("&", "&amp;") in prompt
    assert not UUID_SHAPED.search(prompt) and CLINIC_A not in prompt and canary not in prompt


# --- helpers for the behaviour tests ---------------------------------------------------------------------------

NO_AUTH = {"content-type": "application/json"}
SERIES_URL = "http://analytics:8000/api/analytics/timeseries"
UTIL_WINDOW = {"start": "2026-12-08", "end": "2026-12-14"}
BOOKED = [{"day": "2026-12-08", "value": 18}, {"day": "2026-12-09", "value": 20}, {"day": "2026-12-10", "value": 10}]
COMPLETED = [{"day": "2026-12-08", "value": 15}, {"day": "2026-12-09", "value": 17}, {"day": "2026-12-10", "value": 8}]
SERIES = {"appointments_booked": BOOKED, "completed_visits": COMPLETED}
GOOD_SENTENCE = "Staff booked 48 appointments and completed 40 visits [1]."
STRICT_KINDS = ("daily_summary", "utilisation")


def body_for(kind: str, **extra: Any) -> dict[str, Any]:
    window = {"day": DAY} if kind == "daily_summary" else dict(UTIL_WINDOW)
    return {"kind": kind, **window, **extra}


def assert_one_terminal_last(events: list[tuple[str, dict[str, Any]]]) -> None:
    names = [name for name, _ in events]
    assert names, "empty stream"
    assert names[-1] in ("final", "error")
    assert sum(name in ("final", "error") for name in names) == 1


def text_of(events: list[tuple[str, dict[str, Any]]]) -> str:
    return "".join(data["text"] for name, data in events if name == "token")


def untouched(provider: Any, recording: RecordingTransport) -> bool:
    return provider.calls == 0 and not recording.requests


def make_reader(recording: RecordingTransport) -> LiveReader:
    return LiveReader(
        client=recording.client(),
        scheduling_url=settings.scheduling_service_url,
        analytics_url=settings.analytics_service_url,
        timeout_seconds=settings.live_read_timeout_seconds,
        max_bytes=settings.live_read_max_bytes,
        token=SecretStr("graph-level-token"),
    )


async def run_report(provider: Any, recording: RecordingTransport, kind: str = "daily_summary", **state: Any) -> list[dict[str, Any]]:
    """Run the real report graph once (no app, no HTTP) and return every custom-stream item."""
    graph = build_report_graph(GraphDeps(provider=provider, settings=settings))
    window = (datetime.date(2026, 12, 14),) * 2 if kind == "daily_summary" else (datetime.date(2026, 12, 8), datetime.date(2026, 12, 14))
    state = {"kind": kind, "window": window, "clinic_id": None, "scope_label": "all clinics", "reader": make_reader(recording), **state}
    return [item async for item in graph.astream(state, stream_mode="custom")]


# --- the utilisation flow ---------------------------------------------------------------------------------------


async def test_utilisation_reads_three_aggregates_with_one_window_and_states_the_department_limitation() -> None:
    provider = FakeProvider(chunks=(GOOD_SENTENCE,))
    recording = RecordingTransport(series=SERIES)
    app = build_report_app(provider, user=make_user(Role.FRONT_DESK, CLINIC_A), http_client=recording.client())

    response, events = await post_report(app, {"kind": "utilisation", **UTIL_WINDOW})

    assert response.status_code == 200
    assert_one_terminal_last(events)

    # Three GETs, identical window and clinic, one summary and one series per metric.
    assert len(recording.requests) == 3 and {r.method for r in recording.requests} == {"GET"}
    assert sorted(r.url.path for r in recording.requests) == [
        "/api/analytics/summary",
        "/api/analytics/timeseries",
        "/api/analytics/timeseries",
    ]
    for sent in recording.requests:
        assert sent.url.params["from"] == "2026-12-08" and sent.url.params["to"] == "2026-12-14"
        assert sent.url.params["clinic_id"] == CLINIC_A
    assert sorted(r.url.params["metric"] for r in recording.requests if "metric" in r.url.params) == [
        "appointments_booked",
        "completed_visits",
    ]

    text = text_of(events)
    assert text.startswith("Clinic-level utilisation report for 2026-12-08 to 2026-12-14 (your clinic)\n")
    assert "Completion rate: 83.3%\n" in text
    assert "2026-12-08: booked 18, completed 15\n" in text
    assert "2026-12-09: booked 20, completed 17\n" in text
    assert "2026-12-10: booked 10, completed 8\n" in text
    assert DEPARTMENT_LIMITATION + "\n" in text  # streamed exactly as the constant

    final = events[-1][1]
    assert final["kind"] == "report" and final["reason"] is None and final["disclaimer"] == DISCLAIMER
    report = final["report"]
    assert report["kind"] == "utilisation" and report["scope"] == "clinic"
    assert report["window"] == {"start": "2026-12-08", "end": "2026-12-14"}
    assert report["limitations"] == [DEPARTMENT_LIMITATION]
    assert report["figures"]["completion_rate"] == 0.8333
    assert report["figures"]["appointments_booked"] == 48 and report["figures"]["completed_visits"] == 40
    assert report["series"] == [
        {"day": "2026-12-08", "booked": 18, "completed": 15},
        {"day": "2026-12-09", "booked": 20, "completed": 17},
        {"day": "2026-12-10", "booked": 10, "completed": 8},
    ]
    # COMM-03 as amended: clinic level only. No department key and no per-department figure exists.
    assert json.dumps(report).lower().count("department") == 1  # the limitation sentence, nothing else


async def test_the_three_utilisation_reads_run_concurrently_not_one_after_another() -> None:
    recording = RecordingTransport(series=SERIES)
    for path in ("/api/analytics/summary", "/api/analytics/timeseries"):
        recording.delay[path] = 0.3
    app = build_report_app(FakeProvider(chunks=(GOOD_SENTENCE,)), user=make_user(Role.ADMIN), http_client=recording.client())

    started = time.perf_counter()
    response, events = await post_report(app, {"kind": "utilisation", **UTIL_WINDOW})
    elapsed = time.perf_counter() - started

    assert response.status_code == 200 and events[-1][0] == "final"
    assert elapsed < 0.8, elapsed  # sequential reads would take about 0.9 s


async def test_the_default_windows_are_today_and_the_last_seven_days() -> None:
    recording = RecordingTransport(series=SERIES)
    app = build_report_app(FakeProvider(chunks=(GOOD_SENTENCE,)), user=make_user(Role.ADMIN), http_client=recording.client())
    today = datetime.datetime.now(datetime.UTC).date()

    await post_report(app, {"kind": "daily_summary"})
    daily = recording.requests[0]
    assert daily.url.params["from"] == today.isoformat() == daily.url.params["to"]

    recording.requests.clear()
    await post_report(app, {"kind": "utilisation"})
    window = {(r.url.params["from"], r.url.params["to"]) for r in recording.requests}
    assert window == {((today - datetime.timedelta(days=6)).isoformat(), today.isoformat())}


# --- roles ------------------------------------------------------------------------------------------------------


async def test_no_token_is_a_401_with_no_downstream_call() -> None:
    provider, recording = FakeProvider(), RecordingTransport()
    app = build_report_app(provider, user=None, http_client=recording.client())

    response, events = await post_report(app, {"kind": "daily_summary"}, headers=NO_AUTH)

    assert response.status_code == 401 and events == []
    assert untouched(provider, recording)


@pytest.mark.parametrize("role", [Role.PATIENT, Role.PROVIDER])
async def test_a_patient_or_provider_is_refused_before_any_part_a_or_model_call(role: Role) -> None:
    provider, recording = FakeProvider(), RecordingTransport()
    app = build_report_app(provider, user=make_user(role, CLINIC_A), http_client=recording.client())

    for body in ({"kind": "daily_summary"}, {"kind": "utilisation"}, {"nonsense": 1}):  # even an invalid body: the gate is first
        response, events = await post_report(app, body)
        assert response.status_code == 403 and events == []
    assert untouched(provider, recording)


@pytest.mark.parametrize(("role", "clinic"), [(Role.FRONT_DESK, CLINIC_A), (Role.ADMIN, None)])
@pytest.mark.parametrize("kind", STRICT_KINDS)
async def test_front_desk_and_admin_are_served_both_kinds(role: Role, clinic: str | None, kind: str) -> None:
    provider, recording = FakeProvider(chunks=(GOOD_SENTENCE,)), RecordingTransport(series=SERIES)
    app = build_report_app(provider, user=make_user(role, clinic), http_client=recording.client())

    response, events = await post_report(app, body_for(kind))

    assert response.status_code == 200 and events[-1][0] == "final"
    assert events[-1][1]["report"]["kind"] == kind
    assert_one_terminal_last(events)


# --- clinic scope ----------------------------------------------------------------------------------------------


def clinic_params(recording: RecordingTransport) -> set[str | None]:
    return {r.url.params.get("clinic_id") for r in recording.requests}


@pytest.mark.parametrize("claim", [None, "not-a-uuid", ""])
async def test_front_desk_without_a_usable_clinic_claim_is_403_before_any_request(claim: str | None) -> None:
    provider, recording = FakeProvider(), RecordingTransport()
    app = build_report_app(provider, user=make_user(Role.FRONT_DESK, claim), http_client=recording.client())

    response, events = await post_report(app, {"kind": "daily_summary"})

    assert response.status_code == 403 and response.json() == {"detail": "clinic not in scope"} and events == []
    assert untouched(provider, recording)


@pytest.mark.parametrize("kind", STRICT_KINDS)
async def test_front_desk_naming_another_clinic_is_403_before_any_stream_or_request(kind: str) -> None:
    provider, recording = FakeProvider(), RecordingTransport()
    app = build_report_app(provider, user=make_user(Role.FRONT_DESK, CLINIC_A), http_client=recording.client())

    response, events = await post_report(app, body_for(kind, clinic_id=CLINIC_B))

    assert response.status_code == 403 and response.json() == {"detail": "clinic not in scope"} and events == []
    assert untouched(provider, recording)


async def test_front_desk_naming_nothing_or_its_own_clinic_reads_its_own_clinic() -> None:
    for extra in ({}, {"clinic_id": CLINIC_A}):
        provider, recording = FakeProvider(chunks=(GOOD_SENTENCE,)), RecordingTransport()
        app = build_report_app(provider, user=make_user(Role.FRONT_DESK, CLINIC_A), http_client=recording.client())
        response, events = await post_report(app, body_for("daily_summary", **extra))
        assert response.status_code == 200 and clinic_params(recording) == {CLINIC_A}
        assert events[-1][1]["report"]["scope"] == "clinic"
        assert "(your clinic)" in text_of(events)


async def test_an_admin_may_name_any_clinic_or_none() -> None:
    provider, recording = FakeProvider(chunks=(GOOD_SENTENCE,)), RecordingTransport()
    app = build_report_app(provider, user=make_user(Role.ADMIN, CLINIC_A), http_client=recording.client())

    named, events = await post_report(app, body_for("daily_summary", clinic_id=CLINIC_B))
    assert named.status_code == 200 and clinic_params(recording) == {CLINIC_B}
    assert events[-1][1]["report"]["scope"] == "clinic" and "(the selected clinic)" in text_of(events)

    recording.requests.clear()
    anywhere, events = await post_report(app, body_for("daily_summary"))
    assert anywhere.status_code == 200
    assert all("clinic_id" not in r.url.params for r in recording.requests) and len(recording.requests) == 1
    assert events[-1][1]["report"]["scope"] == "all_clinics" and "(all clinics)" in text_of(events)


# --- validation (422, the input is never echoed) -----------------------------------------------------------------

LEAK = "zqxjcanaryleak"


@pytest.mark.parametrize("field", ["patient_id", "provider_id", "department_id", "rows", "message", "topic"])
async def test_an_unknown_field_is_a_422_because_the_schema_is_closed(field: str) -> None:
    provider, recording = FakeProvider(), RecordingTransport()
    app = build_report_app(provider, user=make_user(Role.FRONT_DESK, CLINIC_A), http_client=recording.client())

    response, events = await post_report(app, {"kind": "daily_summary", field: LEAK})

    assert response.status_code == 422 and events == []
    assert LEAK not in response.text
    assert untouched(provider, recording)


_BAD_BODIES = [
    pytest.param({"kind": "weekly"}, id="unknown-kind"),
    pytest.param({}, id="empty-body"),
    pytest.param({"kind": "utilisation", "start": "2026-11-01", "end": "2026-12-02"}, id="window-32-days"),
    pytest.param({"kind": "utilisation", "start": "2026-12-10", "end": "2026-12-09"}, id="end-before-start"),
    pytest.param({"kind": "daily_summary", "start": "2026-12-01"}, id="daily-with-start"),
    pytest.param({"kind": "daily_summary", "end": "2026-12-01"}, id="daily-with-end"),
    pytest.param({"kind": "utilisation", "day": "2026-12-01"}, id="utilisation-with-day"),
    pytest.param({"kind": "daily_summary", "day": "2026-13-45"}, id="malformed-date"),
    pytest.param({"kind": "daily_summary", "day": f"{LEAK}"}, id="not-a-date"),
    pytest.param({"kind": "utilisation", "start": 5}, id="date-number"),
    pytest.param({"kind": "daily_summary", "clinic_id": "not-a-uuid"}, id="clinic-malformed"),
    pytest.param({"kind": "daily_summary", "clinic_id": 5}, id="clinic-number"),
]


@pytest.mark.parametrize("body", _BAD_BODIES)
async def test_an_invalid_request_is_a_422_with_location_message_and_type_only(body: dict[str, Any]) -> None:
    provider, recording = FakeProvider(), RecordingTransport()
    app = build_report_app(provider, user=make_user(Role.FRONT_DESK, CLINIC_A), http_client=recording.client())

    response, events = await post_report(app, body)

    assert response.status_code == 422 and events == []
    detail = response.json()["detail"]
    assert detail and all(set(item) == {"loc", "msg", "type"} for item in detail)
    assert LEAK not in response.text
    assert untouched(provider, recording)


async def test_a_31_day_window_is_accepted() -> None:
    provider, recording = FakeProvider(chunks=(GOOD_SENTENCE,)), RecordingTransport(series=SERIES)
    app = build_report_app(provider, user=make_user(Role.ADMIN), http_client=recording.client())

    response, _ = await post_report(app, {"kind": "utilisation", "start": "2026-11-12", "end": "2026-12-12"})

    assert response.status_code == 200


# --- failure semantics (OD-11-9) --------------------------------------------------------------------------------

SUMMARY_PATH = "/api/analytics/summary"
SERIES_PATH = "/api/analytics/timeseries"
ERROR_CASES = [
    pytest.param("status", SUMMARY_PATH, 401, "analytics_denied", False, id="summary-401"),
    pytest.param("status", SUMMARY_PATH, 403, "analytics_denied", False, id="summary-403"),
    pytest.param("status", SUMMARY_PATH, 503, "analytics_unavailable", True, id="summary-503"),
    pytest.param("status", SUMMARY_PATH, 500, "analytics_unavailable", True, id="summary-500"),
    pytest.param("raises", SUMMARY_PATH, httpx.ConnectError("boom"), "analytics_unavailable", True, id="summary-connect"),
    pytest.param("raises", SUMMARY_PATH, httpx.ReadTimeout("slow"), "analytics_unavailable", True, id="summary-timeout"),
    pytest.param("body", SUMMARY_PATH, b"not json", "analytics_malformed", False, id="summary-not-json"),
    pytest.param("body", SUMMARY_PATH, b"[1, 2]", "analytics_malformed", False, id="summary-list"),
    pytest.param("body", SUMMARY_PATH, b'{"appointments_booked": 1}', "analytics_malformed", False, id="summary-missing-keys"),
    pytest.param("summary", SUMMARY_PATH, {"appointments_booked": -4}, "analytics_malformed", False, id="summary-negative"),
    pytest.param("summary", SUMMARY_PATH, {"cancellation_rate": 7}, "analytics_malformed", False, id="summary-rate-7"),
    pytest.param("status", SERIES_PATH, 403, "analytics_denied", False, id="series-403"),
    pytest.param("status", SERIES_PATH, 503, "analytics_unavailable", True, id="series-503"),
    pytest.param("raises", SERIES_PATH, httpx.ConnectError("boom"), "analytics_unavailable", True, id="series-connect"),
    pytest.param("body", SERIES_PATH, b'{"day": "2026-12-08"}', "analytics_malformed", False, id="series-dict"),
]


@pytest.mark.parametrize(("knob", "path", "value", "code", "retryable"), ERROR_CASES)
async def test_an_analytics_failure_is_one_fixed_error_event_and_never_calls_the_model(
    knob: str, path: str, value: Any, code: str, retryable: bool
) -> None:
    provider = FakeProvider(chunks=(GOOD_SENTENCE,))
    recording = RecordingTransport(series=SERIES)
    if knob == "summary":
        recording.summary = {**CANNED_SUMMARY, **value}
    else:
        getattr(recording, knob)[path] = value
    app = build_report_app(provider, user=make_user(Role.FRONT_DESK, CLINIC_A), http_client=recording.client())

    response, events = await post_report(app, body_for("utilisation"))

    assert response.status_code == 200
    assert events == [("error", {"code": code, "retryable": retryable})]
    assert provider.calls == 0  # no figures, no report, no model call
    assert_one_terminal_last(events)


async def test_a_slow_analytics_read_ends_with_a_retryable_unavailable_error_within_the_total_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "live_read_total_seconds", 0.2)
    provider = FakeProvider(chunks=(GOOD_SENTENCE,))
    recording = RecordingTransport(series=SERIES)
    recording.delay["/api/analytics/summary"] = 2.0
    app = build_report_app(provider, user=make_user(Role.ADMIN), http_client=recording.client())

    started = time.perf_counter()
    response, events = await post_report(app, body_for("daily_summary"))
    elapsed = time.perf_counter() - started

    assert response.status_code == 200
    assert events == [("error", {"code": "analytics_unavailable", "retryable": True})]
    assert elapsed < 1.5, elapsed
    assert provider.calls == 0


async def test_a_slow_series_read_is_bounded_by_the_same_total_and_a_fast_failure_does_not_wait_for_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "live_read_total_seconds", 0.2)
    recording = RecordingTransport(series=SERIES)
    recording.delay["/api/analytics/timeseries"] = 2.0
    app = build_report_app(FakeProvider(), user=make_user(Role.ADMIN), http_client=recording.client())
    started = time.perf_counter()
    _, events = await post_report(app, body_for("utilisation"))
    assert events == [("error", {"code": "analytics_unavailable", "retryable": True})]
    assert time.perf_counter() - started < 1.5

    # A summary that fails at once while a series read is still slow: the failure code wins, no waiting.
    recording = RecordingTransport(series=SERIES)
    recording.delay["/api/analytics/timeseries"] = 2.0
    recording.status["/api/analytics/summary"] = 403
    monkeypatch.setattr(settings, "live_read_total_seconds", 5.0)
    app = build_report_app(FakeProvider(), user=make_user(Role.ADMIN), http_client=recording.client())
    started = time.perf_counter()
    _, events = await post_report(app, body_for("utilisation"))
    assert events == [("error", {"code": "analytics_denied", "retryable": False})]
    assert time.perf_counter() - started < 1.5


async def test_an_analytics_failure_never_leaks_the_token_or_the_clinic_into_the_stream() -> None:
    canary = "CANARY-TOKEN-77b1"
    recording = RecordingTransport()
    recording.status["/api/analytics/summary"] = 503
    app = build_report_app(FakeProvider(), user=make_user(Role.ADMIN, None, raw_token=canary), http_client=recording.client())

    response, events = await post_report(app, body_for("daily_summary", clinic_id=CLINIC_B))

    assert events == [("error", {"code": "analytics_unavailable", "retryable": True})]
    assert canary not in response.text and CLINIC_B not in response.text


# --- the narrative (OD-11-14) -----------------------------------------------------------------------------------


async def test_only_grounded_sentences_are_released_and_the_ungrounded_one_is_counted_as_blocked() -> None:
    provider = FakeProvider(chunks=("Staff booked 48 visits [1]. ", "Staff booked 49 visits [1]. ", "That is all [1]."))
    items = await run_report(provider, RecordingTransport())

    final = terminal_of(items)
    assert final["event"] == "final" and final["data"]["reason"] is None
    narrative = "".join(i["data"]["text"] for i in items if i["event"] == "token")
    assert "Staff booked 48 visits." in narrative and "That is all." in narrative
    assert "49" not in narrative
    assert final["stats"]["released"] == 2 and final["stats"]["blocked"] == 1
    assert final["data"]["report"]["narrative"] is True


async def test_a_figure_is_never_written_by_the_model_the_streamed_figures_come_from_the_aggregates() -> None:
    provider = FakeProvider(chunks=("Appointments booked: 9999 [1].",))
    items = await run_report(provider, RecordingTransport())

    text = "".join(i["data"]["text"] for i in items if i["event"] == "token")
    assert "9999" not in text
    assert "Appointments booked: 48\n" in text
    final = terminal_of(items)
    assert final["data"]["report"]["figures"]["appointments_booked"] == 48
    assert final["data"]["reason"] == "narrative_unavailable" and final["data"]["report"]["narrative"] is False


async def test_a_provider_failure_after_the_figures_ends_with_narrative_unavailable_and_complete_figures() -> None:
    provider = FakeProvider(fail_after=0)
    recording = RecordingTransport(series=SERIES)
    app = build_report_app(provider, user=make_user(Role.FRONT_DESK, CLINIC_A), http_client=recording.client())

    response, events = await post_report(app, body_for("utilisation"))

    assert response.status_code == 200 and provider.calls == 1
    assert_one_terminal_last(events)
    final = events[-1]
    assert final[0] == "final" and final[1]["kind"] == "report" and final[1]["reason"] == "narrative_unavailable"
    assert final[1]["report"]["narrative"] is False
    assert final[1]["report"]["figures"]["appointments_booked"] == 48
    assert final[1]["report"]["limitations"] == [DEPARTMENT_LIMITATION]
    text = text_of(events)
    assert "Appointments booked: 48\n" in text and DEPARTMENT_LIMITATION in text  # the figures were streamed first


@pytest.mark.parametrize(
    "sentence",
    [
        "See https://example.com/report for the figures [1].",
        "Open www.example.com for 48 details [1].",
        "A ![chart](http://x.y/p.png) of 48 bookings [1].",
        "Email someone@example.org about 48 bookings [1].",
        "Patient 123456 booked 48 visits [1].",
        "Reference 2f6c1c2e-3b9a-4d51-9d3e-0a1b2c3d4e5f booked 48 visits [1].",
        "Patients should take 40 mg daily [1].",
        "You have asthma and 48 bookings [1].",
    ],
)
async def test_a_link_identifier_dose_or_diagnosis_in_the_narrative_is_dropped(sentence: str) -> None:
    items = await run_report(FakeProvider(chunks=(sentence, " Staff booked 48 visits [1].")), RecordingTransport())

    text = "".join(i["data"]["text"] for i in items if i["event"] == "token")
    for fragment in ("http", "www.", "](", "@", "123456", "2f6c1c2e", "mg", "asthma"):
        assert fragment not in text, fragment
    assert "Staff booked 48 visits." in text
    assert terminal_of(items)["stats"]["blocked"] == 1


async def test_citation_markers_never_reach_the_stream_or_the_final_event() -> None:
    items = await run_report(FakeProvider(chunks=(GOOD_SENTENCE + " It was a busy day [1][1].",)), RecordingTransport())

    text = "".join(i["data"]["text"] for i in items if i["event"] == "token")
    assert not re.search(r"\[\s*\d", text)
    assert terminal_of(items)["data"]["citations"] == []


# --- the prompt contract (COMM-03: no row-level data, no ids) ------------------------------------------------------


@pytest.mark.parametrize("kind", STRICT_KINDS)
@pytest.mark.parametrize(("role", "claim", "named"), [(Role.FRONT_DESK, CLINIC_A, None), (Role.ADMIN, None, CLINIC_B), (Role.ADMIN, None, None)])
async def test_the_prompt_holds_only_the_rendered_figures_and_the_kind(
    kind: str, role: Role, claim: str | None, named: str | None
) -> None:
    canary = "CANARY-TOKEN-5d2e"
    provider = FakeProvider(chunks=(GOOD_SENTENCE,))
    recording = RecordingTransport(series=SERIES)
    # Part A's answer carries the clinic id and extra keys the rendering never prints: none may travel on.
    recording.summary = {
        **CANNED_SUMMARY,
        "clinic_id": CLINIC_B,
        "canary_key": "CANARY-EXTRA-VALUE",
        "patient_id": "2f6c1c2e-3b9a-4d51-9d3e-aaaaaaaaaaaa",
    }
    app = build_report_app(provider, user=make_user(role, claim, raw_token=canary), http_client=recording.client())
    extra = {} if named is None else {"clinic_id": named}

    response, events = await post_report(app, body_for(kind, **extra))

    assert response.status_code == 200 and events[-1][0] == "final"
    request = provider.last_request
    assert request is not None and request.system == REPORT_SYSTEM_PROMPT
    assert len(request.messages) == 1
    prompt = request.messages[0].content
    assert f"<kind>{kind}</kind>" in prompt
    assert not UUID_SHAPED.search(prompt)
    assert CLINIC_A not in prompt and CLINIC_B not in prompt and canary not in prompt
    assert find_patient_shaped(prompt) is None
    assert "CANARY-EXTRA-VALUE" not in prompt and "canary_key" not in prompt
    assert "CANARY-EXTRA-VALUE" not in response.text and "patient_id" not in response.text
    assert not UUID_SHAPED.search(response.text)


# --- terminal invariant and admission -------------------------------------------------------------------------


@pytest.mark.parametrize("kind", STRICT_KINDS)
async def test_every_outcome_ends_with_exactly_one_terminal_event(kind: str) -> None:
    scenarios = []
    for provider, tweak in (
        (FakeProvider(chunks=(GOOD_SENTENCE,)), lambda r: None),
        (FakeProvider(fail_after=0), lambda r: None),
        (FakeProvider(chunks=("Nothing usable here",)), lambda r: None),
        (FakeProvider(), lambda r: r.status.update({"/api/analytics/summary": 503})),
        (FakeProvider(), lambda r: r.status.update({"/api/analytics/summary": 401})),
        (FakeProvider(), lambda r: r.body.update({"/api/analytics/summary": b"junk"})),
    ):
        recording = RecordingTransport(series=SERIES)
        tweak(recording)
        app = build_report_app(provider, user=make_user(Role.FRONT_DESK, CLINIC_A), http_client=recording.client())
        _, events = await post_report(app, body_for(kind))
        assert_one_terminal_last(events)
        scenarios.append(events[-1][0])
    assert scenarios == ["final", "final", "final", "error", "error", "error"]


async def test_the_admission_cap_gives_a_503_with_retry_after_and_no_work() -> None:
    bulkhead = Bulkhead(1, 0, 5, 5.0)
    held = bulkhead.admit("someone-else")
    assert held is not None
    provider, recording = FakeProvider(), RecordingTransport()
    app = build_report_app(provider, user=make_user(Role.FRONT_DESK, CLINIC_A), http_client=recording.client(), bulkhead=bulkhead)
    try:
        response, events = await post_report(app, {"kind": "daily_summary"})
    finally:
        held.release()

    assert response.status_code == 503 and response.headers["retry-after"] == "5" and events == []
    assert provider.calls == 0 and not recording.requests
    assert bulkhead.admitted == 0


async def test_a_cancelled_report_leaves_no_pending_read_task() -> None:
    recording = RecordingTransport(series=SERIES)
    for path in ("/api/analytics/summary", "/api/analytics/timeseries"):
        recording.delay[path] = 5.0
    graph = build_report_graph(GraphDeps(provider=FakeProvider(), settings=settings))
    state = {
        "kind": "utilisation",
        "window": (datetime.date(2026, 12, 8), datetime.date(2026, 12, 14)),
        "clinic_id": None,
        "scope_label": "all clinics",
        "reader": make_reader(recording),
    }

    async def drain() -> None:
        async for _ in graph.astream(state, stream_mode="custom"):
            pass

    before = {task for task in asyncio.all_tasks()}
    task = asyncio.ensure_future(drain())
    await asyncio.sleep(0.1)
    assert len(recording.requests) == 3  # the reads were in flight
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await asyncio.sleep(0)
    leftover = {t for t in asyncio.all_tasks() if not t.done()} - before - {asyncio.current_task()}
    assert leftover == set()
