---
phase: 07-index-freshness
plan: 05
subsystem: knowledge-service / catalog sync workflow
tags: [temporal, drain, dirty-queue, debounce, coalescing, prometheus, freshness]

requires:
  - phase: 07-index-freshness
    provides: "07-01 dirty_sources queue (mark_dirty, db_now, due_count, clear_up_to, backlog) and knowledge-index handler; 07-02 CatalogSyncWorkflow full mode, SyncInput/SyncResult, sync test package"
provides:
  - "CatalogSyncWorkflow drain mode: begin, idle short-circuit, one ingest-corpus child round, finish; full mode gains the same begin/finish"
  - "SyncActivities.begin / finish: t0 from the database clock; clear markers at or before t0 on outcome ok only"
  - "knowledge_sync_* metrics with labels from SYNC_MODES and SYNC_OUTCOMES only; record_round"
  - "contracts: ACT_SYNC_BEGIN, ACT_SYNC_FINISH, BeginInput, BeginResult, FinishInput, FinishResult, SYNC_ACTIVITY"
affects: [07-06, 07-07, 07-09]

actuals:
  tokens: 11500
  tasks: 3
  commits: 3

plan_head_before: 98731b8e17ed33722a8a5d8c5ed410b5eacd9c8d
plan_head_after: f31d774e3ea20465ab6fa8f0c5e58ec30ebf9f46

tech-stack:
  added: []
  patterns:
    - "Round start t0 read from the database clock in a begin activity before the child starts; clear by last_marked_at <= t0, never by key"
    - "Finish on busy and failed paths is best effort (logged, never masks the outcome); on ok it must succeed"
    - "Sync metrics live in the activities module (default registry) with a record_round guard over fixed label sets"

key-files:
  created:
    - services/knowledge/activities/sync.py
    - tests/knowledge/sync/test_burst_coalescing.py
    - tests/knowledge/sync/test_drain_rules.py
    - tests/knowledge/sync/test_sync_failure.py
  modified:
    - services/knowledge/workflows/contracts.py
    - services/knowledge/workflows/sync.py
    - tests/knowledge/sync/conftest.py

key-decisions:
  - "record_round for a finished round runs after the clear, so an activity retry after a failed clear cannot count the round twice; the idle outcome is counted in begin because the workflow returns right after it"
  - "test_marker_written_during_a_round_survives reads the round's t0 from the begin activity's recorded result in workflow history, so the assertion is last_marked_at > t0 exactly, not a wall-clock approximation"
  - "The burst test builds envelopes from event_record(...) converted to EventEnvelope (handle_event takes an EventEnvelope, not the decoded dict)"

requirements-completed: [FRESH-02, FRESH-01]

coverage:
  - id: D1
    description: "25 provider.schedule_changed events for one provider, through the real knowledge-index handler and one drain round, cost one providers export walk and one embed call of one text; the dirty row (event_count 25) is cleared and the active provider chunk holds the new window end"
    requirement: "FRESH-02"
    verification:
      - kind: integration
        ref: "tests/knowledge/sync/test_burst_coalescing.py::test_a_burst_for_one_provider_costs_one_round_and_one_embed"
        status: pass
    human_judgment: false
  - id: D2
    description: "A burst across two providers (one changed, one not) embeds one text and clears both rows"
    requirement: "FRESH-02"
    verification:
      - kind: integration
        ref: "tests/knowledge/sync/test_burst_coalescing.py::test_a_burst_across_two_providers_embeds_only_the_changed_one"
        status: pass
    human_judgment: false
  - id: D3
    description: "Idle tick runs no round (no export fetched, no embed); a row inside the debounce window is not drained; a row past max wait is drained although re-marked just now"
    requirement: "FRESH-01"
    verification:
      - kind: integration
        ref: "tests/knowledge/sync/test_drain_rules.py"
        status: pass
    human_judgment: false
  - id: D4
    description: "A marker written during a round (after t0) survives that round's clear and is drained by the next run; a successful full round clears the markers it saw"
    requirement: "FRESH-02"
    verification:
      - kind: integration
        ref: "tests/knowledge/sync/test_drain_rules.py::test_marker_written_during_a_round_survives"
        status: pass
      - kind: integration
        ref: "tests/knowledge/sync/test_drain_rules.py::test_full_round_clears_markers_up_to_t0"
        status: pass
    human_judgment: false
  - id: D5
    description: "Failed and busy rounds clear no marker; ok rounds move rounds_total, cleared_total, round_seconds, dirty_backlog and last_success; idle counted once; record_round refuses labels outside the fixed sets"
    requirement: "FRESH-02"
    verification:
      - kind: integration
        ref: "tests/knowledge/sync/test_sync_failure.py"
        status: pass
    human_judgment: false

duration: 22min
completed: 2026-12-13
status: complete
---

# Phase 7 Plan 05: Drain mode, burst coalescing and sync metrics Summary

**CatalogSyncWorkflow drain mode turns due dirty markers into one ingest-corpus catalog round and clears exactly the markers that round saw (t0 from the database clock, `last_marked_at <= t0`, success only); 25 events for one provider cost one export walk and one embed of one text.**

## Performance

- **Duration:** 22 min
- **Started:** 2026-12-13T17:12:00Z
- **Completed:** 2026-12-13T17:35:00Z
- **Tasks:** 3 (1 tracer, 2 auto/tdd)
- **Files modified:** 7

## Accomplishments

- Run order in `workflows/sync.py` for both modes: `begin` (t0, backlog, due) -> for a drain with `due == 0` return `idle` with no child -> child `IngestCorpusWorkflow` under `ingest-corpus` -> `finish` with `ok`, `busy` or `failed`. On `failed` the `CatalogSyncFailed` error is raised after finish; finish failure on the busy and failed paths is logged and does not mask the outcome. The workflow module still imports no sqlalchemy, repository or activities module (AST-checked). A full round's `due` is the backlog row count, so a scheduled full round also clears markers.
- Event-to-index tracer: 25 `provider.schedule_changed` envelopes through the real `handle_event` leave one `dirty_sources` row with `event_count` 25; one drain run (debounce 0) returns `ok`, `due` 1, `cleared` 1, the embedder gets exactly one call of one text (equal to the independently computed changed-chunk count: only the provider record prints windows), the providers export is fetched exactly once more, and the active provider chunk contains the new window end `to 23:45`. A second test proves an unchanged provider with several events is not re-embedded and both rows clear in one round.
- Drain rules proven: idle tick touches no export and no embedder; a row inside a 3600 s debounce stays and yields `idle`; a row first marked 200 s ago and re-marked now drains under max wait 120; a marker written by a wrapped `FakeCatalog.fetch_all` mid-round survives with `last_marked_at > t0` (t0 read from the begin activity's result in history) and is cleared by the next run.
- Metrics exported from the default registry: `knowledge_sync_rounds_total{mode,outcome}`, `knowledge_sync_round_seconds{mode}`, `knowledge_sync_dirty_backlog`, `knowledge_sync_dirty_oldest_seconds`, `knowledge_sync_last_success_timestamp_seconds{mode}`, `knowledge_sync_cleared_total`. `record_round` raises `ValueError` outside `SYNC_MODES` / `SYNC_OUTCOMES`; no id, error text or record text is a label; logs carry mode, outcome, due, backlog, cleared and embedded only.

## Task Commits

1. **Task 1 (tracer): contracts, begin/finish activities, drain mode, burst tests** - `fc0f9ba` (feat)
2. **Task 2: debounce, max wait, idle and t0 clear-rule tests** - `cb7a8f2` (test)
3. **Task 3: sync metrics, failed/busy marker retention tests** - `f31d774` (feat)

Tracer gate: Task 1's `<verify>` (10 passed across burst, 07-02 catalog sync and single-writer tests) was green before expansion; `human_verify_mode` is end-of-phase with an automated-only verify, so no checkpoint.

## Files Created/Modified

- `services/knowledge/workflows/contracts.py` - `ACT_SYNC_BEGIN`, `ACT_SYNC_FINISH`, `SYNC_ACTIVITY`, `BeginInput`, `BeginResult`, `FinishInput`, `FinishResult` (and `__all__`)
- `services/knowledge/activities/sync.py` - `SyncActivities` (`begin`, `finish`, `all`), metrics, `record_round`
- `services/knowledge/workflows/sync.py` - drain mode, begin/finish in both modes
- `tests/knowledge/sync/conftest.py` - `sync_env` registers `SyncActivities(...).all()`
- `tests/knowledge/sync/test_burst_coalescing.py`, `test_drain_rules.py`, `test_sync_failure.py` - 2 + 5 + 5 tests

## Decisions Made

- See `key-decisions` in the frontmatter. In addition, flagged assumptions A1, A3 and the two unresolved edges stand as the plan wrote them (debounce 20 s / max wait 120 s are `SyncInput` defaults; every drain round re-walks all exports, about 13 s per research Q5; OD-7-2 delta activation deferred; an embedder outage fails the round after activity retries and markers stay).

## Deviations from Plan

None - plan executed as written.

Notes (not deviations):
- Task 2 is marked `tdd="true"`, but its five tests passed on first run because Task 1's tracer already implemented the run order. To show they are not vacuous, `clear_up_to`'s SQL was temporarily changed to delete every row (`WHERE :t0 IS NOT NULL`) and `test_marker_written_during_a_round_survives` (with two others) then failed; the change was reverted with `git checkout -- services/knowledge/repository/dirty.py` and is not in any commit.
- No separate RED commit exists for Task 2 for the reason above.

## Issues Encountered

- `ruff` is not installed in `.venv`, so no lint run; imports were kept sorted by hand.
- Out of this plan's file list and left as is: `services/knowledge/worker.py` does not yet register `SYNC_WORKFLOWS` or `SyncActivities`, and no Schedule starts a drain round (07-06 owns both). Until then the new workflow code runs only in tests.

## Verification

- `tests/knowledge/sync`: 23 passed. Full `tests/knowledge`: 798 passed (753 before 07-05 plus 07-03/07-04 additions and 12 new here).
- Acceptance greps: `ACT_SYNC_BEGIN` in `workflows/sync.py` 2, `clear_up_to` in `activities/sync.py` 3, `knowledge_sync_last_success_timestamp_seconds` in `activities/sync.py` 1, sandbox-import AST check exits 0, metric-name check exits 0.
- Semgrep (`p/python` + `p/security-audit`) on `workflows/sync.py`, `workflows/contracts.py`, `activities/sync.py`: no findings printed (quiet mode, exit 0). I did not confirm the rule packs were fetched in this environment; treat as unverified until a run with visible rule counts.
- The plan's `<verification>` also names `tests/knowledge/consumer` and `tests/knowledge/store`; both are inside the full `tests/knowledge` run above.

## Live-store interaction

None. All tests run on per-test schemas (the `knowledge_schema` fixture) and the in-process time-skipping Temporal test server; the live `knowledge_db` schema, live Temporal and the live Kafka stack were not touched. One temporary local edit to `dirty.py` (mutation check above) was reverted before any commit.

## Known Stubs

None.

## Threat Flags

None beyond the plan's register. T-07-18 is covered by `test_marker_written_during_a_round_survives`, `test_failed_round_keeps_markers`, `test_busy_round_keeps_markers`; T-07-20 by `test_record_round_refuses_unknown_labels` and label-free logs; T-07-19 and T-07-21 stay as accepted/mitigated in the plan (schedule overlap and autovacuum belong to 07-06 and 07-01).

## Compliance note

Healthcare-operations code. The new activities carry timestamps, counts and outcome names only; no provider name, availability text or other record text enters a payload, log line or metric label. Which of these controls count as "in place" for any HITRUST/HIPAA mapping is for the control owner to verify; this summary does not assert it.

## Next Phase Readiness

07-06 must register `CatalogSyncWorkflow` and `SyncActivities(session_factory).all()` on the knowledge worker and create the drain Schedule (SKIP overlap) with the settings values for debounce and max wait. 07-07 applies `knowledge_0003` live; until then a drain run against the live database would fail on the missing `dirty_sources` table.

## Self-Check: PASSED

All created files exist on disk; commits `fc0f9ba`, `cb7a8f2`, `f31d774` exist in `git log`.
