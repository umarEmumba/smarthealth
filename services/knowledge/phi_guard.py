"""Patient-shaped string detector (Phase 5, A9 and A16, ING-06).

One rule, shared by every place that must stop a patient identifier from becoming
embedded text:

* the name bounds of the operational-record renderers (`records/renderers.py`,
  `check_name_field`, plan 05-04);
* the staging detector that scans every chunk's text before it is stored (plan 05-07);
* the content scan of the corpus (plan 05-01, D-06), which uses the same three patterns.

A value is "patient-shaped" when it holds

* `digit_run`  a run of six or more digits (a medical record number, a national id);
* `at_sign`    an at sign (an e-mail address);
* `phone`      a phone-number pattern with separators, optional country code and area code.

`find_patient_shaped` returns only the KIND of the first pattern that matched, in the
order above, or None. It never returns, logs or raises the matched text or its position,
so a caller that reports the result cannot leak the value it was checking (D-34).

Limits (stated, not hidden): a bare personal name with no digits is not detectable by a
pattern, and the rule-based scrubber that would address it is deferred (CONTEXT, deferred
ideas). The allow-list at the renderer and the manifest, hash and strict-schema refusals are
the other layers.

Standard library only: no I/O, no clock, no logging.
"""

from __future__ import annotations

import re

PATIENT_SHAPED_KINDS: tuple[str, ...] = ("digit_run", "at_sign", "phone")

DIGIT_RUN_PATTERN = re.compile(r"\d{6,}")
AT_SIGN_PATTERN = re.compile(r"@")
PHONE_PATTERN = re.compile(r"(?<!\d)(?:\+\d{1,3}[ .-]?)?(?:\(\d{3}\)|\d{3})[ .-]\d{3}[ .-]\d{4}(?!\d)")

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("digit_run", DIGIT_RUN_PATTERN),
    ("at_sign", AT_SIGN_PATTERN),
    ("phone", PHONE_PATTERN),
)


def find_patient_shaped(text: str) -> str | None:
    """The first matching kind of `PATIENT_SHAPED_KINDS`, or None; never the matched text."""
    for kind, pattern in _PATTERNS:
        if pattern.search(text):
            return kind
    return None


__all__ = [
    "AT_SIGN_PATTERN",
    "DIGIT_RUN_PATTERN",
    "PATIENT_SHAPED_KINDS",
    "PHONE_PATTERN",
    "find_patient_shaped",
]
