---
phase: 04-knowledge-foundation
plan: 01
subsystem: infra
tags: [postgres, docker, baseline, backup, rollback, pytest, d-08, knw-05]
status: complete
requires: []
provides:
  - scripts/db_integrity_snapshot.py capture/diff (D-02 data-intact check)
  - scripts/docker_stats_snapshot.py capture and d08 (amended D-08 rule, coded before any pre-add number)
  - scripts/compare_test_outcomes.py (sectioned KNW-05 new-failure gate)
  - scripts/pg_backup.sh and scripts/pg_restore_volume.sh (D-01, D-05 tooling for 04-02)
  - 04-BASELINE-DB.json, 04-DOCKER-STATS-BEFORE.json, 04-TEST-BASELINE.txt
affects: [04-02, 04-08, 04-09, 04-11]
tech-stack:
  added: []
  patterns: [stdlib-only ops scripts, docker exec over the container's local socket, fake-docker shell tests]
key-files:
  created:
    - scripts/db_integrity_snapshot.py
    - scripts/docker_stats_snapshot.py
    - scripts/compare_test_outcomes.py
    - scripts/pg_backup.sh
    - scripts/pg_restore_volume.sh
    - tests/infra/test_db_integrity_snapshot.py
    - tests/infra/test_pg_backup_scripts.py
    - .planning/phases/04-knowledge-foundation/04-BASELINE-DB.json
    - .planning/phases/04-knowledge-foundation/04-DOCKER-STATS-BEFORE.json
    - .planning/phases/04-knowledge-foundation/04-TEST-BASELINE.txt
  modified: []
key-decisions:
  - "Slot and connector states are compared for equality with the recorded baseline (all four dbz_* slots already lost, all four connector tasks FAILED), never against an assumed healthy state"
  - "D-08 bands (83.0 / 87.0) are module constants with unit tests at 82.99, 83.0, 83.01, 87.0 and 87.01, fixed before any pre-add number is read"
  - "The two tests/infra/test_pg_backup_scripts.py failures that appeared in the non-e2e run were this plan's own mid-edit tests, so they are excluded from the baseline failure list and the exclusion is noted inside the file"
duration: "about 3h40m wall clock, of which 73 minutes were the two baseline test runs (the run also paused on a rate limit)"
completed: 2026-12-07
commits: 2
plan_head_before: d171051b7047b4a9a3b0179ab2a739f41797ee7b
plan_head_after: 2a66abab85af149dd7a765c35d7d0672cf5cf973
actuals:
  tokens: 18000
  tasks: 2
  commits: 2
---

# Phase 4 Plan 01: Baselines and backup tooling Summary

Recorded the pre-Phase-4 integrity, idle-memory and test baselines from the revived stack on its current images, and landed the stdlib-only snapshot/diff/compare scripts plus the dry-run-by-default backup and restore scripts that plan 04-02 runs during the image swap.

## Commits

| Task | Commit | Content |
|------|--------|---------|
| 1 (tracer) | 3447e4c | three scripts, unit tests, three baseline files |
| 2 | 2a66aba | pg_backup.sh, pg_restore_volume.sh, fake-docker tests |

No file under `infra/` was touched (`git diff --name-only -- infra` is empty).

## Stack bring-up

`docker compose -f infra/docker-compose.yml up -d --no-build` (nothing built, nothing removed, no service stopped; no retries were needed). Final state: 28 containers running, all with a healthcheck healthy except:

- `smarthealth-notification-celery-1`: **unhealthy** for the whole session. Its healthcheck gets `Connection refused` from a local URL; the Celery worker itself connected to RabbitMQ and reported ready. Pre-existing, not touched (out of scope).
- `smarthealth-connect-init-1`: exited 1 (`connector patient-outbox FAILED: RUNNING FAILED`). Expected: every Debezium slot was already `lost`. All four connectors report connector RUNNING with task FAILED.
- Prometheus, Grafana, Jaeger, Temporal UI have no healthcheck and are running.

## Baselines

**Idle memory (04-DOCKER-STATS-BEFORE.json, label before-new-containers):** 28 containers, 5,754,511,689 bytes = **70.03 %** of the 8,217,665,536-byte VM (7.653 GiB). Total CPU 26.17 % of 800, so the VM was idle and no top-consumer list is needed. Taken about 17 minutes after the last service became healthy (5-minute wait satisfied).

**Database integrity (04-BASELINE-DB.json):** server 15.19, 12 databases (eleven named plus `postgres`), 76 tables, 23 roles, four slots `dbz_patient|provider|scheduling|visit` all `active=f`, `wal_status=lost`. Note: this is the preliminary baseline taken before the test runs; the e2e run writes synthetic rows, so row counts are now higher. A post-test capture compared with `diff --cdc-only` printed `intact`, so slot and connector state did not move. 04-02 takes the authoritative before-snapshot with writers frozen.

**Test baseline (04-TEST-BASELINE.txt), every later KNW-05 gate means no new failure in either section:**

| Section | Baseline failed or errored | Pytest SUMMARY |
|---------|---------------------------|----------------|
| non-e2e | **16** | 18 failed, 2126 passed, 11 skipped, 98 deselected in 29m48s (2 of the 18 were this plan's own new tests, fixed, see Deviations) |
| e2e (`SMARTHEALTH_E2E_REQUIRE_STACK=1`) | **58** (28 failed + 30 errors) | 28 failed, 39 passed, 5 deselected, 30 errors in 43m07s |

non-e2e failures by file (all trace-related with `OTEL_SDK_DISABLED=true`, plus one load-test seed): `tests/e2e/test_trace_propagation.py` (4), `tests/events/test_consumer_base.py` (2), `tests/events/test_outbox_roundtrip.py`, `tests/events/test_trace_chain.py`, `tests/libs/test_internal_client.py`, `tests/libs/test_observability.py` (2), `tests/libs/test_service_client.py`, `tests/loadtest/test_seed_plan.py`, `tests/notification/test_tasks.py`, `tests/scheduling/test_outbox.py`, `tests/workflows/test_trace.py`. The run also surfaced librdkafka `localhost:9092 ::1 connection refused` noise, which made it slow.

e2e failures by file: `test_demo_concurrent_booking.py` (1), `test_loadtest_smoke.py` (1), `test_phase3_analytics.py` (3), `test_phase3_heartbeat_wal.py` (4), `test_phase3_metrics.py` (6), `test_phase3_outbox_cdc.py` (13); errors in `test_phase2_flows.py` (5), `test_phase3_booking_events.py` (5), `test_phase3_logs.py` (1), `test_phase3_notifications.py` (8), `test_phase3_redelivery.py` (2), `test_phase3_registry_events.py` (2), `test_phase3_trace.py` (1), `test_phase3_visit_downstream.py` (6, two reported twice for setup and teardown). The CDC, heartbeat, booking-event and downstream groups depend on the already-lost Debezium slots; the metrics group depends on Prometheus/Grafana state. These are expected pre-existing entries, not regressions.

**Backup preflight (`pg_backup.sh --check --dest ~/smarthealth-backups`, read-only):** volume `smarthealth_postgres_data` 1,208,263,547 bytes (1.2 GB), free space 12,825,227,264 bytes (about 11.9 GiB), exit 0, "preflight ok" (needs 3 times the volume size; 3.6 GB). No backup file exists under the repository.

## Tests

- `tests/infra/test_db_integrity_snapshot.py`: 39 passed (compare, parse_size, parse_stats, d08 band edges, sections, new_failures, exit codes 0/1/2).
- `tests/infra/test_pg_backup_scripts.py`: 15 passed (static safety, refusal inside the repo, cold refusal while running, 0700/0600 modes, dry-run default, wrong or missing confirmation, save-before-restore).
- `compare_test_outcomes.py` on the baseline against itself prints `no new failures`.

## Deviations from Plan

**1. [Rule 1 - Bug] Fake docker and `--check` free-space bugs in my own new code**
- **Found during:** Task 2 (first run of the new tests).
- **Issue:** the fake `docker` did not create the tar output the scripts then `chmod`; and `pg_backup.sh --check` ran `df` on a destination directory that does not exist yet.
- **Fix:** fake docker emulates `tar -czpf /b/NAME`; `--check` walks up to the nearest existing parent before `df` (as the plan specified).
- **Files:** scripts/pg_backup.sh, tests/infra/test_pg_backup_scripts.py. **Commit:** 2a66aba.
- **Baseline effect:** the non-e2e run started while two of these tests still failed, so its pytest SUMMARY reads 18 failed. 04-TEST-BASELINE.txt lists the 16 pre-existing failures and carries a `# note:` line explaining the 2 excluded ids; the SUMMARY line is the verbatim pytest line.

**2. [Observation] The e2e run restarted containers**
- The e2e durability tests (`test_connect_stopped...`, `test_connect_hard_kill...`) stop and kill Connect and other containers themselves; the stack recovered by the end of the run (same health states, `diff --cdc-only` intact). This is part of the plan's mandated e2e baseline, not an executor action; no container was stopped by this plan (D-09 respected).

## Known Stubs

None.

## Threat Flags

None. No new endpoint or trust boundary; snapshots record names, counts and states only (T-04-01); backup scripts refuse repository destinations and use 0600/0700 (T-04-02); restore is dry-run by default (T-04-03).

## Semgrep status

Passed. `semgrep --config auto` on the three Python scripts and two shell scripts: exit 0, no findings, no action needed.

## Risks and rollback

No runtime change was made (no Compose, image or data edit); rollback is `git revert` of the two commits. Risk carried to 04-02: the e2e run wrote synthetic rows, so the authoritative before-snapshot must be retaken with writers frozen; `notification-celery` stays unhealthy (pre-existing).

## Self-Check: PASSED

All 10 created files exist; commits 3447e4c and 2a66aba exist on the branch.
