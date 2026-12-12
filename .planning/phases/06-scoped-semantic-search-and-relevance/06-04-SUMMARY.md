---
phase: 06-scoped-semantic-search-and-relevance
plan: 04
subsystem: testing
tags: [rbac, scope, leakage, pgvector, semantic-search, ret-02]
status: complete

requires:
  - phase: 06-scoped-semantic-search-and-relevance
    provides: pure resolve_scope (amended OD-2), scoped single-statement search, shared seeded_search seam
provides:
  - RET-02 negative matrix through the gateway (4 roles x 2 clinics, foreign and unbound 403s, malformed claim, admin, inactive generations)
  - pure test table for every amended OD-2 rule row
  - statement-capture proof that every chunks statement carries the audience, clinic and active-generation predicates
  - one ROLE_AUDIENCES definition (scope.py), re-exported by golden.py
affects: [06-05, 06-06, 06-07, 06-08, 06-09, 06-10]

actuals:
  tokens: 9000
  tasks: 2
  commits: 2
plan_head_before: 160cc93fd94fd4dc602ee7016c10e96b7346edf1
plan_head_after: 631e76dea4cbdbd1316296fa69594cb8853d2389
commits: 2

tech-stack:
  added: []
  patterns:
    - "independent oracle (literal audience sets, no import of production table) compared by set equality"
    - "before_cursor_execute listener on the seeded engine to prove predicates live in the SQL text"

key-files:
  created:
    - tests/knowledge/test_scope.py
    - tests/knowledge/search/test_scope_matrix.py
  modified:
    - services/knowledge/golden.py

key-decisions:
  - "No defect found in services/knowledge/scope.py; the contingent fix target was not edited"
  - "Oracle in the matrix test duplicates the audience table on purpose so a defect in the production table cannot hide"

patterns-established:
  - "expected_keys(rows, role, token_clinic, requested) returns None for a denied call, else the exact (document_id, ordinal) set"

requirements-completed: [RET-02]

duration: 12min
completed: 2026-12-12
---

# Phase 6 Plan 04: RET-02 scope leakage proof Summary

**Role and clinic scoping is proven end to end: 4 roles x 2 clinics return exactly the oracle set, other-clinic, unbound and malformed-claim callers get 403 before embedding, and captured SQL shows every chunks statement carrying the audience, clinic and active-generation predicates.**

## Accomplishments

- Task 1 (tracer, `741d463`): `golden.py` now imports `ROLE_AUDIENCES` from `services.knowledge.scope` (identity-equal object, one definition). `test_scope_matrix.py` introduced `expected_keys`, an oracle written from the amended OD-2 table with its own literal sets, and proved a front_desk at clinic A sees exactly its scope while requesting clinic B gives the fixed 403 body, no query echo and no embedder call.
- Task 2 (`631e76d`): `tests/knowledge/test_scope.py` (pure, unmarked, no sqlalchemy import) pins every OD-2 row plus parse_clinic_claim, malformed-claim fail-closed for patient, provider and front_desk, admin unaffected by a malformed claim, unknown role denied, fixed `ScopeDenied` message, and the golden re-export. The matrix file gained `test_four_roles_by_two_clinics`, `test_non_admin_requesting_the_other_clinic_is_403`, `test_unbound_callers`, `test_malformed_clinic_claim_is_403_before_embedding`, `test_malformed_clinic_claim_keeps_admin_scope`, `test_admin_scope` and `test_every_chunks_statement_carries_the_predicates` (`ChunkStatementLog`).

## Verification

- `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/test_scope.py tests/knowledge/search/test_scope_matrix.py tests/knowledge/test_golden_set.py -q`: 78 passed. `test_scope_matrix.py` alone: 30 passed (acceptance floor was 18).
- `tests/knowledge/test_half_a_purity.py` stays green after golden.py gained the scope import.
- `g.ROLE_AUDIENCES is s.ROLE_AUDIENCES` holds; the import line count in golden.py is 1.

## Deviations from Plan

None - plan executed exactly as written. Task 2 is marked `tdd="true"`, but the behavior under test shipped in 06-01, so the tests passed on first run (no RED commit: there was no missing behavior to fail against); `scope.py` was not edited because no test exposed a defect.

## Known Stubs

None.

## Threat Flags

None. Test-only plan plus a de-duplicating import; no new endpoint, auth path or schema.

## Self-Check: PASSED

- FOUND: tests/knowledge/test_scope.py, tests/knowledge/search/test_scope_matrix.py, services/knowledge/golden.py
- FOUND commits: 741d463, 631e76d
