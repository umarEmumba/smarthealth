---
phase: 06-scoped-semantic-search-and-relevance
plan: 05
subsystem: api
tags: [pgvector, hnsw, iterative-scan, exact-fallback, prometheus, opentelemetry, semantic-search]
status: complete

requires:
  - phase: 06-scoped-semantic-search-and-relevance
    provides: "06-01 scoped_search, SearchService, shared search test seam"
provides:
  - "materialized re-sort of the HNSW top-k (AS MATERIALIZED, outer ORDER BY distance, document_id, ordinal)"
  - "exact mode (KNOWLEDGE_SEARCH_MODE=exact) and the short-result exact-scan fallback in ann mode (OD-1)"
  - "scoped_search(..., allow_fallback=True), search_statement(), search_params(), ITERATIVE_SCAN_MODE, EXACT_SETTINGS"
  - "search metrics (stage latency, outcomes per role, top score, empties, fallbacks) with fixed label sets"
  - "spans knowledge.search / .embed / .db with content-free attributes and an injectable tracer"
affects: [06-06, 06-07, 06-08, 06-09, 06-10]

actuals:
  tokens: 10900
  tasks: 3
  commits: 3
plan_head_before: 6c1ad9ec79e9b0156deca681b332d6924587c2bd
plan_head_after: bddb9e4f4b2f146550fb654a86f8ee096e6659fc
commits: 3

tech-stack:
  added: []
  patterns:
    - "set_config(name, value, true) for every planner and HNSW setting, so nothing outlives the transaction on a pooled connection"
    - "ANN statement first, identical statement re-run as an exact scan in the same transaction when fewer than k rows come back"
    - "metric labels validated against frozen sets before they reach prometheus_client; spans with exception events switched off"

key-files:
  created:
    - services/knowledge/search/metrics.py
    - tests/knowledge/search/test_filtered_hnsw.py
  modified:
    - services/knowledge/search/repository.py
    - services/knowledge/search/service.py

key-decisions:
  - "Tests force the HNSW path with enable_seqscan off plus enable_sort off (test-only), because at 3,000 rows the planner otherwise never picks the index"
  - "Unknown roles are not metered (ROLES stays the four Role values); the log line still records them"
  - "An unexpected exception is not an outcome: no request counter or stage sample, the HTTP layer counts the 500"

patterns-established:
  - "force_hnsw(session) test helper plus restoring seqscan and sort in the patched EXACT_SETTINGS so the fallback re-run models production planner state"

requirements-completed: [RET-03, RET-01]

duration: 40min
completed: 2026-12-12
---

# Phase 6 Plan 05: Filtered HNSW correctness, exact fallback and search observability Summary

**A filtered search returns k rows whenever k match: iterative HNSW scan first, then the same statement re-run as an exact scan if the ANN answer is short; `KNOWLEDGE_SEARCH_MODE=exact` forces exact search; every search emits bounded, query-free metrics and spans.**

## Accomplishments

- Task 1 (tracer, `1cdde00`): `search_statement()` wraps the ANN select in `WITH hits AS MATERIALIZED (... ORDER BY c.embedding <=> CAST(:q AS vector) LIMIT :k) SELECT * FROM hits ORDER BY distance, document_id, ordinal`; the inner ORDER BY stays the bare operator expression. Proven on 3,000 seeded unit vectors (45 in scope for a patient at clinic A, 2,952 staff rows of clinic B, 3 admin rows): `relaxed_order` returns exactly 10 in-scope rows, iterative scan off returns 1 (sensitive), and `EXPLAIN (FORMAT JSON)` lists `ix_chunks_embedding_hnsw`. The exact path and fallback in `scoped_search` were written in the same edit, so this commit already contains the Task 2 implementation; Task 2's commit adds its tests.
- Task 2 (`8493005`): five behavior tests. The fallback returns exactly the exact-mode rows when the ANN statement is short; exact mode equals a Python brute-force cosine ranking of the 45 in-scope rows; an admin-only scope with k=10 returns all 3 rows with `fallback_used` True; distances are non-decreasing in every case; on a `pool_size=1` engine the next use of the same backend pid shows `hnsw.iterative_scan` off, `hnsw.ef_search` at its prior value, and `enable_indexscan` / `enable_bitmapscan` on (T-6-17).
- Task 3 (`bddb9e4`): `search/metrics.py` (fixed `STAGES`, `OUTCOMES`, `ROLES`; `record_outcome` and `observe_stage` raise `ValueError` on any other label) and `SearchService` instrumentation: `tracer=` keyword, spans `knowledge.search`, `.embed`, `.db`, outcome accounting for ok, empty, denied, unavailable and query_too_long, top-score, empty and fallback counters. Tests cover the fallback and empty counters, stage samples for embed/db/total, label refusal, the span attribute key set and absence of a canary query, and that exact mode never sets `hnsw.iterative_scan`.

## Verification

- `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/search -q -m "not e2e"`: 74 passed (12 tests in `test_filtered_hnsw.py`, including the two 06-01 API/scope files re-run for regressions).
- Acceptance commands: `grep -c "AS MATERIALIZED"` prints 1; `grep -c knowledge_search_fallback_total metrics.py` prints 1; the `allow_fallback` / `EXACT_SETTINGS` and `STAGES` / `OUTCOMES` introspection commands exit 0.
- Not run: Semgrep (06-10 owns it), ruff and mypy (not installed in the project venv).

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] The planner does not use HNSW on the 3,000-row fixture, so the plan's EXPLAIN and sensitivity proofs needed a planner nudge**
- **Found during:** Task 1
- **Issue:** With the production statement on 3,000 rows (the planner estimates 1 row for the scope filter), the plan was a seqscan plus top-N sort, and with `enable_seqscan` off it used `ix_chunks_generation_id` plus a sort. HNSW never ran, so iterative scan off also returned 10 rows (the proof would have passed for the wrong reason) and EXPLAIN had no HNSW node. At 32k rows (research) the planner picks HNSW unaided.
- **Fix:** test helper `force_hnsw(session)` sets `enable_seqscan` and `enable_sort` off transaction-locally. With it, relaxed returns 10 and off returns 1, and EXPLAIN lists the HNSW index. The plan's EXPLAIN spec said seqscan off only; sort off was added. Production code never sets either.
- **Files modified:** tests/knowledge/search/test_filtered_hnsw.py
- **Commit:** 1cdde00

**2. [Rule 1 - Bug, test-only] The forced planner state defeated the fallback re-run**
- **Found during:** Task 2
- **Issue:** under `force_hnsw`, the fallback's `enable_indexscan` off did not stop the planner choosing the HNSW path (every alternative was penalised), so the "exact" re-run returned the same short answer.
- **Fix:** tests patch `EXACT_SETTINGS` to also restore `enable_seqscan` and `enable_sort` on, which reproduces production planner state for the re-run. Production `EXACT_SETTINGS` is unchanged (the two plan-specified settings). Note for 06-08: on a planner state that disables seqscan, the fallback is not guaranteed to be exact; the default planner state is what ships.
- **Commit:** 8493005

**3. [Rule 3 - Blocking] `SHOW hnsw.*` fails on a fresh backend**
- **Issue:** the `hnsw.*` parameters exist only after pgvector is loaded in the backend. The settings-lifetime test touches the `vector` type before each SHOW.
- **Commit:** 8493005

**4. EXPLAIN bound parameters**
- The driver accepted bound parameters inside `EXPLAIN (FORMAT JSON)`, so no inlined literals were needed.

## Known Stubs

None.

## Threat Flags

None beyond the plan's threat model. T-6-17 mitigated and proven (pooled-connection test), T-6-19 mitigated (fixed label sets enforced in code, span key set and canary asserted; the multi-sink canary is 06-07), T-6-20 mitigated (`fallback_used` surfaces in `SearchRows`, the counter and `search.fallback`). T-6-18 accepted as planned.

## Notes for later plans

- `scoped_search(..., allow_fallback=False)` is available for 06-08's pure-ANN versus exact comparison.
- The fallback repairs short results only, not full results with poor recall (A4).
- Unknown roles (outside the four `Role` values) are not counted in `knowledge_search_requests_total`; `resolve_scope` denies them and the log line still records `denied`.
- Spans disable exception events and record `error.type` by class name only.

## Self-Check: PASSED

- Created files exist: services/knowledge/search/metrics.py, tests/knowledge/search/test_filtered_hnsw.py.
- Commits `1cdde00`, `8493005`, `bddb9e4` exist in `git log`.
