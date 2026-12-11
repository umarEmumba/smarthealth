---
phase: 05-corpus-and-ingestion
plan: 05
subsystem: knowledge
tags: [golden-set, retrieval-eval, ret-04, yaml, pydantic, corpus-pin, owner-review]

requires:
  - phase: 05-corpus-and-ingestion
    provides: corpus manifest and generated corpus documents (05-01, 05-02)
provides:
  - "data/golden/golden_queries_v0.yaml: 43 hand-written golden queries, status reviewed, pinned to the corpus manifest SHA-256"
  - "services/knowledge/golden.py: GoldenSet schema, BUCKET_MINIMUMS, ROLE_AUDIENCES, load_golden, validate_golden"
  - "tests/knowledge/test_golden_set.py: schema and corpus-consistency validator (21 tests)"
affects: [06 retrieval (RET-02 must confirm or replace ROLE_AUDIENCES; RET-04 scores this set)]

actuals:
  tokens: 35000
  tasks: 3
  commits: 2

plan_head_before: 7c027a08fe762c2153d31f86c904a57ba4c6f3b8
plan_head_after: b793718

tech-stack:
  added: []
  patterns:
    - "Strict pydantic schema (extra keys forbidden, so no score fields) over yaml.safe_load"
    - "Golden set pins sha256 of data/corpus/manifest.json; any corpus regeneration fails the validator until re-reviewed"

key-files:
  created:
    - services/knowledge/golden.py
    - data/golden/golden_queries_v0.yaml
    - tests/knowledge/test_golden_set.py
  modified: []

key-decisions:
  - "Task 2 owner review (blocking-human, D-36): approved with no query changes; reviewer recorded as Umar Hanif Khan"
  - "reviewed_at is a date field in the schema, so the review date 2026-12-11 (UTC) is recorded rather than a full timestamp; the schema was not changed"
  - "ROLE_AUDIENCES is a Phase 5 stand-in; Phase 6 RET-02 must confirm or replace it"

requirements-completed: []
requirements-advanced: [RET-04]

duration: spanned a blocking-human checkpoint (not measured)
completed: 2026-12-11
status: complete
---

# Phase 5 Plan 05: Golden-Query Set v0 Summary

**43 hand-written golden queries across five buckets, validated against the committed corpus by a strict schema and pinned to the corpus manifest hash, reviewed by the owner before Phase 6 scores it.**

## What was built

- `services/knowledge/golden.py`: strict pydantic schema (`extra="forbid"`, so a score field cannot be added), `yaml.safe_load` only, `BUCKET_MINIMUMS`, `ROLE_AUDIENCES`, `load_golden`, `validate_golden` (checks against the `CorpusManifest`). No SQLAlchemy, Temporal or embedder import (Half A, D-01).
- `data/golden/golden_queries_v0.yaml`: the set, written from corpus text, never from embedder or retrieval output (D-36).
- `tests/knowledge/test_golden_set.py`: 21 tests. Duplicate id, bucket under minimum, document_id not in manifest, section not a heading, exact-term absent from the expected document, role not in `ROLE_AUDIENCES`, out-of-audience expected document for any role, cross-clinic expected document, and the manifest pin.

## Bucket counts

| Bucket | Count | Plan minimum |
|--------|-------|--------------|
| paraphrase | 12 | 10 |
| exact_term | 8 | 8 |
| cross_document | 8 | 8 |
| filtered | 8 | 8 |
| out_of_scope | 7 | 6 |
| **Total** | **43** | |

## Per-role query counts

| Role | Queries |
|------|---------|
| patient | 38 |
| admin | 2 |
| front_desk | 2 |
| provider | 1 |

The role distribution is heavily patient-weighted, matching the main user of the knowledge assistant; the non-patient roles are present mainly in the filtered bucket so the audience check is exercised for every role that appears in the file.

## ROLE_AUDIENCES (A18)

| Role | Audiences it may be shown |
|------|---------------------------|
| patient | public |
| provider | public, staff |
| front_desk | public, staff |
| admin | public, staff, admin |

Its keys are exactly the `libs.auth.roles.Role` values. This table is a Phase 5 stand-in: **Phase 6 RET-02 must confirm or replace it**. Until then it is the only definition of "outside the asking role's audience".

## Task 2 owner review (D-36, blocking-human), recorded verbatim

The owner's replies in the orchestrating session:

1. `approved as NAME` (the owner typed the template placeholder literally)
2. When asked who to record as reviewer: `Umar hanif khan`

Interpretation: approved with no query changes; reviewer name recorded as "Umar Hanif Khan". The owner's review covered the sample entries and the flagged items (filt-006, para-008) as presented in the checkpoint report, and gave no change requests. The review did not walk all 43 entries individually; the approval is of the set as presented with those samples and flags.

## Task 3 result

Only the three header fields of the YAML changed: `status: reviewed`, `reviewed_by: Umar Hanif Khan`, `reviewed_at: 2026-12-11`. No query, expected entry or pin was edited. Validator re-run: 21 passed; `load_golden()` reports status reviewed, reviewer Umar Hanif Khan, date 2026-12-11. The review commit (b793718) touches only `data/golden/golden_queries_v0.yaml`.

## Task Commits

1. Task 1: golden-query set v0 draft, schema and validator: `b8adec8`
2. Task 2: owner review checkpoint (no commit; resolved in the orchestrating session)
3. Task 3: mark reviewed: `b793718`

## Verification

- `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/test_golden_set.py -q`: 21 passed
- `load_golden()` status/reviewer/date assertion: passed
- Semgrep (`semgrep --config auto services/knowledge/golden.py`): **Passed**, 290 rules, 1 file, 0 findings, no action needed

## Deviations from Plan

**1. [Rule 3 - Schema fit] Review date recorded as a date, not a timestamp**
- **Found during:** Task 3
- **Issue:** The checkpoint resolution asked for the current UTC timestamp, but `GoldenSet.reviewed_at` is typed `date` and the plan says "today's date".
- **Fix:** Recorded 2026-12-11 (UTC date of the review, 2026-12-11T08:04Z). Schema left unchanged; no other edits to the golden set.
- **Commit:** b793718

Otherwise, plan executed as written.

## Known Stubs

None.

## Threat Flags

None. T-05-17 mitigated (blocking-human review, no score fields, manifest pin, Task 3 applied only owner-listed edits, which were none). T-05-18 mitigated (`yaml.safe_load`, strict schema).

## Risks and notes for Phase 6

- Any corpus regeneration changes the manifest hash and fails the validator test until the set is re-reviewed (intended, D-36).
- Catalog expectations name an entity type and name, not a UUID; Phase 6 resolves them.
- Owner review was a sampled review (see above); Phase 6 scoring should treat set quality as owner-approved, not exhaustively audited.

## Self-Check: PASSED

- FOUND: services/knowledge/golden.py, data/golden/golden_queries_v0.yaml, tests/knowledge/test_golden_set.py
- FOUND commits: b8adec8, b793718
