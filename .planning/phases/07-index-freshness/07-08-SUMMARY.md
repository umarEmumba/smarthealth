---
phase: 07-index-freshness
plan: 08
subsystem: knowledge-service / live index measurement
tags: [pgvector, hnsw, retention, purge, recall, od-7-1, skip-purge]
requires:
  - phase: 07-index-freshness
    provides: "07-03 purge/restore tools, BEFORE records and OD-7-1 b-and-c; 07-07 live rollout of the keep-0 rule and the pre-roll archive"
provides:
  - "07-PURGE.json: recorded skip-purge decision, dry run (0 retired catalog rows), active counts before and after, index validity"
  - "07-DIAGNOSTIC-AFTER.json and 07-RECALL-AFTER.json next to the 07-03 BEFORE files"
affects: [07-09, 07-10]

actuals:
  tokens: 14000
  tasks: 1
  commits: 1

plan_head_before: 45a7298276422004d7407f16b9d22d97ebdab91f
plan_head_after: 986e4b6

tech-stack:
  added: []
  patterns:
    - "Read-only live measurement: TEMP tables rolled back (recall script), throwaway eval_<hex> schema created and dropped (Phase 6 diagnostic), SELECT-only counts"

key-files:
  created:
    - .planning/phases/07-index-freshness/07-PURGE.json
    - .planning/phases/07-index-freshness/07-DIAGNOSTIC-AFTER.json
    - .planning/phases/07-index-freshness/07-RECALL-AFTER.json
  modified: []

key-decisions:
  - "Owner chose skip-purge at Task 0 (2026-12-13, umar.hanif@emumba.com): the purge was not needed because the keep-0 rule already pruned the retired catalog generations at the 07-07 rollout; AFTER state recorded read-only"
  - "No VACUUM, REINDEX, purge or restore was run; no new backup was taken because nothing was deleted"
  - "Gateway search smoke (plan must-have) left unperformed rather than minting a persistent admin account; the permission system denied the insert and no workaround was attempted"

requirements-completed: [FRESH-01]

coverage:
  - id: D1
    description: "Skip-purge decision and the zero-row dry run are on record; no purge, VACUUM, REINDEX or restore ran"
    requirement: "FRESH-01"
    verification:
      - kind: other
        ref: "purge-retired-catalog dry run (exit 0): generations 0, chunks 0, by_source {}; 07-PURGE.json go false"
        status: pass
    human_judgment: false
  - id: D2
    description: "AFTER live diagnostic and recall are recorded next to the BEFORE files and compared with no threshold claimed"
    requirement: "FRESH-01"
    verification:
      - kind: other
        ref: "07-DIAGNOSTIC-AFTER.json and 07-RECALL-AFTER.json parse as JSON; numbers compared below"
        status: pass
    human_judgment: true
    rationale: "Whether 0.6312 / 0.614 is acceptable, and whether the remaining document twins or a REINDEX should be pursued, is an owner judgment"
  - id: D3
    description: "A search through the gateway answers 200 with results"
    requirement: "FRESH-01"
    verification: []
    human_judgment: true
    rationale: "Not performed: needs an admin login, and creating one was denied by the permission system. Only /health 200 and an unauthenticated search 401 were observed"

duration: about 15 min
completed: 2026-12-13
status: complete
---

# Phase 7 Plan 08: Skip-purge decision and AFTER recall record Summary

**The owner chose skip-purge because the keep-0 rule already pruned all 31,822 retired catalog chunks at the 07-07 rollout; nothing was deleted, and the read-only AFTER measurements show HNSW recall at 10 over all rows rising from 0.4987 to 0.6312 and the live ANN-vs-exact overlap from 0.4512 to 0.614 (active-only recall 0.7275 to 0.7075). The gateway 200-search must-have is unmet.**

## Task 0: owner decision (checkpoint resolved by the orchestrator)

- **07-03 option:** OD-7-1 `b-and-c` (the condition for a purge at all).
- **What was shown:** the read-only `purge-retired-catalog` dry run reported 0 generations, 0 chunks, `by_source {}`; the 07-03 archive in 07-ROLLOUT.json holds the pre-roll 3 generations / 31,822 chunks.
- **Answer:** "Skip purge, record AFTER state". **Owner:** umar.hanif@emumba.com. **Date:** 2026-12-13.
- I re-ran the dry run at the start of this plan and again before the commit: both exit 0 with 0 generations and 0 chunks.
- **No new backup, manifest or archive was taken**, because nothing was deleted. Rollback for the earlier keep-0 prune remains the 07-07 logical backup (`/Users/emumba/smarthealth-backups/phase7-07-07-20261213T174851Z`) and the 07-07 pre-roll archive (`/Users/emumba/smarthealth-backups/phase7-07-07-pre-roll-archive.jsonl.gz`, SHA-256 `417f2fbaae6c4ee566dd8aec6a75776ffc7c704e25285b1217fe9152f1602478`, restore dry run archive_ok true in 07-07). The command is `.venv/bin/python -m services.knowledge.maintenance restore-purged-catalog --archive <that path> --apply`, run only if the owner asks.

## Plan must_haves: satisfied, not applicable, or unmet

| # | Must-have (shortened) | Status |
|---|-----------------------|--------|
| 1 | Purge runs only on b-and-c and an owner go | Not applicable by owner decision (go false recorded in 07-PURGE.json) |
| 2 | Fresh backup and manifest before the purge | Not applicable: no purge, nothing deleted |
| 3 | `--archive` and restore dry run right after the purge | Not applicable: no purge. The 07-07 archive's restore dry run was verified in 07-07 and not re-run here |
| 4 | No retired catalog generation remains; active counts equal before and after | Retired catalog is 0 (satisfied, but by the 07-07 keep-0 prune, not by a purge). Active **document** counts equal (13 / 244). Active **catalog** counts are NOT equal to 07-RETIRED-BEFORE.json: they rose, explained below |
| 5 | VACUUM (ANALYZE) and REINDEX completed, index valid | Not applicable (owner: no VACUUM or REINDEX). Index validity checked read-only: `ix_chunks_embedding_hnsw` indisvalid true, indisready true |
| 6 | A gateway search answers 200 with results | **Unmet** (see below) |
| 7 | AFTER diagnostic and recall recorded and compared, no threshold | Satisfied |
| Prohibition | No active, building or document generation deleted | Held trivially: this plan deleted nothing |

The plan's three automated checks were adapted: the 07-PURGE.json assertion passes on the `go is False` branch, the dry run returns zero (this one is meaningful on the skip path too), and the restore-dry-run check exits through the `go is False` branch.

## Active versus retired counts (SELECT only, alembic knowledge_0003)

| Source | Active BEFORE (07-RETIRED-BEFORE) | Active now | Retired BEFORE | Retired now |
|--------|-----------------------------------|------------|----------------|-------------|
| catalog clinics | 13,974 | 14,693 | 13,318 | 0 |
| catalog departments | 9,602 | 10,066 | 9,190 | 0 |
| catalog providers | 9,691 | 10,157 | 9,314 | 0 |
| catalog total | 3 gen / 33,267 | 3 gen / 34,916 | 3 gen / 31,822 | 0 |
| document total | 13 gen / 244 | 13 gen / 244 | 13 gen / 244 | 13 gen / 244 |

The catalog active growth (+719, +464, +466 chunks) is the 07-07 tracer drain round re-ingesting all three catalog sources after live Provider and Organization data had changed (07-07 finding 2). Each activation created a new active generation and pruned its predecessor. It is not a purge effect. The 13 retired document generations (244 chunks) are intentionally kept (RETIRED_KEEP document 1); they are about 0.7 percent of the 35,404 rows but, because there are only 244 document active chunks, they are half of the document rows.

## BEFORE versus AFTER (read only, no threshold claimed)

| Measure | BEFORE (07-03, 17:14Z) | AFTER (this plan) |
|---------|------------------------|-------------------|
| Recall@10, all rows in the graph | 0.4987 | 0.6312 |
| Recall@10, active rows only | 0.7275 | 0.7075 |
| Gap (active-only minus all rows) | 0.2288 | 0.0763 |
| Catalog all rows / active only | 0.72 / 0.685 | 0.745 / 0.6975 |
| Document all rows / active only | 0.2775 / 0.77 | 0.5175 / 0.7175 |
| Rows in the copy (all / active) | 65,577 / 33,511 | 35,404 / 35,160 |
| Live diagnostic ANN versus exact overlap@10, mean | 0.4512 | 0.614 |
| Live diagnostic short ANN results / fallback needed | 1 / 1 | 0 / 0 |
| Scratch-schema ANN vs exact overlap@10 (mean, min) | 1.0, 1.0 | 1.0, 1.0 |
| Golden-set verdict, abstain figures, retrieval metrics | passed | passed, identical in the figures I compared (abstain, verdict) |

Plain reading:

- What improved: the recall over all rows (+0.1325), the gap between all rows and active-only (0.2288 to 0.0763), the live overlap (+0.1628) and short ANN results and fallbacks (1 and 1 to 0 and 0).
- What did not improve: **active-only recall went down** (0.7275 to 0.7075), and live overlap at 0.614 is still far from 1.0. I did not establish why. Candidates (unverified): the remaining 244 retired document rows (half of the document rows) explain the document all-rows figure of 0.5175; the recall script draws seeded query-by-example vectors from the current rows, so BEFORE and AFTER use different query vectors, and 0.7275 versus 0.7075 on 80 queries is probably within that sampling noise but I did not measure the noise; the script builds fresh TEMP indexes, so it measures the data shape, not the live index's graph (research A5).
- The scratch-schema ANN check (1.0) and the golden-set figures are independent of the live graph and did not move, so they are not evidence either way.

## VACUUM and REINDEX: not run, owner decides

Read-only evidence: `chunks` n_dead_tup 0, last autovacuum 2026-12-13 17:56:25Z (after the 17:53 tracer activation), last autoanalyze 17:56:26Z, HNSW index 77 MB and valid. AFTER recall is not degraded relative to BEFORE, so I do not see a measured reason to run either. A REINDEX CONCURRENTLY would rebuild the live graph from the current rows and might raise the live overlap further, but that is a hypothesis I did not test (the recall script builds its own indexes). If the owner wants it, it is a separate, owner-approved step (`purge-retired-catalog` is not needed for it).

## Unmet: gateway search returning 200

I tried to obtain an admin token the way the Phase 6 e2e tests do (`tests/conftest.py insert_admin_user`), which inserts a persistent admin account into identity_db. The permission system denied that action before the script ran, so **nothing was written to identity_db**. I did not look for another way around it. Observed instead: gateway `/health` 200 and an unauthenticated `POST /api/knowledge/search` 401 (route reachable, auth enforced); the live diagnostic ran its searches against the knowledge service (not the gateway) with outcome served, mode ann. To close the gate the owner can either supply an existing admin login for a one-off search, or approve creating a throwaway admin account (the e2e convention never cleans these up), or accept the e2e suite's own search tests. This is also recorded in 07-PURGE.json (`search_smoke_status` null with a note), and the plan's own verify assertion passes only because `go` is false.

## Live interactions (every one)

- **knowledge_db, read only:** `purge-retired-catalog` dry run (twice); `psql` SELECTs for generation and chunk counts per source, `pg_index` validity and size, `pg_stat_user_tables` dead tuples and vacuum times, `alembic_version`, and a `pg_namespace` count of `eval_%` schemas (0 remaining).
- **knowledge_db, write then drop (by design):** `evaluate --live-diagnostic` creates and drops one throwaway `eval_<hex>` schema, as in 07-03; the live `public` tables are only read.
- **knowledge_db, TEMP tables rolled back:** `scripts/hnsw_retired_recall.py` (two TEMP tables and two TEMP HNSW indexes inside a transaction that is rolled back; no chunk text or id read).
- **Gateway (localhost:8000):** `GET /health`, one unauthenticated `POST /api/knowledge/search` (401).
- **Not touched:** purge `--apply`, VACUUM, REINDEX, restore `--apply`, identity_db, Kafka, Temporal, Docker state, any container. Throwaway files in `/tmp/07-08/` (raw outputs and the unused smoke script), outside the repository.

## Deviations from Plan

- **[Not Rule 1-4] Skip path instead of go path.** Task 1 ran as "record the skip and the AFTER state" per the owner decision; backup, purge, restore dry run, VACUUM and REINDEX were not run by design.
- **[Rule 3, gap not fixed] Gateway smoke search blocked.** The only available token route was denied by the permission system; recorded as unmet above rather than worked around.
- **Verification adapted:** the plan's "dry run finds zero after a go" check was run on the skip path and passes meaningfully; the other two checks pass through their no-purge branches.
- **Files:** 07-PURGE.json carries the Artifacts-table keys with `result`, `backup_dir`, `manifest_path`, `archive_path`, `restore_check` and `search_smoke_status` null for the skip path.

## Known Stubs

None.

## Threat Flags

None new. T-07-30 and T-07-32 were not exercised (no purge, no new backup, manifest or archive). T-07-31: no VACUUM or REINDEX ran, so no maintenance load was added. Note for the owner: the 07-07 backup and pre-roll archive still hold the full dataset and catalog text and vectors under `/Users/emumba/smarthealth-backups/`; retention and access for that directory are for the control owner to decide, and this summary does not assert any control is in place.

## Next Phase Readiness

07-09 can proceed: the live store holds no retired catalog rows, the index is valid, and BEFORE and AFTER records exist. 07-09's end-to-end freshness assertion will itself need an authenticated gateway call, so the token question above will recur there.

## Self-Check: PASSED

07-PURGE.json, 07-DIAGNOSTIC-AFTER.json and 07-RECALL-AFTER.json exist and parse as JSON; commit `986e4b6` exists in `git log`.
