---
phase: 07-index-freshness
plan: 03
subsystem: knowledge-service / chunk store retention
tags: [pgvector, hnsw, retention, purge, archive, restore, recall, od-7-1]

requires:
  - phase: 05-ingestion
    provides: "generations and chunks store, activate_generation, prune_retired (D-25)"
  - phase: 06-retrieval
    provides: "evaluate --live-diagnostic, scoped search"
provides:
  - "RETIRED_KEEP = {document: 1, catalog: 0} and prune_retired(session, source, *, keep=None)"
  - "python -m services.knowledge.maintenance: purge-retired-catalog, archive-retired-catalog, restore-purged-catalog"
  - "scripts/hnsw_retired_recall.py (research Q4 measurement, TEMP tables only)"
  - "Live BEFORE records at alembic head knowledge_0002: 07-DIAGNOSTIC-BEFORE.json, 07-RECALL-BEFORE.json, 07-RETIRED-BEFORE.json"
affects: [07-07, 07-08, 07-09]

actuals:
  tokens: 26000
  tasks: 3
  commits: 3

plan_head_before: 730a4fbb622c7e2163e53cf7417af71b66d04529
plan_head_after: ce933b1aaced795c94b9197e04b885c5a5d17846

tech-stack:
  added: []
  patterns:
    - "Destructive maintenance is archive-first: the archive (gzip JSON lines, 0600, SHA-256 trailer) is renamed into place before the delete runs, and a restore command is the tested rollback"
    - "Delete restricted to the ids it just locked and archived, plus the fixed predicate; invariant counts of every other row compared before and after in the same transaction"
    - "Read-only live measurement through TEMP tables inside a rolled-back transaction"

key-files:
  created:
    - services/knowledge/maintenance.py
    - scripts/hnsw_retired_recall.py
    - tests/knowledge/test_maintenance.py
    - tests/knowledge/test_recall_script.py
    - .planning/phases/07-index-freshness/07-03-OD-7-1-DECISION.md
    - .planning/phases/07-index-freshness/07-DIAGNOSTIC-BEFORE.json
    - .planning/phases/07-index-freshness/07-RECALL-BEFORE.json
    - .planning/phases/07-index-freshness/07-RETIRED-BEFORE.json
  modified:
    - services/knowledge/repository/generations.py
    - tests/knowledge/store/test_generations.py

key-decisions:
  - "OD-7-1 answered b-and-c by the project owner (umar.hanif@emumba.com) on 2026-12-13, through the orchestrator: catalog sources keep zero retired generations (amends Phase 5 D-25 for catalog only) plus a one-time owner-gated purge tool; the purge is NOT run in this plan, only in 07-08 after a second go/no-go and a fresh backup"
  - "A path that already exists is refused for --archive (purge and archive) and --manifest (exit 2) so a prior archive is never overwritten; restore requires the archive to exist"
  - "The purge deletes only the ids it locked and archived (id = ANY(:ids) AND the fixed predicate), so a retired catalog generation created by a concurrent activation after the lock can never be deleted unarchived"
  - "vacuum_chunks gained an optional search_path keyword (tests target a private schema); the contract signature is otherwise unchanged"

requirements-completed: [FRESH-01]

coverage:
  - id: D1
    description: "A catalog activation leaves no retired catalog generation; a document source keeps its most recent retired generation; prune keep 0 is idempotent; an explicit keep overrides the rule; another source's rows keep their xmin"
    requirement: "FRESH-01"
    verification:
      - kind: integration
        ref: "tests/knowledge/store/test_generations.py::test_catalog_activation_keeps_no_retired_generation"
        status: pass
      - kind: integration
        ref: "tests/knowledge/store/test_generations.py::test_document_retention_is_unchanged"
        status: pass
      - kind: integration
        ref: "tests/knowledge/store/test_generations.py::test_a_catalog_activation_never_touches_another_source"
        status: pass
    human_judgment: false
  - id: D2
    description: "Catalog rollback is a re-ingest: after a bad activation pruned the previous generation, re-ingesting the correct content restores the same content hashes and texts with no retired generation"
    requirement: "FRESH-01"
    verification:
      - kind: integration
        ref: "tests/knowledge/store/test_generations.py::test_catalog_rollback_is_a_reingest"
        status: pass
    human_judgment: false
  - id: D3
    description: "purge-retired-catalog is dry-run by default, deletes only retired catalog generations and their chunks, refuses --apply without --archive and any manifest or archive path inside the repository, and a second apply deletes nothing"
    requirement: "FRESH-01"
    verification:
      - kind: integration
        ref: "tests/knowledge/test_maintenance.py"
        status: pass
    human_judgment: false
  - id: D4
    description: "restore-purged-catalog reproduces the purged generation and chunk rows column for column (embeddings included), dry run writes nothing, a second restore inserts nothing, a tampered, miscounted, truncated or out-of-scope archive is refused with nothing written"
    requirement: "FRESH-01"
    verification:
      - kind: integration
        ref: "tests/knowledge/test_maintenance.py::test_restore_returns_the_purged_rows_exactly"
        status: pass
      - kind: integration
        ref: "tests/knowledge/test_maintenance.py::test_tampered_archive_is_refused"
        status: pass
    human_judgment: false
  - id: D5
    description: "The recall script measures on TEMP tables only and leaves no permanent relation; the script source has no write statement against a non-temp table"
    requirement: "FRESH-01"
    verification:
      - kind: integration
        ref: "tests/knowledge/test_recall_script.py"
        status: pass
    human_judgment: false
  - id: D6
    description: "The live BEFORE state is on record while the live head is knowledge_0002: Phase 6 live diagnostic, HNSW recall with and without retired rows, retired and active generation and chunk counts per source"
    requirement: "FRESH-01"
    verification:
      - kind: other
        ref: ".planning/phases/07-index-freshness/07-RECALL-BEFORE.json, 07-DIAGNOSTIC-BEFORE.json, 07-RETIRED-BEFORE.json (parse as JSON, alembic_version knowledge_0002)"
        status: pass
    human_judgment: true
    rationale: "Whether the recorded BEFORE numbers are the right baseline for the 07-08 AFTER comparison is an owner judgment"

duration: 12min
completed: 2026-12-13
status: complete
---

# Phase 7 Plan 03: Retired-row policy, archive-first purge tool and live BEFORE records Summary

**Catalog sources now keep zero retired generations (owner decision OD-7-1, b-and-c), a dry-run-first purge tool removes today's 31,822 retired catalog chunks only behind a restorable archive (tested purge-then-restore equals the pre-purge rows), and the live BEFORE state (HNSW recall 0.4987 over all rows versus 0.7275 active-only) is recorded at alembic head knowledge_0002.**

## Performance

- **Duration:** 12 min (2026-12-13T17:05:09Z to about 17:18Z)
- **Tasks:** 3 (Task 0 decision, Task 1 tracer, Task 2 auto/tdd)
- **Files:** 10 created or modified

## Task 0: owner decision OD-7-1

- **Chosen option:** `b-and-c` (zero retired generations for catalog sources, plus the one-time owner-gated purge tool).
- **Owner:** the project owner, umar.hanif@emumba.com, answered through the orchestrator.
- **Date:** 2026-12-13.
- **Plans affected:** this plan's Task 1 (retention rule) and Task 2 (purge, archive and restore tools, BEFORE records); 07-07 (takes the pre-roll archive with `archive-retired-catalog` before the keep-0 rule goes live); 07-08 (applies the purge, only after a second go/no-go and a fresh backup).
- Recorded in `07-03-OD-7-1-DECISION.md` (commit `c1eccc2`) before any retention code changed. The purge was not run against the live store.

## Accomplishments

- **Retention rule (Task 1, `1e6bfc5`):** `RETIRED_KEEP = {"document": 1, "catalog": 0}`; `prune_retired(session, source, *, keep=None)` with keep 0 deleting every retired generation of the source and keep 1 keeping the most recent (D-25 ordering). `activate_generation` and `retire_source` are unchanged and pick the rule up through the source kind. Six new tests; the existing document retention test is untouched and passes. 51 passed across store, corpus workflow and kill recovery.
- **Maintenance CLI (Task 2, `ce933b1`):** `purge-retired-catalog` (dry run by default; `--apply` requires `--archive`, exit 2 before any connection), `archive-retired-catalog` (read-only REPEATABLE READ transaction, no delete path), `restore-purged-catalog` (dry run by default). The archive is gzip JSON lines, mode 0600, written to a temporary name, fsynced and renamed before the delete, closed by a SHA-256 of the body. The purge locks the retired catalog rows, archives them, deletes exactly those ids under the fixed predicate and rolls back if any active, building or document generation or chunk count changed.
- **Restore:** verifies format, version, header counts, scope (only retired catalog generations; every chunk belongs to an archived generation) and digest before any insert, then re-inserts absent generations and their chunks through `jsonb_populate_record` in one transaction; the apply pass re-checks the digest so a file swapped after verification rolls back.
- **Recall script:** `scripts/hnsw_retired_recall.py` implements research Measurement 1 on two TEMP tables inside a rolled-back transaction.
- **Tests:** 17 in `test_maintenance.py`, 2 in `test_recall_script.py`; plan-level verification `tests/knowledge/store test_maintenance test_recall_script ingest` 111 passed.

## Live BEFORE state (read only; recorded 2026-12-13 at git 1e6bfc5)

- Live alembic head: `knowledge_0002` (no Phase 7 schema is live).
- Generations and chunks: catalog active 3 generations / 33,267 chunks; catalog retired 3 / 31,822 (clinics 13,318, departments 9,190, providers 9,314); document active 13 / 244; document retired 13 / 244.
- Recall at k 10 (80 seeded query-by-example vectors, ef_search 40, relaxed_order, index forced): all rows in the graph **0.4987**, active rows only **0.7275** (catalog 0.72 vs 0.685, document 0.2775 vs 0.77). Rows in the copy: 65,577 all, 33,511 active. This reproduces the research figures (0.49 and 0.79; the seed and sample differ).
- Phase 6 live diagnostic: ANN versus exact overlap at 10, mean **0.4512**, one query with short ANN results, one needing fallback.
- The purge dry run printed 3 generations and 31,822 chunks and deleted nothing (counts re-read afterwards are identical).

## Recovery statement for 07-09 (cite verbatim)

What the keep-0 rule makes unrecoverable and how each part is recovered:

1. **Active catalog content** is always recoverable by a catalog-only re-sync (`python -m services.knowledge.ingest_cli --catalog-only`, or a run of the `knowledge-catalog-sync-full` Schedule from 07-06), because the catalog is derived from the owners' exports; `test_catalog_rollback_is_a_reingest` proves a re-ingest returns the store to the pre-bad-activation hashes and texts without a retired generation.
2. **Retired catalog generations that existed before the rollout** are recoverable from the 07-07 pre-roll archive with `restore-purged-catalog --archive <path> --apply`, which skips any generation still present.
3. **A catalog generation superseded after the rollout is not recoverable.** It is deleted in the transaction that activates its successor; its content was the owners' data at the previous round and no export still serves it. The owner accepted this at Task 0.
4. **The rule is not reversible by configuration** (no setting, so the recall regression cannot return silently). It is reversed by setting `RETIRED_KEEP["catalog"]` back to 1 in `services/knowledge/repository/generations.py` and rebuilding the worker image; that affects later activations only. Restored retired rows survive only until their source's next change-bearing activation unless the rule is reversed too.

The purge's own rollback: `restore-purged-catalog --archive PATH --apply` (primary, tested) and the 07-08 logical backup (secondary).

## Deviations from Plan

None - plan executed as written. Additions inside the plan's intent: `--archive` and `--manifest` paths that already exist are refused (never overwritten); `vacuum_chunks` takes an optional `search_path`; `main` takes `database_url` and `search_path` keywords so the CLI is tested on a private schema; two extra tests (`test_archive_with_a_foreign_row_is_refused`, `test_existing_archive_path_is_never_overwritten`) plus a manifest content test.

## Issues Encountered

- `evaluate --live-diagnostic` (mandated by Task 2) builds its throwaway `eval_<hex>` schema inside knowledge_db and drops it afterwards (Phase 6 design, OD-1); it reads the live `public` tables only. No live table was written; every other live access was a SELECT, a read-only transaction or TEMP tables rolled back.
- Two small self-inflicted test errors fixed during the run (a wrong chunk-count constant and a row-order assumption in `test_restore_returns_the_purged_rows_exactly`); no behavior change.
- One Semgrep finding on the first draft (`text(f"REINDEX ...")`); replaced by a literal statement.

## Verification

- `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/store tests/knowledge/test_maintenance.py tests/knowledge/test_recall_script.py tests/knowledge/ingest -q`: 111 passed.
- Acceptance: RETIRED_KEEP assertion exits 0; docstring grep for `re-sync|pre-roll archive|not recoverable` prints 3; test_generations.py gained 6 tests (21 pass); predicate grep 6, `restore-purged-catalog` grep 6, `jsonb_populate_record` grep 3, `CREATE TEMP TABLE` grep 2; the three BEFORE files parse and `alembic_version` is `knowledge_0002`.
- Semgrep (`p/python` + `p/security-audit`) on `maintenance.py`, `hnsw_retired_recall.py` and `generations.py`: 0 findings. No PHI is read, stored or logged: the code handles ids, counts, paths and digests; the archive holds catalog chunk text and vectors (provider, clinic and department records, no patient data) and is refused inside the repository, mode 0600.

## Known Stubs

None.

## Threat Flags

None beyond the plan's register: T-07-10, T-07-11, T-07-12, T-07-13, T-07-40 and T-07-41 are covered by the tests named above. Operational note for 07-07 and 07-08: the archive contains catalog text and vectors, so store it outside the repository with the same care as the logical backup.

## Next Phase Readiness

07-07 takes the pre-roll archive with `archive-retired-catalog --archive <path outside the repo>` before the new worker image goes live. 07-08 runs `purge-retired-catalog --apply --archive ... --manifest ... --reindex` only after a second go/no-go and a fresh backup, then re-runs the three BEFORE measurements as AFTER records. Note for 07-08: until the purge runs, the live store still holds the retired catalog twins; the keep-0 rule only prunes a source at its next change-bearing activation.

## Self-Check: PASSED

All created files exist on disk; commits `c1eccc2`, `1e6bfc5`, `ce933b1` exist in `git log`.
