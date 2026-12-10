"""Clinic slug resolution (D-05, A2): exact name, active clinics only, never guessed."""

from __future__ import annotations

from services.knowledge.records.clinic_resolver import ClinicResolution, resolve_clinic_ids

SLUGS = {"clinic-a": "Northside Family Clinic", "clinic-b": "Riverside Medical Centre"}


def clinic(clinic_id: str, name: str, active: bool = True) -> dict[str, object]:
    return {"id": clinic_id, "name": name, "timezone": "Asia/Karachi", "is_active": active}


def test_slugs_resolve_to_the_one_active_clinic_with_the_exact_name() -> None:
    rows = [clinic("id-a", "Northside Family Clinic"), clinic("id-b", "Riverside Medical Centre"), clinic("id-x", "Other")]
    result = resolve_clinic_ids(SLUGS, rows)
    assert result == ClinicResolution(resolved={"clinic-a": "id-a", "clinic-b": "id-b"}, unresolved={})


def test_a_name_that_matches_no_active_clinic_is_unknown() -> None:
    result = resolve_clinic_ids(SLUGS, [clinic("id-a", "Northside Family Clinic")])
    assert result.resolved == {"clinic-a": "id-a"}
    assert result.unresolved == {"clinic-b": "UnknownClinic"}


def test_two_active_clinics_with_the_same_name_are_ambiguous_and_never_guessed() -> None:
    rows = [clinic("id-1", "Northside Family Clinic"), clinic("id-2", "Northside Family Clinic")]
    result = resolve_clinic_ids({"clinic-a": "Northside Family Clinic"}, rows)
    assert result.resolved == {}
    assert result.unresolved == {"clinic-a": "AmbiguousClinic"}


def test_matching_is_case_sensitive_and_exact() -> None:
    rows = [clinic("id-a", "northside family clinic"), clinic("id-b", "Riverside Medical Centre ")]
    result = resolve_clinic_ids(SLUGS, rows)
    assert result.resolved == {}
    assert result.unresolved == {"clinic-a": "UnknownClinic", "clinic-b": "UnknownClinic"}


def test_an_inactive_clinic_with_the_exact_name_does_not_match() -> None:
    result = resolve_clinic_ids({"clinic-a": "Northside Family Clinic"}, [clinic("id-a", "Northside Family Clinic", active=False)])
    assert result.unresolved == {"clinic-a": "UnknownClinic"}


def test_an_inactive_duplicate_does_not_make_an_active_clinic_ambiguous() -> None:
    rows = [clinic("id-old", "Northside Family Clinic", active=False), clinic("id-new", "Northside Family Clinic")]
    assert resolve_clinic_ids({"clinic-a": "Northside Family Clinic"}, rows).resolved == {"clinic-a": "id-new"}


def test_only_the_requested_slugs_are_resolved() -> None:
    rows = [clinic("id-a", "Northside Family Clinic"), clinic("id-b", "Riverside Medical Centre")]
    result = resolve_clinic_ids(SLUGS, rows, slugs=["clinic-b"])
    assert result.resolved == {"clinic-b": "id-b"}
    assert result.unresolved == {}
    unknown_slug = resolve_clinic_ids(SLUGS, rows, slugs=["clinic-z"])
    assert unknown_slug.unresolved == {"clinic-z": "UnknownClinic"}


def test_it_never_raises_for_an_empty_catalog() -> None:
    result = resolve_clinic_ids(SLUGS, [])
    assert result.resolved == {}
    assert set(result.unresolved) == set(SLUGS)
