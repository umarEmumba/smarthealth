---
phase: 04-knowledge-foundation
verified: 2026-12-08T14:00:00Z
status: passed
score: 5/5 must-haves verified (4 verified outright, 1 PASSED by owner override: KNW-05 as "no worse than baseline")
covered_files:
  - .planning/phases/04-knowledge-foundation/04-01-PLAN.md
  - .planning/phases/04-knowledge-foundation/04-01-SUMMARY.md
  - .planning/phases/04-knowledge-foundation/04-02-PLAN.md
  - .planning/phases/04-knowledge-foundation/04-02-SUMMARY.md
  - .planning/phases/04-knowledge-foundation/04-03-PLAN.md
  - .planning/phases/04-knowledge-foundation/04-03-SUMMARY.md
  - .planning/phases/04-knowledge-foundation/04-04-PLAN.md
  - .planning/phases/04-knowledge-foundation/04-04-SUMMARY.md
  - .planning/phases/04-knowledge-foundation/04-05-PLAN.md
  - .planning/phases/04-knowledge-foundation/04-05-SUMMARY.md
  - .planning/phases/04-knowledge-foundation/04-06-PLAN.md
  - .planning/phases/04-knowledge-foundation/04-06-SUMMARY.md
  - .planning/phases/04-knowledge-foundation/04-07-PLAN.md
  - .planning/phases/04-knowledge-foundation/04-07-SUMMARY.md
  - .planning/phases/04-knowledge-foundation/04-08-PLAN.md
  - .planning/phases/04-knowledge-foundation/04-08-SUMMARY.md
  - .planning/phases/04-knowledge-foundation/04-09-PLAN.md
  - .planning/phases/04-knowledge-foundation/04-09-SUMMARY.md
  - .planning/phases/04-knowledge-foundation/04-10-PLAN.md
  - .planning/phases/04-knowledge-foundation/04-10-SUMMARY.md
  - .planning/phases/04-knowledge-foundation/04-11-PLAN.md
  - .planning/phases/04-knowledge-foundation/04-11-SUMMARY.md
  - infra/docker-compose.yml
  - infra/postgres-init/create-service-databases.sh
  - libs/embedding.py
  - services/embedder/app.py
  - services/knowledge/api/status.py
  - services/knowledge/app.py
  - services/knowledge/catalog_client.py
  - services/knowledge/config.py
  - services/organization/api/internal.py
  - services/provider/api/internal.py
covered_digest: "v2:sha256:712398472bd4641416232ba97a0fc762454b2bed80e7c0523e860f413c465f03"
behavior_unverified: 0
overrides_applied: 1
overrides:
  - must_have: "The existing test suite passes after the image swap and the new containers (ROADMAP SC5 / KNW-05), read as 'green'"
    reason: "Accepted as 'no worse than baseline': no test fails now that did not already fail at the start of Phase 4. The v1.0 e2e suite is red at 54 ids because the four Phase 3 Debezium replication slots were already lost before Phase 4 began; tracked as a Phase 3 carry-over."
    accepted_by: "project owner (real user), decision 'accept-baseline', given in the live session on 2026-12-08 and relayed to the verifier by the orchestrating agent; recorded in .planning/REQUIREMENTS.md and 04-11-SUMMARY.md"
    accepted_at: "2026-12-08"
re_verification:
  previous_status: human_needed (KNW-05 acceptance pending; the previous file was hand-edited to passed without a digest)
  previous_score: 4/5 verified, 1 partial
  gaps_closed:
    - "KNW-05 owner decision obtained (accept-baseline)"
  gaps_remaining: []
  regressions: []
gaps: []
---

# Phase 4: Knowledge Foundation Verification Report

**Phase Goal:** The platform runs a pgvector-enabled Postgres with every existing database intact and a new authenticated `knowledge` service on its own `knowledge_db`. A local, memory-capped embedder serves vectors, with its cost on this machine measured. The knowledge service can read catalog data only through guarded export routes. The whole existing test suite stays green.
**Verified:** 2026-12-08
**Status:** passed
**Re-verification:** Yes. The previous report was stale (covered files changed) and carried an unsigned hand edit of status and score. This one is regenerated with a real digest.

## Verdict in plain terms

KNW-01 to KNW-04 are met and were confirmed against the live stack and recorded test results. KNW-05 is met only as "no worse than baseline". It is not met as "the suite is green", and this report does not claim it is. The owner explicitly accepted the weaker reading, and the acceptance is written into REQUIREMENTS.md and 04-11-SUMMARY.md. That acceptance is what turns the status to `passed`; without it the status would be `human_needed`. The unresolved cause (Debezium slots lost) remains open work outside this phase.

## What changed since the previous run, and checks on it

- Source files under `services/`, `infra/`, `libs/`, `tests/` have no uncommitted changes (`git status`), and the last commit touching them is `095c756` (the MiniLM switch), already covered by the earlier run. Only planning documents changed: `REQUIREMENTS.md` and `04-11-SUMMARY.md`.
- `REQUIREMENTS.md` line 18 (KNW-05): checked by diff. It keeps the original requirement text and appends an italic note: accepted 2026-12-08 as "no worse than baseline", the e2e suite is red at 54 ids because the Phase 3 Debezium slots are lost, tracked as a Phase 3 carry-over, owner decision "accept-baseline". Accurate; it no longer implies a green suite. The traceability row still says `Complete`, which is consistent with an accepted requirement.
- `04-11-SUMMARY.md` KNW-05 bullet: checked by diff. It now opens with "complete, accepted as 'no worse than baseline'", states "the suite is not green", gives 54 e2e ids and the Debezium cause, then repeats the no-new-failure result. Accurate and consistent with the numbers in the baseline and final files. The note I wrote earlier ("04-11-SUMMARY says KNW-05 complete" overstates) is resolved.
- One limit on what I can attest: I cannot independently observe the owner's answer; I rely on the orchestrator's statement and on the two files above now carrying it.

## Goal Achievement: Observable Truths (ROADMAP Success Criteria)

| # | Truth | Status | Evidence |
|---|---|---|---|
| 1 | pgvector image on existing volume, all v1.0 DBs intact, `knowledge_db` has `vector` created by bootstrap as superuser | VERIFIED | Live now: `smarthealth-postgres-1` runs `pgvector/pgvector:0.8.7-pg15-trixie`; `knowledge_db` has `vector 0.8.7`; extension created at `infra/postgres-init/create-service-databases.sh` (superuser bootstrap). Recorded `04-SWAP-BEFORE.json` vs `04-SWAP-AFTER.json`: table sets of the 12 pre-existing DBs equal, only `knowledge_db` added (checked in the earlier run; files unchanged). |
| 2 | Gateway 401 without token, JWKS-verified JWT succeeds, healthy, own Alembic under own role, other roles refused | VERIFIED | Live now: `GET localhost:8000/api/knowledge/status` returns 401; `alembic_version = knowledge_0001`; container healthy. Role isolation (CONNECT false for the 10 other roles, owner `knowledge_svc`) confirmed in the earlier run and the `tests/knowledge` isolation tests; I did not re-run DB-writing tests. The valid-JWT success path was not exercised by me live; it is covered by `tests/e2e/test_knowledge_stack.py`, recorded as 7/7 passing in 04-11. |
| 3 | Embedder returns 384-dim vectors, no runtime network need, memory limit and thread caps, measurements and fallback recorded | VERIFIED (note) | Live now: `smarthealth-embedder-1` healthy, mem 805306368 (768 MiB) = swap, OOMKilled false, 0 restarts. Earlier run: 384-float `/embed` response, thread caps and offline flags, no host port. `04-EMBEDDER-BENCH.json` holds peak RSS, throughput and p50/p95 for both models; fallback is the measured MiniLM model (now selected, owner-confirmed D-07) plus the D-08 in-process topology note. Note: the container is not egress-blocked; "no network" is proven as "needs none" (`--network none` selfcheck), matching D-06 wording. |
| 4 | Catalog export routes guarded (401 / 403), no Patient client, enforced by a test | VERIFIED | Routes in `services/provider/api/internal.py` and `services/organization/api/internal.py` behind `require_internal_caller` with `allowed_services={"knowledge"}`. Caller matrix and `tests/knowledge/test_no_patient_client.py` passed in the earlier run; source unchanged since. |
| 5 | Existing suite passes, including connection-budget test and Prometheus config test | PASSED (override) | Not green: owner accepted "no worse than baseline". Re-run today (read-only comparison of recorded files): `python3 scripts/compare_test_outcomes.py 04-TEST-BASELINE.txt 04-TEST-FINAL.txt` prints "no new failures", exit 0 (the script fails closed on missing sections). Budget and Prometheus tests passed in the earlier run (`TOTAL 251 of 297`, matching the Compose comment). Baseline e2e red 58 ids, final 54 ids. Live now: all four `dbz_*` slots (`dbz_patient`, `dbz_provider`, `dbz_visit`, `dbz_scheduling`) are `active=f, wal_status=lost`, the stated root cause. |

**Score:** 5/5 (4 verified, 1 PASSED by override).

## Requirements Coverage

| Requirement | Status | Evidence |
|---|---|---|
| KNW-01 | SATISFIED | live image, extension, DB diff |
| KNW-02 | SATISFIED | live 401, Alembic head, role isolation |
| KNW-03 | SATISFIED | live embedder limits, benchmark JSON, fallback recorded |
| KNW-04 | SATISFIED | guarded exports, 401/403 matrix, no-Patient test |
| KNW-05 | SATISFIED as accepted deviation | owner "accept-baseline"; recorded in REQUIREMENTS.md and 04-11-SUMMARY.md |

No orphaned requirement IDs: all five IDs are claimed by plans; ING-xx and later map to Phases 5 and onward.

## Anti-Patterns

No TBD/FIXME/XXX in `services/knowledge`, `services/embedder`, `libs/embedding.py`, `tests/knowledge`, `tests/embedder` (earlier scan; sources unchanged).

## Warnings carried forward (non-blocking)

| Item | Severity | Note |
|---|---|---|
| Six minor code-review follow-ups unfixed | Warning | Recorded in `04-SECURITY-GATE.json`; e.g. per-request `get_logger("embedder")`. None touches a requirement or the security posture. |
| Code review covered 32 of 70 files | Warning | Verdict APPROVED; reviewer read all production and infra files, the unread 38 are tests and scripts. Do not cite the gate as a full review. |
| gunicorn "Control server error: Permission denied '/home/knowledge'" | Warning | Non-fatal log noise; container healthy, 0 restarts. |
| Embedder egress not blocked | Warning | Hardening step only (internal network); consistent with D-06 wording. |
| `04-VALIDATION.md` still `status: draft`, `nyquist_compliant: false` | Warning | Validation sign-off never finalized. |
| e2e suite red (54 ids), Debezium slots lost | Warning | Accepted for Phase 4, but still open. The STATE.md deferred list mentions "slot invalidation" (IN-06) and the NFR gaps, but I found no line that names the 54-id red e2e suite or the four lost slots as a carry-over; suggest adding one so the acceptance has a tracked follow-up. |
| ROADMAP line 43 still shows Phase 4 as `[ ]`; STATE progress shows 0 percent | Info | Closed at phase transition by the orchestrator. |
| `tests/embedder/test_model.py` fastembed test skipped on host | Info | Covered by in-container selfcheck and live `/embed`. |

## Side effects of my verification

Read-only: docker inspect, `psql` SELECTs, one gateway GET, git status and diffs, the comparison script over recorded files. I ran no test that writes to the databases, and stopped, restarted and modified no container or source file. (The earlier run's catalog tests did insert synthetic clinic/department/provider rows into live databases; they were not repeated.)

## Human Verification Required

None open. The single earlier item (KNW-05 acceptance) is resolved by the owner's "accept-baseline" decision.

---

_Verified: 2026-12-08_
_Verifier: Claude (gsd-verifier)_
