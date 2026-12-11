"""The patient-shaped string detector (A16): positives, corpus-shaped negatives, kind-only return."""

from __future__ import annotations

import pytest

from services.knowledge.phi_guard import PATIENT_SHAPED_KINDS, find_patient_shaped


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("MRN 83920417", "digit_run"),
        ("record 123456", "digit_run"),
        ("+1 555 014 7293", "phone"),
        ("555-010-2299", "phone"),
        ("(555) 014-7293", "phone"),
        ("front@desk", "at_sign"),
        ("a@b", "at_sign"),
        # 05 review WR-05: formats the original three patterns missed.
        ("123-45-6789", "national_id"),
        ("SSN 123-45-6789", "national_id"),
        ("(555)123-4567", "phone"),
        ("(555)-123-4567", "phone"),
        ("555-1234", "phone"),
        ("call 555.1234 now", "phone"),
        ("MRN 12-34-56", "id_label"),
        ("MRN 1234 5678", "id_label"),
        ("mrn: 42", "id_label"),
        ("Medical Record Number 9 8 7", "id_label"),
        ("patient id #77-12", "id_label"),
        ("Patient: Jane Doe DOB 03/04/1980", "dob"),
        ("DOB: 1980-03-04", "dob"),
        ("D.O.B. 4.3.80", "dob"),
        ("date of birth: 4 March 1980", "dob"),
        ("Born March 4, 1980", "dob"),
    ],
)
def test_patient_shaped_values_are_flagged_with_their_kind(text: str, kind: str) -> None:
    assert find_patient_shaped(text) == kind


@pytest.mark.parametrize(
    "text",
    [
        "Fee (USD) is 40",
        "Mondays 09:00 to 13:00 and 14:00 to 17:00",
        "1.1 Cancellations",
        "Page 2 of 3",
        "Duration (min) is 15",
        "2026",
        "12345",
        "Asia/Karachi",
        "Dr Ayesha Khan, Cardiology department, North Clinic.",
        # WR-05 false-positive guards: dates, times, fees and labels with no identifier.
        "Effective 2026-12-11 for all clinics",
        "Valid from 01/01/2026 to 31/12/2026",
        "Mondays 09:00-13:00 and 14:00-17:00",
        "Fee 100.25 USD, 40-60 minutes",
        "Sections 1.2-1.4 and 10-20",
        "The medical records office is open; ask about a medical record request.",
        "Newborn care and children born in the network are covered",
        "Bring your member card and a photo id",
        "Born to care: our mission",
        "Room 101, Suite 200",
    ],
)
def test_corpus_shaped_strings_are_not_flagged(text: str) -> None:
    assert find_patient_shaped(text) is None


def test_every_return_value_is_none_or_a_known_kind() -> None:
    samples = ["MRN 83920417", "x@y", "555-010-2299", "plain words", "", "2026", "1234567 and a@b"]
    for sample in samples:
        assert find_patient_shaped(sample) in (None, *PATIENT_SHAPED_KINDS)


def test_the_first_kind_in_the_fixed_order_wins() -> None:
    assert find_patient_shaped("a@b 1234567") == "digit_run"
    assert PATIENT_SHAPED_KINDS == ("digit_run", "at_sign", "phone", "national_id", "id_label", "dob")
    assert find_patient_shaped("SSN 123-45-6789 DOB 03/04/1980") == "national_id"


def test_the_return_value_never_carries_the_matched_text() -> None:
    value = "MRN 83920417 call 555-010-2299 mail a@b"
    result = find_patient_shaped(value)
    assert result in PATIENT_SHAPED_KINDS
    assert "83920417" not in result and "2299" not in result and "@" not in result
