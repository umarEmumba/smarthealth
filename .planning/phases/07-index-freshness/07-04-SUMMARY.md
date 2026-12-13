---
phase: 07-index-freshness
plan: 04
subsystem: knowledge-service / event consumer tests and docs
tags: [kafka, dlq, consumer, tests, docs, freshness]

requires:
  - phase: 07-index-freshness
    provides: "07-01 knowledge-index consumer (handle_event, build_consumer), DLQ topic registration"
provides:
  - "tests/knowledge/consumer/test_consumer_dlq.py: poison, invalid, transient, ignored, header and subscription tests through the real EventConsumer._handle_message"
  - "Docs corrected: provider.schedule_changed is not consumed by Scheduling but is consumed by the knowledge-index group (change signal only)"
  - "STALE_CLAIMS guard against the 'not consumed' claim returning, incl. a dashboard check"
affects: [07-05, 07-06, 09]

requirements-completed: [FRESH-02]

actuals:
  tokens: 9500
  tasks: 2
  commits: 2

plan_head_before: 823d306acaa71f5cf32263d6c5f19087f43e5771
plan_head_after: d6ebb93ffbacf191428c099db49bcff90de52de1

key-files:
  created:
    - tests/knowledge/consumer/test_consumer_dlq.py
  modified:
    - README.md
    - docs/architecture.html
    - docs/architecture-dashboard.html
    - docs/erd.md
    - docs/erd.html
    - tests/docs/test_phase3_docs.py
    - tests/docs/test_dashboard.py

key-decisions:
  - "Async tests drive the synchronous _handle_message and EventConsumer.close through asyncio.to_thread, because the consumer base runs handlers on its own asyncio.Runner and cannot start a loop inside a running one"
  - "The dashboard is not in documents(), so a dedicated dashboard test checks the three new STALE_CLAIMS patterns"

duration: 14min
completed: 2026-12-13
status: complete
---

# Phase 7 Plan 04: Knowledge consumer DLQ proof and docs correction Summary

**Through the real consumer base with the stand-in Kafka consumer, a poison provider.schedule_changed goes to smarthealth.dlq.knowledge-index and the next message marks its provider dirty; every doc that said the event was unconsumed is corrected and guarded by STALE_CLAIMS.**

## Accomplishments

- `test_consumer_dlq.py` (8 tests, 8 passed): undecodable bytes are dead-lettered with `dlq.error_type=DeserializationError`, key and value preserved, offset 7 committed, and offset 8 (a valid event) is PROCESSED, committed and leaves one `dirty_sources` row. Missing, non-uuid and mismatched `provider_id` dead-letter after exactly one handler call (`NonRetryableEventError`, `dlq.attempts=1`, no row, offset committed). A SQLSTATE 08006 `DBAPIError` gives `RETRY_LATER` with no DLQ write, no commit call and one seek to the message offset. An `appointment.booked` record is IGNORED and committed. DLQ headers are the original headers plus exactly the six `dlq.*` type/position headers, and a sentinel exception message appears in none. The consumer subscribes to `smarthealth.provider.events` only.
- Docs: 12 false sentences in README, `architecture.html`, `architecture-dashboard.html`, `erd.md`, `erd.html` now say Scheduling does not consume the event (pull feed and paused poller unchanged) and the `knowledge-index` group consumes it as a change signal (ids only).
- `STALE_CLAIMS` gained the three plan patterns; `STALE_DOCS` / `STALE_DOCS_ALL` cover README, architecture.html, erd.md, erd.html, and a new dashboard test covers the dashboard.
- Verification: `pytest tests/knowledge/consumer tests/docs -q` gives 194 passed.

## Task Commits

1. **Task 1 (tracer): consumer DLQ tests** - `064e82a` (test). Tracer gate: Task 1's `<verify>` passed (8 passed) before Task 2; human_verify_mode is end-of-phase with an automated-only verify, so no checkpoint.
2. **Task 2: docs correction and stale-claim guard** - `d6ebb93` (docs)

## Deviations from Plan

**1. [Rule 3 - Blocking] `tests/docs/test_dashboard.py` required the stale phrase**
- **Found during:** Task 2
- **Issue:** `test_phase3_honesty_items_present` asserted that the dashboard contains "published but not consumed", which contradicts the plan's goal and the new guard.
- **Fix:** replaced that needle with "does not consume" and "knowledge-index" (with a comment naming 07-04). Not in the plan's `files_modified`.
- **Commit:** `d6ebb93`

**2. [Rule 2 - Missing critical] `docs/erd.html` also carried the claim**
- **Found during:** Task 2
- **Issue:** `docs/erd.html` line 183 said "nothing consumes it". `erd.html` is in `STALE_DOCS_ALL`, so leaving it would be an inconsistent document (07-01 flagged it as still stale).
- **Fix:** corrected the sentence. Not in the plan's `files_modified`.
- **Commit:** `d6ebb93`

**3. [Rule 2 - Missing critical] Dashboard not covered by the guard**
- **Issue:** `documents()` does not include `architecture-dashboard.html`, so extending `STALE_CLAIMS` alone would not have protected it, although must_have truth 6 names it.
- **Fix:** added `test_the_dashboard_does_not_claim_the_provider_event_is_unconsumed` in `tests/docs/test_phase3_docs.py` (a listed file).
- **Commit:** `d6ebb93`

**Total deviations:** 3 (1 blocking, 2 missing-critical). No change to production code; `services/knowledge/consumer.py` was not touched by this plan, and no handler defect surfaced.

## Live-store interaction

- The 6 DB-backed tests use the `knowledge_schema` fixture, which creates and drops a per-test schema (`test_k_*`) inside the live `knowledge_db`. After the run: 0 leaked `test_k_*` schemas, and `alembic_version` is still `knowledge_0002` (live database not migrated, as in 07-01).
- No Kafka broker, no DLQ topic and no live table was written: `_write_dlq` is replaced by a recorder and Kafka is the stand-in consumer.

## Known Stubs

None.

## Threat Flags

None. T-07-14 to T-07-17 are mitigated by the tests and guard listed above. Semgrep was not run (test and doc changes only); no PHI is read or logged (provider ids and synthetic event ids only).

## Self-Check: PASSED

`tests/knowledge/consumer/test_consumer_dlq.py` exists; commits `064e82a` and `d6ebb93` exist in `git log`; `grep -ci "published but not consumed"` is 0 for README, architecture.md, architecture.html, architecture-dashboard.html, erd.md.
