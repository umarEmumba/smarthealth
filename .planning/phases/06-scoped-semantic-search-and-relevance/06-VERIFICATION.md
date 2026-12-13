---
phase: 06-scoped-semantic-search-and-relevance
verified: 2026-12-13T15:00:00Z
status: human_needed
score: 5/5 must-haves verified
covered_files:
  - docs/knowledge-retrieval-decisions.md
  - services/knowledge/api/search.py
  - services/knowledge/evaluation/runner.py
  - services/knowledge/retriever.py
  - services/knowledge/scope.py
  - services/knowledge/search/repository.py
  - services/knowledge/search/service.py
covered_digest: "v2:sha256:8afe092c2757586e5e2fb93a8055101fb2fd296ecbf059e3ee7efd3bb45e0e41"
behavior_unverified: 0
overrides_applied: 0
gaps: []
deferred: []
human_verification:
  - test: "Owner acknowledgement of the RET-03 recall limitation on the live store"
    expected: "Owner confirms KNOWLEDGE_SEARCH_MODE=ann stays the default knowing the corrected diagnostic shows overlap@10 of about 0.45 when forced onto HNSW (0.9465 on the planner's own plan, single run). Already decided by the owner; recorded here so it is not silently absorbed into a clean pass."
    why_human: "A product and risk decision, not a code defect. No test gates live-store recall, and which production statements the planner sends through the index is not measured."
  - test: "Clean rebuild of the knowledge image"
    expected: "docker compose build knowledge (no overlay), restart, then the real-model gate (tests/knowledge/relevance/test_real_model_bar.py) and the evaluate CLI still pass."
    why_human: "The running image was refreshed by docker cp/overlay. The gate passed against the overlaid container (verified below). A from-scratch build is unproven."
---

# Phase 6: Scoped Semantic Search and Relevance Verification Report

**Phase Goal:** An authenticated user can search the knowledge base through the gateway. They get cited, relevant chunks limited to what their role and clinic may see. The relevance bar is one a broken embedder cannot pass. The same scoped search is available as a LangChain retriever for the Week 5 assistant.
**Verified:** 2026-12-13
**Status:** human_needed (no gaps found; two owner/ops items are recorded and non-blocking)
**Re-verification:** No, initial verification

## Goal Achievement

### Observable Truths (ROADMAP success criteria)

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | `POST /api/knowledge/search` via the gateway returns top-k chunks with scores and citations, never vectors; query text in no log line or span | VERIFIED | Route `/api/knowledge` is in `services/gateway/routing.py:42`. Live call without a token returns 401. `SearchResponse` carries text, score, ordinal and a citation of document_id, title, page, section (`search/service.py`). `tests/knowledge/search/test_query_canary.py` covers the 200, 401, 403, 413, 422, 422-too-long, 503 and retriever paths. 170 search tests passed. |
| 2 | Role x clinic negative tests show no above-role and no cross-clinic results, other clinic gives 403, predicates in the same SQL statement (OD-2 exception honoured) | VERIFIED | `scope.py` `resolve_scope` implements the OD-2 rule table. The audience, clinic and `generations.status='active'` predicates sit in the same SELECT as `ORDER BY embedding <=> ... LIMIT` (`search/repository.py` `_SEARCH_SQL`). `api/search.py` maps `ScopeDenied` to 403. `test_scope_matrix.py`, `test_scope.py` and `test_search_api.py` pass. |
| 3 | Filtered search returns k results whenever at least k match; EXPLAIN with seqscan off shows the HNSW index path | VERIFIED, with a recall limitation (see RET-03) | `scoped_search` sets `hnsw.iterative_scan=relaxed_order` and `ef_search` via `set_config(..., true)` (transaction-local). A short ANN answer re-runs as an exact scan in the same transaction. `test_iterative_scan_returns_k_when_k_match`, `test_short_ann_result_falls_back_to_exact` and `test_explain_shows_the_hnsw_index_with_seqscan_off` pass. The EXPLAIN test runs the production `search_statement()` with `force_hnsw`, on a 3,000-vector fixture. |
| 4 | Golden set scored with hit@1/3/5 and MRR vs BM25 and random baselines, from a CLI and a non-skippable pytest; real model clears the bar, random fails it, OOS below a calibrated abstain threshold | VERIFIED | I ran the CLI in the live knowledge container: verdict passed, no failures, model all-MiniLM-L6-v2, bar_sha256 matches. Dense overall is hit@3 0.889, hit@5 0.972, MRR 0.800. The floors are 0.85, 0.90 and 0.75. The relative gates are dense MRR and hit@3 at least BM25. `tests/knowledge/relevance` ran 63 passed, 0 skipped, including `test_real_model_bar.py`, `test_broken_embedders.py` and `test_ann_diagnostic.py`. The abstain threshold is 0.55 (calibrated, pinned to model, corpus and golden version); all 7 OOS queries are below it. |
| 5 | Oversized body or query rejected; 503 (not empty) when the embedder is down; same scoped search callable as a langchain-core `BaseRetriever` with the same results as the API | VERIFIED | `test_search_bounds.py` covers 413 at the declared and chunked cap, 422 without echo, `test_embedder_down_is_503_never_empty` and the database-failure 503. `test_retriever_adapter.py::test_retriever_returns_the_same_results_as_the_api` passes. The langchain-core pin is `==1.9.4` in a separate `retriever` extra. Static guards test that the API process never imports langchain. |

**Score:** 5/5 truths verified, 0 behavior-unverified.

### How RET-03 is and is not satisfied (stated precisely)

Satisfied as written. The requirement text is "returns k results whenever k matching chunks exist (iterative HNSW scan set per transaction), and an EXPLAIN test shows the index path with sequential scans disabled". All three parts hold in code and tests. The k-guarantee comes from the combination of the iterative scan and the exact fallback in `repository.py`. A short ANN answer is repaired by an exact scan in the same transaction (OD-1).

Not covered, and not claimed by the requirement:
- The fallback fires only on a short result. A full set of k rows from the HNSW graph is returned as is, and its recall can be lower than exact.
- Corrected diagnostic after the CR-01 fix (commit 9c0aef3). Verified in `evaluation/runner.py::_exact_and_ann`: each mode now runs in its own transaction, and the ann leg sets `enable_seqscan` and `enable_sort` off.

| Measurement | overlap@10 mean | short results |
|---|---|---|
| Eval store, ann leg on HNSW (262 chunks) | 1.0 | 0 |
| Live store, planner's own plan (single run) | 0.9465 | 0 |
| Live store, ann leg forced onto HNSW (3 runs) | about 0.4465 to 0.4488 | 1, repaired by the fallback |

- The live store carries 33,267 active catalog chunks and about 31.8k retired chunks that HNSW still indexes. This is the likely cause. It is not proven.
- No test gates live-store recall. The eval-store figure (1.0) is a weak guard at 262 chunks.
- The default stays `KNOWLEDGE_SEARCH_MODE=ann` by owner decision. `exact` is documented as the operator option.
- The decision record (`docs/knowledge-retrieval-decisions.md`) was corrected in 9c0aef3 and now states this plainly.

I treat this as a documented known limitation, not a failed truth, as instructed. The CR-01 regression test (`test_ann_diagnostic.py`) passes and checks the planner state and the index in the plan.

### Required Artifacts

| Artifact | Status | Details |
|---|---|---|
| `services/knowledge/search/repository.py` | VERIFIED | One scoped statement, bound parameters only, transaction-local settings, fallback. |
| `services/knowledge/search/service.py` | VERIFIED | Scope first, embed before the session opens, fixed exceptions, metrics and spans free of query text. |
| `services/knowledge/api/search.py` | VERIFIED | Wired into the app. 403, 422 and 503 mapping. |
| `services/knowledge/scope.py` | VERIFIED | Pure OD-2 resolver, fail closed on a malformed claim. |
| `services/knowledge/retriever.py` | VERIFIED | `BaseRetriever` adapter. Refuses tracing and sync calls. |
| `services/knowledge/evaluation/*`, `evaluate.py`, `data/golden/relevance_bar.json` | VERIFIED | Run in the live container, exit 0. |
| `libs/body_limit.py` | VERIFIED | Exercised by the 413 tests, including chunked bodies. |

### Key Links

| From | To | Status |
|---|---|---|
| Gateway `/api/knowledge` | knowledge service | WIRED (routing.py, live 401) |
| `api/search.py` | `SearchService`, `scoped_search` | WIRED |
| Retriever | the same `SearchService` | WIRED (equality test passes) |
| Eval runner | production `scoped_search` | WIRED (the live container holds `_exact_and_ann`) |

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|---|---|---|---|
| Search suite | `pytest tests/knowledge/search tests/knowledge/test_scope.py -m "not e2e"` | 170 passed | PASS |
| Relevance suite | `pytest tests/knowledge/relevance -m "not e2e"` | 63 passed, 0 skipped | PASS |
| Real-model CLI in the container | `docker compose exec knowledge python -m services.knowledge.evaluate --format json` | verdict passed | PASS |
| Gateway without a token | `POST /api/knowledge/search` | 401 | PASS |
| Container has the CR-01 fix | `grep -c _exact_and_ann` in the container's runner.py | 3 | PASS |

### Requirements Coverage

| Requirement | Source plans | Status | Evidence |
|---|---|---|---|
| RET-01 | 06-01, 06-05, 06-06, 06-07, 06-10 | SATISFIED | Truth 1 |
| RET-02 | 06-01, 06-04, 06-10 | SATISFIED | Truth 2 |
| RET-03 | 06-05, 06-10 | SATISFIED as written, with the recall limitation above | Truth 3 |
| RET-04 | 06-03, 06-08, 06-09, 06-10 | SATISFIED | Truth 4 |
| RET-05 | 06-06, 06-10 | SATISFIED | Truth 5 |
| RET-07 | 06-02, 06-07, 06-10 | SATISFIED | Truth 5 |

All six phase IDs appear in plan frontmatter and are marked Complete in REQUIREMENTS.md. There are no orphaned requirements: RET-06 and RET-08 are mapped to Phase 8 and RET-09 is deferred.

### Anti-Patterns Found

| File | Pattern | Severity | Impact |
|---|---|---|---|
| Phase 6 source files | TBD, FIXME and XXX markers | None found | n/a |
| `06-REVIEW.md` WR-01 | `evaluate.py` does not map DB or OS errors to exit 2; a traceback exits 1, the same as "bar failed" | Warning | Tooling only. The CI cannot tell infrastructure down from a failed bar. |
| `06-REVIEW.md` WR-02 and WR-03 | `eval_store` cleanup can orphan an `eval_*` schema; the failure-path drop is untested | Warning | Tooling only. Throwaway schema in the live `knowledge_db`. |
| `06-REVIEW.md` WR-04 | Search embedder `httpx.AsyncClient` is never closed | Warning | Leaks a pool per retriever built. Matters for the Week 5 assistant. |
| `06-SECURITY-GATE.json` | Records APPROVED with 0 findings | Warning | Stale relative to 06-REVIEW. That gate reviewed the tree before the review found CR-01. The Semgrep findings (12 `avoid-sqlalchemy-text`) are dispositioned as false positives with stated reasons. |

WR-01 to WR-04 are unfixed. They are advisory and block no success criterion. Recommended for Phase 7 or Phase 8 hygiene.

### Regression

The 06-TEST-FINAL.txt compare against the Phase 5 baseline reports no new failures (15 non-e2e failures and 33 e2e failures plus 21 errors, identical ids to the baseline). I did not re-run the full suite. The failures are trace, Kafka, Grafana and k6 tests against an environment where Jaeger and connect-init are not healthy, and are unrelated to Phase 6.

### Human Verification Required

1. **Recall limitation acknowledgement (RET-03).** Test: owner re-confirms keeping `KNOWLEDGE_SEARCH_MODE=ann` given the corrected diagnostic numbers. Expected: the decision is recorded (it already is in the decision record). Why human: product and risk trade-off, and live-store recall is not test-gated.
2. **Clean image rebuild.** Test: `docker compose build knowledge` without overlay, restart, rerun the real-model gate. Expected: still passes. Why human: the build and restart touch the running stack. The overlaid container passes today.

### Gaps Summary

No gaps. All five roadmap success criteria and all six requirement IDs are backed by code, passing targeted tests and a live-container run. Two items stay open and honestly flagged:
- The live-store HNSW recall loss is real, measured and untested by any gate.
- The image has not been rebuilt cleanly.

---

_Verified: 2026-12-13_
_Verifier: Claude (gsd-verifier)_
