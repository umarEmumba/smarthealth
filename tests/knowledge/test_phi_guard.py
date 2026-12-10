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
    assert PATIENT_SHAPED_KINDS == ("digit_run", "at_sign", "phone")


def test_the_return_value_never_carries_the_matched_text() -> None:
    value = "MRN 83920417 call 555-010-2299 mail a@b"
    result = find_patient_shaped(value)
    assert result in PATIENT_SHAPED_KINDS
    assert "83920417" not in result and "2299" not in result and "@" not in result
