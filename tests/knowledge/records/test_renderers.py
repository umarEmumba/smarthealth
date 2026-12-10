"""Operational-record renderers (ING-04, Half A): pure unit tests with a fake counter and fake fits."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from services.knowledge.records.renderers import WEEKDAYS, render_catalog

AS_OF = date(2026, 12, 8)
BUDGET = 200


def fake_count(text: str) -> int:
    """Whitespace words plus 2, standing in for the real counter's [CLS] and [SEP]."""
    return len(text.split()) + 2


def fake_fits_with(budget: int):
    def fits(entity_type: str, part: str) -> bool:
        return fake_count(part) <= budget

    return fits


fake_fits = fake_fits_with(BUDGET)


def clinic_row(clinic_id: str = "clinic-1", name: str = "North Clinic", tz: str = "Asia/Karachi", active: bool = True) -> dict[str, Any]:
    return {"id": clinic_id, "name": name, "timezone": tz, "is_active": active}


def department_row(dept_id: str = "dept-1", clinic_id: str = "clinic-1", name: str = "Cardiology", active: bool = True) -> dict[str, Any]:
    return {"id": dept_id, "clinic_id": clinic_id, "name": name, "is_active": active}


def provider_row(
    provider_id: str = "prov-1",
    dept_id: str = "dept-1",
    name: str = "Dr Ayesha Khan",
    specialties: list[str] | None = None,
    active: bool = True,
) -> dict[str, Any]:
    return {
        "id": provider_id,
        "department_id": dept_id,
        "full_name": name,
        "specialties": ["Interventional Cardiology"] if specialties is None else specialties,
        "is_active": active,
    }


def template_row(
    template_id: str,
    provider_id: str,
    day: int,
    start: str,
    end: str,
    *,
    effective_from: str = "2026-01-01",
    effective_to: str | None = None,
    active: bool = True,
) -> dict[str, Any]:
    return {
        "id": template_id,
        "provider_id": provider_id,
        "day_of_week": day,
        "start_time": start,
        "end_time": end,
        "effective_from": effective_from,
        "effective_to": effective_to,
        "is_active": active,
    }


def read_windows(part: str) -> list[tuple[int, str, str]]:
    """The weekly windows printed in one part, read back from its sentence."""
    match = re.search(r"Weekly hours \(clinic local time, [^)]*\): (.*)\.$", part)
    if match is None:
        return []
    found: list[tuple[int, str, str]] = []
    for group in match.group(1).split("; "):
        day_name, rest = group.split(" ", 1)
        for span in rest.split(" and "):
            start, end = span.split(" to ")
            found.append((WEEKDAYS.index(day_name), start, end))
    return found


def test_provider_record_renders_from_export_shaped_rows() -> None:
    templates = [
        template_row("t1", "prov-1", 0, "09:00:00", "13:00:00"),
        template_row("t2", "prov-1", 0, "14:00:00", "17:00:00"),
        template_row("t3", "prov-1", 3, "10:00:00", "12:00:00"),
    ]
    result = render_catalog(
        [clinic_row()],
        [department_row()],
        [provider_row()],
        templates,
        as_of=AS_OF,
        fits=fake_fits,
        count_tokens=fake_count,
    )
    assert result.failures == ()
    providers = [record for record in result.records if record.entity_type == "provider"]
    assert len(providers) == 1
    record = providers[0]
    assert record.entity_id == "prov-1"
    assert record.clinic_id == "clinic-1"
    assert len(record.parts) == 1
    text = record.parts[0]
    for expected in (
        "Dr Ayesha Khan",
        "Cardiology",
        "North Clinic",
        "Interventional Cardiology",
        "Mondays 09:00 to 13:00 and 14:00 to 17:00",
        "Thursdays",
        "Asia/Karachi",
    ):
        assert expected in text
    lowered = text.lower()
    assert "slot" not in lowered and "booked" not in lowered
    assert not re.search(r"\d{4}-\d{2}-\d{2}", text)


def test_long_provider_record_splits_into_parts() -> None:
    windows = [(day, h) for day in range(7) for h in ("08", "10", "12")]
    templates = [
        template_row(f"t-{day}-{h}", "prov-1", day, f"{h}:00:00", f"{int(h) + 1:02d}:00:00") for day, h in windows
    ]
    fits = fake_fits_with(40)
    result = render_catalog(
        [clinic_row()],
        [department_row()],
        [provider_row()],
        templates,
        as_of=AS_OF,
        fits=fits,
        count_tokens=fake_count,
    )
    assert result.failures == ()
    record = result.records[0]
    assert len(record.parts) >= 2
    head = "Provider: Dr Ayesha Khan, Cardiology department, North Clinic."
    for part in record.parts:
        assert part.startswith(head)
        assert fits("provider", part)
    read_back = [window for part in record.parts for window in read_windows(part)]
    expected = [(day, f"{h}:00", f"{int(h) + 1:02d}:00") for day, h in windows]
    assert read_back == expected
    assert len(read_back) == 21
