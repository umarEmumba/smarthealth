---
phase: 07-index-freshness
plan: 01
subsystem: knowledge-service / event consumer
tags: [kafka, consumer, idempotency, postgres, alembic, dirty-queue, freshness]

requires:
  - phase: 03-event-driven-system-observability
    provides: "consumer base (EventConsumer), claim_event idempotency, event catalog, DLQ conventions, provider.schedule_changed event"
  - phase: 05-ingestion
    provides: "knowledge_0002 chunk store (generations, documents, chunks)"
provides:
  - "knowledge_0003 migration: processed_events, dirty_sources, chunks autovacuum scale factors 0.02, reversible downgrade"
  - "services/knowledge/repository/dirty.py: mark_dirty, db_now, due_count, clear_up_to, Backlog, backlog"
  - "services/knowledge/consumer.py: knowledge-index consumer (handle_event, build_consumer, main)"
  - "knowledge-index registered in CONSUMER_GROUPS with smarthealth.dlq.knowledge-index created by the topic script and named in architecture.md"
affects: [07-03, 07-04, 07-05, 07-06, 07-07, 07-09]

actuals:
  tokens: 14000
  tasks: 3
  commits: 3

plan_head_before: 85f17c68147929f43443cd91a5eda699de5f95db
plan_head_after: c88999a54518f498a8ce0581af1a984059933d24

tech-stack:
  added: []
  patterns:
    - "Kafka as a change signal only: claim + marker in one transaction, no payload text stored"
    - "Time-based clear (clear_up_to(t0)) on the database clock, never by key"
    - "Migration tests apply a revision on a per-test scratch schema via MigrationContext/Operations, never to the live database"

key-files:
  created:
    - services/knowledge/migrations/versions/knowledge_0003_freshness.py
    - services/knowledge/repository/dirty.py
    - services/knowledge/consumer.py
    - tests/knowledge/consumer/__init__.py
    - tests/knowledge/consumer/test_consumer.py
    - tests/knowledge/store/test_dirty_queue.py
  modified:
    - services/knowledge/repository/models.py
    - services/knowledge/config.py
    - libs/events/catalog.py
    - infra/kafka/create-topics.sh
    - docs/architecture.md
    - tests/events/test_replay_dlq.py
    - tests/knowledge/test_migrations.py

key-decisions:
  - "mark_dirty uses last_marked_at = GREATEST(existing, now()) so ck_dirty_sources_order holds when two concurrent transactions commit out of start order"
  - "The handler validates provider_id (uuid, equals aggregate_id) before opening the transaction; invalid events raise NonRetryableEventError('InvalidEvent') and write nothing"
  - "Unknown change_type is not dead-lettered; it is logged as 'other' so a free-form string never reaches a log line"
  - "Migration tests never migrate the live knowledge_db: live DB stays at knowledge_0002 until 07-07"

requirements-completed: [FRESH-02]

coverage:
  - id: D1
    description: "A provider.schedule_changed envelope claims (event_id, knowledge-index) and upserts one per-provider dirty_sources row in one transaction; replays and bursts collapse to one row; failed marker rolls the claim back; invalid events are non-retryable and write nothing"
    requirement: "FRESH-02"
    verification:
      - kind: integration
        ref: "tests/knowledge/consumer/test_consumer.py"
        status: pass
    human_judgment: false
  - id: D2
    description: "knowledge-index consumer process (build_consumer/main) and registration in the event catalog, topic script, replay-DLQ pin and architecture doc"
    requirement: "FRESH-02"
    verification:
      - kind: integration
        ref: "tests/docs/test_phase3_docs.py tests/infra/test_cdc_config.py tests/events/test_replay_dlq.py tests/knowledge/consumer/test_consumer.py"
        status: pass
    human_judgment: false
  - id: D3
    description: "Dirty-queue due predicate, clear rule that keeps later markers, backlog reading"
    requirement: "FRESH-02"
    verification:
      - kind: integration
        ref: "tests/knowledge/store/test_dirty_queue.py"
        status: pass
    human_judgment: false
  - id: D4
    description: "knowledge_0003 is the Alembic head; upgrade/downgrade proven on a scratch schema and offline; live database untouched (still knowledge_0002)"
    requirement: "FRESH-02"
    verification:
      - kind: integration
        ref: "tests/knowledge/test_migrations.py"
        status: pass
    human_judgment: false

duration: 12min
completed: 2026-12-13
status: complete
---

# Phase 7 Plan 01: Knowledge-index consumer and dirty queue Summary

**knowledge-index Kafka consumer that claims each provider.schedule_changed id and upserts one per-provider dirty_sources marker in a single transaction, backed by the reversible knowledge_0003 migration and a registered DLQ topic.**

## Performance

- **Duration:** 12 min
- **Started:** 2026-12-13T16:35:00Z
- **Completed:** 2026-12-13T16:47:16Z
- **Tasks:** 3
- **Files modified:** 13

## Accomplishments

- `handle_event` validates the envelope, then in one `db.begin()` block runs `claim_event` and `mark_dirty`. Replays are no-ops, ten events for one provider leave one row with `event_count` 10, a failed marker write rolls the claim back, and extra free-text payload fields never reach the row. The module imports no embedder, catalog client or temporalio (AST-checked).
- `knowledge_0003` creates `processed_events` and `dirty_sources` (three named check constraints, composite primary key) and sets autovacuum scale factors to 0.02 on `chunks`. Its downgrade resets those two parameters and drops exactly the two tables.
- `repository/dirty.py` provides `due_count` (debounce OR max-wait), `clear_up_to(t0)` (deletes only markers last marked at or before `t0`, so a mid-round marker survives), `db_now` and `backlog`, all on the database clock with bound parameters.
- `knowledge-index` is registered in `CONSUMER_GROUPS`, its DLQ topic is created explicitly by `create-topics.sh`, and `docs/architecture.md` names the group, topic and recovery route; the Phase 3 contract tests are green again.
- `test_migrations.py` no longer touches the live database: the online upgrade-twice test was replaced by a read-only live check and a scratch-schema upgrade/downgrade of `knowledge_0003`.

## Task Commits

1. **Task 1: handler, migration, models, dirty repository (tracer)** - `af49029` (feat)
2. **Task 2: consumer process, settings, catalog and topic registration, docs** - `269e710` (feat)
3. **Task 3: dirty-queue tests and migration-head tests** - `c88999a` (test)

Tracer gate: Task 1's `<verify>` (9 passed) was green before expansion; human_verify_mode is end-of-phase with an automated-only verify, so no checkpoint.

`repository/dirty.py` (`db_now`, `due_count`, `clear_up_to`, `Backlog`, `backlog`) was written complete in Task 1 so the tracer's module was one coherent unit; Task 3 therefore adds its tests only, with no further change to `dirty.py`.

## Files Created/Modified

- `services/knowledge/migrations/versions/knowledge_0003_freshness.py` - processed_events, dirty_sources, chunks autovacuum tuning, downgrade
- `services/knowledge/repository/models.py` - `DirtySource`, `ProcessedEvent`
- `services/knowledge/repository/dirty.py` - the dirty-queue repository
- `services/knowledge/consumer.py` - handler, `build_consumer`, `main` (`python -m services.knowledge.consumer`)
- `services/knowledge/config.py` - `consumer_metrics_port`, `consumer_heartbeat_path`, `consumer_start`
- `libs/events/catalog.py`, `infra/kafka/create-topics.sh`, `tests/events/test_replay_dlq.py`, `docs/architecture.md` - group and DLQ registration
- `tests/knowledge/consumer/test_consumer.py`, `tests/knowledge/store/test_dirty_queue.py`, `tests/knowledge/test_migrations.py` - tests

## Decisions Made

- `GREATEST(existing last_marked_at, now())` in the upsert, because `now()` is the transaction start time and two concurrent markers committing out of start order could otherwise violate `ck_dirty_sources_order`.
- Flagged edges from the plan kept as written: an event for a non-existent provider still marks a row (cleared by the next successful round); an unknown `change_type` still marks and is logged as `other`.
- `KNOWLEDGE_CONSUMER_START` code default `earliest`; Compose `latest` with `pin_start_offsets` is wired in 07-06 (A8 / OD-7-6).

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Concurrent-commit ordering of marker timestamps**
- **Found during:** Task 1
- **Issue:** `last_marked_at = now()` can be earlier than a `first_marked_at` committed by a concurrent transaction that started later, violating `ck_dirty_sources_order`.
- **Fix:** `last_marked_at = GREATEST(dirty_sources.last_marked_at, now())`.
- **Files modified:** `services/knowledge/repository/dirty.py`
- **Commit:** `af49029`

**2. [Rule 1 - Bug] Live-database HNSW assertion not schema-scoped**
- **Found during:** Task 3
- **Issue:** The `pg_indexes` lookup for `ix_chunks_embedding_hnsw` matched the per-test schemas other tests create (`MultipleResultsFound` when the suites ran concurrently).
- **Fix:** Added `schemaname = 'public'`.
- **Files modified:** `tests/knowledge/test_migrations.py`
- **Commit:** `c88999a`

**Total deviations:** 2 auto-fixed (2 bugs). **Impact:** none on scope.

## Issues Encountered

- `tests/events/test_consumer_base.py` (and other tests in `tests/events` that open a real Kafka producer) fail in this environment with `Connect to ipv6#[::1]:9092 ... Connection refused`. Reproduced before any Task 2 change reached them and unrelated to this plan (pre-existing local-environment issue; not fixed per scope boundary). The plan's own verification set does not depend on it.
- Not done in this plan (out of the plan's file list, owned by Phase 9's rewrite): `README.md`, `docs/architecture.html`, `docs/architecture-dashboard.html` and `docs/erd.md` / `docs/erd.html` still say `provider.schedule_changed` is not consumed. Their doc tests pass.

## Verification

- Plan verification set (`tests/knowledge/consumer`, `test_dirty_queue.py`, `test_migrations.py`, `tests/docs/test_phase3_docs.py`, `tests/infra/test_cdc_config.py`, `tests/events/test_replay_dlq.py`): 147 passed.
- Full `tests/knowledge` run: 739 passed. `tests/docs` as a whole: passed.
- Acceptance criteria: all pass. `make_interval` count 2; `knowledge_0003` appears 13 times in `test_migrations.py`; every alembic subprocess call uses `_UNREACHABLE_ENV` (gate count 0); `DLQ_TOPICS['knowledge-index']` correct; `build_consumer(...)` check exits 0.
- Live database after the plan's tests: `SELECT version_num FROM alembic_version` on `knowledge_db` prints `knowledge_0002` (the live DB is not migrated; 07-07 applies `knowledge_0003` after the backup).

## Known Stubs

None.

## Threat Flags

None beyond the plan's threat register (T-07-01 to T-07-05, T-07-39 are mitigated by the tests listed above).

## Compliance note

This is engineering work in a healthcare-operations codebase. The marker holds only a source type, a provider uuid and counters, and logs carry ids and an error class name only. Semgrep was not run for this plan; no PHI is read, stored or logged by the new code (provider ids and event ids only).

## Next Phase Readiness

Ready for 07-02 onward: `dirty.py` reads and `build_consumer` are available to 07-04 and 07-05. 07-06 must add the Compose service and secret pin for the consumer; 07-07 must apply `knowledge_0003` live after backup.

## Self-Check: PASSED

All created files exist on disk; commits `af49029`, `269e710`, `c88999a` exist in `git log`.
