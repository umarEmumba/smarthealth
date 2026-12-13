---
phase: 06-scoped-semantic-search-and-relevance
reviewed: 2026-12-13T00:00:00Z
depth: standard
files_reviewed: 41
files_reviewed_list:
  - data/golden/relevance_bar.json
  - libs/body_limit.py
  - services/embedder/app.py
  - services/knowledge/Dockerfile
  - services/knowledge/api/search.py
  - services/knowledge/app.py
  - services/knowledge/config.py
  - services/knowledge/embedder_client.py
  - services/knowledge/evaluate.py
  - services/knowledge/evaluation/bar.py
  - services/knowledge/evaluation/baselines.py
  - services/knowledge/evaluation/metrics.py
  - services/knowledge/evaluation/relevance.py
  - services/knowledge/evaluation/runner.py
  - services/knowledge/evaluation/store.py
  - services/knowledge/golden.py
  - services/knowledge/retriever.py
  - services/knowledge/scope.py
  - services/knowledge/search/metrics.py
  - services/knowledge/search/models.py
  - services/knowledge/search/repository.py
  - services/knowledge/search/service.py
  - tests/knowledge/relevance/conftest.py
  - tests/knowledge/relevance/test_broken_embedders.py
  - tests/knowledge/relevance/test_evaluate_cli.py
  - tests/knowledge/relevance/test_real_model_bar.py
  - tests/knowledge/search/conftest.py
  - tests/knowledge/search/test_embed_query.py
  - tests/knowledge/search/test_filtered_hnsw.py
  - tests/knowledge/search/test_query_canary.py
  - tests/knowledge/search/test_search_bounds.py
  - tests/knowledge/search/test_scope_matrix.py
  - tests/knowledge/search/test_search_api.py
  - tests/knowledge/search/test_retriever_adapter.py
  - tests/knowledge/test_scope.py
  - tests/knowledge/relevance/test_bar.py
  - tests/knowledge/relevance/test_bar_pins.py
  - tests/knowledge/relevance/test_baselines.py
  - tests/knowledge/relevance/test_metrics.py
  - tests/knowledge/search/test_search_bounds.py
  - pyproject.toml
findings:
  critical: 1
  warning: 4
  info: 5
  total: 10
status: issues_found
---

# Phase 6: Code Review Report

**Reviewed:** 2026-12-13
**Depth:** standard
**Files Reviewed:** 41 (the tests under `tests/knowledge/relevance` and `tests/knowledge/search` that were not read in full were checked by grep for skips, bypasses and vacuous assertions)
**Status:** issues_found

## Summary

The request path is in good shape. Scope is derived only from the verified token plus an optional requested clinic. It is enforced inside the one SELECT that orders by distance, together with the active-generation join. Every request value is a bound parameter, and the only interpolated SQL fragments are module constants. The query text never reaches an exception message, a span attribute, a metric label or a log field. The 422 handler strips `input`, and the body cap sits ahead of JSON parsing. `get_search_service` is correctly async and build-once, because nothing awaits between the check and the store. I found no scope bypass, no SQL injection and no query-text leak.

The defects are in the evaluation tooling, and one of them invalidates a published measurement. The "ANN versus exact" diagnostic compares exact against exact, so the Phase 6 claim "overlap 1.0, no short results, recall loss not observed" rests on a vacuous number, and the gate test that asserts it cannot fail. The remaining findings are error mapping in the CLI, fragile eval-schema cleanup, unclosed HTTP clients, and test gaps.

## Critical Issues

### CR-01: The ANN-vs-exact diagnostic runs the "ANN" statement with index scans disabled, so overlap is always 1.0

**File:** `services/knowledge/evaluation/runner.py:222-230` and `services/knowledge/evaluation/runner.py:333-338` (cause: `services/knowledge/search/repository.py:43-46,160-163`)
**Issue:** `run_evaluation` and `_live_diagnostic` call `scoped_search(..., mode="exact")` and then `scoped_search(..., mode="ann", allow_fallback=False)` inside the same `session.begin()` transaction. The exact path applies `EXACT_SETTINGS` (`enable_indexscan=off`, `enable_bitmapscan=off`) through `set_config(name, value, true)`. That setting is transaction-local and lasts until the transaction ends. The ann path sets only `hnsw.iterative_scan` and `hnsw.ef_search`, and never turns index scans back on. The second statement therefore runs as an exact sequential scan, with the HNSW index disabled. As a result:

- `ann_vs_exact.overlap_at_10_mean/min` is always 1.0 and `ann_short_results` is always 0, whatever the index recall is.
- The decision record's statement "the live diagnostic did not reproduce the research recall loss (overlap 1.0, no short results)" is not evidence about HNSW at all.
- `tests/knowledge/relevance/test_real_model_bar.py::test_ann_matches_exact_on_the_eval_store` (lines 139-142) asserts `>= 0.95 / 0.8` on that number, so the gate cannot fail for the thing it claims to guard (A27).

The production fallback path in `scoped_search` runs ann first and then exact, so it is unaffected. The runner and the live diagnostic invert that order. The tests in `test_filtered_hnsw.py` avoid the problem by opening a fresh transaction per mode, and `test_hnsw_settings_revert_after_the_transaction` shows the author knew the setting is transaction-scoped. No test covers the runner's exact-then-ann sequence in one transaction.

**Fix:** Run each mode in its own transaction, or run ann before exact. Better, add a regression test that fails on this bug.
```python
async with store.session_factory() as session:
    async with session.begin():
        candidates = await candidates_for(session, scope)
        ann_rows = await scoped_search(session, scope, vector, RANK_DEPTH,
                                       ef_search=ef_search, mode="ann", allow_fallback=False)
async with store.session_factory() as session:
    async with session.begin():
        exact_rows = await scoped_search(session, scope, vector, RANK_DEPTH,
                                         ef_search=ef_search, mode="exact")
```
Apply the same split in `_live_diagnostic`. The planner at this corpus size may still pick a sequential scan for the ANN statement (the tests need `force_hnsw` for that reason). The diagnostic should therefore also record the plan or set `enable_seqscan=off` for the ANN leg, so the number really measures the index. After the fix, re-run the diagnostic and re-record the 06-09 decision text, which currently says "not observed" on the strength of this measurement.

## Warnings

### WR-01: The evaluation CLI does not map database or OS failures to exit 2, and an unhandled traceback exits 1 ("bar failed")

**File:** `services/knowledge/evaluate.py:187-206` (contract at lines 11-13)
**Issue:** The module docstring says exit 2 means "the eval store precondition or the golden pin failed (or the database was unreachable)". `main()` catches only `EvalStoreUnavailable`, `GoldenPinMismatch`, `EmbedderUnavailable`, `EmbedderContractError` and `SearchUnavailable`. With the database down, `_check_preconditions` raises a `sqlalchemy.exc.SQLAlchemyError`, `OSError` or `asyncpg` error from `eval_store`. That error is not a `SearchUnavailable`, because it is raised before `SearchService` exists. It propagates as a traceback, and the interpreter exits with status 1, the same as `EXIT_BAR_FAILED`. A CI wrapper then cannot tell "retrieval quality failed" from "infrastructure down", and the stdout "one JSON line" contract is broken (stdout is empty). `FileNotFoundError` and `ValidationError` from `load_golden`, `load_relevance_bar` and `load_manifest` behave the same way. `test_main_maps_failures_to_exit_codes` covers only the five mapped cases.
**Fix:**
```python
except (SQLAlchemyError, OSError) as exc:
    code, payload = EXIT_STORE_OR_PIN, _error("DatabaseUnavailable", error=type(exc).__name__)
except (ValidationError, ValueError) as exc:  # unreadable bar, golden set or manifest
    code, payload = EXIT_STORE_OR_PIN, _error("InvalidInput", error=type(exc).__name__)
```
Report the class name only. Add parametrized cases to the exit-code test.

### WR-02: Eval-schema cleanup in `eval_store` can be skipped or can mask the original error

**File:** `services/knowledge/evaluation/store.py:211-217`
**Issue:** The `finally` block runs `engine.dispose()`, then the `DROP SCHEMA`, then `admin.dispose()`, with no isolation between the steps.
- If `engine.dispose()` raises, the `DROP SCHEMA ... CASCADE` never runs and the `eval_<hex>` schema, with copied chunks and HNSW index, is orphaned in the live `knowledge_db`.
- If the `DROP` itself fails (for example the database dropped mid-run), the exception replaces the original error that triggered the cleanup, and `admin.dispose()` is skipped.
- `created = True` is set only after `admin.begin()` has exited. If the commit succeeded on the server but the client then failed or was cancelled, the schema exists but `created` is false, so it is never dropped.
- Nothing sweeps stale `eval_*` schemas after a `SIGKILL` or container restart. The CLI is designed to run inside the production `knowledge` container.

The docstring promise "the schema is dropped in a `finally` block, on success and on failure" holds only on the happy path.
**Fix:** Make each cleanup step independent and decide on dropping from a flag set before the `CREATE`:
```python
finally:
    try:
        if engine is not None:
            await engine.dispose()
    finally:
        try:
            if attempted_create:  # set to True immediately BEFORE the CREATE SCHEMA statement
                async with admin.begin() as conn:
                    await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        finally:
            await admin.dispose()
```
Consider a startup sweep that drops `eval_%` schemas older than some age (record a creation timestamp via `COMMENT ON SCHEMA`).

### WR-03: The eval-schema drop on the failure path is untested

**File:** `tests/knowledge/relevance/test_broken_embedders.py:82-118`
**Issue:** The only cleanup test (`test_eval_store_copies_the_corpus_and_leaves_live_tables_untouched`) covers the success path. Nothing raises inside the `async with eval_store(...)` body, or fails a step after `CREATE SCHEMA` (for example `create_all` or `_copy`), and then asserts `_schema_exists(schema)` is false. The failure-path guarantee the module advertises (OD-1, T-6-33) therefore has no test, and WR-02 would not be caught. The same test hard-codes `assert len(documents) == 13`, which breaks silently when the corpus manifest changes.
**Fix:** Add two tests. One raises inside the context body. The other monkeypatches `store._copy` (or `_count`) to raise after the schema is created. Both capture `schema` (for example by also patching `uuid.uuid4`) and assert the schema is gone afterwards. Derive the document count from `manifest.documents`.

### WR-04: Search embedder `httpx.AsyncClient`s are never closed

**File:** `services/knowledge/embedder_client.py:165-172`, `services/knowledge/api/search.py:31-42`, `services/knowledge/retriever.py:132-145`, `services/knowledge/evaluate.py:149`
**Issue:** `build_search_embedder_client` creates a new `httpx.AsyncClient` on every call, and nothing ever calls `aclose()`.
- `get_search_service` caches the service on `app.state`, but `lifespan` in `services/knowledge/app.py` has no shutdown step, so the client and its connection pool are abandoned at worker shutdown or restart.
- `build_retriever` calls `build_search_service(settings)` for every retriever it constructs, which leaks one client and its pool per retriever when the Week 5 assistant builds retrievers per request.
- The CLI never closes its client either. That one is harmless at process exit, but the retriever and API paths are long-lived.

**Fix:** Give `SearchService` or the embedder an `aclose()`. Close `app.state.search_service` in the knowledge `lifespan` after `yield`. Have `build_retriever` take a shared service (or cache one per loop) instead of building a new one each call.

## Info

### IN-01: The golden-run bar is applied without checking that the bar was calibrated for the model that ran

**File:** `services/knowledge/evaluation/runner.py:267-268,288-299`
**Issue:** `run_evaluation` checks only the golden manifest pin. The `calibrated_on` block of `relevance_bar.json` (model, revision, golden version, manifest hash) is compared with the live model and revision only by `test_bar_pins.py`, never at run time. A CLI run against a different model revision still applies the floors and the abstain threshold, and reports `bar_status: calibrated`. The report carries both values, so a human can spot it, but the verdict does not.
**Fix:** In `run_evaluation`, compare `bar.calibrated_on` with `store.model`, `model_revision` and `corpus_hash`. Add a `calibration_mismatch` flag or a failure string to the verdict.

### IN-02: `test_body_at_the_cap_is_not_413` does not test a body at the cap

**File:** `tests/knowledge/search/test_search_bounds.py:119-130`
**Issue:** The test posts a tiny body (`{"query": ..., "k": 3}`) that is far below `search_max_body_bytes`. The name and intent ("at the cap") are not exercised. An off-by-one in `seen > limit` or `int(declared) > limit` (rejecting a body of exactly `limit` bytes) would pass unnoticed.
**Fix:** Build a valid JSON body padded to exactly `settings.search_max_body_bytes` bytes (an allowed-extra field is not possible with `extra="forbid"`, so pad the query to the 500-character limit and the JSON whitespace) and assert it is not 413, then assert `limit + 1` is 413. Alternatively, unit-test `BodyLimitMiddleware` directly at `limit` and `limit + 1`.

### IN-03: Some test assertions are tautological or only partially check what they claim

**File:** `tests/knowledge/relevance/test_real_model_bar.py:145-152`; `tests/knowledge/search/test_search_bounds.py:150-153`
**Issue:** `test_report_names_the_real_model` asserts `real_report["model"] == settings.embedding_model`. The report's `model` field is copied from the same setting (`store.model = expected_model`), so it cannot fail. The model that actually answered is validated only through `_service_revision`, and the revision is checked only as "non-empty and not `control`". In the 422 shape test, the `{"query": "   "}` parameter case never contains the canary, so `assert canary not in resp.text` is meaningless there. The blank-query case proves only the shape.
**Fix:** Compare `model_revision` with the revision pinned in `relevance_bar.json` `calibrated_on` (or with `GET /health` of the embedder). Put the canary in the blank-query payload, for example `"   " + canary` with the canary inside whitespace padding, or drop the canary assertion for that case.

### IN-04: The evaluation CLI, DDL logic and golden data ship in the production API image

**File:** `services/knowledge/Dockerfile:25-26`, `services/knowledge/evaluation/store.py:185-186`
**Issue:** The `knowledge` image now carries `data/golden` and `services.knowledge.evaluate`, which issues `CREATE SCHEMA` / `DROP SCHEMA CASCADE` through the service's own `knowledge_svc` credentials. This is a deliberate choice (OD-3: the real-model gate runs inside the container because the embedder is reachable only on the Compose network). It means the runtime API role must hold `CREATE` on `knowledge_db`, wider than a read-only search path needs, and the eval code runs against the live database. The blast radius is limited by the `eval_` prefix and the uuid-derived name, but this widening should be a recorded decision.
**Fix:** Record the privilege requirement and a mitigation in the decision record: a dedicated `knowledge_eval` role with `CREATE` only, or a separate evaluation image or Compose profile that reuses the same code.

### IN-05: Live-diagnostic engine is never disposed

**File:** `services/knowledge/evaluate.py:167`
**Issue:** `get_session_factory(settings.database_url)` for `--live-diagnostic` registers a pooled engine for the CLI's event loop. `asyncio.run` closes the loop with the pool still open, relying on the registry's closed-loop retirement, which only runs on the next lookup, and none happens in a CLI process. Idle connections close only at interpreter teardown. This is harmless for a one-shot process, but it is the only engine in the evaluation path that is not explicitly disposed.
**Fix:** After `run_evaluation` returns, call `await get_engine(settings.database_url).dispose()` when `args.live_diagnostic` is set.

---

_Reviewed: 2026-12-13_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
