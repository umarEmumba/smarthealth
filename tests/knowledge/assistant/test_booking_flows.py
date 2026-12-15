"""Booking guidance through the real graph and the real chat route (Phase 11, 11-02; BOOK-01).

The real compiled graph runs in every test; the retrieval store, Part A's slot route and the model
are stubs. The tracer proves one slice end to end: "show available appointments this week" streams,
with no model call, the open times of an in-scope provider read live with the caller's token, then the
fixed booking steps, and a structured `booking` object whose option is attributed to its catalog chunk.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from libs.auth.roles import Role
from services.knowledge.assistant.booking import (
    BOOKING_STEPS_TEXT,
    NEXT_STEP,
    booking_retrieval_query,
    format_instant,
    next_step_payload,
)
from services.knowledge.assistant.config import settings
from services.knowledge.assistant.providers import FakeProvider
from tests.asgi_stream import parse_sse
from tests.knowledge.assistant.conftest import (
    RecordingTransport,
    StubSearchService,
    build_test_app,
    make_hit,
    make_provider_hit,
    make_slot,
    make_user,
)

CLINIC_A = "2f6c1c2e-3b9a-4d51-9d3e-0a1b2c3d4e5f"
P1 = "6d4f1b52-7a3e-4c80-9f21-5b8e0c7d9a11"
AUTH = {"content-type": "application/json", "authorization": "Bearer ignored-by-override"}
MARKER = re.compile(r"\[\s*\d")


def _in_days(days: int, hour: int) -> datetime:
    """A whole-hour UTC instant `days` after today, always inside a rolling seven-day window."""
    base = datetime.now(UTC) + timedelta(days=days)
    return base.replace(hour=hour, minute=0, second=0, microsecond=0)


async def _chat(app: Any, message: str) -> tuple[list[tuple[str, dict[str, Any]]], httpx.Response]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://assistant") as client:
        response = await client.post("/api/assistant/chat", headers=AUTH, json={"message": message})
    assert response.status_code == 200
    return parse_sse(response.content), response


# --- tracer ---------------------------------------------------------------------------------------------


async def test_tracer_show_available_appointments_this_week_reads_live_slots_and_ends_with_the_steps() -> None:
    canary = f"tok-{uuid.uuid4().hex}"
    first, second = _in_days(1, 9), _in_days(2, 14)
    slots = [make_slot(P1, first), make_slot(P1, second)]
    recording = RecordingTransport(slots={P1: slots})
    provider_hit = make_provider_hit(P1, "Dr Ada Example")
    search = StubSearchService([provider_hit, make_hit()])
    provider = FakeProvider()
    app = build_test_app(
        provider,
        user=make_user(Role.PATIENT, CLINIC_A, raw_token=canary),
        search_service=search,
        http_client=recording.client(),
    )
    message = "show available appointments this week"

    events, response = await _chat(app, message)

    names = [name for name, _ in events]
    assert names[-1] == "final" and names.count("final") == 1 and "error" not in names
    text = "".join(data["text"] for name, data in events if name == "token")
    assert format_instant(first) in text and format_instant(second) in text
    assert "Dr Ada Example" in text
    assert text.endswith(BOOKING_STEPS_TEXT)
    assert "POST /api/appointments" in text
    assert not MARKER.search(text)  # code-rendered lines never carry a citation marker

    final = events[-1][1]
    assert final["kind"] == "booking" and final["reason"] is None
    booking = final["booking"]
    assert set(booking) == {"as_of", "window", "live", "options", "next_step"}
    assert booking["live"] is True
    assert booking["next_step"] == next_step_payload()
    assert booking["next_step"] == {key: list(v) if isinstance(v, tuple) else v for key, v in NEXT_STEP.items()}
    (option,) = booking["options"]
    assert option["provider_id"] == P1
    assert option["name"] == "Dr Ada Example"
    assert {slot["slot_id"] for slot in option["slots"]} == {slots[0]["id"], slots[1]["id"]}
    assert option["citation"] == 1
    assert final["citations"] == [
        {
            "n": 1,
            "document_id": P1,
            "ordinal": provider_hit.ordinal,
            "title": "Dr Ada Example",
            "page": None,
            "section": "provider",
        }
    ]

    # The provider was discovered by the provider-directed query through the caller's own scoped search.
    assert len(search.calls) == 1
    principal, request = search.calls[0]
    assert request.query == booking_retrieval_query(message, settings.search_query_max_chars)
    assert request.k == settings.booking_retrieval_k
    assert principal.role is Role.PATIENT

    # Exactly one live read: GET /api/slots for that provider, the caller's token in the header only.
    assert len(recording.requests) == 1
    live = recording.requests[0]
    assert live.method == "GET" and live.url.path == "/api/slots"
    assert live.url.params["provider_id"] == P1
    assert live.headers["authorization"] == f"Bearer {canary}"
    assert [name for name, value in live.headers.items() if canary in value] == ["authorization"]
    assert canary not in str(live.url) and canary not in response.text

    assert provider.calls == 0  # the availability answer never touches the model
    assert json.dumps(final)  # the final payload is plain JSON
