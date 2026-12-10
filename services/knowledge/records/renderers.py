"""Operational-record renderers (Phase 5, ING-04, Half A: pure code, no database, no clock).

Turns the catalog export rows into self-contained text records, one logical record per
active entity whose parents are all active:

    clinic       {id, name, timezone, is_active}                                 Organization
    department   {id, clinic_id, name, is_active}                                Organization
    provider     {id, department_id, full_name, specialties, is_active}          Provider
    availability {id, provider_id, day_of_week, start_time, end_time,
                  effective_from, effective_to, is_active}                       Provider (05-10)

Rules this module owns:

* PHI boundary (D-21, A9): `allow_list` copies only `ALLOWED_FIELDS[entity]` out of a row
  before any text is built, so a decoy `patient_id`, `slot_id`, `mrn` or phone key an export
  gains later can never become text. Every name the record prints (clinic, department,
  provider, each specialty, the time zone) goes through `check_name_field`: a length cap in
  characters and in tokens plus the shared patient-shaped detector (`phi_guard`, A16).
* Availability (D-19): weekly templates only, filtered by `is_active` and by their effective
  window against an INJECTED `as_of` date, written as plain sentences in the clinic's own
  time zone ("Mondays 09:00 to 13:00"). Never a date, a slot, or a booked or free state.
* Budget (A23, which supersedes A15's truncation): a record that does not fit the chunk
  budget is split into numbered parts. Every part repeats the entity heading and its parent
  context, every item (a name, a specialty, a weekly window) lands in exactly one part, and
  nothing is truncated, dropped or replaced by a count. `fits(entity_type, part)` and
  `count_tokens(text)` are injected (D-02 pattern): 05-03 supplies the real ones through its
  chunk rule, tests supply fakes. Size never fails a record: within the name bounds a part
  holding the head and one list item always fits the 200-token budget.
* Failure (A23): a record fails ONLY for a safety reason, alone, as
  `RecordFailure(entity_type, entity_id, "UnsafeField")`. An unsafe value fails the entity's
  own record and every record that must print it as a parent; every other record of the same
  render is still produced. Errors and failures carry entity type, entity id and field names
  only, never a value (D-34).

Half A rule (D-01, A13): nothing here imports SQLAlchemy, Temporal, httpx, asyncpg, the catalog
client or the embedder client. Persistence of the parts is 05-07, which stores part k as the
chunk with ordinal `record` (k = 1) or `record-{k}` (k >= 2).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any, Literal
from zoneinfo import ZoneInfo

from services.knowledge.phi_guard import find_patient_shaped

EntityType = Literal["clinic", "department", "provider"]
FailureType = Literal["UnsafeField", "PatientShapedText"]

ALLOWED_FIELDS: dict[str, tuple[str, ...]] = {
    "clinics": ("id", "name", "timezone", "is_active"),
    "departments": ("id", "clinic_id", "name", "is_active"),
    "providers": ("id", "department_id", "full_name", "specialties", "is_active"),
    "availability_templates": (
        "id",
        "provider_id",
        "day_of_week",
        "start_time",
        "end_time",
        "effective_from",
        "effective_to",
        "is_active",
    ),
}

NAME_MAX_CHARS = 120
# The injected counter includes [CLS] and [SEP], so 42 is 40 content tokens. With every name at
# the cap, a head (3 names) plus one list item (1 name) is about 4 x 40 + punctuation words, under
# about 190 tokens, so a part holding the head and one item always fits the 200-token budget.
NAME_MAX_TOKENS = 42

WEEKDAYS: tuple[str, ...] = (
    "Mondays",
    "Tuesdays",
    "Wednesdays",
    "Thursdays",
    "Fridays",
    "Saturdays",
    "Sundays",
)

_TIME_ZONE_PATTERN = re.compile(r"^[A-Za-z_]+(/[A-Za-z0-9_+-]+)*$")
_TYPE_ORDER: dict[str, int] = {"clinic": 0, "department": 1, "provider": 2}


@dataclass(frozen=True)
class RenderedRecord:
    """One logical record: 1..N part bodies, never empty, in order (A23)."""

    entity_type: EntityType
    entity_id: str
    clinic_id: str
    title: str
    parts: tuple[str, ...]


@dataclass(frozen=True)
class RecordFailure:
    """A record that failed for a safety reason only: ids and a fixed vocabulary (A23)."""

    entity_type: EntityType
    entity_id: str
    error_type: FailureType


@dataclass(frozen=True)
class CatalogRender:
    records: tuple[RenderedRecord, ...]
    failures: tuple[RecordFailure, ...]


@dataclass(frozen=True)
class ListSpec:
    """One list of a record: its items and how one part's subset of them reads."""

    items: tuple[Any, ...]
    render: Callable[[Sequence[Any]], str]
    empty_text: str


class RecordContractError(Exception):
    """An export row broke the export contract (a missing or malformed field): fails the render."""

    def __init__(self, entity: str, entity_id: str, fields: Sequence[str] = ()) -> None:
        self.entity = entity
        self.entity_id = entity_id
        self.fields = tuple(fields)
        detail = f" fields={','.join(self.fields)}" if self.fields else ""
        super().__init__(f"export contract broken: entity={entity} id={entity_id}{detail}")


class UnsafeFieldError(Exception):
    """A name-like value failed the bounds or the patient-shaped detector (A9, A16).

    The message carries the entity type, entity id and field name only, never the value.
    """

    def __init__(self, entity: str, entity_id: str, field: str) -> None:
        self.entity = entity
        self.entity_id = entity_id
        self.field = field
        super().__init__(f"unsafe field: entity={entity} id={entity_id} field={field}")


def _row_id(row: Mapping[str, Any]) -> str:
    return str(row["id"]) if "id" in row else "unknown"


def allow_list(entity: str, row: Mapping[str, Any]) -> dict[str, Any]:
    """A new dict of exactly `ALLOWED_FIELDS[entity]`; every other key is dropped (D-21)."""
    fields = ALLOWED_FIELDS.get(entity)
    if fields is None:
        raise ValueError(f"no allow-list for export entity {entity!r}")
    missing = tuple(field for field in fields if field not in row)
    if missing:
        raise RecordContractError(entity, _row_id(row), missing)
    return {field: row[field] for field in fields}


def check_name_field(
    value: str,
    *,
    entity: str,
    entity_id: str,
    field: str,
    count_tokens: Callable[[str], int],
) -> str:
    """`value` when it is a safe name-like string, else UnsafeFieldError (A9, owner-confirmed A24).

    Rejected: not a string, blank, not printable (a control character could add a line to the
    embedded text), over NAME_MAX_CHARS characters, over NAME_MAX_TOKENS tokens, or flagged by
    the shared patient-shaped detector.
    """
    if (
        not isinstance(value, str)
        or not value.strip()
        or not value.isprintable()
        or len(value) > NAME_MAX_CHARS
        or find_patient_shaped(value) is not None
        or count_tokens(value) > NAME_MAX_TOKENS
    ):
        raise UnsafeFieldError(entity, entity_id, field)
    return value


def _check_time_zone(value: str, *, entity_id: str, count_tokens: Callable[[str], int]) -> str:
    """A clinic time zone: a name bound plus a real IANA zone (field "timezone")."""
    check_name_field(value, entity="clinic", entity_id=entity_id, field="timezone", count_tokens=count_tokens)
    if not _TIME_ZONE_PATTERN.match(value):
        raise UnsafeFieldError("clinic", entity_id, "timezone")
    try:
        ZoneInfo(value)
    except (ValueError, OSError, KeyError):  # ZoneInfoNotFoundError is a KeyError
        raise UnsafeFieldError("clinic", entity_id, "timezone") from None
    return value


def _active(entity: str, row: Mapping[str, Any]) -> bool:
    flag = row["is_active"]
    if not isinstance(flag, bool):
        raise RecordContractError(entity, _row_id(row), ("is_active",))
    return flag


def _parse_date(value: Any, row: Mapping[str, Any], field: str) -> date | None:
    if value is None:
        return None
    try:
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        return date.fromisoformat(str(value))
    except ValueError:
        raise RecordContractError("availability_templates", _row_id(row), (field,)) from None


def _clock(value: Any, row: Mapping[str, Any], field: str) -> str:
    try:
        parsed = value if isinstance(value, time) else time.fromisoformat(str(value))
    except ValueError:
        raise RecordContractError("availability_templates", _row_id(row), (field,)) from None
    return f"{parsed.hour:02d}:{parsed.minute:02d}"


def weekly_windows(templates: Sequence[Mapping[str, Any]], as_of: date) -> list[tuple[int, str, str]]:
    """Active templates whose effective window holds `as_of`, as (day_of_week, "HH:MM", "HH:MM").

    Sorted by day of week then start, identical windows de-duplicated. `as_of` is injected,
    never read from the clock, so the output is deterministic (D-19).
    """
    windows: set[tuple[int, str, str]] = set()
    for template in templates:
        row = allow_list("availability_templates", template)
        if not _active("availability_templates", row):
            continue
        day = row["day_of_week"]
        if isinstance(day, bool) or not isinstance(day, int) or not 0 <= day <= 6:
            raise RecordContractError("availability_templates", _row_id(row), ("day_of_week",))
        effective_from = _parse_date(row["effective_from"], row, "effective_from")
        effective_to = _parse_date(row["effective_to"], row, "effective_to")
        if effective_from is not None and effective_from > as_of:
            continue
        if effective_to is not None and effective_to < as_of:
            continue
        windows.add((day, _clock(row["start_time"], row, "start_time"), _clock(row["end_time"], row, "end_time")))
    return sorted(windows)


def weekly_hours_sentence(windows: Sequence[tuple[int, str, str]], tz: str) -> str:
    """One part's windows, grouped per weekday, in the clinic's time zone; never a date."""
    if not windows:
        return "Weekly hours: not published."
    by_day: dict[int, list[str]] = {}
    for day, start, end in windows:
        by_day.setdefault(day, []).append(f"{start} to {end}")
    groups = "; ".join(f"{WEEKDAYS[day]} {' and '.join(spans)}" for day, spans in sorted(by_day.items()))
    return f"Weekly hours (clinic local time, {tz}): {groups}."


_EMPTY = object()


def split_into_parts(
    entity_type: str,
    head: str,
    lists: Sequence[ListSpec],
    fits: Callable[[str, str], bool],
) -> tuple[str, ...]:
    """The budget split of A23: 1..N parts, each opening with `head`, every item exactly once.

    The whole record is tried as one part first. Otherwise parts are packed greedily in the
    fixed list order: a part takes the next items for as long as it passes `fits`, and always
    holds the head and at least one item. A list opens its label in every part that holds one
    of its items (so a weekday continued in the next part repeats its weekday name). The same
    input always gives the same parts. An empty list is one fixed sentence ("none"), printed
    once, in the part where its turn comes.
    """
    flat: list[tuple[int, Any]] = []
    for index, spec in enumerate(lists):
        if spec.items:
            flat.extend((index, item) for item in spec.items)
        else:
            flat.append((index, _EMPTY))
    total = len(flat)

    def render(start: int, stop: int) -> str:
        groups: dict[int, list[Any]] = {}
        for index, item in flat[start:stop]:
            groups.setdefault(index, []).append(item)
        sentences = [head]
        for index, items in groups.items():
            spec = lists[index]
            sentences.append(spec.empty_text if items[0] is _EMPTY else spec.render(items))
        return " ".join(sentences)

    whole = render(0, total)
    if total == 0 or fits(entity_type, whole):
        return (whole,)

    def ok(start: int, stop: int) -> bool:
        return fits(entity_type, render(start, stop))

    parts: list[str] = []
    start = 0
    while start < total:
        # A part always holds the head and at least one item; the name bounds make that one fit.
        low = start + 1
        high: int | None = None
        step = 1
        while low < total:
            probe = min(total, low + step)
            if ok(start, probe):
                low, step = probe, step * 2
            else:
                high = probe
                break
        if high is not None:
            while high - low > 1:
                mid = (low + high) // 2
                if ok(start, mid):
                    low = mid
                else:
                    high = mid
        parts.append(render(start, low))
        start = low
    return tuple(parts)


def _names_list(label: str, names: Iterable[str]) -> ListSpec:
    items = tuple(sorted(set(names), key=lambda name: (name.casefold(), name)))
    return ListSpec(
        items=items,
        render=lambda chosen: f"{label}: {', '.join(chosen)}.",
        empty_text=f"{label}: none.",
    )


def _windows_list(windows: Sequence[tuple[int, str, str]], tz: str) -> ListSpec:
    return ListSpec(
        items=tuple(windows),
        render=lambda chosen: weekly_hours_sentence(chosen, tz),
        empty_text=weekly_hours_sentence([], tz),
    )


def _specialties(provider: Mapping[str, Any]) -> list[str]:
    specialties = provider["specialties"]
    if not isinstance(specialties, (list, tuple)):
        raise RecordContractError("providers", _row_id(provider), ("specialties",))
    return list(specialties)


def _name_ok(
    value: Any, *, entity: str, entity_id: str, field: str, count_tokens: Callable[[str], int]
) -> bool:
    try:
        check_name_field(value, entity=entity, entity_id=entity_id, field=field, count_tokens=count_tokens)
    except UnsafeFieldError:
        return False
    return True


def render_catalog(
    clinics: Sequence[Mapping[str, Any]],
    departments: Sequence[Mapping[str, Any]],
    providers: Sequence[Mapping[str, Any]],
    templates: Sequence[Mapping[str, Any]],
    *,
    as_of: date,
    fits: Callable[[str, str], bool],
    count_tokens: Callable[[str], int],
    clinic_ids: Collection[str] | None = None,
) -> CatalogRender:
    """Render one record per active entity whose ancestors are all active (D-18).

    With `clinic_ids`, only those clinics and the departments and providers under them are
    rendered (the catalog-scope setting of 05-07); with None every active clinic is.
    Raises RecordContractError when an export row breaks its contract; every safety failure
    is returned in `CatalogRender.failures` instead and never stops the other records.
    """
    clinic_rows = [allow_list("clinics", row) for row in clinics]
    department_rows = [allow_list("departments", row) for row in departments]
    provider_rows = [allow_list("providers", row) for row in providers]
    template_rows = [allow_list("availability_templates", row) for row in templates]
    scope = None if clinic_ids is None else {str(clinic_id) for clinic_id in clinic_ids}

    live_clinics = {
        str(row["id"]): row
        for row in clinic_rows
        if _active("clinics", row) and (scope is None or str(row["id"]) in scope)
    }
    live_departments = {
        str(row["id"]): row
        for row in department_rows
        if _active("departments", row) and str(row["clinic_id"]) in live_clinics
    }
    live_providers = [
        row
        for row in provider_rows
        if _active("providers", row) and str(row["department_id"]) in live_departments
    ]

    clinic_ok: dict[str, bool] = {}
    for clinic_id, row in live_clinics.items():
        name_ok = _name_ok(row["name"], entity="clinic", entity_id=clinic_id, field="name", count_tokens=count_tokens)
        try:
            _check_time_zone(row["timezone"], entity_id=clinic_id, count_tokens=count_tokens)
            zone_ok = True
        except UnsafeFieldError:
            zone_ok = False
        clinic_ok[clinic_id] = name_ok and zone_ok
    department_ok = {
        department_id: _name_ok(
            row["name"], entity="department", entity_id=department_id, field="name", count_tokens=count_tokens
        )
        for department_id, row in live_departments.items()
    }

    templates_by_provider: dict[str, list[dict[str, Any]]] = {}
    for template in template_rows:
        templates_by_provider.setdefault(str(template["provider_id"]), []).append(template)

    departments_by_clinic: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for department_id, department in live_departments.items():
        departments_by_clinic.setdefault(str(department["clinic_id"]), []).append((department_id, department))

    records: list[tuple[tuple[int, str, str], RenderedRecord]] = []
    failures: list[RecordFailure] = []

    def add_record(entity_type: EntityType, entity_id: str, clinic_id: str, title: str, parts: tuple[str, ...]) -> None:
        records.append(
            ((_TYPE_ORDER[entity_type], title.casefold(), entity_id), RenderedRecord(entity_type, entity_id, clinic_id, title, parts))
        )

    # Providers first: which of them can be printed decides the department and clinic lists.
    printable_by_department: dict[str, list[tuple[dict[str, Any], list[str]]]] = {}
    for provider in live_providers:
        provider_id = str(provider["id"])
        department_id = str(provider["department_id"])
        department = live_departments[department_id]
        clinic_id = str(department["clinic_id"])
        clinic = live_clinics[clinic_id]
        specialties = _specialties(provider)
        own_ok = _name_ok(
            provider["full_name"], entity="provider", entity_id=provider_id, field="full_name", count_tokens=count_tokens
        ) and all(
            _name_ok(item, entity="provider", entity_id=provider_id, field="specialties", count_tokens=count_tokens)
            for item in specialties
        )
        if not (own_ok and department_ok[department_id] and clinic_ok[clinic_id]):
            failures.append(RecordFailure("provider", provider_id, "UnsafeField"))
            continue
        printable_by_department.setdefault(department_id, []).append((provider, specialties))
        windows = weekly_windows(templates_by_provider.get(provider_id, []), as_of)
        head = f"Provider: {provider['full_name']}, {department['name']} department, {clinic['name']}."
        parts = split_into_parts(
            "provider",
            head,
            [_names_list("Specialties", specialties), _windows_list(windows, clinic["timezone"])],
            fits,
        )
        add_record("provider", provider_id, clinic_id, provider["full_name"], parts)

    for department_id, department in live_departments.items():
        clinic_id = str(department["clinic_id"])
        if not (department_ok[department_id] and clinic_ok[clinic_id]):
            failures.append(RecordFailure("department", department_id, "UnsafeField"))
            continue
        clinic = live_clinics[clinic_id]
        printable = printable_by_department.get(department_id, [])
        head = f"Department: {department['name']}, part of {clinic['name']} ({clinic['timezone']})."
        parts = split_into_parts(
            "department",
            head,
            [
                _names_list("Providers", (provider["full_name"] for provider, _ in printable)),
                _names_list("Specialties", (item for _, specialties in printable for item in specialties)),
            ],
            fits,
        )
        add_record("department", department_id, clinic_id, department["name"], parts)

    for clinic_id, clinic in live_clinics.items():
        if not clinic_ok[clinic_id]:
            failures.append(RecordFailure("clinic", clinic_id, "UnsafeField"))
            continue
        listed = [
            (department_id, department)
            for department_id, department in departments_by_clinic.get(clinic_id, [])
            if department_ok[department_id]
        ]
        printable = [entry for department_id, _ in listed for entry in printable_by_department.get(department_id, [])]
        head = f"Clinic: {clinic['name']}. Time zone: {clinic['timezone']}."
        parts = split_into_parts(
            "clinic",
            head,
            [
                _names_list("Departments", (department["name"] for _, department in listed)),
                _names_list("Providers", (provider["full_name"] for provider, _ in printable)),
                _names_list("Specialties offered", (item for _, specialties in printable for item in specialties)),
            ],
            fits,
        )
        add_record("clinic", clinic_id, clinic_id, clinic["name"], parts)

    records.sort(key=lambda entry: entry[0])
    failures.sort(key=lambda failure: (_TYPE_ORDER[failure.entity_type], failure.entity_id))
    return CatalogRender(tuple(entry[1] for entry in records), tuple(failures))


__all__ = [
    "ALLOWED_FIELDS",
    "NAME_MAX_CHARS",
    "NAME_MAX_TOKENS",
    "WEEKDAYS",
    "CatalogRender",
    "ListSpec",
    "RecordContractError",
    "RecordFailure",
    "RenderedRecord",
    "UnsafeFieldError",
    "allow_list",
    "check_name_field",
    "render_catalog",
    "split_into_parts",
    "weekly_hours_sentence",
    "weekly_windows",
]
