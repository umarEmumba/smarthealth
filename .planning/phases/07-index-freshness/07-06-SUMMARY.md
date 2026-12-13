---
phase: 07-index-freshness
plan: 06
subsystem: knowledge-service / Temporal Schedules and Compose wiring
tags: [temporal, schedules, compose, prometheus, kafka-consumer, freshness, connection-budget]

requires:
  - phase: 07-index-freshness
    provides: "07-01 knowledge-index consumer and settings; 07-02/07-05 CatalogSyncWorkflow, SyncInput, SYNC_WORKFLOWS, SyncActivities"
provides:
  - "ensure_schedules: knowledge-catalog-sync-drain (30 s) and knowledge-catalog-sync-full (900 s), SKIP overlap, pinned SyncInput"
  - "sync_* settings with a debounce <= max wait validator"
  - "Delay promise single-sourced: EVENT_DELAY_PROMISE_SECONDS 120, event 115 s, starvation 215 s, scheduled 960 s (derived from settings)"
  - "knowledge worker registers the four workflows and the sync activities, ensures Schedules before polling, exits 1 on a failed registration"
  - "knowledge-consumer Compose service (least privilege, 2 + 2 pool, mem 192m) and Prometheus job smarthealth-knowledge-consumer"
affects: [07-07, 07-09, 08]

actuals:
  tokens: 7650
  tasks: 2
  commits: 2

plan_head_before: 5dba6e5767881a90d1d9c3ed93a1a0db251a3a79
plan_head_after: 351be37b9ed826edb2b90a1d90b73e1ee219acb3

tech-stack:
  added: []
  patterns:
    - "ensure_schedules idempotent create (ScheduleAlreadyRunningError = registered), SKIP overlap, copied in shape from services/scheduling/schedules.py"
    - "Test Schedules created paused under a test-<hex> prefix and deleted in teardown"
    - "Delay bounds are functions of the same settings the Schedules use, so the promise cannot drift from the intervals"

key-files:
  created:
    - services/knowledge/schedules.py
    - tests/knowledge/sync/test_schedules.py
  modified:
    - services/knowledge/config.py
    - services/knowledge/worker.py
    - tests/knowledge/test_worker_config.py
    - infra/docker-compose.yml
    - tests/knowledge/test_compose_knowledge.py
    - infra/prometheus.yml
    - tests/infra/test_prometheus_config.py
    - docs/architecture.md

key-decisions:
  - "ensure_schedules runs right after the Temporal connection and before the activities are built or the Worker is constructed (plan Contracts); an RPCError logs worker.schedules_failed with the error class only and returns 1"
  - "build_activities keeps returning IngestActivities; a new build_sync_activities adds SyncActivities over the same knowledge_db session factory, and main joins both lists, so no existing signature changed"
  - "The consumer service carries no KNOWLEDGE_CLIENT_SECRET_PATH and no secrets entry; the existing secret-mount pin stays {identity, knowledge, knowledge-worker}"
  - "The one-time update path for a changed interval is documented as delete-and-restart plus the Temporal CLI schedule update; the CLI flags are not verified here"

requirements-completed: [FRESH-01, FRESH-02]

coverage:
  - id: D1
    description: "Drain and full Schedules registered on Compose Temporal with SKIP overlap, CatalogSyncWorkflow on knowledge-tq, action id, interval and decoded SyncInput (mode, stage timeout, debounce, max wait) equal to settings; a second registration creates nothing"
    requirement: "FRESH-01"
    verification:
      - kind: integration
        ref: "tests/knowledge/sync/test_schedules.py::test_ensure_schedules_registers_drain_and_full_then_is_a_no_op"
        status: pass
    human_judgment: false
  - id: D2
    description: "Delay bounds derived from settings: event path 115 s <= 120 s promise, scheduled path full interval + 60 s, debounce above max wait rejected, definitions follow the settings object they are given"
    requirement: "FRESH-02"
    verification:
      - kind: unit
        ref: "tests/knowledge/sync/test_schedules.py"
        status: pass
    human_judgment: false
  - id: D3
    description: "Worker registers four workflows and the sync activities; main calls ensure_schedules after the connection and before Worker(...); a failed registration returns 1"
    requirement: "FRESH-01"
    verification:
      - kind: unit
        ref: "tests/knowledge/test_worker_config.py"
        status: pass
    human_judgment: false
  - id: D4
    description: "knowledge-consumer Compose service: command, build, 2 + 2 pool, mem_limit equal to memswap_limit, no port, no secret, start latest, depends_on set, heartbeat healthcheck; budget comment derives to 260 of 297; Prometheus job scrapes knowledge-consumer:9100"
    requirement: "FRESH-02"
    verification:
      - kind: unit
        ref: "tests/knowledge/test_compose_knowledge.py, tests/infra/test_prometheus_config.py, tests/libs/test_postgres_registry.py::test_compose_connection_budget"
        status: pass
    human_judgment: false
  - id: D5
    description: "The live stack runs these Schedules and the consumer without an operator (image rebuilt, knowledge_0003 applied, worker and consumer restarted)"
    requirement: "FRESH-01"
    verification: []
    human_judgment: true
    rationale: "Nothing in this plan rebuilds or restarts live containers or migrates the live database; 07-07 owns the live proof and 07-09 the end-to-end assertion"

duration: 45min
completed: 2026-12-13
status: complete
---

# Phase 7 Plan 06: Schedules, worker wiring and the knowledge-consumer container Summary

**The knowledge worker now registers two Temporal Schedules (drain every 30 s, full every 900 s, SKIP overlap, SyncInput pinned to settings) before polling, the knowledge-index consumer is a least-privilege Compose service scraped by Prometheus inside a 260 of 297 connection budget, and the documented delay (120 s event path, 960 s scheduled path) is derived from the same settings in code.**

## Performance

- **Duration:** about 45 min (about 8 of them the full verification run)
- **Tasks:** 2 (1 tracer, 1 auto)
- **Files:** 10 (2 created, 8 modified)

## Accomplishments

- `services/knowledge/schedules.py`: `schedule_definitions(prefix, settings_, *, paused)` and `ensure_schedules(client, *, id_prefix="knowledge", paused=False)`. Ids `knowledge-catalog-sync-drain` and `knowledge-catalog-sync-full`, action ids `...-run`, `ScheduleOverlapPolicy.SKIP`, task queue `knowledge-tq`, `SyncInput(mode, stage_timeout_seconds, debounce_seconds, max_wait_seconds)` from settings. The module docstring lists both Schedules, the delay derivation and the one-time update path (research Pitfall 9).
- Delay promise in code: `EVENT_LAG_ALLOWANCE_S` 5, `ROUND_ALLOWANCE_S` 60, `EVENT_DELAY_PROMISE_SECONDS` 120. With defaults: `event_delay_bound_seconds` = 5 + 20 + 30 + 60 = 115 (at most 120), `starvation_bound_seconds` = 215, `scheduled_delay_bound_seconds` = 900 + 60 = 960. These are the flagged assumption A1 values, not measurements; Phase 8 (RET-06) is meant to measure them.
- `config.py`: `sync_drain_interval_seconds` (10..300), `sync_full_interval_seconds` (60..86400), `sync_debounce_seconds` (0..600), `sync_max_wait_seconds` (1..3600) with `KNOWLEDGE_SYNC_*` env names and a validator that rejects debounce above max wait.
- `worker.py`: registers `[*WORKFLOWS, *SYNC_WORKFLOWS]` and `[*IngestActivities.all(), *SyncActivities.all()]`; `ensure_schedules(client)` right after the connection, `RPCError` gives `worker.schedules_failed` (class only) and exit 1. Docstring no longer says there are no Schedules.
- Compose: `knowledge-consumer` on the knowledge Dockerfile, command `python -m services.knowledge.consumer`, pool 2 + 2, `mem_limit` = `memswap_limit` = 192m (A7, 07-07 measures), no ports, no secrets, `KNOWLEDGE_CONSUMER_START` latest, heartbeat healthcheck on `/tmp/knowledge-consumer.alive`, `restart: unless-stopped`, depends_on knowledge, kafka, schema-registry (healthy) and kafka-init (completed). Budget comment adds "knowledge-consumer, 1 process x (2 + 2)" and states 260 of 297 (derived by the existing test). knowledge-worker comment names the two Schedules.
- Prometheus job `smarthealth-knowledge-consumer` (`knowledge-consumer:9100`); `docs/architecture.md` service-table row.

## Task Commits

1. **Task 1 (tracer): Schedules, settings, worker wiring and tests** - `16fd3a1` (feat). Tracer gate: `human_verify_mode` is end-of-phase with an automated-only verify, so the verify was re-run (38 passed) before expansion; no checkpoint.
2. **Task 2: knowledge-consumer in Compose and Prometheus** - `351be37` (feat)

## Deviations from Plan

None - plan executed as written. Notes (not deviations):

- The plan lists `tests/knowledge/test_worker_config.py` for the registration test; the existing `test_worker_registers_the_three_ingestion_workflows` asserted `== WORKFLOWS` and would have failed, so it was replaced by the four-workflow test the plan describes.
- `test_compose_knowledge.py`: the plan says to extend the patient-setting check to the consumer. I also extended the no-port and memory-cap pins to the consumer through a new `any_svc` fixture (the consumer-specific pins repeat them, deliberately). The secret-mount pin is unchanged.
- `ruff` is not installed in `.venv` (as in 07-05); imports were sorted by hand.

## Verification

- Task 1 verify: 38 passed. Task 2 verify: 138 passed (includes the derived budget test, `tests/docs/test_phase3_docs.py`, `tests/knowledge/test_no_patient_client.py`).
- Plan `<verification>`: `pytest tests/knowledge tests/infra tests/docs tests/libs/test_postgres_registry.py::test_compose_connection_budget -m "not e2e"` gives 1132 passed, 1 skipped (484 s).
- Acceptance: `ScheduleOverlapPolicy.SKIP` in schedules.py 2; `ensure_schedules` in worker.py 2; bound check exits 0; budget comment 1; `knowledge-consumer:9100` 1; Compose service assertion prints ok.
- Semgrep was not run on the new Python (no rule packs configured in this environment); status unverified.

## Live-store interaction

- **Live Temporal (localhost:7233), as the plan mandates:** the integration test connected and created two Schedules paused under a `test-<12 hex>` prefix, described them, then deleted both in teardown. A `list_schedules` after each test run showed only `scheduling-*` and `visit-reconciler` Schedules: no `test-*` left over and no `knowledge-catalog-sync-*` created. Nothing started a workflow.
- Live `knowledge_db`, live Kafka and the running containers were not touched. No container was built, started or restarted.

## Requirement status: is FRESH-01 truly satisfied?

Not yet, on the running stack. In the repository, FRESH-01 ("a scheduled catalog sync") is code-complete and test-pinned: the full Schedule is defined, registered by the worker and verified against Compose Temporal. FRESH-02 is likewise complete in code, test and Compose configuration. I did not change requirement status beyond the plan's `requirements-completed` (07-05 had already marked both); both stay as marked. What remains before either is true on the live stack, all outside this plan:

1. The knowledge image must be rebuilt and `knowledge-worker` and `knowledge-consumer` started from it. The currently running worker has no Schedules and does not register `CatalogSyncWorkflow`; no `knowledge-catalog-sync-*` Schedule exists on live Temporal today.
2. 07-07 must apply `knowledge_0003` (`dirty_sources`) to the live database first. If the new worker is started earlier, the drain `begin` activity fails against the missing table on every tick (the full round fails the same way), and the consumer's marker writes fail and retry. Order matters: migrate, then restart.
3. 07-09 asserts the delay promise end to end. The 115 s and 960 s figures are derived from assumed allowances (5 s event lag, 60 s round), not measured.

I recommend the verifier treat FRESH-01 and FRESH-02 as "implemented in code, unproven live" until 07-07 and 07-09 pass.

## Known Stubs

None.

## Threat Flags

None beyond the register. T-07-22 pinned by the consumer tests (no secret, no port, no Patient key); T-07-23 by the derived 260 of 297 budget; T-07-24 by the settings-pinned interval and decoded-argument tests plus the documented update path; T-07-25 by paused `test-` Schedules deleted in teardown (confirmed none left). Also noted: Schedule creation is idempotent and never updates, so a changed interval in settings does not reach an existing live Schedule until it is updated or deleted once.

## Compliance note

Healthcare-operations code; the new surface carries ids, modes and counts only, no record text. Whether the consumer's least-privilege posture counts as an "in place" HIPAA/HITRUST control is for the control owner to verify; this summary does not assert it.

## Next Phase Readiness

07-07: apply `knowledge_0003` live, rebuild the image, start the worker and consumer, measure the consumer's idle memory (A7, D-08) and confirm the two Schedules appear. 07-09: assert the e2e delay against `event_delay_bound_seconds(settings)` and `scheduled_delay_bound_seconds(settings)`.

## Self-Check: PASSED

`services/knowledge/schedules.py` and `tests/knowledge/sync/test_schedules.py` exist; commits `16fd3a1` and `351be37` exist in `git log`.
