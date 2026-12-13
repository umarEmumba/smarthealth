---
phase: 06-scoped-semantic-search-and-relevance
verified: 2026-12-13T16:00:00Z
status: passed
score: 5/5 must-haves verified
covered_files:
  - .planning/phases/06-scoped-semantic-search-and-relevance/06-01-PLAN.md
  - .planning/phases/06-scoped-semantic-search-and-relevance/06-01-SUMMARY.md
  - .planning/phases/06-scoped-semantic-search-and-relevance/06-02-PLAN.md
  - .planning/phases/06-scoped-semantic-search-and-relevance/06-02-SUMMARY.md
  - .planning/phases/06-scoped-semantic-search-and-relevance/06-03-PLAN.md
  - .planning/phases/06-scoped-semantic-search-and-relevance/06-03-SUMMARY.md
  - .planning/phases/06-scoped-semantic-search-and-relevance/06-04-PLAN.md
  - .planning/phases/06-scoped-semantic-search-and-relevance/06-04-SUMMARY.md
  - .planning/phases/06-scoped-semantic-search-and-relevance/06-05-PLAN.md
  - .planning/phases/06-scoped-semantic-search-and-relevance/06-05-SUMMARY.md
  - .planning/phases/06-scoped-semantic-search-and-relevance/06-06-PLAN.md
  - .planning/phases/06-scoped-semantic-search-and-relevance/06-06-SUMMARY.md
  - .planning/phases/06-scoped-semantic-search-and-relevance/06-07-PLAN.md
  - .planning/phases/06-scoped-semantic-search-and-relevance/06-07-SUMMARY.md
  - .planning/phases/06-scoped-semantic-search-and-relevance/06-08-PLAN.md
  - .planning/phases/06-scoped-semantic-search-and-relevance/06-08-SUMMARY.md
  - .planning/phases/06-scoped-semantic-search-and-relevance/06-09-PLAN.md
  - .planning/phases/06-scoped-semantic-search-and-relevance/06-09-SUMMARY.md
  - .planning/phases/06-scoped-semantic-search-and-relevance/06-10-PLAN.md
  - .planning/phases/06-scoped-semantic-search-and-relevance/06-10-SUMMARY.md
  - data/golden/relevance_bar.json
  - docs/knowledge-retrieval-decisions.md
  - libs/body_limit.py
  - services/knowledge/api/search.py
  - services/knowledge/evaluate.py
  - services/knowledge/evaluation/runner.py
  - services/knowledge/retriever.py
  - services/knowledge/scope.py
  - services/knowledge/search/repository.py
  - services/knowledge/search/service.py
covered_digest: "v2:sha256:8b99fca7fc8fd993c2a6f7e51354f00e63fd07a502c4b2fc24af01804e74178f"
behavior_unverified: 0
overrides_applied: 0
re_verification:
  previous_status: human_needed
  previous_score: 5/5
  gaps_closed: []
  gaps_remaining: []
  regressions: []
gaps: []
deferred: []
---

# Phase 6: Scoped Semantic Search and Relevance Verification Report

**Phase Goal:** An authenticated user can search the knowledge base through the gateway. They get cited, relevant chunks limited to what their role and clinic may see. The relevance bar is one a broken embedder cannot pass. The same scoped search is available as a LangChain retriever for the Week 5 assistant.
**Verified:** 2026-12-13
**Status:** passed (no gaps; known limitations recorded below, none blocks a success criterion)
**Re-verification:** Yes. The previous report was `human_needed` with two owner/ops items. Both are now resolved (see "Resolved human items"). No covered source file changed since commit 9c0aef3. The earlier digest was not computed by the gsd-tools algorithm and its covered-file list omitted the phase PLAN and SUMMARY files, which the staleness check requires. This report's digest comes from `query verification.fingerprint`.

## Goal Achievement

### Observable Truths (ROADMAP success criteria)

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | `POST /api/knowledge/search` via the gateway returns top-k chunks with scores and citations, never vectors; query text in no log line or span | VERIFIED | Route `/api/knowledge` is in `services/gateway/routing.py:42`. `SearchResponse` carries text, score, ordinal and a citation of document_id, title, page, section (`search/service.py`). `tests/knowledge/search/test_query_canary.py` covers the 200, 401, 403, 413, 422, 503 and retriever paths. Search suite passes in this run. |
| 2 | Role x clinic negative tests show no above-role and no cross-clinic results, other clinic gives 403, predicates in the same SQL statement (OD-2 exception honoured) | VERIFIED | `scope.py` `resolve_scope` implements the OD-2 rule table. The audience, clinic and `generations.status='active'` predicates sit in the same SELECT as `ORDER BY embedding <=> ... LIMIT` (`search/repository.py` `_SEARCH_SQL`). `api/search.py` maps `ScopeDenied` to 403. `test_scope_matrix.py`, `test_scope.py` and `test_search_api.py` pass. |
| 3 | Filtered search returns k results whenever at least k match; EXPLAIN with seqscan off shows the HNSW index path | VERIFIED, with a recall limitation (see below) | `scoped_search` sets `hnsw.iterative_scan=relaxed_order` and `ef_search` transaction-locally. A short ANN answer re-runs as an exact scan in the same transaction. `test_iterative_scan_returns_k_when_k_match`, `test_short_ann_result_falls_back_to_exact` and `test_explain_shows_the_hnsw_index_with_seqscan_off` pass. |
| 4 | Golden set scored with hit@1/3/5 and MRR vs BM25 and random baselines, from a CLI and a non-skippable pytest; real model clears the bar, random fails it, OOS below a calibrated abstain threshold | VERIFIED | `tests/knowledge/relevance` passes with `test_real_model_bar.py`, `test_broken_embedders.py` and `test_ann_diagnostic.py` included. After the clean rebuild (UAT test 2), `python -m services.knowledge.evaluate --format json` in the rebuilt container exited 0 with verdict passed true and no failures. Dense overall hit@3 0.889, hit@5 0.972, MRR 0.800 against floors 0.85, 0.90, 0.75. The abstain threshold is 0.55 and all 7 OOS queries fall below it. |
| 5 | Oversized body or query rejected; 503 (not empty) when the embedder is down; same scoped search callable as a langchain-core `BaseRetriever` with the same results as the API | VERIFIED | `test_search_bounds.py` covers 413 (declared and chunked), 422 without echo, `test_embedder_down_is_503_never_empty` and the database-failure 503. `test_retriever_adapter.py::test_retriever_returns_the_same_results_as_the_api` passes. langchain-core is pinned `==1.9.4` in a separate `retriever` extra. |

**Score:** 5/5 truths verified, 0 behavior-unverified.

### Fresh checks in this run

| Check | Command | Result |
|---|---|---|
| Search, relevance and scope suites | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/search tests/knowledge/relevance tests/knowledge/test_scope.py -m "not e2e"` | 233 passed, 0 failed, 0 skipped (218.8 s) |
| Source drift since the CR-01 fix | `git diff 9c0aef3 HEAD --stat -- services libs tests docs data` | empty; `git status` on those paths clean |
| CR-01 fix present | `grep -c _exact_and_ann services/knowledge/evaluation/runner.py` | 3 |
| Gateway route | `services/gateway/routing.py:42` | `("/api/knowledge", "knowledge")` |
| Debt markers (TBD, FIXME, XXX) in the Phase 6 source files | grep | none |
| Clean rebuild and gate (recorded in `06-UAT.md`, test 2, not re-run by me) | `docker compose build knowledge knowledge-worker`, then `evaluate --format json` in the container | build exit 0, both services healthy, evaluate exit 0, verdict passed |

### Resolved human items (both closed, see `06-UAT.md`, status complete, 2/2 pass)

1. **Recall limitation acknowledgement (RET-03).** The owner acknowledged that `KNOWLEDGE_SEARCH_MODE=ann` stays the default despite the measured HNSW recall loss. This is a documented limitation tracked as an open follow-up, not a defect closed by code.
2. **Clean image rebuild.** A from-scratch `docker compose build knowledge knowledge-worker` (no overlay, no `docker cp`) succeeded. Both services are healthy on the new image. The container holds `data/golden` and the CR-01 fix. The evaluate CLI exits 0 with verdict passed.

### How RET-03 is and is not satisfied (stated precisely)

Satisfied as written. The requirement text is "returns k results whenever k matching chunks exist (iterative HNSW scan set per transaction), and an EXPLAIN test shows the index path with sequential scans disabled". All three parts hold in code and tests. The k-guarantee comes from the iterative scan plus the exact fallback in `repository.py` (OD-1).

Known limitation, not claimed by the requirement:
- The fallback fires only on a short result. A full set of k rows from the HNSW graph is returned as is, and its recall can be lower than an exact scan.
- Corrected diagnostic after CR-01 (commit 9c0aef3, `evaluation/runner.py::_exact_and_ann`): each mode runs in its own transaction, and the ann leg disables seqscan and sort.

| Measurement | overlap@10 mean | short results |
|---|---|---|
| Eval store, ann leg on HNSW (262 chunks) | 1.0 | 0 |
| Live store, planner's own plan (single run) | 0.9465 | 0 |
| Live store, ann leg forced onto HNSW (3 runs) | about 0.4465 to 0.4488 | 1, repaired by the fallback |

- The live store carries 33,267 active catalog chunks and about 31.8k retired chunks that HNSW still indexes. This is the likely cause. It is not proven.
- No test gates live-store recall. The eval-store figure of 1.0 is a weak guard at 262 chunks. Which production statements the planner sends through the index is not measured.
- `exact` mode is documented as the operator option. The decision record (`docs/knowledge-retrieval-decisions.md`) states this plainly.

I treat this as a documented known limitation with owner sign-off, not a failed truth.

### Required Artifacts

| Artifact | Status | Details |
|---|---|---|
| `services/knowledge/search/repository.py` | VERIFIED | One scoped statement, bound parameters only, transaction-local settings, exact fallback. |
| `services/knowledge/search/service.py` | VERIFIED | Scope first, embed before the session opens, fixed exceptions, metrics and spans free of query text. |
| `services/knowledge/api/search.py` | VERIFIED | Wired into the app. 403, 422 and 503 mapping. |
| `services/knowledge/scope.py` | VERIFIED | Pure OD-2 resolver, fails closed on a malformed claim. |
| `services/knowledge/retriever.py` | VERIFIED | `BaseRetriever` adapter over the same `SearchService`. |
| `services/knowledge/evaluation/*`, `evaluate.py`, `data/golden/relevance_bar.json` | VERIFIED | CLI exits 0 in the rebuilt container. |
| `libs/body_limit.py` | VERIFIED | Exercised by the 413 tests, including chunked bodies. |

### Key Links

| From | To | Status |
|---|---|---|
| Gateway `/api/knowledge` | knowledge service | WIRED (`routing.py:42`) |
| `api/search.py` | `SearchService`, `scoped_search` | WIRED |
| Retriever | the same `SearchService` | WIRED (equality test passes) |
| Eval runner | production `scoped_search` | WIRED |

### Requirements Coverage

| Requirement | Source plans | Status | Evidence |
|---|---|---|---|
| RET-01 | 06-01, 06-05, 06-06, 06-07, 06-10 | SATISFIED | Truth 1 |
| RET-02 | 06-01, 06-04, 06-10 | SATISFIED | Truth 2 |
| RET-03 | 06-05, 06-10 | SATISFIED as written, with the recall limitation above | Truth 3 |
| RET-04 | 06-03, 06-08, 06-09, 06-10 | SATISFIED | Truth 4 |
| RET-05 | 06-06, 06-10 | SATISFIED | Truth 5 |
| RET-07 | 06-02, 06-07, 06-10 | SATISFIED | Truth 5 |

All six IDs appear in plan frontmatter and are marked Complete in REQUIREMENTS.md. No orphans: RET-06 and RET-08 map to Phase 8, RET-09 is deferred.

### Anti-Patterns and Known Unfixed Items

| Item | Severity | Impact |
|---|---|---|
| `06-REVIEW.md` WR-01: `evaluate.py` does not map DB or OS errors to exit 2; a traceback exits 1, the same as "bar failed" | Warning, unfixed | Tooling only. CI cannot tell infrastructure down from a failed bar. |
| WR-02 and WR-03: `eval_store` cleanup can orphan an `eval_*` schema; the failure-path drop is untested | Warning, unfixed | Tooling only. Throwaway schema in the live `knowledge_db`. |
| WR-04: the search embedder `httpx.AsyncClient` is never closed | Warning, unfixed | Leaks a pool per retriever built. Matters for the Week 5 assistant. |
| `06-SECURITY-GATE.json` records APPROVED with 0 findings | Warning, stale | That gate reviewed the tree before the code review found CR-01 and was not re-run after the fix. The 12 `avoid-sqlalchemy-text` Semgrep findings are dispositioned as false positives with stated reasons. A re-run is recommended before release. |

WR-01 to WR-04 are advisory and block no success criterion. Recommended for Phase 7 or Phase 8 hygiene.

### Regression

`06-TEST-FINAL.txt` against the Phase 5 baseline reports no new failures (same failing ids as the baseline: trace, Kafka, Grafana and k6 tests against an environment where Jaeger and connect-init are not healthy, unrelated to Phase 6). I did not re-run the full suite.

### Gaps Summary

No gaps. All five roadmap success criteria and all six requirement IDs are backed by code, 233 passing targeted tests and a clean-rebuild gate run. Open follow-ups, none blocking: the live-store HNSW recall loss (owner-acknowledged, ungated), WR-01 to WR-04, and a re-run of the security gate after the CR-01 fix.

---

_Verified: 2026-12-13_
_Verifier: Claude (gsd-verifier)_
