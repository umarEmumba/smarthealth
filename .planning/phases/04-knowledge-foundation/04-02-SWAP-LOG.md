# Phase 4 Plan 02: swap log (partial, e2e regression section pending)

Status: Tasks 1, 2 and 3 complete. Task 4 is partly done: the CDC check and the non-e2e section are
finished, the e2e section is still running and has not produced a result. This file is NOT the plan
SUMMARY; the continuation folds it into 04-02-SUMMARY.md once the e2e section has a result.

## Go/no-go (Task 2)

Owner answer, recorded verbatim from the orchestrator's owner_approval block: "continue run the swap".
Interpreted as option `proceed` (full client freeze). The orchestrator stated this satisfies the
go/no-go gate. No load test, demo or long job was found running (`pgrep` for k6/locust/loadtest/demo
printed nothing before the first stop).

## Task 1 result

Empty-cluster probe on a throwaway `pgvector/pgvector:0.8.7-pg15-trixie` container (`--network none`,
no named volume): bootstrap ran twice, exit 0 both times, vector 0.8.7, role knowledge_svc present,
PUBLIC cannot CONNECT to knowledge_db. Probe container removed (`docker ps -a --filter name=smarthealth-pg-empty-probe` empty).
Live server image was still postgres:15-trixie afterwards. Commit 258436d.

## Command log (UTC, 2026-12-07)

| Time | Step |
|------|------|
| 17:38:30 | `bash scripts/pg_backup.sh --check --dest ~/smarthealth-backups` exit 0 (volume 1,212,097,403 bytes, free 12,420,431,872) |
| 17:38:35 | step 1: PRESTOP capture (live; connectors RUNNING with FAILED task, 4 slots dbz_* all `lost`, server 15.19) |
| 17:38:54 | first `compose stop` attempt: zsh did not word-split the service list, "no such service", NOTHING stopped |
| 17:39:09-17:39:16 | step 2: `docker compose stop -t 60` of the 20 client services (gateway identity organization provider patient scheduling scheduling-worker billing visit visit-worker visit-consumer analytics analytics-consumer notification-celery notification-consumer notification-temporal-worker temporal-ui temporal connect grafana); 0 client backends left |
| 17:39:21 | step 3: BEFORE capture, writers frozen (Connect field `not-running`) |
| 17:39:32 | first `pg_backup.sh --logical` stopped at `smarthealth` ("dump is empty or unreadable"): the legacy database has no tables. Bug in my 04-01 script, fixed in commit 8d8d22e (verify the archive by its header). The partial directory `~/smarthealth-backups/20261207T173932Z` was left in place, nothing deleted |
| 17:40:15-17:40:22 | step 4: `pg_backup.sh --logical` to BACKUP_DIR, exit 0 |
| 17:40:29 | CHECKPOINT; `compose stop -t 120 postgres`; log shows "database system is shut down" (clean fast shutdown) |
| 17:40:30-17:40:44 | `pg_backup.sh --cold` exit 0 |
| 17:40:51-17:41:30 | step 5 rehearsal on a copy of the tarball (volume smarthealth_pgvector_rehearsal, container smarthealth-pg-rehearsal, `--network none`): bootstrap exit 0, diff vs BEFORE with `--expect-new-db knowledge_db --expect-new-role knowledge_svc` exit 0 ("intact", 15.19 to 15.20 info), vector 0.8.7, 0 "collation version" log lines. Container and volume removed by exact name |
| 17:41:30 | step 6: `docker compose up -d --no-deps postgres` (recreate on smarthealth_postgres_data, healthy after about 8 s, 0 collation warnings) |
| 17:41:42, 17:41:44 | `docker compose up --no-deps db-init` twice, exit 0 both times (second run: "extension vector already exists, skipping") |
| 17:41:49 | step 7: AFTER capture and diff vs BEFORE: exit 0, "intact", only knowledge_db and knowledge_svc new, 15.19 to 15.20 |
| 17:42:01 | step 8: `tests/infra/test_pgvector_bootstrap.py` 11 passed, 1 skipped (the probe, needs its env var), all four integration tests passed |
| 17:42:07 | step 9: `up -d --no-build --no-deps` of the same 20 services |
| 17:52:17 | all 28 services from step 1 running again; `notification-celery` is healthy now (it was unhealthy at 04-01) |
| 17:52:34 | Task 4: CDC capture; `--cdc-only` diff vs 04-BASELINE-DB.json exit 0 ("intact"); diff vs 04-SWAP-PRESTOP.json exit 0 ("intact"). Slots all `lost`, connectors RUNNING with FAILED task, identical to the baseline |

The Task 3 precondition ordering holds: the postgres recreate (17:41:30) came before the first live db-init run (17:41:42).

## Backups (outside the repository)

BACKUP_DIR: `/Users/emumba/smarthealth-backups/20261207T174015Z` (mode 700; files mode 600)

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
| rehearsal-snapshot.json | snapshot of the rehearsal copy (names and counts only) |

## Test regression (Task 4)

- non-e2e (`04-TEST-POST-SWAP.txt`): 15 failed, 2142 passed, 12 skipped, 98 deselected in 29m53s. Baseline list has 16 failures; all 15 current failures are in the baseline list, none new. `tests/loadtest/test_seed_plan.py::test_build_world_creates_clinic_providers_patients_and_a_collision_free_plan` failed at baseline and passes now.
- e2e: NOT FINISHED. The run (`SMARTHEALTH_E2E_REQUIRE_STACK=1 OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/e2e -m e2e -q -rfE -p no:cacheprovider`, started about 18:23Z, pid 95153) had 40 results after more than 4 hours of wall time. Result letters so far: `F.FEEEEEFFFEEEEE.FFFFFF.....s.FFs..FFFFFF`, which is test_phase3_metrics.py at the `test_http_request_counters_...` parametrised tests; these and the earlier F/E entries fall in the baseline failure groups (metrics 6, analytics 3, heartbeat 4, phase2/booking-event errors), but no comparison has been made.
- Cause of the slowness: the host (battery power, lid closed) keeps entering sleep and dark-wake cycles (`pmset -g log`), which freezes Docker and the test run; `caffeinate -i -w 95153` does not prevent lid-closed sleep. Load average was also about 21 to 25 (Kafka container about 76 % CPU, `duetexpertd`). No test was hung and no container was down (28 running).
- Raw output of both sections is in the executor scratchpad, which is session-local: `.../scratchpad/nonE2E.out` and `.../scratchpad/e2e.out` (the e2e file is still being written; `tests.done` appears when the script ends).

## Rollback (D-05)

1. Image back (data intact, expected path): set the postgres image line in `infra/docker-compose.yml` to `postgres:15-trixie`, then `docker compose -f infra/docker-compose.yml up -d --no-deps postgres`. The volume is untouched.
2. Data damaged only: with the stack frozen and postgres stopped, `bash scripts/pg_restore_volume.sh` (dry run prints the sequence) and, only after the owner confirms, `bash scripts/pg_restore_volume.sh --apply --from /Users/emumba/smarthealth-backups/20261207T174015Z/pgdata.tgz --confirm-volume smarthealth_postgres_data`.

## Semgrep status

Passed. `semgrep --config auto infra/postgres-init tests/infra/test_pgvector_bootstrap.py` exit 0, no findings; `semgrep --config auto scripts/pg_backup.sh tests/infra/test_pg_backup_scripts.py` exit 0, no findings. No action needed.
