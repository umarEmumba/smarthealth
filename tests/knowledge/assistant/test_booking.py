"""Booking rules: intent, provider-directed query, windows, candidates, slots, rendering (Phase 11, 11-02).

Pure functions, so every rule is table-driven without a graph or a network. Positive controls sit next
to each negative so a broken rule cannot pass vacuously.
"""

from __future__ import annotations

import ast
import re
import time
import uuid
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from langchain_core.documents import Document

from services.knowledge.assistant import booking
from services.knowledge.assistant.booking import (
    AVAILABILITY_HEADER,
    BOOKING_STEPS_TEXT,
    LIVE_PARTIAL_TEXT,
    LIVE_UNAVAILABLE_TEXT,
    NEXT_STEP,
    NO_PROVIDER_TEXT,
    NO_SLOTS_LINE,
    ProviderListing,
    availability_window,
    booking_intent,
    booking_retrieval_query,
    format_instant,
    next_step_payload,
    parse_slots,
    provider_candidates,
    render_availability,
)
from services.knowledge.phi_guard import find_patient_shaped
from tests.knowledge.assistant.conftest import make_slot

NOW = datetime(2026, 12, 15, 10, 30, tzinfo=UTC)  # a Tuesday
P1 = str(uuid.UUID("6d4f1b52-7a3e-4c80-9f21-5b8e0c7d9a11"))
P2 = str(uuid.UUID("0b3c9d7e-1f42-4a65-8c30-2d9e7f1a4b66"))
QUERY_BOUND = 500


# --- intent ----------------------------------------------------------------------------------------------

AVAILABILITY_ONLY = [
    "show available appointments this week",
    "are there any slots tomorrow",
    "when can I book with a cardiologist this week",
    "show me available slots next week",
    "which providers have availability today",
    "is dr smith available this week",
    "next available appointment with cardiology",
    "can i book an appointment this week",
]
GUIDANCE_ONLY = [
    "what preparation do I need",
    "what preparation do i need for an MRI",
    "what do I need to bring to my appointment",
    "how do I book an appointment",
]
NEITHER = [
    "what are the visiting hours",
    "where is the cardiology department",
    "is parking free for patients",
    "is parking available for patients",
    "what are the opening hours",
]


@pytest.mark.parametrize("message", AVAILABILITY_ONLY)
def test_availability_phrases_ask_for_availability_only(message: str) -> None:
    intent = booking_intent(message)

    assert intent.availability is True and intent.guidance is False and intent.any


@pytest.mark.parametrize("message", GUIDANCE_ONLY)
def test_guidance_phrases_ask_for_guidance_without_availability(message: str) -> None:
    intent = booking_intent(message)

    assert intent.guidance is True and intent.availability is False and intent.any


def test_a_message_can_ask_for_both() -> None:
    intent = booking_intent("show available appointments this week and what preparation do I need")

    assert intent.availability is True and intent.guidance is True


@pytest.mark.parametrize("message", NEITHER)
def test_unrelated_questions_are_not_booking_intents(message: str) -> None:
    intent = booking_intent(message)

    assert intent.availability is False and intent.guidance is False and not intent.any


@pytest.mark.parametrize(
    ("message", "label"),
    [
        ("show available appointments today", "today"),
        ("any slots tomorrow", "tomorrow"),
        ("show me available slots next week", "next_week"),
        ("show available appointments this week", "week"),
        ("show available appointments", "week"),
        ("slots today or tomorrow", "tomorrow"),
    ],
)
def test_the_window_label(message: str, label: str) -> None:
    assert booking_intent(message).window == label


def test_the_intent_ignores_case_and_odd_spacing() -> None:
    assert booking_intent("  SHOW   Available\tAppointments, THIS week!! ").availability is True


# --- the provider-directed query -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("show available appointments this week", "Provider: department clinic"),
        ("when can I book with a cardiologist this week", "Provider: cardiologist"),
        ("is dr smith available this week", "Provider: dr smith"),
        ("next available appointment with cardiology", "Provider: cardiology"),
        ("", "Provider: department clinic"),
    ],
)
def test_the_provider_directed_query_table(message: str, expected: str) -> None:
    assert booking_retrieval_query(message, QUERY_BOUND) == expected


def test_the_same_message_always_gives_the_same_query() -> None:
    message = "Is Dr. Smith available this week?"

    assert len({booking_retrieval_query(message, QUERY_BOUND) for _ in range(5)}) == 1


def test_the_query_never_exceeds_the_bound() -> None:
    long_subject = "cardiology " * 500

    for bound in (1, 10, 11, 25, 100):
        assert len(booking_retrieval_query(long_subject, bound)) <= bound
    assert booking_retrieval_query("show slots", 0) == ""


def test_a_hundred_thousand_characters_are_cut_to_the_bound() -> None:
    query = booking_retrieval_query("cardiology " * 10_000, QUERY_BOUND)

    assert query.startswith("Provider: cardiology")
    assert len(query) <= QUERY_BOUND


# --- windows -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("label", ["today", "tomorrow", "next_week", "week", "anything-else"])
@pytest.mark.parametrize(
    ("max_days", "horizon"),  # settings validation keeps max_days <= horizon
    [(1, 1), (1, 3), (1, 14), (4, 4), (4, 14), (7, 7), (7, 14), (7, 28)],
)
@pytest.mark.parametrize("now", [NOW, NOW.replace(hour=0, minute=0), NOW.replace(hour=23, minute=59, second=59)])
def test_every_window_stays_inside_the_bounds(label: str, horizon: int, max_days: int, now: datetime) -> None:
    start, end = availability_window(label, now, max_days=max_days, horizon_days=horizon)

    assert start.tzinfo is not None and end.tzinfo is not None
    assert start.utcoffset() == timedelta(0) and end.utcoffset() == timedelta(0)
    assert start >= now
    assert start < end
    assert end - start <= timedelta(days=max_days)
    assert end <= now + timedelta(days=horizon)


def test_the_default_window_is_the_next_seven_days() -> None:
    assert availability_window("week", NOW, max_days=7, horizon_days=14) == (NOW, NOW + timedelta(days=7))


def test_today_ends_at_the_next_utc_midnight_and_tomorrow_is_the_next_utc_day() -> None:
    midnight = datetime(2026, 12, 16, tzinfo=UTC)

    assert availability_window("today", NOW, max_days=7, horizon_days=14) == (NOW, midnight)
    assert availability_window("tomorrow", NOW, max_days=7, horizon_days=14) == (midnight, midnight + timedelta(days=1))


def test_next_week_is_cut_at_the_horizon() -> None:
    start, end = availability_window("next_week", NOW, max_days=7, horizon_days=10)

    assert start == NOW + timedelta(days=7)
    assert end == NOW + timedelta(days=10)
    assert availability_window("next_week", NOW, max_days=7, horizon_days=14) == (
        NOW + timedelta(days=7),
        NOW + timedelta(days=14),
    )


def test_an_offset_clock_is_converted_to_utc() -> None:
    local = datetime(2026, 12, 15, 23, 0, tzinfo=timezone(timedelta(hours=5)))

    start, _ = availability_window("week", local, max_days=7, horizon_days=14)

    assert start == local and start.utcoffset() == timedelta(0)


def test_a_naive_clock_is_refused() -> None:
    with pytest.raises(ValueError):
        availability_window("week", datetime(2026, 12, 15, 10, 0), max_days=7, horizon_days=14)


# --- provider candidates -------------------------------------------------------------------------------------


def _chunk(document_id: str, *, section: str | None = "provider", title: str | None = "Dr Ada Example", text: str = "") -> Document:
    return Document(
        page_content=text or f"Provider: {title or 'Someone'}, Cardiology department, Clinic A.",
        metadata={"document_id": document_id, "ordinal": "provider-001", "title": title, "page": None, "section": section},
    )


def test_candidates_keep_only_provider_chunks_with_a_uuid_id() -> None:
    docs = [
        _chunk(P1),
        _chunk("doc-visiting-policy"),  # a slug id: a document chunk whose section happens to be provider
        _chunk(P2, section="Hours"),  # a UUID id but not a provider section
        _chunk(P2, section=None),
    ]

    found = provider_candidates(docs, 5)

    assert [c.provider_id for c in found] == [P1]
    assert found[0].document is docs[0]


def test_candidates_are_deduplicated_capped_and_in_retrieval_order() -> None:
    docs = [_chunk(P1, title="First"), _chunk(P2), _chunk(P1, title="Again"), _chunk(str(uuid.uuid4())), _chunk(str(uuid.uuid4()))]

    assert [c.provider_id for c in provider_candidates(docs, 5)][:2] == [P1, P2]
    assert len(provider_candidates(docs, 5)) == 4  # the repeated P1 is dropped
    assert [c.name for c in provider_candidates(docs, 1)] == ["First"]
    assert provider_candidates(docs, 0) == []


def test_a_uuid_must_be_in_canonical_form() -> None:
    for odd in (f"{{{P1}}}", f"urn:uuid:{P1}", P1.replace("-", ""), f" {P1}"):
        assert provider_candidates([_chunk(odd)], 3) == [], odd
    assert [c.provider_id for c in provider_candidates([_chunk(P1.upper())], 3)] == [P1]  # canonicalised


@pytest.mark.parametrize(
    ("title", "text", "expected"),
    [
        ("Dr Ada Example", "", "Dr Ada Example"),
        ("Dr. Anne-Marie O'Brien", "", "Dr. Anne-Marie O'Brien"),
        (None, "Provider: Dr Head Name, Cardiology department, Clinic A.", "Dr Head Name"),
        ("", "Provider: Dr Head Name, Cardiology department, Clinic A.", "Dr Head Name"),
        (None, "No catalog head here at all", "Provider"),
        ("Dr <b>Bold</b>", "", "Provider"),
        ("Dr [Link](https://evil.example)", "", "Provider"),
        ("Dr Smith (https://evil.example)", "", "Provider"),
        ("Dr\nSmith", "", "Provider"),
        ("Dr\x00Smith", "", "Provider"),
        ("Dr Smith\n", "", "Dr Smith"),
        ("x" * 121, "", "Provider"),
        ("x" * 120, "", "x" * 120),
        ("...", "", "Provider"),
        ("Catalog: providers", "", "Provider"),
    ],
)
def test_the_display_name(title: str | None, text: str, expected: str) -> None:
    (candidate,) = provider_candidates([_chunk(P1, title=title, text=text)], 1)

    assert candidate.name == expected


# --- slots ---------------------------------------------------------------------------------------------------

WINDOW = (NOW, NOW + timedelta(days=7))


def _slot(provider: str, hours: int, **overrides: object) -> dict:
    item = make_slot(provider, NOW + timedelta(hours=hours))
    item.update(overrides)
    return item


def test_parse_slots_keeps_open_slots_of_the_asked_provider_inside_the_window_sorted() -> None:
    late, early, mid = _slot(P1, 50), _slot(P1, 5), _slot(P1, 20)

    slots = parse_slots([late, early, mid], P1, WINDOW, 5)

    assert [s.slot_id for s in slots] == [early["id"], mid["id"], late["id"]]
    assert all(s.start.tzinfo is not None for s in slots)


@pytest.mark.parametrize(
    "bad",
    [
        {"id": "not-a-uuid"},
        {"id": None},
        {"provider_id": P2},
        {"provider_id": None},
        {"status": "held"},
        {"status": "booked"},
        {"start_time": "2026-12-16T09:00:00"},  # naive
        {"start_time": "garbage"},
        {"start_time": None},
        {"start_time": 12345},
        {"end_time": "2026-12-15T10:00:00Z"},  # ends before it starts
        {"start_time": "2026-12-15T10:29:00Z", "end_time": "2026-12-15T11:00:00Z"},  # starts before the window
        {"start_time": "2026-12-22T10:00:00Z", "end_time": "2026-12-22T10:30:01Z"},  # ends after the window
        {"start_time": "9" * 100},
    ],
)
def test_parse_slots_drops_a_bad_item(bad: dict) -> None:
    good = _slot(P1, 5)
    broken = _slot(P1, 6, **bad)

    assert [s.slot_id for s in parse_slots([broken, good], P1, WINDOW, 5)] == [good["id"]]


def test_parse_slots_drops_non_dict_items_and_non_list_payloads() -> None:
    good = _slot(P1, 5)

    assert [s.slot_id for s in parse_slots([None, 3, "x", [], good], P1, WINDOW, 5)] == [good["id"]]
    for payload in (None, {}, {"detail": "x"}, "slots", 7):
        assert parse_slots(payload, P1, WINDOW, 5) == []


def test_a_missing_status_is_accepted_and_an_available_status_too() -> None:
    no_status = _slot(P1, 5)
    del no_status["status"]

    assert len(parse_slots([no_status, _slot(P1, 6, status="available")], P1, WINDOW, 5)) == 2


def test_parse_slots_caps_at_the_limit_after_sorting() -> None:
    items = [_slot(P1, hours) for hours in (40, 10, 30, 20, 50)]

    slots = parse_slots(items, P1, WINDOW, 2)

    assert [s.start for s in slots] == [NOW + timedelta(hours=10), NOW + timedelta(hours=20)]
    assert parse_slots(items, P1, WINDOW, 0) == []


def test_parse_slots_accepts_an_offset_instant_and_returns_utc() -> None:
    item = _slot(P1, 5, start_time="2026-12-15T22:00:00+05:00", end_time="2026-12-15T22:30:00+05:00")

    (slot,) = parse_slots([item], P1, WINDOW, 5)

    assert slot.start == datetime(2026, 12, 15, 17, 0, tzinfo=UTC) and slot.start.utcoffset() == timedelta(0)


def test_parse_slots_looks_at_a_bounded_number_of_items() -> None:
    good = _slot(P1, 5)
    padding = [{"id": "x"}] * 1000

    assert parse_slots([*padding, good], P1, WINDOW, 5) == []  # beyond the item bound: ignored, never an error


# --- rendering -----------------------------------------------------------------------------------------------


def _listing(name: str, provider: str, hours: list[int]) -> ProviderListing:
    (candidate,) = provider_candidates([_chunk(provider, title=name)], 1)
    return ProviderListing(candidate, parse_slots([_slot(provider, h) for h in hours], provider, WINDOW, 5))


def test_format_instant_is_a_fixed_utc_string() -> None:
    assert format_instant(datetime(2026, 12, 16, 9, 0, tzinfo=UTC)) == "Wed 2026-12-16 09:00 UTC"
    assert format_instant(datetime(2026, 12, 20, 23, 5, tzinfo=timezone(timedelta(hours=-5)))) == "Mon 2026-12-21 04:05 UTC"


def test_render_one_provider_with_two_slots() -> None:
    listing = _listing("Dr Ada Example", P1, [23, 47])  # NOW + 23h = Wed 09:30, + 47h = Thu 09:30

    lines = render_availability(WINDOW, [listing], failed=0)

    assert lines == [
        "Open appointment times from Tue 2026-12-15 10:30 UTC to Tue 2026-12-22 10:30 UTC, checked live:\n",
        "- Dr Ada Example: Wed 2026-12-16 09:30 UTC, Thu 2026-12-17 09:30 UTC\n",
    ]


def test_render_a_provider_without_slots_and_a_partial_failure() -> None:
    lines = render_availability(WINDOW, [_listing("Dr Ada Example", P1, []), _listing("Dr Bo Other", P2, [5])], failed=1)

    assert lines[1] == f"- Dr Ada Example: {NO_SLOTS_LINE}\n"
    assert lines[2].startswith("- Dr Bo Other: Tue 2026-12-15 15:30 UTC")
    assert lines[-1] == LIVE_PARTIAL_TEXT + "\n"


def test_render_with_every_read_failed_or_no_provider() -> None:
    assert render_availability(WINDOW, [], failed=2) == [LIVE_UNAVAILABLE_TEXT + "\n"]
    assert render_availability(WINDOW, [], failed=0) == [NO_PROVIDER_TEXT + "\n"]


def test_the_header_names_the_window_in_utc_and_says_checked_live() -> None:
    assert "{start}" in AVAILABILITY_HEADER and "{end}" in AVAILABILITY_HEADER
    assert "checked live" in AVAILABILITY_HEADER


CONSTANTS = {
    "BOOKING_STEPS_TEXT": BOOKING_STEPS_TEXT,
    "AVAILABILITY_HEADER": AVAILABILITY_HEADER,
    "NO_PROVIDER_TEXT": NO_PROVIDER_TEXT,
    "LIVE_UNAVAILABLE_TEXT": LIVE_UNAVAILABLE_TEXT,
    "LIVE_PARTIAL_TEXT": LIVE_PARTIAL_TEXT,
    "NO_SLOTS_LINE": NO_SLOTS_LINE,
}


@pytest.mark.parametrize("name", sorted(CONSTANTS))
def test_no_constant_holds_a_citation_marker_or_a_patient_shaped_value(name: str) -> None:
    text = CONSTANTS[name]

    assert re.search(r"\[\s*\d", text) is None
    assert find_patient_shaped(text) is None


def test_rendered_lines_hold_no_citation_marker() -> None:
    lines = render_availability(WINDOW, [_listing("Dr Ada Example", P1, [5, 30])], failed=1)

    assert all(re.search(r"\[\s*\d", line) is None for line in lines)


def test_the_booking_steps_name_the_endpoint_header_body_and_the_202_status() -> None:
    for needle in ("POST /api/appointments", "Idempotency-Key", "slot_id", "patient_id", "202 Accepted", "status_url", "does not book"):
        assert needle in BOOKING_STEPS_TEXT, needle


def test_next_step_is_a_read_only_mapping_with_a_json_ready_copy() -> None:
    assert dict(NEXT_STEP) == {
        "method": "POST",
        "path": "/api/appointments",
        "header": "Idempotency-Key",
        "body_fields": ("slot_id",),
    }
    with pytest.raises(TypeError):
        NEXT_STEP["method"] = "GET"  # type: ignore[index]
    payload = next_step_payload()
    assert payload["body_fields"] == ["slot_id"]
    payload["body_fields"].append("x")
    assert next_step_payload()["body_fields"] == ["slot_id"]  # a fresh copy each time


# --- bounds and purity ---------------------------------------------------------------------------------------

ADVERSARIAL = {
    "words": "show available appointments " * 4000,
    "spaces": "when can i book" + " " * 100_000,
    "prepar": "prepar " * 15000,
    "what_do_i_need": "what do i need " + "a " * 40_000,
    "invisible": "slots​" * 20_000,
    "alpha": "a" * 100_000,
    "punct": "!?-_ " * 20_000,
}


@pytest.mark.parametrize("name", sorted(ADVERSARIAL))
def test_intent_and_query_finish_within_the_guard_time_bound_on_adversarial_input(name: str) -> None:
    text = ADVERSARIAL[name][:100_000]

    for call in (lambda: booking_intent(text), lambda: booking_retrieval_query(text, QUERY_BOUND)):
        started = time.perf_counter()
        call()
        assert time.perf_counter() - started < 0.2, name


FORBIDDEN_ROOTS = {
    "logging", "structlog", "socket", "http", "urllib", "requests", "httpx", "aiohttp", "sqlalchemy", "asyncpg",
    "redis", "pymongo", "os", "subprocess", "pathlib", "langchain_core", "langgraph", "anthropic", "asyncio",
}  # fmt: skip


def test_booking_imports_no_logging_network_clock_or_database_module() -> None:
    tree = ast.parse(Path(booking.__file__).read_text(encoding="utf-8"))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".")[0])

    assert roots & FORBIDDEN_ROOTS == set()


def test_booking_never_reads_the_clock() -> None:
    source = Path(booking.__file__).read_text(encoding="utf-8")

    assert ".now(" not in source and ".utcnow(" not in source and "time.time" not in source
