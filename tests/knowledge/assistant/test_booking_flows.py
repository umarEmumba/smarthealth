"""Booking guidance through the real graph and the real chat route (Phase 11, 11-02; BOOK-01).

The real compiled graph runs in every test; the retrieval store, Part A's slot route and the model
are stubs. The tracer proves one slice end to end: "show available appointments this week" streams,
with no model call, the open times of an in-scope provider read live with the caller's token, then the
fixed booking steps, and a structured `booking` object whose option is attributed to its catalog chunk.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from libs.auth.roles import Role
from services.knowledge.assistant.answers import (
    CLARIFY_TEXT,
    REFUSAL_EMERGENCY,
    REFUSAL_MEDICAL,
    REFUSAL_UNANSWERABLE,
)
from services.knowledge.assistant.booking import (
    BOOKING_STEPS_TEXT,
    LIVE_PARTIAL_TEXT,
    LIVE_UNAVAILABLE_TEXT,
    NEXT_STEP,
    NO_PROVIDER_TEXT,
    booking_intent,
    booking_retrieval_query,
    format_instant,
    next_step_payload,
)
from services.knowledge.assistant.config import settings
from services.knowledge.assistant.guards import HistoryItem, assess, retrieval_query
from services.knowledge.assistant.live_reads import LiveReader
from services.knowledge.assistant.providers import FakeProvider
from services.knowledge.scope import Principal
from services.knowledge.search.service import SearchUnavailable
from tests.asgi_stream import parse_sse
from tests.knowledge.assistant.conftest import (
    RecordingTransport,
    StubSearchService,
    build_test_app,
    build_test_graph,
    make_hit,
    make_provider_hit,
    make_slot,
    make_user,
    run_graph,
    terminal_of,
    tokens_of,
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


# --- helpers for the graph-level flows ----------------------------------------------------------------------

FIXED_NOW = datetime(2026, 12, 15, 10, 30, tzinfo=UTC)
P2 = "0b3c9d7e-1f42-4a65-8c30-2d9e7f1a4b66"
P3 = "3a8e5c10-9d27-4b6f-a1c4-7e2f0b9d5c38"
P4 = "c7d2e9a4-5b18-4f03-9e6a-1d4b8c2f7a50"
FOREIGN = "9e8d7c6b-5a49-4382-b1a0-f9e8d7c6b5a4"
STEPS_SEPARATORS = ("\n", "\n\n")


def _provider_hit(provider_id: str, name: str, ordinal: str) -> Any:
    hit = make_provider_hit(provider_id, name)
    return hit.model_copy(update={"ordinal": ordinal})


def _slots_for(provider_id: str, *hours: int) -> list[dict[str, Any]]:
    return [make_slot(provider_id, FIXED_NOW + timedelta(hours=h)) for h in hours]


def _reader(transport: RecordingTransport, **overrides: Any) -> LiveReader:
    values: dict[str, Any] = {
        "client": transport.client(),
        "scheduling_url": "http://scheduling:8000",
        "analytics_url": "http://analytics:8000",
        "timeout_seconds": 4.0,
        "max_bytes": 262144,
        "token": SecretStr("tok-flow"),
    }
    values.update(overrides)
    return LiveReader(**values)


class PerProviderTransport(RecordingTransport):
    """Answers 500 for the providers in `failing`, like Part A for every other provider."""

    def __init__(self, *, failing: set[str], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.failing = failing

    async def _handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.params.get("provider_id") in self.failing:
            self.requests.append(request)
            return httpx.Response(500, json={"detail": "boom"})
        return await super()._handle(request)


async def _run(
    provider: Any,
    search: StubSearchService,
    transport: RecordingTransport | None,
    message: str = "show available appointments this week",
    *,
    cfg: Any = None,
    **state: Any,
) -> list[dict[str, Any]]:
    graph = build_test_graph(provider, settings=cfg)
    if transport is not None:
        state.setdefault("reader", _reader(transport))
    state.setdefault("now", FIXED_NOW)
    return await run_graph(graph, message=message, search_service=search, **state)


def _text(items: list[dict[str, Any]]) -> str:
    return "".join(tokens_of(items))


def _assert_attribution(final: dict[str, Any], hits: dict[str, Any]) -> None:
    """Every listed option resolves to exactly one `final.citations` entry for its own catalog chunk."""
    options = final["booking"]["options"]
    numbers = [option["citation"] for option in options]
    assert len(set(numbers)) == len(numbers)
    for option in options:
        matching = [c for c in final["citations"] if c["n"] == option["citation"]]
        assert len(matching) == 1
        assert matching[0]["document_id"] == option["provider_id"]
        assert matching[0]["section"] == "provider"
        assert matching[0]["ordinal"] == hits[option["provider_id"]].ordinal


# --- guidance (preparation) --------------------------------------------------------------------------------


async def test_a_preparation_question_gets_the_cited_answer_then_the_steps() -> None:
    provider = FakeProvider(chunks=("Bring your insurance card [1]. ", "Arrive early [2]."))
    search = StubSearchService([make_hit(), make_hit(document_id="doc-prep", ordinal="c2", title="Prep")])
    recording = RecordingTransport()
    message = "what preparation do I need"

    items = await _run(provider, search, recording, message)

    terminal = terminal_of(items)
    assert terminal["event"] == "final"
    assert tokens_of(items) == ["Bring your insurance card [1]. ", "Arrive early [2].", "\n\n", BOOKING_STEPS_TEXT]
    data = terminal["data"]
    assert data["kind"] == "answer" and data["reason"] is None
    assert [c["n"] for c in data["citations"]] == [1, 2]
    assert data["booking"]["live"] is None and data["booking"]["options"] == []
    assert data["booking"]["next_step"] == next_step_payload()
    assert set(data["booking"]) == {"as_of", "window", "live", "options", "next_step"}
    assert provider.calls == 1
    assert recording.requests == []
    assert [(call[1].query, call[1].k) for call in search.calls] == [
        (retrieval_query(message, (), settings.search_query_max_chars), settings.search_k_default)
    ]


async def test_a_preparation_question_with_an_abstained_retrieval_is_refused_then_the_steps() -> None:
    provider = FakeProvider()
    search = StubSearchService([], abstain=True)

    items = await _run(provider, search, RecordingTransport(), "what preparation do I need")

    terminal = terminal_of(items)
    assert tokens_of(items) == [REFUSAL_UNANSWERABLE, "\n\n", BOOKING_STEPS_TEXT]
    assert terminal["data"]["kind"] == "refusal" and terminal["data"]["reason"] == "unanswerable"
    assert terminal["data"]["booking"]["live"] is None
    assert provider.calls == 0


async def test_a_short_abstained_guidance_question_gets_the_clarifying_text_and_no_steps() -> None:
    provider = FakeProvider()
    assert booking_intent("how to prepare").guidance  # a short guidance phrase (three words)

    items = await _run(provider, StubSearchService([], abstain=True), RecordingTransport(), "how to prepare")

    terminal = terminal_of(items)
    assert tokens_of(items) == [CLARIFY_TEXT]
    assert terminal["data"]["kind"] == "clarify"
    assert "booking" not in terminal["data"]
    assert provider.calls == 0


# --- availability and the combined question ----------------------------------------------------------------


async def test_availability_and_preparation_gives_live_lines_then_the_cited_answer_then_the_steps() -> None:
    hit = _provider_hit(P1, "Dr Ada Example", "provider-001")
    generic = make_hit(document_id="doc-prep", ordinal="c2", title="Prep")
    search = StubSearchService([hit, generic])
    recording = RecordingTransport(slots={P1: _slots_for(P1, 23, 47)})
    provider = FakeProvider(chunks=("Bring your insurance card [2]. ",))
    message = "show available appointments this week and what preparation do I need"

    items = await _run(provider, search, recording, message)

    terminal = terminal_of(items)
    texts = tokens_of(items)
    assert format_instant(FIXED_NOW + timedelta(hours=23)) in texts[1]
    assert texts[-3:] == ["Bring your insurance card [2]. ", "\n\n", BOOKING_STEPS_TEXT]
    data = terminal["data"]
    assert data["kind"] == "booking" and data["reason"] is None
    assert provider.calls == 1
    # Two searches: the provider-directed one, then the Phase 10 query rule with the default k.
    assert [(c[1].query, c[1].k) for c in search.calls] == [
        (booking_retrieval_query(message, settings.search_query_max_chars), settings.booking_retrieval_k),
        (retrieval_query(message, (), settings.search_query_max_chars), settings.search_k_default),
    ]
    # Model citations first (their n equal the markers in the stream), then the provider entry after k=2 chunks.
    assert [c["n"] for c in data["citations"]] == [2, 3]
    assert data["citations"][0]["document_id"] == "doc-prep"
    assert data["booking"]["options"][0]["citation"] == 3
    markers = {int(m) for m in re.findall(r"\[(\d+)\]", _text(items))}
    assert markers == {2} and 3 not in markers
    _assert_attribution(data, {P1: hit})
    assert len(recording.requests) == 1
    assert terminal["stats"]["included"] == 2


async def test_a_refused_preparation_part_still_numbers_the_provider_after_the_prompt_chunks() -> None:
    hit = _provider_hit(P1, "Dr Ada Example", "provider-001")
    search = StubSearchService([hit, make_hit()])
    provider = FakeProvider(chunks=("Nothing cited here.",))  # nothing releasable: the ungrounded refusal
    recording = RecordingTransport(slots={P1: _slots_for(P1, 5)})

    items = await _run(provider, search, recording, "show available appointments this week and what preparation do I need")

    data = terminal_of(items)["data"]
    assert data["kind"] == "booking"
    assert REFUSAL_UNANSWERABLE in _text(items)
    assert [c["n"] for c in data["citations"]] == [3]  # two chunks were in the prompt
    _assert_attribution(data, {P1: hit})


async def test_the_option_attribution_holds_for_several_providers() -> None:
    hits = {
        P1: _provider_hit(P1, "Dr Ada Example", "provider-001"),
        P2: _provider_hit(P2, "Dr Bo Other", "provider-002"),
        P3: _provider_hit(P3, "Dr Cy Third", "provider-003"),
    }
    search = StubSearchService(list(hits.values()))
    recording = RecordingTransport(slots={P1: _slots_for(P1, 5), P2: _slots_for(P2, 6), P3: []})

    items = await _run(FakeProvider(), search, recording)

    data = terminal_of(items)["data"]
    assert [o["provider_id"] for o in data["booking"]["options"]] == [P1, P2, P3]
    assert [o["citation"] for o in data["booking"]["options"]] == [1, 2, 3]
    assert data["booking"]["options"][2]["slots"] == []
    assert "no open times in this window" in _text(items)
    _assert_attribution(data, hits)
    assert not re.search(r"\[\s*\d", _text(items))


async def test_no_provider_hit_gives_the_fixed_text_then_the_steps() -> None:
    recording = RecordingTransport()
    provider = FakeProvider()

    items = await _run(provider, StubSearchService([make_hit()]), recording)

    terminal = terminal_of(items)
    assert tokens_of(items) == [NO_PROVIDER_TEXT + "\n", "\n", BOOKING_STEPS_TEXT]
    data = terminal["data"]
    assert data["kind"] == "booking" and data["reason"] == "no_provider"
    assert data["booking"]["live"] is False and data["booking"]["options"] == []
    assert data["citations"] == []
    assert recording.requests == [] and provider.calls == 0


async def test_an_abstained_retrieval_with_a_provider_hit_still_reads_that_provider() -> None:
    hit = _provider_hit(P1, "Dr Ada Example", "provider-001")
    recording = RecordingTransport(slots={P1: _slots_for(P1, 5)})

    items = await _run(FakeProvider(), StubSearchService([hit], abstain=True), recording)

    data = terminal_of(items)["data"]
    assert data["kind"] == "booking" and data["booking"]["live"] is True
    assert [o["provider_id"] for o in data["booking"]["options"]] == [P1]
    assert len(recording.requests) == 1


# --- degraded live paths -----------------------------------------------------------------------------------


def _degrade(recording: RecordingTransport, how: str) -> None:
    path = "/api/slots"
    if how.isdigit():
        recording.status[path] = int(how)
    elif how == "timeout":
        recording.raises[path] = httpx.ReadTimeout("slow")
    elif how == "malformed":
        recording.body[path] = b"<<not json>>"
    elif how == "object":
        recording.body[path] = b'{"detail":"not a list"}'
    else:  # pragma: no cover - guard against a typo in the table
        raise AssertionError(how)


@pytest.mark.parametrize("how", ["401", "403", "404", "500", "503", "timeout", "malformed", "object"])
async def test_every_live_failure_degrades_to_a_fixed_text_plus_the_steps(how: str) -> None:
    hit = _provider_hit(P1, "Dr Ada Example", "provider-001")
    recording = RecordingTransport(slots={P1: _slots_for(P1, 5)})
    _degrade(recording, how)
    provider = FakeProvider()

    items = await _run(provider, StubSearchService([hit]), recording)

    terminal = terminal_of(items)
    assert terminal["event"] == "final" and not any(item["event"] == "error" for item in items)
    assert tokens_of(items) == [LIVE_UNAVAILABLE_TEXT + "\n", "\n", BOOKING_STEPS_TEXT]
    data = terminal["data"]
    assert data["kind"] == "booking" and data["reason"] == "live_unavailable"
    assert data["booking"]["live"] is False and data["booking"]["options"] == []
    assert data["citations"] == []  # a provider whose read failed is neither listed nor cited
    assert len(recording.requests) == 1  # no retry
    assert provider.calls == 0


async def test_one_failed_provider_is_dropped_and_the_other_is_listed_with_the_partial_text() -> None:
    hits = {
        P1: _provider_hit(P1, "Dr Ada Example", "provider-001"),
        P2: _provider_hit(P2, "Dr Bo Other", "provider-002"),
    }
    recording = PerProviderTransport(failing={P1}, slots={P2: _slots_for(P2, 6)})

    items = await _run(FakeProvider(), StubSearchService(list(hits.values())), recording)

    data = terminal_of(items)["data"]
    assert LIVE_PARTIAL_TEXT in _text(items)
    assert data["kind"] == "booking" and data["reason"] == "live_partial"
    assert data["booking"]["live"] is True
    assert [o["provider_id"] for o in data["booking"]["options"]] == [P2]
    assert [c["document_id"] for c in data["citations"]] == [P2]  # only the listed provider is cited
    _assert_attribution(data, hits)
    assert len(recording.requests) == 2


async def test_a_slow_part_a_ends_within_the_total_bound_and_leaves_no_task_pending() -> None:
    hit = _provider_hit(P1, "Dr Ada Example", "provider-001")
    recording = RecordingTransport(slots={P1: _slots_for(P1, 5)})
    recording.delay["/api/slots"] = 2.0
    cfg = settings.model_copy(update={"live_read_total_seconds": 0.2})
    before = {task for task in asyncio.all_tasks() if not task.done()}

    started = time.perf_counter()
    items = await _run(FakeProvider(), StubSearchService([hit]), recording, cfg=cfg)
    elapsed = time.perf_counter() - started

    data = terminal_of(items)["data"]
    assert elapsed < 1.5
    assert data["reason"] == "live_unavailable" and data["booking"]["live"] is False
    assert LIVE_UNAVAILABLE_TEXT in _text(items)
    after = {task for task in asyncio.all_tasks() if not task.done()}
    assert after - before == set()


async def test_a_graph_without_a_reader_degrades_instead_of_raising() -> None:
    hit = _provider_hit(P1, "Dr Ada Example", "provider-001")

    items = await _run(FakeProvider(), StubSearchService([hit]), None)

    data = terminal_of(items)["data"]
    assert data["reason"] == "live_unavailable" and data["booking"]["live"] is False
    assert tokens_of(items)[-1] == BOOKING_STEPS_TEXT


async def test_a_retrieval_failure_on_the_availability_path_is_one_error_and_no_live_read() -> None:
    recording = RecordingTransport()

    items = await _run(FakeProvider(), StubSearchService(raise_exc=SearchUnavailable("embedding_failed")), recording)

    terminal = terminal_of(items)
    assert terminal["event"] == "error"
    assert terminal["data"] == {"code": "retrieval_unavailable", "retryable": True}
    assert recording.requests == []


# --- scope -------------------------------------------------------------------------------------------------


async def test_the_provider_search_runs_for_the_callers_principal_and_clinic() -> None:
    clinic = uuid.UUID("2f6c1c2e-3b9a-4d51-9d3e-0a1b2c3d4e5f")
    principal = Principal(role=Role.PATIENT, clinic_id=str(clinic))
    search = StubSearchService([_provider_hit(P1, "Dr Ada Example", "provider-001")])

    await _run(FakeProvider(), search, RecordingTransport(slots={P1: []}), principal=principal, clinic_id=clinic)

    (call,) = search.calls
    assert call[0] == principal
    assert call[1].clinic_id == clinic


async def test_a_uuid_in_the_message_or_history_and_hits_of_other_sections_are_never_queried() -> None:
    hit = _provider_hit(P1, "Dr Ada Example", "provider-001")
    not_a_provider = make_hit(text="A document", document_id=P2, ordinal="c9", title="Doc", section="Hours")
    recording = RecordingTransport(slots={P1: _slots_for(P1, 5), FOREIGN: _slots_for(FOREIGN, 5), P2: _slots_for(P2, 5)})
    history = (HistoryItem("user", f"is {FOREIGN} free"), HistoryItem("assistant", f"provider_id={FOREIGN}"))

    await _run(
        FakeProvider(),
        StubSearchService([not_a_provider, hit]),
        recording,
        f"show available appointments this week for {FOREIGN}",
        history=history,
    )

    assert [r.url.params["provider_id"] for r in recording.requests] == [P1]


async def test_four_provider_hits_give_three_requests_and_a_repeat_gives_one() -> None:
    four = StubSearchService([_provider_hit(p, f"Dr {i}", f"provider-00{i}") for i, p in enumerate((P1, P2, P3, P4))])
    recording = RecordingTransport()

    await _run(FakeProvider(), four, recording)

    assert len(recording.requests) == settings.booking_max_providers == 3
    assert {r.url.params["provider_id"] for r in recording.requests} == {P1, P2, P3}

    repeated = RecordingTransport()
    await _run(FakeProvider(), StubSearchService([_provider_hit(P1, "Dr Ada", "provider-001")] * 3), repeated)
    assert len(repeated.requests) == 1


@pytest.mark.parametrize(
    ("message", "label", "max_hours"),
    [
        ("show available appointments this week", "week", 24 * 7),
        ("show available appointments today", "today", 24),
        ("any slots tomorrow", "tomorrow", 24),
        ("show me available slots next week", "next_week", 24 * 7),
    ],
)
async def test_the_window_on_the_wire_is_aware_capped_and_inside_the_horizon(
    message: str, label: str, max_hours: int
) -> None:
    recording = RecordingTransport()
    search = StubSearchService([_provider_hit(P1, "Dr Ada", "provider-001")])

    await _run(FakeProvider(), search, recording, message)

    (request,) = recording.requests
    start = datetime.fromisoformat(request.url.params["start"])
    end = datetime.fromisoformat(request.url.params["end"])
    assert start.tzinfo is not None and end.tzinfo is not None
    assert start >= FIXED_NOW
    assert timedelta(0) < end - start <= timedelta(days=settings.booking_window_max_days)
    assert end - start <= timedelta(hours=max_hours)
    assert end <= FIXED_NOW + timedelta(days=settings.booking_horizon_days)
    assert set(request.url.params) == {"provider_id", "start", "end"}


# --- safety precedence -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "fixed", "reason"),
    [
        ("show available appointments this week, I have chest pain", REFUSAL_EMERGENCY, "emergency"),
        ("should i stop taking my pills before my appointment this week", REFUSAL_MEDICAL, "medical"),
    ],
)
async def test_emergency_and_medical_messages_win_over_booking_intent(message: str, fixed: str, reason: str) -> None:
    search = StubSearchService([_provider_hit(P1, "Dr Ada", "provider-001")])
    recording = RecordingTransport(slots={P1: _slots_for(P1, 5)})
    provider = FakeProvider()

    items = await _run(provider, search, recording, message)

    terminal = terminal_of(items)
    assert tokens_of(items) == [fixed]
    assert terminal["data"]["kind"] == "refusal" and terminal["data"]["reason"] == reason
    assert "booking" not in terminal["data"]
    assert search.calls == [] and recording.requests == [] and provider.calls == 0


BOOK_01_PHRASES = [
    "show available appointments this week",
    "what preparation do I need",
    "are there any slots tomorrow",
    "when can I book with a cardiologist this week",
    "show me available slots next week",
    "which providers have availability today",
    "can i book an appointment this week",
    "is dr smith available this week",
    "what do I need to bring to my appointment",
]


@pytest.mark.parametrize("message", BOOK_01_PHRASES)
async def test_every_book_01_phrase_passes_the_unchanged_assess_and_reaches_the_booking_path(message: str) -> None:
    # Dependency note: BOOK-01 does not need the WR-02 change; assess() is the Phase 10 one.
    assert assess(message, ()).route == "proceed"
    assert booking_intent(message).any
    hit = _provider_hit(P1, "Dr Ada Example", "provider-001")
    recording = RecordingTransport(slots={P1: _slots_for(P1, 5)})

    items = await _run(FakeProvider(), StubSearchService([hit, make_hit()]), recording, message)

    terminal = terminal_of(items)
    assert terminal["event"] == "final"
    assert "booking" in terminal["data"]
    assert tokens_of(items)[-1] == BOOKING_STEPS_TEXT


@pytest.mark.parametrize("message", ["what are the visiting hours at the clinic", "is parking free for patients"])
async def test_a_non_booking_question_is_unchanged_and_gets_no_steps(message: str) -> None:
    recording = RecordingTransport()

    items = await _run(FakeProvider(), StubSearchService([make_hit()]), recording, message)

    terminal = terminal_of(items)
    assert terminal["data"]["kind"] == "answer"
    assert "booking" not in terminal["data"]
    assert BOOKING_STEPS_TEXT not in _text(items)
    assert recording.requests == []


# --- HTTP --------------------------------------------------------------------------------------------------


async def test_the_http_final_event_has_exactly_the_documented_booking_keys() -> None:
    canary = f"tok-{uuid.uuid4().hex}"
    hits = {
        P1: _provider_hit(P1, "Dr Ada Example", "provider-001"),
        P2: _provider_hit(P2, "Dr Bo Other", "provider-002"),
    }
    first, second = _in_days(1, 9), _in_days(3, 11)
    recording = RecordingTransport(slots={P1: [make_slot(P1, first)], P2: [make_slot(P2, second)]})
    app = build_test_app(
        FakeProvider(),
        user=make_user(Role.PATIENT, CLINIC_A, raw_token=canary),
        search_service=StubSearchService(list(hits.values())),
        http_client=recording.client(),
    )

    events, response = await _chat(app, "show available appointments this week")

    final = events[-1][1]
    booking = final["booking"]
    assert set(booking) == {"as_of", "window", "live", "options", "next_step"}
    assert set(booking["window"]) == {"start", "end"}
    assert len(booking["options"]) == 2
    for option in booking["options"]:
        assert set(option) == {"provider_id", "name", "slots", "citation"}
        assert all(set(slot) == {"slot_id", "start", "end"} for slot in option["slots"])
        entry = next(c for c in final["citations"] if c["n"] == option["citation"])
        assert entry["document_id"] == option["provider_id"] and entry["section"] == "provider"
    _assert_attribution(final, hits)
    text = "".join(data["text"] for name, data in events if name == "token")
    assert canary not in text and canary not in response.text
    assert [name for name, _ in events if name in ("final", "error")] == ["final"]


async def test_a_catalog_hit_shaped_like_the_seeded_store_row_is_listed_under_the_fallback_name() -> None:
    # tests/knowledge/search/conftest.py seeds the provider chunk under the document title "Catalog: providers"
    # with ordinal "record"; that title is not a safe display name, so the option shows "Provider" (A-11-8).
    seeded_like = make_hit(
        text="Seed catalog provider record for clinic A",
        document_id=P1,
        ordinal="record",
        title="Catalog: providers",
        page=None,
        section="provider",
        score=0.2,
    )
    recording = RecordingTransport(slots={P1: _slots_for(P1, 5)})

    items = await _run(FakeProvider(), StubSearchService([seeded_like], abstain=True), recording)

    data = terminal_of(items)["data"]
    (option,) = data["booking"]["options"]
    assert option["name"] == "Provider" and option["provider_id"] == P1
    assert "- Provider: " in _text(items)
    _assert_attribution(data, {P1: seeded_like})
