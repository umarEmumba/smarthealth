"""Patient-shaped string detector (Phase 5, A9 and A16, ING-06).

One rule, shared by every place that must stop a patient identifier from becoming
embedded text:

* the name bounds of the operational-record renderers (`records/renderers.py`,
  `check_name_field`, plan 05-04);
* the staging detector that scans every chunk's text before it is stored (plan 05-07);
* the content scan of the corpus (plan 05-01, D-06), which uses the same patterns.

A value is "patient-shaped" when it holds

* `digit_run`    a run of six or more digits (a medical record number, a national id);
* `at_sign`      an at sign (an e-mail address);
* `phone`        a phone-number pattern with separators, optional country code and area code
  (the area code may be parenthesised with or without a space after it), or a seven-digit local
  number `555-1234`;
* `national_id`  a dashed 3-2-4 national id such as `123-45-6789`;
* `id_label`     an identifier label (MRN, SSN, medical record number, patient id, member id,
  social security number) followed by a digit, however the digits are grouped or spaced
  (`MRN 12-34-56`, `MRN 1234 5678`);
* `dob`          a date-of-birth label (DOB, date of birth, born, birth date) followed by a date
  in numeric or month-name form.

The last three were added by the 05 review (WR-05): an unbroken digit run is not how people write
identifiers. The label rules are keyword-anchored on purpose so bare digit groups such as times,
dates and fees in the corpus do not trip the detector.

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

PATIENT_SHAPED_KINDS: tuple[str, ...] = ("digit_run", "at_sign", "phone", "national_id", "id_label", "dob")

DIGIT_RUN_PATTERN = re.compile(r"\d{6,}")
AT_SIGN_PATTERN = re.compile(r"@")
PHONE_PATTERN = re.compile(
    r"(?<!\d)(?:\+\d{1,3}[ .-]?)?(?:\(\d{3}\)[ .-]?|\d{3}[ .-])\d{3}[ .-]\d{4}(?!\d)"  # full number
    r"|(?<![\d-])(?<!\d\.)\d{3}[.-]\d{4}(?![\d-])(?!\.\d)"  # seven-digit local number, 555-1234
)
NATIONAL_ID_PATTERN = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")
ID_LABEL_PATTERN = re.compile(
    r"\b(?:mrn|ssn|medical[ -]record(?: (?:number|no\.?|#))?|patient (?:id|number|no\.?|#)"
    r"|member (?:id|number)|social security(?: (?:number|no\.?))?)\b[\s:#.=-]{0,4}\d",
    re.IGNORECASE,
)
DOB_PATTERN = re.compile(
    r"\b(?:dob|d\.o\.b|date of birth|birth ?date|born(?: on)?)\b[\s:.#=-]{0,4}"
    r"(?:\d{1,4}[/.-]\d{1,2}[/.-]\d{1,4}"
    r"|\d{1,2}(?:st|nd|rd|th)?\s+[a-z]{3,9}\.?,?\s+\d{2,4}"
    r"|[a-z]{3,9}\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{2,4})",
    re.IGNORECASE,
)

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("digit_run", DIGIT_RUN_PATTERN),
    ("at_sign", AT_SIGN_PATTERN),
    ("phone", PHONE_PATTERN),
    ("national_id", NATIONAL_ID_PATTERN),
    ("id_label", ID_LABEL_PATTERN),
    ("dob", DOB_PATTERN),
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
    "DOB_PATTERN",
    "ID_LABEL_PATTERN",
    "NATIONAL_ID_PATTERN",
    "PATIENT_SHAPED_KINDS",
    "PHONE_PATTERN",
    "find_patient_shaped",
]
