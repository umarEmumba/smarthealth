---
phase: 08-retrieval-observability-and-measured-nfrs
plan: 04
subsystem: knowledge retrieval live e2e tests (RET-08 scoped answers, D-09 overlap freshness)
tags: [e2e, scope, ret-08, freshness, overlap, temporal-timeouts]
requires:
  - phase: 06-retrieval
    provides: "services.knowledge.scope role audiences, gateway search route"
  - phase: 07-index-freshness
    provides: "knowledge Schedules, scheduled_delay_bound_seconds, EVENT_DELAY_PROMISE_SECONDS"
provides:
  - "tests/e2e/test_knowledge_ingest.py: RET-08 test test_staff_and_public_users_get_cited_correctly_scoped_answers_through_the_gateway, and timeouts on every Temporal call of knowledge_schedules_paused"
  - "tests/e2e/test_knowledge_freshness.py: test_event_path_delay_with_a_full_round_in_progress (D-09 overlap measurement) and an optional timeout_s on _temporal_run"
affects: [08-06, 08-07]

actuals:
  tokens: 6200
  tasks: 2
  commits: 2

plan_head_before: 1df23184cb580b31752723daaba402f88ba9d20e
plan_head_after: 1841dbaf7f02a82674ed8132b9e4ec86724e0e4f

tech-stack:
  added: []
  patterns:
    - "Scope proof on document ids and sha256 chunk fingerprints, with a staff positive control and a comparator against the restricted-chunk set read from knowledge_db, so the public absence is not vacuous"
    - "Restricted, staff, admin and clinic-a document ids derived from the corpus manifest audience and clinic_slug fields, never literals"
    - "Measurement test that reports a number and asserts only the hard bound, so a miss of a promise is recorded rather than hidden"

key-files:
  created: []
  modified:
    - tests/e2e/test_knowledge_ingest.py
    - tests/e2e/test_knowledge_freshness.py

key-decisions:
  - "_search in the RET-08 module returns (results, abstain) instead of results alone, because the summary line must report public_abstained."
  - "The comparator and fingerprint helper is named _chunk_digest (not _fingerprint) so the plan's literal grep for print calls carrying hit text has no false positive on 'fingerprint(hit[\"text\"])'."
  - "The overlap test waits for no marker in a finally block after printing its numbers, so a missed bound still leaves the module clean for the deactivation test."

requirements-completed: []

status: complete
---

# Phase 8 Plan 04: RET-08 and overlap-case live tests Summary

**Two live tests written and collecting, neither run here (D-15): the RET-08 end-to-end scoped-answer test for a staff (front_desk, clinic-b) and a public (patient) user through the gateway, and the D-09 overlap-case freshness measurement with both Schedules unpaused.**

## Accomplishments

- `tests/e2e/test_knowledge_ingest.py`
  - `TEMPORAL_CALL_TIMEOUT_SECONDS = 60`; every `asyncio.run` in `knowledge_schedules_paused` is now wrapped in `asyncio.wait_for` (pause and unpause 60 s, the wait for an open run `SCHEDULE_QUIET_SECONDS + 60`), so a Temporal hang fails (07-VERIFICATION open item 3 trap).
  - `_ensure_seed` accepts optional credentials; with none it behaves as before.
  - RET-08 test: ensures the corpus is ingested (reuses a settled CLI run from `_STATE`, else runs the CLI and prints `cli_run_seconds`), resolves the clinic-b id from `organization_db`, takes env credentials (`SMARTHEALTH_E2E_STAFF_*`, `SMARTHEALTH_E2E_PUBLIC_*`, all four required) or creates two uuid-suffixed accounts through `POST /api/auth/admin/users` and deletes them in `finally` after a no-secret pre-delete record, asserting 0 rows remain. It reads each token's own unverified claims only to confirm role and clinic. Staff queries `filt-003`, `filt-005` must return cited hits with no clinic-a or admin document, must cite every expected staff document, and at least one restricted hit must match a fingerprint read from `knowledge_db`. Public queries `filt-003`, `filt-005`, `exact-005`, `filt-007` must cite no restricted document, carry no restricted fingerprint, and no clinic-a document when the patient holds the clinic-b claim. One summary line: `ret08 staff_hits=... staff_restricted_cited=[...] public_hits=... public_restricted_cited=0 public_abstained=...`.
  - Module docstring documents purpose, env names, account policy, rollback of the account deletes and the `-k scoped_answers` run command.
- `tests/e2e/test_knowledge_freshness.py`
  - `_temporal_run(operation, timeout_s=None)` wraps the whole call in `asyncio.wait_for` when set; existing callers are unchanged.
  - New constants `WINDOW_END_OVERLAP`, `OVERLAP_START_WAIT_SECONDS`, `TEMPORAL_CALL_TIMEOUT_SECONDS`, `PROMETHEUS_URL`; helpers `_ingest_corpus_running` and `_prom_sum`.
  - `test_event_path_delay_with_a_full_round_in_progress`, placed directly before `test_deactivated_clinic_leaves_search`: waits for idle rounds and no marker, reads the drain busy counter, triggers the full Schedule, confirms `ingest-corpus` is open (fails with "the overlap case was not exercised" otherwise), PATCHes the template end, produces one id-only event, and prints `overlap_event_path_seconds`, `overlap_drain_busy_ticks`, `overlap_ingest_running_at_produce`, `overlap_within_promise` and `freshness_clinic_id`. It asserts only the scheduled hard bound; the 120 s verdict is left to 08-07. No Schedule is paused anywhere in it.

## Task Commits

1. Task 1 (tracer): RET-08 scoped-answer test and pause-fixture timeouts: `ceb479c`
2. Task 2: overlap-case freshness measurement: `1841dba`

## Verification

Targeted checks only (D-15); no live run, no full suite.

- `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/e2e/test_knowledge_ingest.py -m e2e -q --collect-only -k scoped_answers`: 1 collected (3 deselected).
- Task 1 AST/content check: ok (single `_psql`, all required strings present). `grep -c "admin-records-access-review"` prints 0; the print-leak grep shows no line.
- `pytest tests/e2e/test_knowledge_freshness.py -m e2e -q --collect-only`: 8 tests collected (the seven existing plus the new one).
- Task 2 AST check: new test is directly before `test_deactivated_clinic_leaves_search`, `_temporal_run` last parameter is `timeout_s`, bound and metric names present. The `_set_paused` / `_schedules_paused` lines in the module (172-233, 397, 549, 607) all lie outside the new test (lines 702-757).
- Tracer gate: the Task 1 offline verify passed before Task 2 began (the test is a live-only test and could not be re-run end to end here by instruction).

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Acceptance grep false positive on a helper name**
- **Found during:** Task 1
- **Issue:** the helper `_fingerprint(` made `grep -nE "print\(.*(...|\[.text.\])"` match two non-print lines (`_fingerprint(hit["text"])`), failing the literal acceptance check.
- **Fix:** renamed the helper to `_chunk_digest`.
- **Files modified:** `tests/e2e/test_knowledge_ingest.py`
- **Commit:** `ceb479c`

**2. [Plan nuance] `_search` returns results and abstain**
- The plan says return results; the summary line needs the abstain flag, so the helper returns `(results, abstain)`.

Otherwise the plan was executed as written.

## Known Stubs

None.

## Threat Flags

None. The only new surface is test code calling existing routes (`/api/auth/admin/users`, `/api/knowledge/search`) and a read-only Prometheus query. T-08-13 to T-08-17 mitigations are in code: disjoint ids and fingerprints with a positive control and comparator, env-first accounts with finally-delete and 0-row assertion, no secret printed, timeouts on Temporal calls, and the overlap test never pauses a Schedule.

## Notes for later plans

- 08-06 (live RET-08): the owner decides whether account creation is allowed; otherwise supply all four `SMARTHEALTH_E2E_STAFF_*` / `SMARTHEALTH_E2E_PUBLIC_*` values. Run `-k scoped_answers`. If the staff positive control misses on the live ANN index, the test fails with ids only; record it (D-16), do not retry until green.
- 08-07 (live overlap): run `-k "template_edit or full_round_in_progress or deactivated_clinic"` so the module's own deactivation test removes its entities; record the printed `overlap_*` line against the 120 s promise in `docs/knowledge-nfr.md`. If the run fails before the deactivation test, deactivate the clinic printed as `freshness_clinic_id` through the gateway. `overlap_drain_busy_ticks` can undercount by one Prometheus scrape interval.
- RET-08 and RET-06 are not marked complete: their live proof is deferred to 08-06 and 08-07.

## Self-Check: PASSED

- Files exist: `tests/e2e/test_knowledge_ingest.py`, `tests/e2e/test_knowledge_freshness.py`.
- Commits found: `ceb479c`, `1841dba`.
