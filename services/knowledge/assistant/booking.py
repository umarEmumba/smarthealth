"""Booking guidance rules (Phase 11, 11-02; BOOK-01).

Pure functions and fixed texts only: standard library plus `guards.normalize_text`, no logging, no
I/O, no clock (`now` is always a parameter), so no user text can reach a log (C-2) and every rule is
testable without a graph or a network. The graph (`graph.py`) wires these rules to the scoped
retriever and the read-only `LiveReader`; this module never reaches either.

What lives here:

* `booking_intent`: does a message ask for live availability, for preparation or booking guidance,
  or both (decided only after `assess()` returned proceed, so emergency and medical routes win).
* `booking_retrieval_query` (OD-11-10): the provider-directed query, catalog-head shaped
  ("Provider: <subject words>"), built deterministically from the message.
* `availability_window` (OD-11-5): the capped UTC window for a slot read.
* `provider_candidates` (A-11-3, A-11-8): provider ids come ONLY from retrieved catalog chunks
  (section "provider", UUID document id), never from the message or the history.
* `parse_slots`, `render_availability`: untrusted Part A slot JSON becomes code-rendered lines.
* the fixed texts, the booking steps (display text for BOOK-01: it names the existing booking
  endpoint; the assistant itself never calls it) and the structured `NEXT_STEP`.

Patterns match on `normalize_text` output and are built only from literal alternations and bounded
quantifiers with no nested unbounded repetition (T-10-23 discipline).
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import MappingProxyType
from typing import Any

from services.knowledge.assistant.guards import normalize_text

# --- fixed texts (no citation marker, no patient-shaped value) -----------------------------------------

BOOKING_STEPS_TEXT = (
    "To book, pick a time from the booking details, then send POST /api/appointments with an "
    "Idempotency-Key header and a JSON body holding slot_id (front desk staff also give patient_id). "
    "The reply is 202 Accepted with a status_url, and the booking is final once that status says so. "
    "This assistant does not book for you."
)
NEXT_STEP: Mapping[str, Any] = MappingProxyType(
    {
        "method": "POST",
        "path": "/api/appointments",
        "header": "Idempotency-Key",
        "body_fields": ("slot_id",),
    }
)
AVAILABILITY_HEADER = "Open appointment times from {start} to {end}, checked live:"
NO_PROVIDER_TEXT = (
    "I could not find a provider to check. Name a specialty, department or provider, "
    "for example cardiology, and I will look up their open times."
)
LIVE_UNAVAILABLE_TEXT = "I could not read live availability just now. Please try again in a moment."
LIVE_PARTIAL_TEXT = "Some providers could not be checked just now, so this list may be incomplete."
NO_SLOTS_LINE = "no open times in this window"

FALLBACK_NAME = "Provider"
_NAME_MAX_CHARS = 120
_MAX_SLOT_ITEMS = 1000
_DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def next_step_payload() -> dict[str, Any]:
    """The JSON-ready copy of `NEXT_STEP` (a fresh dict with a list, never the read-only mapping)."""
    return {key: list(value) if isinstance(value, tuple) else value for key, value in NEXT_STEP.items()}


# --- intent ---------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BookingIntent:
    availability: bool
    guidance: bool
    window: str  # "today", "tomorrow", "next_week" or "week" (the default; "this week" is a rolling 7 days)

    @property
    def any(self) -> bool:
        return self.availability or self.guidance


_TIME_PHRASE = r"(?:today|tomorrow|this week|next week|this weekend|this month)"
_AVAILABILITY_WORD = re.compile(r"\bavailab(?:le|ility)\b")
_AVAILABILITY_CONTEXT = re.compile(
    r"\b(?:appointments?|providers?|doctors?|dr|physicians?|specialists?|clinicians?|nurses?|"
    + _TIME_PHRASE
    + r")\b"
)
_SLOT_WORD = re.compile(r"\b(?:slots?|openings)\b")
_BOOK_WORD = re.compile(r"\b(?:book|booking)\b")
_GUIDANCE: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bprepar(?:e|ation|ations|ing)\b"),
    re.compile(r"\bwhat (?:do|should|must) i (?:need to |have to )?bring\b"),
    re.compile(r"\bwhat (?:do|should) i need\b(?: [a-z]{1,15}){0,5} (?:appointments?|visit|booking)\b"),
    re.compile(r"\bhow (?:do|can|should) i (?:book|make|schedule|get) (?:an |a |my )?(?:appointment|visit)\b"),
    re.compile(r"\bhow to (?:book|make|schedule) (?:an |a |my )?(?:appointment|visit)\b"),
)
_TIME_RE = re.compile(r"\b" + _TIME_PHRASE + r"\b")
_WHEN_CAN_I = re.compile(r"\bwhen (?:can|could) i (?:book|see|get)\b")

_WINDOW_TOMORROW = re.compile(r"\btomorrow\b")
_WINDOW_NEXT_WEEK = re.compile(r"\bnext week\b")
_WINDOW_TODAY = re.compile(r"\btoday\b")


def _window_label(norm: str) -> str:
    if _WINDOW_TOMORROW.search(norm):
        return "tomorrow"
    if _WINDOW_NEXT_WEEK.search(norm):
        return "next_week"
    if _WINDOW_TODAY.search(norm):
        return "today"
    return "week"


def _asks_availability(norm: str) -> bool:
    if _SLOT_WORD.search(norm) or _WHEN_CAN_I.search(norm):
        return True
    if _AVAILABILITY_WORD.search(norm) and _AVAILABILITY_CONTEXT.search(norm):
        return True
    return bool(_BOOK_WORD.search(norm) and _TIME_RE.search(norm))


def booking_intent(message: str) -> BookingIntent:
    """What a (proceed-routed) message asks for: live availability, booking guidance, both or neither."""
    norm = normalize_text(message)
    return BookingIntent(
        availability=_asks_availability(norm),
        guidance=any(pattern.search(norm) for pattern in _GUIDANCE),
        window=_window_label(norm),
    )


# --- the provider-directed query -------------------------------------------------------------------------

_QUERY_PREFIX = "Provider: "
_EMPTY_SUBJECT = "department clinic"
_QUERY_STOP_WORDS: frozenset[str] = frozenset(
    {
        "show", "available", "availability", "appointment", "appointments", "slot", "slots", "opening",
        "openings", "book", "booking", "today", "tomorrow", "this", "week", "next", "any", "are", "there",
        "when", "can", "i", "me", "with", "a", "an", "the", "for", "please", "is", "open", "free", "earliest",
    }
)  # fmt: skip


def booking_retrieval_query(message: str, max_chars: int) -> str:
    """"Provider: <subject words>" (the shape of a catalog chunk head), cut to `max_chars`; deterministic."""
    if max_chars <= 0:
        return ""
    subject = " ".join(word for word in normalize_text(message).split() if word not in _QUERY_STOP_WORDS)
    return (_QUERY_PREFIX + (subject or _EMPTY_SUBJECT))[:max_chars].rstrip()


# --- windows ------------------------------------------------------------------------------------------------


def _as_utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    return moment.astimezone(UTC)


def availability_window(label: str, now: datetime, *, max_days: int, horizon_days: int) -> tuple[datetime, datetime]:
    """The (start, end) UTC window for a label: never before `now`, at most `max_days` long, never past the horizon."""
    start_now = _as_utc(now)
    next_midnight = datetime.combine(start_now.date(), datetime.min.time(), tzinfo=UTC) + timedelta(days=1)
    if label == "today":
        start, end = start_now, next_midnight
    elif label == "tomorrow":
        start, end = next_midnight, next_midnight + timedelta(days=1)
    elif label == "next_week":
        start, end = start_now + timedelta(days=7), start_now + timedelta(days=14)
    else:
        start, end = start_now, start_now + timedelta(days=7)
    limit = start_now + timedelta(days=horizon_days)
    end = min(end, start + timedelta(days=max_days), limit)
    if end <= start:
        # Only reachable when a label starts at or past the horizon: fall back to the plain window from now.
        start, end = start_now, min(start_now + timedelta(days=max_days), limit)
    return start, end


# --- provider candidates --------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ProviderCandidate:
    provider_id: str
    name: str
    document: Any  # the retrieved catalog chunk this provider came from (its citation source)


def _canonical_uuid(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = uuid.UUID(value)
    except ValueError:
        return None
    return str(parsed) if str(parsed) == value.lower() else None


# A name is shown to the user by code, never by a model: letters, digits, spaces and a few name
# punctuation marks only (no angle brackets, brackets, parentheses, colons, slashes or controls).
_NAME_OK = re.compile(r"[\w .,'\u2019\-]{1,%d}" % _NAME_MAX_CHARS)
_HEAD_NAME = re.compile(r"Provider: ([^,\n]{1,%d})," % _NAME_MAX_CHARS)


def _clean_name(value: Any) -> str:
    if not isinstance(value, str):
        return FALLBACK_NAME
    name = value.strip()
    return name if _NAME_OK.fullmatch(name) and any(ch.isalnum() for ch in name) else FALLBACK_NAME


def _display_name(title: Any, document: Any) -> str:
    """The chunk title (A-11-8), else the catalog head "Provider: <name>,", else "Provider"."""
    if isinstance(title, str) and title.strip():
        return _clean_name(title)
    text = getattr(document, "page_content", "")
    head = _HEAD_NAME.match(text[:200]) if isinstance(text, str) else None
    return _clean_name(head.group(1)) if head else FALLBACK_NAME


def provider_candidates(documents: Sequence[Any], limit: int) -> list[ProviderCandidate]:
    """Provider chunks in retrieval order, de-duplicated by id, capped at `limit`."""
    found: list[ProviderCandidate] = []
    seen: set[str] = set()
    for document in documents:
        if len(found) >= limit:
            break
        metadata = getattr(document, "metadata", None) or {}
        if metadata.get("section") != "provider":
            continue
        provider_id = _canonical_uuid(metadata.get("document_id"))
        if provider_id is None or provider_id in seen:
            continue
        seen.add(provider_id)
        found.append(ProviderCandidate(provider_id, _display_name(metadata.get("title"), document), document))
    return found


# --- slots ----------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SlotView:
    slot_id: str
    start: datetime
    end: datetime


def _parse_instant(value: Any) -> datetime | None:
    if not isinstance(value, str) or len(value) > 64:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo is not None else None


def parse_slots(
    payload: Any, provider_id: str, window: tuple[datetime, datetime], limit: int
) -> list[SlotView]:
    """The open slots of one provider inside `window`, earliest first, capped at `limit`; malformed items are dropped."""
    if not isinstance(payload, list):
        return []
    window_start, window_end = window
    kept: list[SlotView] = []
    for item in payload[:_MAX_SLOT_ITEMS]:
        if not isinstance(item, dict):
            continue
        slot_id = _canonical_uuid(item.get("id"))
        if slot_id is None or _canonical_uuid(item.get("provider_id")) != provider_id:
            continue
        status = item.get("status")
        if status is not None and status != "available":
            continue
        start, end = _parse_instant(item.get("start_time")), _parse_instant(item.get("end_time"))
        if start is None or end is None or end <= start:
            continue
        if start < window_start or end > window_end:
            continue
        kept.append(SlotView(slot_id, start, end))
    kept.sort(key=lambda slot: slot.start)
    return kept[: max(limit, 0)]


# --- rendering ------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ProviderListing:
    candidate: ProviderCandidate
    slots: list[SlotView]


def format_instant(moment: datetime) -> str:
    utc = moment.astimezone(UTC)
    return f"{_DAY_NAMES[utc.weekday()]} {utc:%Y-%m-%d %H:%M} UTC"


def render_availability(
    window: tuple[datetime, datetime], listings: Sequence[ProviderListing], *, failed: int
) -> list[str]:
    """Lines to stream (each ends with a newline), built from parsed data and fixed texts only."""
    if not listings:
        return [(LIVE_UNAVAILABLE_TEXT if failed else NO_PROVIDER_TEXT) + "\n"]
    start, end = window
    lines = [AVAILABILITY_HEADER.format(start=format_instant(start), end=format_instant(end)) + "\n"]
    for listing in listings:
        times = ", ".join(format_instant(slot.start) for slot in listing.slots) or NO_SLOTS_LINE
        lines.append(f"- {listing.candidate.name}: {times}\n")
    if failed:
        lines.append(LIVE_PARTIAL_TEXT + "\n")
    return lines


__all__ = [
    "AVAILABILITY_HEADER",
    "BOOKING_STEPS_TEXT",
    "FALLBACK_NAME",
    "LIVE_PARTIAL_TEXT",
    "LIVE_UNAVAILABLE_TEXT",
    "NEXT_STEP",
    "NO_PROVIDER_TEXT",
    "NO_SLOTS_LINE",
    "BookingIntent",
    "ProviderCandidate",
    "ProviderListing",
    "SlotView",
    "availability_window",
    "booking_intent",
    "booking_retrieval_query",
    "format_instant",
    "next_step_payload",
    "parse_slots",
    "provider_candidates",
    "render_availability",
]
