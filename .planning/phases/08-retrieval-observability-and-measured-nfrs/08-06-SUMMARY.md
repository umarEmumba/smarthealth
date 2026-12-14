---
phase: 08-retrieval-observability-and-measured-nfrs
plan: 06
subsystem: knowledge retrieval live proof (RET-08 scoped answers through the gateway)
tags: [e2e, live, ret-08, scope, identity, temporal-schedules]
requires:
  - phase: 08-retrieval-observability-and-measured-nfrs
    provides: "08-04 RET-08 test (tests/e2e/test_knowledge_ingest.py, -k scoped_answers); 08-05 stack state"
provides:
  - "08-RET08-RUN.json: owner answer, credential source, one live run, cited ids, CLI timing, generations count, account clean-up, Schedule state, secret scan"
  - "Roadmap Phase 8 criterion 4 (RET-08) shown on the live Compose stack"
affects: [08-07, 08-09]

actuals:
  tokens: 3500
  tasks: 3
  commits: 2

plan_head_before: 4503fb9fb965e9872d582be1f02dc2554a633b62
plan_head_after: 4987ca427ccd6cac0d157cd7e2955393ee3430a3

tech-stack:
  added: []
  patterns:
    - "Throwaway admin held only in one driver process environment, created by insert_admin_user, removed by an EXIT trap with a pre-delete row and remaining-count line; the driver holds commands only"

key-files:
  created:
    - .planning/phases/08-retrieval-observability-and-measured-nfrs/08-RET08-RUN.json
  modified: []

key-decisions:
  - "Owner chose go-create (A2 throwaway admin, B2 two test-created accounts); item D (fresh logical backup) was not approved, so scripts/pg_backup.sh was not run and the record says so."

requirements-completed: [RET-08]

status: complete
---

# Phase 8 Plan 06: Live RET-08 run Summary

**RET-08 passed on the live stack on the first run: a front_desk user with the clinic-b claim got cited answers that include both staff documents, and a patient user was cited no restricted document and received no chunk whose fingerprint belongs to one. The stack was left as found: both Schedules unpaused, all three accounts this plan created are gone (0 rows each).**

## Outcome

- Task 0 (owner decision): answered by the owner, `go-create`, on 2026-12-14 (owner Umar Hanif Khan). Recorded in `08-RET08-RUN.json` `owner_answer` before the test ran. Item D (fresh logical backup) was not approved and was not run.
- Task 1 (tracer): `-k scoped_answers` run once, passed. No re-run was needed (the staff positive control did not miss, so the D-16 note stays a note).
- Task 2: post-run state verified and the record completed.

Verbatim from the run (pytest: `1 passed, 3 deselected in 18.76s`):

```
cli_run_seconds=14.6
ret08 staff_hits=20 staff_restricted_cited=['clinic-b-front-desk-procedures', 'staff-escalation-refund-procedure'] public_hits=40 public_restricted_cited=0 public_abstained=2
```

- The CLI ran a full corpus ingest in `knowledge-worker` (not reused). Read-only count of `generations` created after the run started (knowledge_db clock baseline 2026-12-14 07:14:39+00): **0** for every source_kind and status, the expected result on an unchanged corpus, so nothing in knowledge_db changed and no rollback is needed.
- Staff queries (golden ids `filt-003`, `filt-005`) cited both expected staff documents; the test's own assertions also held for no clinic-a and no admin document, and for the restricted-fingerprint comparator (a staff hit matched a restricted chunk fingerprint, so the public absence is not vacuous). Public queries (`filt-003`, `filt-005`, `exact-005`, `filt-007`) cited 0 restricted documents, 0 restricted fingerprints, and no clinic-a document. Two of the four public queries abstained.
- Both Schedules were paused by the module fixture for the run and unpaused by its teardown; describes before and after show `paused=False` for both. Only the state note text differs ("e2e burst (done)" before, "phase 5 ingest e2e (done)" after), written by the fixture. No post-run unpause was needed.
- Accounts (all `remaining = 0`, confirmed by a separate read-only count by email after the run, plus a pattern count of 0 for `phase8-ret08-%` and `e2e-ret08-%`):
  - throwaway admin `phase8-ret08-throwaway-034b8160@example.com`, created 07:14:39Z, deleted by the EXIT trap at 07:15:01.78Z (pre-delete row: id 1a93e9f8-d68b-4c01-83be-f5dfbd7839dd, role admin);
  - `e2e-ret08-staff-a0df1b4c38e2@example.com` (front_desk, clinic-b), deleted by the test's finally block;
  - `e2e-ret08-public-41be318d73eb@example.com` (patient, clinic-b), deleted by the test's finally block.
  Rollback of the deletes, if ever wanted: recreate the same role and clinic claim through POST /api/auth/admin/users or `insert_admin_user`; they were throwaway accounts, so nothing is restored.
- Secret scan: the record contains no `password` or `token` string, no golden query text, and the driver log grep for the generated admin password in the pytest log returned 0. No credential was written to disk or printed; the driver script and logs (session scratchpad, outside the repository) hold commands and ids only.

## Task Commits

1. Task 1 (tracer), live run and record: `a7d40d3`
2. Task 2, post-run state and clean-up record: `4987ca4`

## Live interactions (every one)

- **identity_db:** 3 INSERT and 3 DELETE (the throwaway admin via `insert_admin_user` and its EXIT-trap `_delete_admin`; the two RET-08 accounts through `POST /api/auth/admin/users` and the test's finally-delete); SELECTs of the rows before delete and read-only counts by email after. One Mongo audit entry per gateway account creation (two) remains, not deleted, as in 07-09.
- **Gateway (localhost:8000):** one health check, logins (admin, staff, public), `seed_catalog` calls (created 0 entities), 2 `POST /api/auth/admin/users`, 6 `POST /api/knowledge/search` (2 staff, 4 public).
- **Temporal (localhost:7233):** pause and unpause of `knowledge-catalog-sync-drain` and `knowledge-catalog-sync-full` by the module fixture, a wait for an open ingest run to close; my own read-only `describe` of both Schedules before and after.
- **Worker container:** one full corpus CLI run (`python -m services.knowledge.ingest_cli` in `knowledge-worker`), 14.6 s.
- **knowledge_db / organization_db:** read-only SELECTs (`now()`, generations count and ids since start, active chunks and clinic id as the test does).
- **Not touched:** `scripts/pg_backup.sh` (item D not approved), any container or Compose state, any other test or suite, Kafka, Prometheus, Jaeger.
- **Leftovers outside the repository:** the driver, two helper scripts and logs in the session scratchpad `phase8-0806/` (commands and ids only, no secret).

## Deviations from Plan

None - plan executed as written. (Compose commands were given `-f infra/docker-compose.yml`, the file the test itself uses.)

## Known Stubs

None.

## Threat Flags

None. T-08-22: no scope leak, the assertions on ids and fingerprints held. T-08-23: all three created accounts deleted with 0-row checks. T-08-24: the throwaway password lived only in the driver process; secret scan clean. T-08-25: both Schedules described unpaused after the run.

## Findings for the owner

1. No staff positive-control miss was observed on this run (single sample); the live ANN recall question (D-16) was not exercised and stays an owner decision.
2. Item D was not approved, so there is no fresh restore point; as the CLI run created 0 generations, nothing needed restoring.

## Self-Check: PASSED

- `08-RET08-RUN.json` exists; both plan verify commands print `ok`.
- Commits found: `a7d40d3`, `4987ca4`.
