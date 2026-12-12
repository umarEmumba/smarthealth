---
phase: 06-scoped-semantic-search-and-relevance
plan: 01
subsystem: api
tags: [fastapi, pgvector, hnsw, rbac, semantic-search, scope]
status: complete

requires:
  - phase: 05-ingestion-and-chunk-store
    provides: chunks, generations and documents tables in knowledge_db, the embedder HTTP contract, the golden-set ROLE_AUDIENCES stand-in
provides:
  - POST /api/knowledge/search through the gateway (cited, scored, scoped chunks, never vectors)
  - pure resolve_scope with the OD-2 rule table (malformed non-admin clinic claim fails closed)
  - one scoped SQL statement (audience, clinic and active-generation join with ORDER BY distance LIMIT k, transaction-local HNSW settings)
  - EmbedderClient.embed_query and build_search_embedder_client; build_search_service composition root
  - shared search test seam (FakeQueryEmbedder, seed matrix, token_for, search_app) for plans 06-04 to 06-09
affects: [06-04, 06-05, 06-06, 06-07, 06-08, 06-09, 06-10]

actuals:
  tokens: 12200
  tasks: 3
  commits: 3
plan_head_before: df7dc49a6791a58c54b4d2952aa0065c07822a3a
plan_head_after: e740ea7781b3fe905279c03eda668f7008682d1d
commits: 3

tech-stack:
  added: []
  patterns:
    - "scope resolved from the verified token in a pure module, enforced inside the one ORDER BY distance statement"
    - "query vector bound as a text parameter and cast in SQL, so the API import graph never imports pgvector"
    - "embed first, open the database transaction second (a slow embedder never holds a pooled connection)"

key-files:
  created:
    - services/knowledge/scope.py
    - services/knowledge/search/__init__.py
    - services/knowledge/search/models.py
    - services/knowledge/search/repository.py
    - services/knowledge/search/service.py
    - services/knowledge/api/search.py
    - tests/knowledge/search/__init__.py
    - tests/knowledge/search/conftest.py
    - tests/knowledge/search/test_search_api.py
    - tests/knowledge/search/test_embed_query.py
  modified:
    - services/knowledge/config.py
    - services/knowledge/app.py
    - services/knowledge/embedder_client.py

key-decisions:
  - "get_search_service is async (not sync as the Contracts sketch) because the session factory is bound to the running event loop"
  - "ROLE_AUDIENCES now lives in scope.py; golden.py still holds its own copy until 06-04 re-points it"
  - "Task 1 answered an absent search service with the fixed 503; Task 3 replaced that branch with the build-once composition"

patterns-established:
  - "FakeQueryEmbedder: deterministic unit vectors from a SHA-256 seed, so a query equal to a chunk text scores it 1.0"
  - "Seed rows are looked up by (document_id, ordinal) through SeededSearch.rows[key]; the response carries no clinic or audience"

requirements-completed: [RET-01, RET-02]

duration: 7min
completed: 2026-12-12
---

# Phase 6 Plan 01: Scoped search tracer Summary

**POST /api/knowledge/search returns cited, scored, role- and clinic-scoped chunks with no vectors; scope comes from a pure token-derived resolver and is enforced in the same SQL statement that orders by cosine distance and joins active generations.**

## Accomplishments

- Task 1 (tracer, `4e40c54`): eight search settings, pure `scope.py` (OD-2 as amended: admin unrestricted, malformed non-admin clinic claim is `ScopeDenied`, absent claim follows the unbound rows), request and response models with the three wire key sets, `scoped_search` (one statement, `set_config(..., true)` for `hnsw.iterative_scan` and `hnsw.ef_search`, bound parameters only), `SearchService`, the route and app registration. Proven through the harness gateway against real Postgres.
- Task 2 (`9642987`): `tests/knowledge/search/conftest.py` holds the shared seam; the seed covers public, staff and admin audiences against network-wide, clinic A and clinic B, one catalog provider record, and retired and building generations. An admin search at k=20 returns exactly the nine active rows.
- Task 3 (`e740ea7`): `embed_query` (one POST, mode `query`, echoed mode validated, fixed-reason errors, zero requests for an empty or oversize query), `build_search_embedder_client` at the 2.0 s search timeout, `build_search_service`, build-once `get_search_service`, and proofs for both citation kinds and the abstain flag.

## Verification

- `pytest tests/knowledge/search tests/knowledge/test_status.py tests/knowledge/test_no_patient_client.py tests/knowledge/test_half_a_purity.py tests/knowledge/ingest/test_document_ingest.py -m "not e2e"`: 86 passed (run with `OTEL_SDK_DISABLED=true`).
- All Task 1 acceptance commands (ROLE_AUDIENCES equality, scope.py purity, default settings, `set_config` grep, `include_router(search_router)` grep, malformed and absent claim cases) exit 0.
- Search test breakdown: 7 integration tests in `test_search_api.py`, 25 unit cases in `test_embed_query.py`.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] get_search_service made async**
- **Found during:** Task 3
- **Issue:** The Contracts sketch defines a sync `def get_search_service`. FastAPI runs sync dependencies in a worker thread, where `libs.db.postgres.get_session_factory` raises because it calls `asyncio.get_running_loop()`. A sync build-once dependency would fail on the first production request and could also race on first build.
- **Fix:** `async def get_search_service(request)`. With no await between the check and the store, the build is atomic. `dependency_overrides[get_search_service]` works identically, so the conftest `search_app` fixture and later plans are unaffected. The unit tests await it.
- **Files modified:** services/knowledge/api/search.py, tests/knowledge/search/test_embed_query.py
- **Commit:** e740ea7

**2. [Rule 3 - Blocking] build_search_service deferred to Task 3 inside service.py**
- **Found during:** Task 1
- **Issue:** `build_search_service` needs `build_search_embedder_client`, which the plan places in Task 3, so importing it in Task 1 would break the module.
- **Fix:** Task 1's `service.py` shipped without it (as the plan's Task 1 text implies); Task 3 added it with the import. No interface change.

## Known Stubs

None.

## Threat Flags

None beyond the plan's threat model. T-6-01 to T-6-07 mitigations in this plan: token-derived scope with fail-closed malformed claim (T-6-01), active-generation join in the single statement with RETIRED and BUILDING rows proven absent (T-6-02), bound parameters only (T-6-03), no query text in logs or exception messages (T-6-04, canary-checked at the client level; full multi-sink canary is 06-07), no vector field or numeric list in the response (T-6-05), fixed 403/422/503 bodies and `from None` on driver errors (T-6-06), transaction-local HNSW settings (T-6-07; the pooled-connection proof is 06-05).

## Notes for later plans

- Pre-existing, unrelated: four `tests/libs` tests (traceparent and Celery/consumer log tests) fail when run with `OTEL_SDK_DISABLED=true`; they were not touched by this plan.
- `mode` is recorded but `scoped_search` always runs the ANN path; 06-05 adds the exact path, the re-sort and the short-result fallback behind the same signature.
- Semgrep was not run in this plan (06-10 owns it).

## Self-Check: PASSED

- All created and modified files exist on disk.
- Commits `4e40c54`, `9642987`, `e740ea7` exist in `git log`.
