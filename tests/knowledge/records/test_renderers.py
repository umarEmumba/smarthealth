"""Operational-record renderers (ING-04, Half A): pure unit tests with a fake counter and fake fits."""

from __future__ import annotations

import ast
import re
from datetime import date, time
from pathlib import Path
from typing import Any

import pytest

import services.knowledge.records.renderers as renderers_module
from services.knowledge.records.renderers import (
    ALLOWED_FIELDS,
    NAME_MAX_CHARS,
    NAME_MAX_TOKENS,
    WEEKDAYS,
    RecordContractError,
    RecordFailure,
    UnsafeFieldError,
    allow_list,
    check_name_field,
    render_catalog,
    weekly_hours_sentence,
    weekly_windows,
)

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
    record = record_for(result, "prov-1")
    assert len(record.parts) >= 2
    head = "Provider: Dr Ayesha Khan, Cardiology department, North Clinic."
    for part in record.parts:
        assert part.startswith(head)
        assert fits("provider", part)
    read_back = [window for part in record.parts for window in read_windows(part)]
    expected = [(day, f"{h}:00", f"{int(h) + 1:02d}:00") for day, h in windows]
    assert read_back == expected
    assert len(read_back) == 21


# ---------------------------------------------------------------------------------------------
# Task 2: clinic and department records, decoys, unsafe values, windows, inactive parents,
# the budget split, the worst case and the failure isolation.
# ---------------------------------------------------------------------------------------------

DECOYS = {
    "patient_id": "4455667788",
    "patient_name": "CANARY-DECOY-NAME",
    "appointment_id": "4455667788",
    "slot_id": "4455667788",
    "mrn": "4455667788",
    "phone": "555-010-2299",
}


def with_decoys(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**row, **DECOYS} for row in rows]


def fixture_catalog() -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    clinics = with_decoys(
        [clinic_row("clinic-1", "North Clinic", "Asia/Karachi"), clinic_row("clinic-2", "South Clinic", "Europe/London")]
    )
    departments = with_decoys(
        [
            department_row("dept-1", "clinic-1", "Cardiology"),
            department_row("dept-2", "clinic-1", "Pediatrics"),
            department_row("dept-3", "clinic-2", "Dermatology"),
        ]
    )
    providers = with_decoys(
        [
            provider_row("prov-1", "dept-1", "Dr Ayesha Khan", ["Cardiology"]),
            provider_row("prov-2", "dept-1", "Dr Bilal Shah", ["Cardiology", "Echocardiography"]),
            provider_row("prov-3", "dept-2", "Dr Sara Malik", ["Pediatrics"]),
            provider_row("prov-4", "dept-3", "Dr Omar Raza", ["Dermatology"]),
        ]
    )
    templates = with_decoys(
        [
            template_row("t1", "prov-1", 0, "09:00:00", "13:00:00"),
            template_row("t2", "prov-1", 2, "10:00:00", "12:00:00"),
            template_row("t3", "prov-2", 1, "08:00:00", "12:00:00"),
            template_row("t4", "prov-4", 4, "13:00:00", "17:00:00"),
        ]
    )
    return clinics, departments, providers, templates


def render(clinics, departments, providers, templates, **overrides):
    options: dict[str, Any] = {"as_of": AS_OF, "fits": fake_fits, "count_tokens": fake_count}
    options.update(overrides)
    return render_catalog(clinics, departments, providers, templates, **options)


def by_type(result, entity_type: str):
    return [record for record in result.records if record.entity_type == entity_type]


def record_for(result, entity_id: str):
    return next(record for record in result.records if record.entity_id == entity_id)


def long_name(tag: str) -> str:
    """Exactly NAME_MAX_CHARS characters of words and spaces, 31 words (33 fake tokens)."""
    text = " ".join([tag] + ["ab"] * 30)
    return text + "b" * (NAME_MAX_CHARS - len(text))


def max_token_name(tag: str) -> str:
    """Exactly NAME_MAX_TOKENS fake tokens (40 words), within NAME_MAX_CHARS characters."""
    return " ".join([tag] + ["a"] * 39)


def names_in(parts: tuple[str, ...], label: str) -> list[str]:
    found: list[str] = []
    for part in parts:
        match = re.search(rf"(?<![A-Za-z]){re.escape(label)}: ([^.]*)\.", part)
        if match:
            found.extend(match.group(1).split(", "))
    return found


def test_fixture_catalog_renders_every_active_entity_once_and_deterministically() -> None:
    result = render(*fixture_catalog())
    assert result.failures == ()
    assert [len(by_type(result, kind)) for kind in ("clinic", "department", "provider")] == [2, 3, 4]
    order = [record.entity_type for record in result.records]
    assert order == ["clinic"] * 2 + ["department"] * 3 + ["provider"] * 4
    provider_names = [record.title for record in by_type(result, "provider")]
    assert provider_names == sorted(provider_names, key=str.casefold)
    assert render(*fixture_catalog()) == result
    owners = {"clinic-1": "clinic-1", "clinic-2": "clinic-2", "dept-1": "clinic-1", "dept-2": "clinic-1", "dept-3": "clinic-2"}
    owners.update({"prov-1": "clinic-1", "prov-2": "clinic-1", "prov-3": "clinic-1", "prov-4": "clinic-2"})
    for record in result.records:
        assert record.clinic_id == owners[record.entity_id]
        assert record.parts and all(isinstance(part, str) and part for part in record.parts)


def test_decoy_keys_never_reach_any_record() -> None:
    result = render(*fixture_catalog())
    haystack = " ".join(
        [*(part for record in result.records for part in record.parts)]
        + [record.title for record in result.records]
        + [record.entity_id for record in result.records]
        + [record.clinic_id for record in result.records]
    )
    for decoy in ("CANARY-DECOY-NAME", "4455667788", "555-010-2299"):
        assert decoy not in haystack


def test_allow_list_copies_only_named_fields() -> None:
    row = {**clinic_row(), **DECOYS}
    assert set(allow_list("clinics", row)) == set(ALLOWED_FIELDS["clinics"])
    assert "patient_id" not in allow_list("clinics", row)
    assert allow_list("clinics", row) is not row


def test_row_missing_an_allow_listed_key_raises_a_contract_error() -> None:
    row = clinic_row("clinic-9", "Secret Name 9")
    del row["timezone"]
    with pytest.raises(RecordContractError) as caught:
        render([row], [], [], [])
    message = str(caught.value)
    assert "clinics" in message and "clinic-9" in message and "timezone" in message
    assert "Secret Name" not in message
    broken_template = template_row("t9", "prov-1", 0, "09:00:00", "10:00:00")
    del broken_template["start_time"]
    with pytest.raises(RecordContractError):
        render(*fixture_catalog()[:3], [broken_template])


@pytest.mark.parametrize(
    "value",
    [
        "x" * (NAME_MAX_CHARS + 1),
        " ".join(["a"] * 60),
        "Dr Number 1234567",
        "front@desk",
        "Dr Phone +1 555 014 7293",
        "",
        "Dr Line\nBreak",
    ],
)
def test_name_field_rejects_unsafe_values_without_echoing_them(value: str) -> None:
    with pytest.raises(UnsafeFieldError) as caught:
        check_name_field(value, entity="provider", entity_id="prov-7", field="full_name", count_tokens=fake_count)
    message = str(caught.value)
    assert "provider" in message and "prov-7" in message and "full_name" in message
    if value.strip():
        assert value not in message


def test_name_field_boundaries_accept_exactly_the_caps() -> None:
    assert len(" ".join(["a"] * 60)) == 119 and fake_count(" ".join(["a"] * 60)) == 62
    exact_tokens = max_token_name("n01")
    assert fake_count(exact_tokens) == NAME_MAX_TOKENS and len(exact_tokens) <= NAME_MAX_CHARS
    assert check_name_field(exact_tokens, entity="clinic", entity_id="c", field="name", count_tokens=fake_count) == exact_tokens
    exact_chars = long_name("n02")
    assert len(exact_chars) == NAME_MAX_CHARS
    assert check_name_field(exact_chars, entity="clinic", entity_id="c", field="name", count_tokens=fake_count) == exact_chars


def test_unsafe_provider_fails_alone() -> None:
    clinics, departments, providers, templates = fixture_catalog()
    providers[1]["full_name"] = "Dr Bilal Shah 1234567"
    providers[1]["specialties"] = ["Echocardiography"]
    result = render(clinics, departments, providers, templates)
    assert result.failures == (RecordFailure("provider", "prov-2", "UnsafeField"),)
    assert {record.entity_id for record in by_type(result, "provider")} == {"prov-1", "prov-3", "prov-4"}
    assert len(by_type(result, "clinic")) == 2 and len(by_type(result, "department")) == 3
    everything = " ".join(part for record in result.records for part in record.parts)
    assert "1234567" not in everything and "Bilal" not in everything and "Echocardiography" not in everything


def test_name_over_token_bound_fails_alone() -> None:
    clinics, departments, providers, templates = fixture_catalog()
    providers[2]["full_name"] = " ".join(["a"] * 60)  # 119 characters, 62 fake tokens
    result = render(clinics, departments, providers, templates)
    assert result.failures == (RecordFailure("provider", "prov-3", "UnsafeField"),)
    assert {record.entity_id for record in by_type(result, "provider")} == {"prov-1", "prov-2", "prov-4"}
    assert len(result.records) == 2 + 3 + 3
    assert " ".join(["a"] * 60) not in " ".join(part for record in result.records for part in record.parts)


def test_unsafe_specialty_fails_its_provider_only() -> None:
    clinics, departments, providers, templates = fixture_catalog()
    providers[0]["specialties"] = ["Cardiology", "call a@b"]
    result = render(clinics, departments, providers, templates)
    assert result.failures == (RecordFailure("provider", "prov-1", "UnsafeField"),)
    assert len(result.records) == 8


def test_unsafe_clinic_fails_itself_and_every_record_under_it_but_not_the_other_clinic() -> None:
    clinics, departments, providers, templates = fixture_catalog()
    clinics[0]["name"] = "North 1234567 Clinic"
    result = render(clinics, departments, providers, templates)
    assert {(failure.entity_type, failure.entity_id) for failure in result.failures} == {
        ("clinic", "clinic-1"),
        ("department", "dept-1"),
        ("department", "dept-2"),
        ("provider", "prov-1"),
        ("provider", "prov-2"),
        ("provider", "prov-3"),
    }
    assert {failure.error_type for failure in result.failures} == {"UnsafeField"}
    assert {record.entity_id for record in result.records} == {"clinic-2", "dept-3", "prov-4"}
    assert [record.entity_id for record in result.records if record.clinic_id == "clinic-2"] == ["clinic-2", "dept-3", "prov-4"]


@pytest.mark.parametrize("bad_zone", ["Mars/Olympus_Mons", "Asia/Karachi; DROP", "1234567", "Asia/Kar achi", "x" * 130])
def test_unsafe_time_zone_fails_the_clinic_and_its_children(bad_zone: str) -> None:
    clinics, departments, providers, templates = fixture_catalog()
    clinics[1]["timezone"] = bad_zone
    result = render(clinics, departments, providers, templates)
    assert {failure.entity_id for failure in result.failures} == {"clinic-2", "dept-3", "prov-4"}
    assert {failure.error_type for failure in result.failures} == {"UnsafeField"}
    assert {record.entity_id for record in result.records} == {
        "clinic-1", "dept-1", "dept-2", "prov-1", "prov-2", "prov-3"
    }


def test_unsafe_department_fails_itself_and_its_providers_and_is_left_out_of_the_clinic_list() -> None:
    clinics, departments, providers, templates = fixture_catalog()
    departments[0]["name"] = "Cardiology 7654321"
    result = render(clinics, departments, providers, templates)
    assert {(failure.entity_type, failure.entity_id) for failure in result.failures} == {
        ("department", "dept-1"),
        ("provider", "prov-1"),
        ("provider", "prov-2"),
    }
    north = record_for(result, "clinic-1")
    assert "7654321" not in " ".join(north.parts)
    assert names_in(north.parts, "Departments") == ["Pediatrics"]
    assert names_in(north.parts, "Providers") == ["Dr Sara Malik"]


def test_unsafe_provider_is_left_out_of_department_and_clinic_lists() -> None:
    clinics, departments, providers, templates = fixture_catalog()
    providers[0]["full_name"] = "Dr Ayesha Khan 9876543"
    result = render(clinics, departments, providers, templates)
    assert names_in(record_for(result, "dept-1").parts, "Providers") == ["Dr Bilal Shah"]
    assert names_in(record_for(result, "clinic-1").parts, "Providers") == ["Dr Bilal Shah", "Dr Sara Malik"]


def test_inactive_entities_and_entities_under_inactive_parents_are_not_rendered() -> None:
    clinics, departments, providers, templates = fixture_catalog()
    providers[0]["is_active"] = False  # inactive provider
    departments[1]["is_active"] = False  # inactive department: its provider prov-3 goes with it
    clinics[1]["is_active"] = False  # inactive clinic: dept-3 and prov-4 go with it
    result = render(clinics, departments, providers, templates)
    assert result.failures == ()
    assert {record.entity_id for record in result.records} == {"clinic-1", "dept-1", "prov-2"}
    north = record_for(result, "clinic-1")
    assert names_in(north.parts, "Departments") == ["Cardiology"]
    assert names_in(north.parts, "Providers") == ["Dr Bilal Shah"]
    assert "Pediatrics" not in " ".join(north.parts) and "Ayesha" not in " ".join(north.parts)


def test_templates_are_filtered_by_active_flag_and_effective_window_against_as_of() -> None:
    templates = [
        template_row("keep", "prov-1", 0, "09:00:00", "10:00:00"),
        template_row("inactive", "prov-1", 1, "09:00:00", "10:00:00", active=False),
        template_row("future", "prov-1", 2, "09:00:00", "10:00:00", effective_from="2026-12-09"),
        template_row("past", "prov-1", 3, "09:00:00", "10:00:00", effective_to="2026-12-07"),
        template_row("today-from", "prov-1", 4, "09:00:00", "10:00:00", effective_from="2026-12-08"),
        template_row("today-to", "prov-1", 5, "09:00:00", "10:00:00", effective_to="2026-12-08"),
    ]
    assert weekly_windows(templates, AS_OF) == [(0, "09:00", "10:00"), (4, "09:00", "10:00"), (5, "09:00", "10:00")]
    clinics, departments, providers, _ = fixture_catalog()
    text = " ".join(part for record in render(clinics, departments, providers, templates).records for part in record.parts)
    assert "Mondays 09:00 to 10:00" in text and "Fridays" in text and "Saturdays" in text
    assert "Tuesdays" not in text and "Wednesdays" not in text and "Thursdays" not in text


def test_weekly_windows_accepts_time_objects_and_sorts_by_day_then_start() -> None:
    templates = [
        {**template_row("b", "p", 3, "10:00:00", "11:00:00"), "start_time": time(10, 0), "end_time": time(11, 0)},
        template_row("a", "p", 0, "14:00:00", "15:00:00"),
        template_row("c", "p", 0, "09:00:00", "10:00:00"),
        template_row("dup", "p", 0, "09:00:00", "10:00:00"),
    ]
    windows = weekly_windows(templates, AS_OF)
    assert windows == [(0, "09:00", "10:00"), (0, "14:00", "15:00"), (3, "10:00", "11:00")]
    assert weekly_hours_sentence(windows, "Asia/Karachi") == (
        "Weekly hours (clinic local time, Asia/Karachi): Mondays 09:00 to 10:00 and 14:00 to 15:00; Thursdays 10:00 to 11:00."
    )
    assert weekly_hours_sentence([], "Asia/Karachi") == "Weekly hours: not published."


def test_output_has_no_dates_slots_or_booking_vocabulary() -> None:
    result = render(*fixture_catalog())
    text = " ".join(part for record in result.records for part in record.parts)
    assert not re.search(r"\b(19|20)\d{2}\b", text)
    assert not re.search(r"\d{4}-\d{2}-\d{2}", text)
    assert not re.search(r"\b(slot|slots|booked|free|appointment|appointments)\b", text, re.IGNORECASE)


def test_provider_without_active_templates_says_hours_are_not_published() -> None:
    result = render(*fixture_catalog())
    assert "Weekly hours: not published." in record_for(result, "prov-3").parts[0]
    empty = render([clinic_row()], [department_row()], [provider_row(specialties=[])], [])
    assert empty.records[-1].parts[0].endswith("Specialties: none. Weekly hours: not published.")


def test_clinic_and_department_records_are_self_contained_with_their_lists() -> None:
    result = render(*fixture_catalog())
    north = record_for(result, "clinic-1").parts[0]
    assert north.startswith("Clinic: North Clinic. Time zone: Asia/Karachi.")
    assert "Departments: Cardiology, Pediatrics." in north
    assert "Providers: Dr Ayesha Khan, Dr Bilal Shah, Dr Sara Malik." in north
    assert "Specialties offered: Cardiology, Echocardiography, Pediatrics." in north
    cardiology = record_for(result, "dept-1").parts[0]
    assert cardiology.startswith("Department: Cardiology, part of North Clinic (Asia/Karachi).")
    assert "Providers: Dr Ayesha Khan, Dr Bilal Shah." in cardiology
    assert "Specialties: Cardiology, Echocardiography." in cardiology


def test_clinic_ids_restricts_the_render_to_those_clinics() -> None:
    clinics, departments, providers, templates = fixture_catalog()
    scoped = render(clinics, departments, providers, templates, clinic_ids={"clinic-2"})
    assert {record.entity_id for record in scoped.records} == {"clinic-2", "dept-3", "prov-4"}
    assert scoped.failures == ()
    everything = render(clinics, departments, providers, templates, clinic_ids=None)
    assert len(everything.records) == 9
    assert render(clinics, departments, providers, templates, clinic_ids=set()).records == ()


def test_oversized_record_splits_into_parts_without_dropping_items() -> None:
    clinics = [clinic_row("clinic-big", "Big Clinic", "Asia/Karachi")]
    departments = [department_row(f"dept-{n:02d}", "clinic-big", f"Dept {n:02d}") for n in range(1, 12)]
    providers = [
        provider_row(f"prov-{n:02d}", f"dept-{(n % 11) + 1:02d}", f"Dr Provider {n:02d}", [f"Spec {(n % 11) + 1:02d}"])
        for n in range(1, 41)
    ]
    fits = fake_fits_with(60)
    result = render(clinics, departments, providers, [], fits=fits)
    assert result.failures == ()
    clinic = record_for(result, "clinic-big")
    assert len(clinic.parts) >= 2
    head = "Clinic: Big Clinic. Time zone: Asia/Karachi."
    for part in clinic.parts:
        assert part.startswith(head)
        assert fits("clinic", part)
        assert not re.search(r"\bmore\b|\d+ others|and \d+", part)
    assert names_in(clinic.parts, "Departments") == [f"Dept {n:02d}" for n in range(1, 12)]
    assert names_in(clinic.parts, "Providers") == [f"Dr Provider {n:02d}" for n in range(1, 41)]
    assert names_in(clinic.parts, "Specialties offered") == [f"Spec {n:02d}" for n in range(1, 12)]
    assert render(clinics, departments, providers, [], fits=fits) == result
    # With a roomy budget the same record is exactly one part.
    roomy = render(clinics, departments, providers, [], fits=fake_fits_with(10_000))
    assert len(record_for(roomy, "clinic-big").parts) == 1
    # No name-count cap exists in the module (A23).
    assert not [name for name in dir(renderers_module) if name.startswith("MAX_") or "MAX_LISTED" in name]


def test_worst_case_names_and_windows_split_into_fitting_parts() -> None:
    clinics = [clinic_row("clinic-w", long_name("c01"), "Asia/Karachi"), clinic_row("clinic-n", "Normal Clinic", "Europe/London")]
    departments = [
        department_row("dept-w1", "clinic-w", long_name("d01")),
        department_row("dept-w2", "clinic-w", long_name("d02")),
        department_row("dept-n", "clinic-n", "Cardiology"),
    ]
    providers = [
        provider_row(f"prov-w{n}", "dept-w1" if n % 2 else "dept-w2", long_name(f"p0{n}"), [long_name(f"s{n}{k}") for k in range(3)])
        for n in range(1, 4)
    ]
    providers.append(provider_row("prov-n", "dept-n", "Dr Normal", ["Cardiology"]))
    windows = [(day, hour) for day in range(7) for hour in ("08", "10", "12")]
    templates = [
        template_row(f"{provider['id']}-{day}-{hour}", provider["id"], day, f"{hour}:00:00", f"{int(hour) + 1:02d}:00:00")
        for provider in providers
        for day, hour in windows
    ]
    result = render(clinics, departments, providers, templates)
    assert result.failures == ()
    assert len(result.records) == 2 + 3 + 4
    expected = [(day, f"{hour}:00", f"{int(hour) + 1:02d}:00") for day, hour in windows]
    assert len(expected) == 21
    split_seen = False
    for record in result.records:
        for part in record.parts:
            assert fake_fits("any", part), (record.entity_id, fake_count(part))
        if record.entity_type != "provider":
            continue
        read_back = [window for part in record.parts for window in read_windows(part)]
        assert read_back == expected, record.entity_id
        listed = names_in(record.parts, "Specialties")
        provider = next(row for row in providers if row["id"] == record.entity_id)
        assert listed == sorted(provider["specialties"], key=lambda name: (name.casefold(), name))
        split_seen = split_seen or len(record.parts) >= 2
    assert split_seen
    # A weekday continued across parts repeats its weekday name: read back above recovers every
    # window per part from the weekday name printed in that same part.
    normal = [record for record in result.records if record.entity_id in {"prov-n", "dept-n", "clinic-n"}]
    assert all(len(record.parts) == 1 for record in normal)


def test_a_part_holding_the_head_and_one_item_fits_with_every_name_at_the_token_bound() -> None:
    clinics = [clinic_row("clinic-m", max_token_name("c01"), "Asia/Karachi")]
    departments = [department_row("dept-m", "clinic-m", max_token_name("d01"))]
    providers = [provider_row("prov-m", "dept-m", max_token_name("p01"), [max_token_name("s01"), max_token_name("s02")])]
    templates = [template_row(f"t{day}", "prov-m", day, "09:00:00", "17:00:00") for day in range(7)]
    result = render(clinics, departments, providers, templates)
    assert result.failures == ()
    assert len(result.records) == 3
    for record in result.records:
        assert all(fake_fits("any", part) for part in record.parts)
    provider = record_for(result, "prov-m")
    assert len(provider.parts) >= 2  # head plus two 40-word specialties exceeds 200 fake tokens
    head = f"Provider: {max_token_name('p01')}, {max_token_name('d01')} department, {max_token_name('c01')}."
    one_item = f"{head} Specialties: {max_token_name('s01')}."
    assert fake_fits("provider", one_item)


def test_every_failure_in_every_scenario_is_an_unsafe_field_with_ids_only() -> None:
    clinics, departments, providers, templates = fixture_catalog()
    clinics[0]["name"] = "a@b"
    providers[3]["full_name"] = "Dr 12345678"
    result = render(clinics, departments, providers, templates)
    assert result.failures
    for failure in result.failures:
        assert failure.error_type == "UnsafeField"
        assert set(vars(failure)) == {"entity_type", "entity_id", "error_type"}


def test_the_package_imports_no_database_workflow_or_client_module() -> None:
    banned = {"sqlalchemy", "temporalio", "httpx", "asyncpg"}
    banned_prefixes = ("services.knowledge.catalog_client", "services.knowledge.embedder")
    package = Path(renderers_module.__file__).parent
    for path in package.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        modules = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
        modules |= {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
        assert not {m for m in modules if m.split(".")[0] in banned}, path.name
        assert not {m for m in modules if m.startswith(banned_prefixes)}, path.name
