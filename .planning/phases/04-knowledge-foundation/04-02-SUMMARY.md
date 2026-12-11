---
phase: 04-knowledge-foundation
plan: 02
subsystem: infra
tags: [postgres, pgvector, docker-compose, backup, rollback, knowledge_db, knw-01, knw-05]
status: complete
requires:
  - phase: 04-knowledge-foundation
    provides: 04-01 baselines, snapshot/diff/compare scripts, pg_backup.sh and pg_restore_volume.sh
provides:
  - Postgres on pgvector/pgvector:0.8.7-pg15-trixie on the existing smarthealth_postgres_data volume
  - knowledge_db with extension vector 0.8.7 (superuser bootstrap) and role knowledge_svc, PUBLIC revoked
  - five recorded snapshots and test outcomes (PRESTOP, BEFORE, AFTER, CDC, TEST-POST-SWAP)
  - backups outside the repository (logical dumps, globals, cold tarball)
affects: [04-03, 04-06, 04-08, 04-09, 04-11]
actuals:
  tokens: 11000
  tasks: 4
  commits: 5
plan_head_before: 1a213709239085aff36409bbe4b4e71b54aa5108
plan_head_after: f9a4f99e617e3a81eac537a1908020117e41f29f
tech-stack:
  added: []
  patterns: [empty-cluster probe on a throwaway container (--network none), rehearsal on a copy of the cold tarball, frozen-writer before/after diff]
key-files:
  created:
    - tests/infra/test_pgvector_bootstrap.py
    - .planning/phases/04-knowledge-foundation/04-SWAP-PRESTOP.json
    - .planning/phases/04-knowledge-foundation/04-SWAP-BEFORE.json
    - .planning/phases/04-knowledge-foundation/04-SWAP-AFTER.json
    - .planning/phases/04-knowledge-foundation/04-SWAP-CDC.json
    - .planning/phases/04-knowledge-foundation/04-TEST-POST-SWAP.txt
    - .planning/phases/04-knowledge-foundation/04-02-SWAP-LOG.md
  modified:
    - infra/docker-compose.yml
    - infra/postgres-init/create-service-databases.sh
    - infra/.env.example
    - scripts/pg_backup.sh
    - tests/infra/test_pg_backup_scripts.py
key-decisions:
  - "D-02 connector and slot state judged as equality with the recorded baseline (all dbz_* slots already lost); the frozen swap diff judges data, roles, extensions and slots only"
  - "Only KNW-01 is marked complete; KNW-02 needs the knowledge service (later plans) and KNW-05 spans the new containers of later plans"
requirements-completed: [KNW-01]
duration: "swap outage window 13 min (17:39:09Z to 17:52:17Z on 2026-12-07); total wall time many hours because the e2e regression run was slowed by the host sleeping on battery"
completed: 2026-12-08
---

# Phase 4 Plan 02: pgvector swap Summary

Postgres now runs `pgvector/pgvector:0.8.7-pg15-trixie` on the existing volume (15.19 to 15.20), `knowledge_db` has `vector` 0.8.7 created by the superuser bootstrap, and a frozen-writer before/after diff shows every v1.0 database intact.

## Commits

| Task | Commit | Content |
|------|--------|---------|
| 1 (tracer) | 258436d | Compose image pin, bootstrap `knowledge` service plus superuser `CREATE EXTENSION vector`, `KNOWLEDGE_DB_PASSWORD`, static/probe/integration tests |
| fix | 8d8d22e | `pg_backup.sh --logical` accepts a header-only dump of an empty database |
| 3 | e816b8a | PRESTOP, BEFORE and AFTER snapshots |
| 4 | 456697c, f9a4f99 | CDC capture, swap log, non-e2e and e2e post-swap outcomes with the flake note |

Task 2 was a decision checkpoint and produced no commit. `04-02-SWAP-LOG.md` holds the full command log with UTC times; the key facts are repeated here.

## Go/no-go

Owner answer, recorded verbatim from the orchestrator's owner_approval block: "continue run the swap". Treated as option `proceed` (full client freeze). The orchestrator stated this satisfies the go/no-go gate. No load test, demo or long job was found running before the first stop.

## Empty-cluster probe (Task 1)

On a throwaway `pgvector/pgvector:0.8.7-pg15-trixie` container (`--network none`, no named volume) the edited bootstrap ran twice, exit 0 both times; vector 0.8.7; role knowledge_svc present; PUBLIC cannot CONNECT to knowledge_db. The probe container was removed. The live server was untouched.

## Swap window (Task 3), 2026-12-07 UTC

- 17:38:35 PRESTOP capture (live): connectors RUNNING with a FAILED task, four `dbz_*` slots `lost`, server 15.19.
- 17:39:09 to 17:39:16 stopped the 20 client services (gateway, identity, organization, provider, patient, scheduling, scheduling-worker, billing, visit, visit-worker, visit-consumer, analytics, analytics-consumer, notification-celery, notification-consumer, notification-temporal-worker, temporal-ui, temporal, connect, grafana); zero client backends remained.
- 17:39:21 BEFORE capture, writers frozen.
- 17:40:15 logical dumps, 17:40:29 CHECKPOINT and clean stop of postgres (log: "database system is shut down"), 17:40:30 cold tarball.
- 17:40:51 to 17:41:30 rehearsal on a copy of the tarball: bootstrap exit 0, diff vs BEFORE intact (15.19 to 15.20 info), vector 0.8.7, zero "collation version" log lines; container and volume removed by exact name.
- 17:41:30 live swap `up -d --no-deps postgres` (healthy after about 8 s, zero collation warnings), then db-init twice (17:41:42, 17:41:44), exit 0 both times. The recreate came before the first live db-init run.
- 17:41:49 AFTER capture; diff vs BEFORE exit 0, "intact", only knowledge_db and knowledge_svc new, server minor change 15.19 to 15.20 reported as info.
- 17:42:01 `tests/infra/test_pgvector_bootstrap.py`: 11 passed, 1 skipped (the probe needs its env variable), all four integration tests passed.
- 17:42:07 restarted the same 20 services with `--no-build --no-deps`; at 17:52:17 all 28 services saved in step 1 were running. `notification-celery` is now healthy (it was unhealthy at 04-01).

## Server version

15.19 (Debian 15.19-1.pgdg13+2, stock postgres:15-trixie) to 15.20 (Debian 15.20-1.pgdg13+1, pgvector image).

## Backups (D-01, D-05)

BACKUP_DIR `/Users/emumba/smarthealth-backups/20261207T174015Z`, mode 700, files mode 600, outside the repository.

| File | Bytes |
|------|-------|
| pgdata.tgz | 177,332,752 |
| globals.sql | 3,437 |
| analytics_db.dump | 753,268 |
| billing_db.dump | 6,200,931 |
| identity_db.dump | 3,139,239 |
| organization_db.dump | 791,567 |
| patient_db.dump | 2,338,922 |
| provider_db.dump | 2,641,768 |
| scheduling_db.dump | 21,673,016 |
| smarthealth.dump | 892 |
| temporal.dump | 2,658,696 |
| temporal_visibility.dump | 121,336 |
| visit_db.dump | 61,111 |
| SHA256SUMS | 1,101 |
| rehearsal-snapshot.json | names and counts only |

A partial earlier directory, `/Users/emumba/smarthealth-backups/20261207T173932Z` (from the first, failed `--logical` attempt, see Deviations), was left in place; nothing was deleted.

## Diffs (Task 3 and Task 4)

| Diff | Result |
|------|--------|
| BEFORE vs AFTER (frozen, `--expect-new-db knowledge_db --expect-new-role knowledge_svc`) | exit 0, intact; 15.19 to 15.20 info |
| 04-SWAP-CDC.json vs 04-BASELINE-DB.json (`--cdc-only`) | exit 0, intact (four slots `lost`, four connectors RUNNING with FAILED task, as recorded in 04-01) |
| 04-SWAP-CDC.json vs 04-SWAP-PRESTOP.json (`--cdc-only`) | exit 0, intact: no pre-existing drift and no swap effect |

CDC was captured at 17:52:34Z, 10 minutes after the restart (the plan asked for 5 minutes).

## Regression counts (Task 4, KNW-05, owner decision 4)

| Section | Baseline failed or errored | Post-swap failed or errored | New ids against the baseline list |
|---------|----------------------------|-----------------------------|-----------------------------------|
| non-e2e | 16 | 15 (15 failed, 2142 passed, 12 skipped, 98 deselected, 29m53s) | 0 (`test_seed_plan.py::test_build_world_...` failed at baseline and passes now) |
| e2e | 58 (28 failed + 30 errors) | 60 (37 failed + 23 errors; 35 passed, 2 skipped, 5 deselected, 36m59s) | 7, all recorded as flakes below |

`compare_test_outcomes.py` on non-e2e: no new failures. On e2e it lists 7 ids and exits 1 until they are recorded as flakes, which they are:

**Flakes (twice-verified):** `tests/e2e/test_phase3_metrics.py::test_http_request_counters_have_no_resets_and_never_decrease[smarthealth-gateway|identity|organization|patient|provider|scheduling|visit]`. In the full run each failed at `assert len(series) == 1` with an empty Prometheus range query for the last 300 seconds. The host was sleeping on battery during the run (`pmset -g log` shows repeated sleep and dark-wake cycles), which leaves a gap in Prometheus scrapes. Each of the 7 passed on two separate single-test re-runs (05:16Z and 05:20Z on 2026-12-08, 7 passed in 4m17s and 7 passed in 4m14s, run under `caffeinate`). `grep` of the whole e2e output finds no collation, extension, vector, InsufficientPrivilege, permission denied or UndefinedTable text, so nothing points at the swap. The other 53 e2e failures and errors are baseline ids (the CDC, heartbeat, booking-event, notification and downstream groups that depend on the already-lost Debezium slots, plus parts of the metrics group); a few baseline ids now pass or changed between FAILED and ERROR, which does not matter to the gate.

Final state check at 05:25Z: all 28 containers running, server 15.20, knowledge_db present, slots and connector states unchanged.

## Rollback commands (D-05)

1. Image back (data intact, the expected path): set the postgres image line in `infra/docker-compose.yml` to `postgres:15-trixie`, then `docker compose -f infra/docker-compose.yml up -d --no-deps postgres`. The volume is untouched. After this, knowledge_db and its role remain in the volume but are unused.
2. Data damaged only: with the stack frozen and postgres stopped, `bash scripts/pg_restore_volume.sh` (dry run prints the sequence) and, only after the owner confirms, `bash scripts/pg_restore_volume.sh --apply --from /Users/emumba/smarthealth-backups/20261207T174015Z/pgdata.tgz --confirm-volume smarthealth_postgres_data`.

## Deviations from Plan

**1. [Rule 1 - Bug] `pg_backup.sh --logical` rejected the empty legacy database**
- **Found during:** Task 3 step 4 (first `--logical` run, 17:39:32Z, Postgres still running).
- **Issue:** the 04-01 script required a non-zero object count, but the legacy `smarthealth` database has no tables, so its valid archive lists only a header.
- **Fix:** verify the archive by its `pg_restore --list` header; two new tests (header-only database accepted, unreadable archive rejected).
- **Files:** scripts/pg_backup.sh, tests/infra/test_pg_backup_scripts.py. **Commit:** 8d8d22e.

**2. [Operational slip, no effect] First `compose stop` call stopped nothing**
- zsh did not word-split the service list and compose answered "no such service" at 17:38:54Z. The call was repeated with the list expanded at 17:39:09Z. No container was affected by the failed call.

**3. [Observation] The e2e run was very slow**
- The host (battery, lid closed) repeatedly slept, freezing Docker and the run, and the load average reached about 21 to 25. `caffeinate -i -w` did not prevent lid-closed sleep; no power setting was changed. This is the only reason for the 7 flakes above. The 5-minute CDC wait was exceeded (10 minutes) for the same reason.

## Auth gates

None.

## Known Stubs

None. Intentional vacuous check: `test_knowledge_package_never_creates_an_extension` passes without checking anything until `services/knowledge` exists (plan 04-06).

## Threat Flags

None. The new surface (knowledge_db, role knowledge_svc) is the one the plan's threat model covers (T-04-07, T-04-08, T-04-09); isolation was proven by the integration tests (provider_svc refused on knowledge_db, knowledge_svc refused on provider_db, extension owned by a superuser).

## Requirements

- KNW-01: complete. Image pinned and running on the existing volume, every database intact (exact frozen diff), `vector` 0.8.7 created at bootstrap as superuser, not by a migration.
- KNW-02: NOT marked. This plan only proves the database side (role, PUBLIC revoked, refusals); the `knowledge` service, its Alembic migrations, JWKS verification and the gateway route come in later plans.
- KNW-05: NOT marked. After the swap the non-e2e section has no new failure and the e2e section has no non-flake new failure against the 04-TEST-BASELINE list, but the requirement also covers the new containers of later plans and the updated connection-budget comment; it is evidenced here and closed at the end of the phase. `tests/libs/test_postgres_registry.py::test_compose_connection_budget` and the infra tests pass (137 passed before the swap, and inside the non-e2e run after it).

## Semgrep status

Passed. `semgrep --config auto infra/postgres-init tests/infra/test_pgvector_bootstrap.py` exit 0, no findings; `semgrep --config auto scripts/pg_backup.sh tests/infra/test_pg_backup_scripts.py` exit 0, no findings. No action needed.

## Risks

Backups live only on this machine (`~/smarthealth-backups`); copy them elsewhere if the volume's data matters beyond this assignment. The Debezium slots remain lost and Connect tasks FAILED (v1.0 carried work, out of scope). Later plans that add containers must re-check the D-08 memory band (04-08).

## Self-Check: PASSED

Created files exist (tests/infra/test_pgvector_bootstrap.py, the five 04-SWAP/TEST artifacts, 04-02-SWAP-LOG.md, this summary); commits 258436d, 8d8d22e, e816b8a, 456697c and f9a4f99 exist on the branch; `docker inspect -f '{{.Config.Image}}' smarthealth-postgres-1` prints `pgvector/pgvector:0.8.7-pg15-trixie`.
