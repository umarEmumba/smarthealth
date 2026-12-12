---
phase: 06-scoped-semantic-search-and-relevance
plan: 07
subsystem: api
tags: [langchain-core, retriever, canary, phi, tracing, callbacks, semantic-search]
status: complete

requires:
  - phase: 06-scoped-semantic-search-and-relevance
    provides: "06-01 search route and seed matrix; 06-02 langchain-core in the venv; 06-05 service spans and metrics; 06-06 body cap and no-echo 422"
provides:
  - "services/knowledge/retriever.py: ScopedKnowledgeRetriever (BaseRetriever), build_retriever, METADATA_KEYS, TRACING_ENV_VARS, TracingEnabledError, assert_tracing_off"
  - "Equality proof: ainvoke returns the same (document_id, ordinal) list and scores as POST /api/knowledge/search across five role/clinic/query cases"
  - "Query-text canary over logs, stdout, stderr, caplog, spans, metric text and error bodies on 200/401/403/413/422/503 and the retriever paths"
affects: [06-08, 06-09, 06-10, phase-08-RET-07]

actuals:
  tokens: 9500
  tasks: 3
  commits: 3
plan_head_before: ab9e18f8092d8fc4436e0902dfa433ebc02a8ac5
plan_head_after: 6481e345aef06f2c47029431e5e327261fb832c8
commits: 3

tech-stack:
  added: []
  patterns:
    - "thin framework adapter over our own service: no retrieval logic in the adapter, only a result mapping"
    - "tracing refusal checked before the framework configures callbacks, not only inside the retrieval method"
    - "canary harness with positive controls and a verified-by-mutation leak detection"

key-files:
  created:
    - services/knowledge/retriever.py
    - tests/knowledge/search/test_retriever_adapter.py
    - tests/knowledge/search/test_query_canary.py
  modified: []

key-decisions:
  - "ainvoke is overridden to assert tracing is off BEFORE super().ainvoke: LangChain starts its tracer while configuring callbacks, ahead of _aget_relevant_documents, so a check only inside the retrieval method would be too late"
  - "invoke is overridden to raise NotImplementedError immediately, so no callback handler ever sees a sync call"
  - "the bounds ValueError is raised outside the pydantic except block so neither __cause__ nor __context__ carries the ValidationError (its message embeds the query)"
  - "stdout and stderr are captured with capfd, not capsys: structlog's cached PrintLogger holds a stdout file object created earlier"

patterns-established:
  - "find_canary(sinks, canary) returns sink names only, never the matched text"

requirements-completed: [RET-07, RET-01]

duration: 30min
completed: 2026-12-13
---

# Phase 6 Plan 07: LangChain retriever adapter and query canary Summary

**The Week 5 assistant can call the exact same scoped search through a `langchain-core` `BaseRetriever` that refuses to run with tracing on, and a canary test proves the query text reaches no log, stream, metric, span or error body on any API or retriever path.**

## Accomplishments

- `ScopedKnowledgeRetriever` takes a `Principal` (never a token) and the same `SearchService`; `_aget_relevant_documents` builds a `SearchRequest`, awaits `service.search`, and maps hits to `Document(page_content=text, id="document_id:ordinal", metadata={document_id, ordinal, title, page, section, score, abstain})`. No logging, no callbacks, no vectors. It imports only `langchain_core.retrievers`, `.documents` and `.callbacks`.
- Safety: tracing variables (`LANGSMITH_TRACING`, `LANGSMITH_TRACING_V2`, `LANGCHAIN_TRACING_V2`, `LANGCHAIN_TRACING`; truthy = 1/true/yes/on, any case) refuse construction and every `ainvoke`; sync `invoke` raises a fixed `NotImplementedError`; a bounds violation is `ValueError("query rejected by search bounds")` with no cause or context; a foreign clinic raises `ScopeDenied` before the embedder is called.
- Import graph: a subprocess import of `services.knowledge.app`, `search.service` and `api.search` finds no `langchain_core` module; an AST check shows `retriever.py` is the only knowledge module importing LangChain and only from the three allowed submodules.
- Canary (`CANARY-QUERY-<uuid4 hex>`, checked whole and by its hex tail) over seven sinks (structlog, stdout, stderr, caplog at DEBUG, local-tracer spans with name/attributes/events/status, default Prometheus registry text, response and exception text). Positive controls cover each sink kind including a leak through the search service's own cached logger. All 200/401/403/413/422/422-query_too_long/503 paths and the retriever success, `ScopeDenied` and bounds-error paths are clean. The default `AsyncCallbackManager.configure(None, None, verbose=False)` has no handlers. `test_an_explicit_callback_handler_receives_the_query_by_framework_design` documents that an explicit handler does receive the query (OD-4), while the adapter's sinks stay clean.
- The harness was checked for blindness by mutation: a temporary `q=<query>` field added to the `knowledge.search` log event made five canary tests fail; the edit was reverted (`git status` clean for `services/`).

## Task Commits

1. Task 1 (tracer): retriever and API-equality tests - `e338756`
2. Task 2: tracing refusal, async-only, bounded errors, import graph - `d0c1b2d`
3. Task 3: query-text canary - `6481e34`

Tracer gate: the Task 1 verify command passed end to end (6 passed) before Task 2 expanded.

## Verification

- `tests/knowledge/search/test_retriever_adapter.py`: 40 passed (plan required at least 11); with `tests/libs/test_dependency_extras.py`: 62 passed.
- `tests/knowledge/search/test_query_canary.py`: 14 passed (plan required at least 10).
- whole `tests/knowledge/search` directory with `-m "not e2e"`: 143 passed.
- `tests/libs/test_dependency_extras.py tests/knowledge/test_no_patient_client.py`: 29 passed.
- `import sys, services.knowledge.app` acceptance one-liner exits 0.
- Tracing variables unset in every run; nothing installed.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 2 - Missing critical functionality] Tracing refusal moved ahead of LangChain's callback configuration**
- **Found during:** Task 2
- **Issue:** The plan placed `assert_tracing_off` at construction and at the start of `_aget_relevant_documents`. `BaseRetriever.ainvoke` configures the callback manager and fires `on_retriever_start` BEFORE it calls `_aget_relevant_documents`, so with tracing enabled after construction LangChain would already have started its tracer with the query.
- **Fix:** `ScopedKnowledgeRetriever.ainvoke` is overridden to call `assert_tracing_off()` then `super().ainvoke`; the in-method check stays as defence in depth. `invoke` is overridden to raise the fixed `NotImplementedError` before any callback runs.
- **Files modified:** services/knowledge/retriever.py
- **Commit:** d0c1b2d

**2. Signature note (not a defect):** `find_canary` takes `(sinks: Mapping[str, str], canary: str)` and returns sink names, rather than `find_canary(texts)`, so the canary can be per-test. Plan acceptance criteria are unaffected.

No leak was found by the canary; none of the four contingent source files (`search/service.py`, `api/search.py`, `app.py`, `embedder_client.py`) needed a change.

## Known Limitations

- The span sink covers spans created through the tracer injected into `SearchService`. Spans from FastAPI auto-instrumentation go to the process-global provider (which the suite runs disabled) and are not exported to the capture; that instrumentation records method, route and status, not bodies (see `libs/observability/otel.py`).
- An explicitly configured LangChain callback handler receives the query by framework design (documented by test and by the module docstring); callers must not configure handlers that persist or ship it.

## Known Stubs

None.

## Threat Flags

None. No new endpoints, auth paths or schema; T-6-25, T-6-27, T-6-28 and T-6-29 are mitigated and tested; T-6-26 is transferred (the adapter takes a `Principal` only; Week 5 owns deriving it from a verified token).

## Self-Check: PASSED

- services/knowledge/retriever.py, tests/knowledge/search/test_retriever_adapter.py, tests/knowledge/search/test_query_canary.py: present
- commits e338756, d0c1b2d, 6481e34: present
