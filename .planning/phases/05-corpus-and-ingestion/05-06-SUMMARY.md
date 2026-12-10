---
phase: 05-corpus-and-ingestion
plan: 06
subsystem: knowledge
tags: [alembic, pgvector, hnsw, generations, chunk-store, activation-transaction, xmin-proof, ing-05, ing-03]

requires:
  - phase: 05-corpus-and-ingestion
    provides: pgvector and the knowledge extra installed (05-01)
  - phase: 04-knowledge-foundation
    provides: knowledge_db under knowledge_svc, db-init provisioned vector extension, baseline knowledge_0001
provides:
  - "Migration knowledge_0002: generations, documents, chunks (vector(384) NULL, HNSW vector_cosine_ops m=16 ef_construction=64, ck_chunks_page_a19, candidate_keys)"
  - "Generation, Document, Chunk models mirroring the migration's names and indexes"
  - "services/knowledge/repository/generations.py: diff, stage, embeddings, one-transaction activation, status, retire, prune, state queries"
  - "tests/knowledge/conftest.py knowledge_schema per-test schema fixture"
  - "Live knowledge container rebuilt and healthy at knowledge_0002 (head)"
affects: [05-07 ingestion activities, 05-08 worker and live walk, 06 retrieval (must join generations.status = 'active'), 08 write-count reading]

actuals:
  tokens: 28000
  tasks: 3
  commits: 4

plan_head_before: e91a5b1e8bdeeea2fde3275dac8fea9489b9f12a
plan_head_after: d187ea78426423933337e98f5b909d06e6b7d8cb

tech-stack:
  added: []
  patterns:
    - "Staged building rows hold only new or changed chunks; carry-over, retire and activate in ONE transaction"
    - "Candidate key set stored on the building generation (jsonb) so no key list travels through Temporal history (A26c)"
    - "Per-test schema in knowledge_db with search_path '<schema>,public' and create_all(checkfirst=False)"
    - "Proof by row snapshots (id, xmin, generation_id), never pg_stat counters"

key-files:
  created:
    - services/knowledge/migrations/versions/knowledge_0002_chunks.py
    - services/knowledge/repository/generations.py
    - tests/knowledge/conftest.py
    - tests/knowledge/store/__init__.py
    - tests/knowledge/store/test_generations.py
  modified:
    - services/knowledge/repository/models.py
    - services/knowledge/migrations/env.py
    - tests/knowledge/test_migrations.py
    - tests/libs/test_service_isolation.py

key-decisions:
  - "Task 1 decision (blocking-human, resolved by the owner), recorded verbatim: `vector-384`"
  - "pending_embeddings returns (chunk id, text, model, token_count); store_embeddings takes {chunk id: vector} and only fills rows still NULL"
  - "record_document_status with no metadata and no row inserts the source id as title and audience 'admin' (never wider); a later activation overwrites it"
  - "Activation also checks that the new generation holds exactly as many rows as candidate_keys (staged plus carried) and raises IncompleteGenerationError otherwise"
  - "The carry and removed statements are each one literal SQL string with bound parameters only (Semgrep avoid-sqlalchemy-text clean)"

requirements-completed: []
requirements-advanced: [ING-05, ING-03]

duration: 40min
completed: 2026-12-10
status: complete
---

# Phase 5 Plan 06: Chunk Store and Generation Swap Summary

**knowledge_db now holds the durable chunk store (generations, documents, chunks with vector(384) and an HNSW cosine index), and a repository that stages only changed chunks, fills embeddings, and flips generations in one transaction, proven with xmin snapshots.**

## Task 1 decision (verbatim)

The owner's answer at the blocking-human decision checkpoint on `chunks.embedding`: **`vector-384`**. The migration therefore uses `vector(384) NULL` with an HNSW index (`vector_cosine_ops`, `m=16`, `ef_construction=64`). One-way door: a model with another dimension needs a new column, a full re-embed and a new index (D-23).

## Accomplishments

- **Migration `knowledge_0002`** (under `knowledge_svc`, no extension statement anywhere): `generations` (with partial unique indexes `uq_generations_one_active` and `uq_generations_one_building`, and `candidate_keys jsonb default '[]'`), `documents` (unique `uq_documents_source`), `chunks` (FK cascade, unique `uq_chunks_generation_key`, HNSW `ix_chunks_embedding_hnsw`, `ck_chunks_page_a19`, `dimension = 384`). Downgrade drops chunks, documents, generations only.
- **Models** `Generation`, `Document`, `Chunk` with the same constraint and index names (HNSW and partial indexes declared in `__table_args__`).
- **Repository** `generations.py`: `diff_chunks(by_unit=...)`, `stage_generation` (deletes a leftover building generation, stores the sorted candidate key set, inserts in batches of 64 with `on_batch` cumulative callbacks), `pending_embeddings`, `store_embeddings`, `activate_generation` (SELECT FOR UPDATE, NULL-embedding assertion, recompute removed and carried from `candidate_keys`, retire old, activate new, conditional document upsert, prune; idempotent when already active), `record_document_status`, `retire_source`, `prune_retired`, `document_state`, `vanished_sources`, `active_chunk_count`. No Temporal or embedder import (a test asserts it).
- **Tests**: 15 repository tests plus the migration tests (head, public table set, HNSW definition, `ck_chunks_page_a19`, `candidate_keys` jsonb, offline upgrade SQL with no EXTENSION, offline downgrade SQL with exactly three DROP TABLE). `OTEL_SDK_DISABLED=true pytest tests/knowledge tests/libs/test_service_isolation.py -q -m "not e2e"`: 258 passed.

## Task Commits

1. Task 1: decision checkpoint, resolved by the owner (`vector-384`); no commit.
2. Task 2 (tracer): `2753ccf` feat(05-06): chunk store migration, models and generation repository with tracer test. Tracer gate: the automated verify (25 passed) and the live `alembic current` check (`knowledge_0002 (head)`) were re-run before expanding.
3. Fix found while proving Task 3: `e6e4a14` fix(05-06): ck_chunks_page_a19 rejects a document chunk with a NULL page.
4. Task 3: `07cc2e7` test(05-06): swap invariants.
5. Semgrep follow-up: `d187ea7` refactor(05-06): single-literal carry and removed SQL.

## Deviations from Plan

### Owner-confirmed amendments implemented as written (not defects)

- **A19 widened by A23, recorded under Deviations from the literal "every chunk carries page" wording of ING-03 / SC2:** `ck_chunks_page_a19` makes `page` non-null (>= 1) for every document chunk and NULL only for catalog-record chunks, whose ordinal is `record` or `record-N` (N >= 2). No page is fabricated; the round-trip test `test_page_round_trip_follows_a19` asserts both directions: page 3 reads back 3, record and record-2 read back NULL, and a document chunk with NULL page, page 0, a record chunk with page 1, a `record-2` chunk with page 1, and a `record-1` chunk with NULL page each raise `IntegrityError` naming `ck_chunks_page_a19` and leave no generation row.
- **A26c:** `generations.candidate_keys jsonb` is the one column added to D-23's list (owner-confirmed). `activate_generation` has no key-list parameter (asserted with `inspect.signature`); the removed and carried counts are recomputed inside the activation transaction, and the recomputed removed count equals the diff's.
- **A23 unit diff:** `diff_chunks(by_unit=True)` treats all chunks sharing a `document_id` as one unit: any change or part-count change restages every candidate part and removes every old part not in the candidate set; an unchanged entity is carried whole. Proven with a three-part entity (change one part: 3 restaged; shrink to two: 1 removed; drop entirely: 2 removed) next to a one-part entity.

### Auto-fixed Issues

**1. [Rule 1 - Bug] ck_chunks_page_a19 as written in the plan let a document chunk with NULL page through**
- **Found during:** Task 3 (page round trip test did not raise)
- **Issue:** the plan's constraint text `(... AND page IS NULL) OR (ordinal !~ ... AND page >= 1)` evaluates to NULL for a non-record ordinal with `page IS NULL`, and a SQL CHECK accepts NULL, so "a document chunk with page None raises IntegrityError" was false.
- **Fix:** the document branch is now `ordinal !~ <pattern> AND page IS NOT NULL AND page >= 1` in the migration and the model; the migration test asserts `page IS NOT NULL` in the live definition. The migration was unreleased (applied only to this local dev database, tables empty: 0 chunks, 0 generations), so it was edited in place. The live constraint was brought to the corrected definition with one non-destructive transaction (`DROP CONSTRAINT` then `ADD CONSTRAINT` under `knowledge_svc`), and the knowledge image was rebuilt so a fresh database gets the same definition. No downgrade was run against the live database.
- **Files modified:** services/knowledge/migrations/versions/knowledge_0002_chunks.py, services/knowledge/repository/models.py, tests/knowledge/test_migrations.py
- **Commit:** e6e4a14

**2. [Rule 1 - Test expectation] Carried rows of the SAME source do change xmin**
- **Found during:** Task 3 (`test_record_parts_are_diffed_as_one_unit`)
- **Issue:** the plan text says E2 "keeps its row id and xmin" when only E1 changes. Carry-over is `UPDATE chunks SET generation_id`, which changes xmin by design (the plan's own write-amplification note says so).
- **Fix:** the test asserts the carried row keeps its id and embedding; xmin stability is asserted where the plan requires it, for rows of OTHER sources (`test_one_changed_chunk_replaces_only_that_chunk`) and for unchanged runs (`test_unchanged_run_writes_nothing`).
- **Commit:** 07cc2e7

**3. [Rule 2 - Missing critical check] Row-count guard at activation**
- **Issue:** with candidate keys recomputed at activation, a missing staged row would silently shrink the new generation.
- **Fix:** after carry, the new generation must hold exactly `jsonb_array_length(candidate_keys)` rows, otherwise `IncompleteGenerationError` and the transaction rolls back, leaving the previous generation active.
- **Commit:** 2753ccf

**4. [Semgrep] avoid-sqlalchemy-text on two concatenated constants**
- The first version built `_CARRY_SQL` and `_REMOVED_SQL` by `+` concatenation of a module constant; Semgrep flagged both. They are now single literal strings with bound parameters only. Commit d187ea7.

## knowledge_schema path

The **per-test schema in knowledge_db** path ran: `has_database_privilege(current_user, current_database(), 'CREATE')` is true for `knowledge_svc`, so each test creates `test_k_<12 hex>` with a NullPool engine at `search_path '<schema>,public'`, runs `KnowledgeBase.metadata.create_all(checkfirst=False)` (the existence check would otherwise see the live `public.chunks` and skip creation), and always drops the schema CASCADE. The `knowledge_scratch_db` fallback was not needed and was not created. The live public tables were never written by any test.

## Rollback

- Schema: `docker compose -f infra/docker-compose.yml exec knowledge alembic -c services/knowledge/migrations/alembic.ini downgrade knowledge_0001` drops chunks, documents and generations (checked in offline `--sql` mode only: exactly three DROP TABLE statements, no EXTENSION; never run against the live database).
- Image: restore the previous image, `docker tag smarthealth-knowledge:phase4 smarthealth-knowledge:latest` then `docker compose -f infra/docker-compose.yml up -d --no-deps knowledge` (run the downgrade first, since the Phase 4 image does not know revision knowledge_0002).

## Image sizes

`docker image ls smarthealth-knowledge`: Phase 4 image (`:phase4`) 1.04GB disk usage, 235MB content size; rebuilt image (`:latest`) 1.15GB, 266MB. The growth comes from the 05-01 dependencies (pdfplumber, semchunk, tokenizers and their transitive packages) now in the knowledge extra; this plan adds only Python source and a migration. The container is healthy and `alembic current` prints `knowledge_0002 (head)`. The final image was built before the last refactor commit (`d187ea7`, a pure SQL-string change in a module the API does not import); 05-08 rebuilds the image again.

## Write-amplification note (for Phase 8)

Carry-over is an `UPDATE chunks SET generation_id`, which changes xmin and, because the HNSW index covers the same row, adds one index entry per carried row (not a HOT update, `[ASSUMED]` in research, not measured here). A partial change therefore costs carried plus staged rows in writes; only an unchanged run costs zero. Retained retired generations hold only replaced or removed rows, since unchanged rows moved to the new generation, so a retired generation is not a full snapshot to roll back to.

## candidate_keys size

The largest test source stages 130 keys (`test_staging_is_batched_and_reports_each_batch`): 2,880 bytes of JSON (about 22 bytes per key). Catalog at the full seeded scale (about 30,000 records, 05-07/05-08) extrapolates to roughly 0.7 to 1.5 MB per building generation depending on entity id length (UUID keys are longer); to be measured on the live walk in 05-08.

## Note for Phase 6

HNSW also indexes `building` and `retired` rows, so a retrieval query must join `generations.status = 'active'` in the same statement as its vector search. Nothing is built here for that.

## Known Stubs

None.

## Threat Surface

No new endpoint, auth path or file access. Threat register: T-05-19 (partial unique indexes, FOR UPDATE activation, idempotent already-active path, all tested), T-05-20 (carry and both flips in one transaction, NULL-embedding and row-count assertions, killed-run test), T-05-21 (bound parameters; repository errors carry ids and counts only, asserted for the stray-chunk refusal), T-05-22 (downgrade drops only the three tables, checked offline; rollback commands above) are mitigated. T-05-SC: no package installed in this plan.

## Semgrep

`semgrep --config auto services/knowledge/repository services/knowledge/migrations`: **Passed.** First run reported 2 findings (`python.sqlalchemy.security.audit.avoid-sqlalchemy-text`, the concatenated carry and removed SQL constants); both were removed by making each statement a single literal string with bound parameters (commit d187ea7). Final run: 290 rules on 8 files, 0 findings.

## Self-Check: PASSED

- Files exist: knowledge_0002_chunks.py, generations.py, models.py, conftest.py, store/__init__.py, store/test_generations.py, 05-06-SUMMARY.md.
- Commits found: 2753ccf, e6e4a14, 07cc2e7, d187ea7 (`git rev-list --count` from the persisted plan ledger: 4).
- Verification: `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge tests/libs/test_service_isolation.py -q -m "not e2e"`: 258 passed; live container healthy at `knowledge_0002 (head)`.
