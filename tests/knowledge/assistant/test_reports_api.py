"""Analytics reports through the real route and the real report graph (Phase 11, 11-04; COMM-03).

The real compiled report graph runs in every test; Part A analytics (a recording transport) and the model
are stubs. The tracer proves one slice end to end: a front desk user asks for a daily summary, the figures
are read from the analytics summary with the caller's own token, rendered by code, and a narrative held to
those figures follows; the stream ends with one `final` event of kind `report`.
"""

from __future__ import annotations

import datetime
import json
import re
from typing import Any

import httpx

from libs.auth.current_user import AuthenticatedUser
from libs.auth.roles import Role
from services.knowledge.assistant.comm_graph import build_report_graph
from services.knowledge.assistant.config import settings
from services.knowledge.assistant.graph import GraphDeps
from services.knowledge.assistant.providers import FakeProvider
from services.knowledge.assistant.reports import REPORT_SYSTEM_PROMPT, parse_summary, render_daily
from tests.asgi_stream import parse_sse
from tests.knowledge.assistant.conftest import CANNED_SUMMARY, RecordingTransport, build_test_app, make_user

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
