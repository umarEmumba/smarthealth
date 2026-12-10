---
phase: 05-corpus-and-ingestion
plan: 04
subsystem: knowledge
tags: [phi-guard, record-renderers, allow-list, clinic-resolver, pure-python]

requires:
  - phase: 04-knowledge-foundation
    provides: catalog export row shapes (clinics, departments, providers) and the no-Patient architecture test
provides:
  - "find_patient_shaped: shared patient-shaped string detector (digit run, at sign, phone), kind-only return"
  - "render_catalog: one allow-listed logical record per active clinic, department and provider, split into budget-sized parts (A23)"
  - "check_name_field: name bounds (120 characters, 42 tokens, detector) used by the renderers and reusable by 05-07"
  - "resolve_clinic_ids: manifest clinic slug to one active catalog clinic id by exact name"
affects: [05-07 staging and storage of record parts, 05-10 availability export route, 05-03 record_fits and TokenCounter]

actuals:
  tokens: 15000
  tasks: 2
  commits: 2

plan_head_before: 7ce2ea30f7f349f970d683a65c68303b57315493
plan_head_after: ff7ca5bedcddfcdafba75aa1ebfa56f3c34cd20d

tech-stack:
  added: []
  patterns:
    - "allow-list at the renderer is the PHI boundary: {k: row[k] for k in ALLOWED_FIELDS[entity]} before any text"
    - "injected fits(entity_type, part) and count_tokens, so Half A has no tokenizer or database dependency"
    - "gallop plus binary search packing: each part costs O(part size), not O(record size)"

key-files:
  created:
    - services/knowledge/phi_guard.py
    - services/knowledge/records/__init__.py
    - services/knowledge/records/renderers.py
    - services/knowledge/records/clinic_resolver.py
    - tests/knowledge/test_phi_guard.py
    - tests/knowledge/records/__init__.py
    - tests/knowledge/records/test_renderers.py
    - tests/knowledge/records/test_clinic_resolver.py
  modified: []

key-decisions:
  - "Part text is the head followed by one sentence per non-empty list, joined by single spaces; part numbering is implicit by position (05-07 maps part k to ordinal record or record-k)"
  - "When even head plus one item fails the injected fits, the part is still emitted (best effort) instead of raising, because size must never fail a record (A23); the name bounds make this unreachable at the 200-token budget"
  - "Records whose parent is unsafe fail as their own RecordFailure; a provider failing only because its department or clinic is unsafe is left out of the parent lists, so lists name only entities that have a stored record"
  - "Blank and non-printable values (control characters, newlines) are also rejected by check_name_field, since a control character could add a line to the embedded text"

patterns-established:
  - "ListSpec(items, render, empty_text) plus split_into_parts: any record type is a head and ordered lists"
  - "Safety failures carry entity type, entity id and a fixed error type only; error messages never carry a value"

requirements-completed: [ING-04, ING-06]

duration: 5min
completed: 2026-12-10
status: complete
---

# Phase 5 Plan 04: Operational Record Renderers Summary

**Allow-listed clinic, department and provider records that split into budget-sized parts instead of truncating, a shared patient-shaped string detector, and an exact-name clinic slug resolver, all pure code with injected counter and fits predicate.**

## Accomplishments

- `services/knowledge/phi_guard.py`: `find_patient_shaped(text)` returns the first matching kind of `("digit_run", "at_sign", "phone")` or None and never the matched text. Patterns: digit_run `\d{6,}`, at_sign `@`, phone `(?<!\d)(?:\+\d{1,3}[ .-]?)?(?:\(\d{3}\)|\d{3})[ .-]\d{3}[ .-]\d{4}(?!\d)`. Stdlib only; shared by the name bounds here and by the 05-07 staging detector.
- `services/knowledge/records/renderers.py`:
  - `allow_list` copies only `ALLOWED_FIELDS[entity]` and raises `RecordContractError(entity, id, fields)` when a key is missing (fails the whole render).
  - `check_name_field`: rejects non-strings, blank, non-printable, over `NAME_MAX_CHARS = 120`, `count_tokens(value) > NAME_MAX_TOKENS = 42`, or a detector hit; `UnsafeFieldError` names entity type, id and field only. The time zone also must match `^[A-Za-z_]+(/[A-Za-z0-9_+-]+)*$` and build a `zoneinfo.ZoneInfo`.
  - `weekly_windows` (active, effective window against injected `as_of`, sorted by day then start, de-duplicated), `weekly_hours_sentence` (grouped per weekday, clinic time zone in the label, never a date), `split_into_parts`, `render_catalog`.
- `services/knowledge/records/clinic_resolver.py`: `resolve_clinic_ids` matches active clinics by exact (case-sensitive) name; zero matches is `UnknownClinic`, two or more is `AmbiguousClinic`; inactive clinics never match; never raises.

## Record format

- `RenderedRecord(entity_type, entity_id, clinic_id, title, parts)`; `RecordFailure(entity_type, entity_id, error_type)`; `CatalogRender(records, failures)`. Records are ordered by entity type (clinic, department, provider), then case-insensitive name, then id; failures by type then id.
- Heads (first sentence of every part): provider `Provider: {name}, {department} department, {clinic}.`; department `Department: {name}, part of {clinic} ({tz}).`; clinic `Clinic: {name}. Time zone: {tz}.`
- Lists in fixed order, sorted case-insensitively and de-duplicated: provider Specialties then Weekly hours; department Providers then Specialties; clinic Departments, Providers, Specialties offered. Empty list reads `{label}: none.`; no windows reads `Weekly hours: not published.`
- Part-packing order: the whole record is tried as one part first. Otherwise items are flattened in list order and a part takes the longest run of next items that still passes `fits` (gallop then binary search, equal to greedy for a monotone predicate), always at least one item, opening each list label in every part that holds one of its items (a weekday continued in the next part repeats its weekday name). Nothing is truncated, dropped or replaced by a count.
- NAME_MAX_TOKENS arithmetic: with the injected counter including [CLS] and [SEP], 42 is 40 content tokens. A provider head with three names at the cap is about 122 words, plus one specialty of 41 words is about 165 tokens, under the 200 budget, so head plus one item always fits and no record fails for size. The minimal-part test asserts this with the fake counter.
- Failure vocabulary: the renderer produces only `UnsafeField`. `PatientShapedText` is in the `RecordFailure` Literal for 05-07's staging detector, which converts failures to its ids-only `FailedRecordRef` (A26e).

## Task Commits

1. Task 1 (tracer): `01c641a` feat(05-04): patient-shape detector and allow-listed provider record renderer with budget split. Tracer gate: automated verify re-run (21 passed), then expanded.
2. Task 2: `ff7ca5b` feat(05-04): clinic and department records, unsafe-value cascade and clinic slug resolver.

## Verification

- `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/test_phi_guard.py tests/knowledge/records tests/knowledge/test_no_patient_client.py -q`: 69 passed in 0.6 s.
- Acceptance one-liners: detector prints `digit_run phone at_sign None`; `NAME_MAX_CHARS`/`NAME_MAX_TOKENS` print `120 42`, `RenderedRecord` has `parts` and no `text`, no `MAX_LISTED*` name; the D-01 AST import check exits 0. Required test names exist (`test_unsafe_provider_fails_alone`, `test_oversized_record_splits_into_parts_without_dropping_items`, `test_worst_case_names_and_windows_split_into_fitting_parts`, `test_name_over_token_bound_fails_alone`).
- Worst case (120-character names, 21 windows, 3 specialties per provider) renders without failure, every part fits the fake 200 budget and every provider record reads back all 21 windows and all specialties exactly once.

## Deviations from Plan

### Owner decision A23 (2026-12-09)

A15's truncate-and-drop with an "and N more" count was replaced by splitting an oversized record into numbered parts, each repeating the entity heading and parent context. This plan implements A23 as written; no name-count cap exists, and size never fails a record.

### Auto-fixed Issues

**1. [Rule 2 - Missing critical functionality] Blank and non-printable name values rejected**
- **Found during:** Task 1 (check_name_field)
- **Issue:** the plan's bounds did not cover an empty value or a control character, which would print a blank entity or add a line to the embedded text.
- **Fix:** `check_name_field` also rejects blank and non-printable values; covered by parametrized tests.
- **Files modified:** services/knowledge/records/renderers.py, tests/knowledge/records/test_renderers.py
- **Commit:** 01c641a

**2. [Rule 2 - Missing critical functionality] `is_active` and `specialties` type checks as export-contract guards**
- **Issue:** a string "false" would be truthy, and a non-list specialties would be iterated character by character.
- **Fix:** both raise `RecordContractError` (an export contract break fails the whole render, like a missing key).
- **Commit:** 01c641a

None otherwise: the plan was executed as written. The Task 1 tracer cases were written first and the Task 2 behavior tests were added alongside the implementation rather than strictly before it.

## Known Stubs

None.

## Threat Surface

No new network endpoint, auth path or schema. T-05-14 (decoy keys) is mitigated and tested with canary strings; T-05-15 (identifier in a name field) by `check_name_field` plus the shared detector; T-05-16 by exact-name resolution with no guessing; T-05-40 by the part split, per-record failure isolation and the worst-case test.

## Semgrep

Passed: `semgrep --config auto services/knowledge/phi_guard.py services/knowledge/records` ran 290 rules on 4 files, 0 findings, no action needed. (`--metrics=off` is rejected together with `--config auto`, so the plan's exact command was used.)

## Risks and Notes

- `zoneinfo.ZoneInfo` needs tzdata at run time. It works on this host; the knowledge image is a Debian-based Python image that ships tzdata, but if a future slim base lacked it every clinic would fail as `UnsafeField`. Worth a one-line check when 05-08 touches the Dockerfile.
- The real `fits` and `count_tokens` come from 05-03; this plan tests only with a fake counter (words plus 2) and a fake budget of 200.

## Self-Check: PASSED

All eight created files exist; commits `01c641a` and `ff7ca5b` exist on the branch; the 69-test run is green.
