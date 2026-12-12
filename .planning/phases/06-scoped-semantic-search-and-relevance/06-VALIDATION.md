---
phase: "6"
slug: "scoped-semantic-search-and-relevance"
# status lifecycle: draft (seeded by plan-phase) → validated (set by validate-phase §6)
# audit-milestone §5.5 distinguishes NOT-VALIDATED (draft) from PARTIAL (validated + nyquist_compliant: false) (#2117)
status: draft
nyquist_compliant: true
wave_0_complete: false
created: "2026-12-11"
---

# Phase 6 — Validation Strategy

> Per-phase validation contract for feedback sampling during execution.

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | pytest 9.1.1 + pytest-asyncio 1.4.0 (`asyncio_mode = "auto"`), markers `integration` and `e2e` |
| **Config file** | `pyproject.toml` `[tool.pytest.ini_options]` (exists) |
| **Quick run command** | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/search tests/knowledge/relevance tests/knowledge/test_scope.py -q -m "not e2e"` |
| **Full suite command** | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/ -m "not e2e" -q -rfE -p no:cacheprovider --deselect tests/provider/test_provider_tracer.py::test_admin_registers_provider_through_gateway`, then the e2e section command of `05-TEST-FINAL.txt`, then `python scripts/compare_test_outcomes.py .planning/phases/05-corpus-and-ingestion/05-TEST-FINAL.txt .planning/phases/06-scoped-semantic-search-and-relevance/06-TEST-FINAL.txt` |
| **Estimated runtime** | per-task commands 5-60 s; real-model gate 60-300 s (docker exec, guard 300 s); full non-e2e suite about 35 min, e2e about 42 min (Phase 5 measurements) |

---

## Sampling Rate

- **After every task commit:** run that task's `<automated>` command (the touched module's test file)
- **After every plan wave:** `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge tests/libs/test_dependency_extras.py tests/embedder/test_api.py tests/gateway -q -m "not e2e"`
- **Before `/gsd-verify-work`:** full suite compared against the Phase 5 baseline (06-10 Task 1), real-model gate green after the image rebuild (06-09), Semgrep and code-review gate recorded (06-10)
- **Max feedback latency:** 60 s for every task except the real-model gate (300 s guard) and the phase gate

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Threat Ref | Secure Behavior | Test Type | Automated Command | File Exists | Status |
|---------|------|------|-------------|------------|-----------------|-----------|-------------------|-------------|--------|
| 6-01-01 | 01 | 1 | RET-01, RET-02 | T-6-01, T-6-03..T-6-07 | scope from verified token (malformed non-admin clinic claim denied with 403, absent claim follows OD-2, admin unaffected), predicate and active join in one statement, no vectors in body, transaction-local GUCs, an uncomposed service answers the fixed 503 | integration (tracer, 9 files, three-chunk fixtures in the test module, injected query embedder) | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/search/test_search_api.py tests/knowledge/test_status.py tests/knowledge/test_no_patient_client.py -q` | ❌ W0 (created by this task) | ⬜ pending |
| 6-01-02 | 01 | 1 | RET-01, RET-02 | T-6-02 | tracer fixtures moved to the shared conftest.py in a test package; shared seed matrix pinned; admin never sees retired or building generation rows | integration | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/search/test_search_api.py -q` | ❌ W0 (conftest.py and package marker created by this task) | ⬜ pending |
| 6-01-03 | 01 | 1 | RET-01 | T-6-04, T-6-05, T-6-06 | query embed contract; exceptions never carry the query; production composition root builds the search service once; catalog and document citations | unit + integration | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/search/test_embed_query.py tests/knowledge/search/test_search_api.py tests/knowledge/ingest/test_document_ingest.py -q` | ❌ W0 | ⬜ pending |
| 6-02-01 | 02 | 1 | RET-07 | T-6-08, T-6-SC | per-package blocking-human verdict before any install | manual gate | n/a (checkpoint:human-verify, gate blocking-human) | n/a | ⬜ pending |
| 6-02-02 | 02 | 1 | RET-07 | T-6-08, T-6-09 | exact pin in a separate extra, no image installs it, no tracing variables in Compose | static | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/libs/test_dependency_extras.py -q` | ✅ (extend) | ⬜ pending |
| 6-03-01 | 03 | 1 | RET-04 | T-6-10, T-6-11 | golden set untouched; strict bar schema | unit (tracer) | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/relevance/test_metrics.py tests/knowledge/test_golden_set.py -q` | ❌ W0 | ⬜ pending |
| 6-03-02 | 03 | 1 | RET-04 | — | deterministic baselines; RRF never imported by the API | unit | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/relevance/test_baselines.py -q` | ❌ W0 | ⬜ pending |
| 6-03-03 | 03 | 1 | RET-04 | T-6-11, T-6-12 | floors never written by calibration; failures carry no query | unit | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/relevance/test_bar.py -q` | ❌ W0 | ⬜ pending |
| 6-04-01 | 04 | 2 | RET-02 | T-6-14 | front_desk at A sees exactly its scope; B request is 403 before embedding | integration (tracer) | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/search/test_scope_matrix.py tests/knowledge/test_golden_set.py -q` | ❌ W0 | ⬜ pending |
| 6-04-02 | 04 | 2 | RET-02 | T-6-13..T-6-16 | 4 roles x 2 clinics, unbound (absent claim), malformed non-admin claim 403 before embedding with admin unaffected, admin, inactive generations, same-statement predicates | unit + integration | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/test_scope.py tests/knowledge/search/test_scope_matrix.py -q` | ❌ W0 | ⬜ pending |
| 6-05-01 | 05 | 2 | RET-03 | T-6-17 | iterative scan returns k of 45 matching among 3,000; EXPLAIN shows ix_chunks_embedding_hnsw | integration (tracer) | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/search/test_filtered_hnsw.py -q -k "iterative_scan_returns_k or explain_shows"` | ❌ W0 | ⬜ pending |
| 6-05-02 | 05 | 2 | RET-03 | T-6-17, T-6-18, T-6-20 | exact fallback, exact mode, settings revert on pooled connection | integration | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/search/test_filtered_hnsw.py -q` | ❌ W0 | ⬜ pending |
| 6-05-03 | 05 | 2 | RET-01, RET-03 | T-6-19 | fixed metric labels; span attributes without query | integration | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/search/test_filtered_hnsw.py tests/knowledge/search/test_search_api.py -q` | ❌ W0 | ⬜ pending |
| 6-06-01 | 06 | 3 | RET-05 | T-6-21 | 413 before parsing through the gateway; embedder 413 unchanged | integration (tracer) | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/search/test_search_bounds.py tests/embedder/test_api.py -q` | ❌ W0 | ⬜ pending |
| 6-06-02 | 06 | 3 | RET-05, RET-01 | T-6-21..T-6-24 | 422 without echo, 503 never empty, DB errors fixed body | integration | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/search/test_search_bounds.py tests/knowledge/test_status.py -q` | ❌ W0 | ⬜ pending |
| 6-07-01 | 07 | 4 | RET-07 | — | retriever results equal API results | integration (tracer) | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/search/test_retriever_adapter.py -q` | ❌ W0 | ⬜ pending |
| 6-07-02 | 07 | 4 | RET-07 | T-6-25..T-6-28 | tracing refused, bounded errors without query, app import graph clean | integration + static | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/search/test_retriever_adapter.py tests/libs/test_dependency_extras.py -q` | ❌ W0 | ⬜ pending |
| 6-07-03 | 07 | 4 | RET-01 | T-6-25, T-6-29 | canary absent from logs, stdout, spans, metrics, error bodies, retriever callbacks; positive controls | integration (default run) | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/search/test_query_canary.py -q` | ❌ W0 | ⬜ pending |
| 6-08-01 | 08 | 3 | RET-04 | T-6-30, T-6-32, T-6-33 | eval store copies corpus, live tables unchanged, schema dropped | integration (tracer) | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/relevance/test_broken_embedders.py -q` | ❌ W0 | ⬜ pending |
| 6-08-02 | 08 | 3 | RET-04 | T-6-31, T-6-34 | hash and constant embedders fail the bar; no query text in report; pin checked first | integration | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/relevance -q` | ❌ W0 | ⬜ pending |
| 6-08-03 | 08 | 3 | RET-04 | T-6-31 | one JSON line, exit codes, golden data in image | integration + static | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/relevance/test_evaluate_cli.py tests/knowledge/test_worker_config.py tests/libs/test_dependency_extras.py -q` | ❌ W0 / ✅ (extend test_worker_config) | ⬜ pending |
| 6-09-01 | 09 | 5 | RET-04 | T-6-35, T-6-37, T-6-38 | real model clears the bar in-container; non-skippable; no embedder port | real stack (default run) | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/relevance/test_real_model_bar.py tests/embedder/test_compose_limits.py tests/knowledge/test_compose_knowledge.py -q` | ❌ W0 (needs image rebuild) | ⬜ pending |
| 6-09-02 | 09 | 5 | RET-04 | T-6-36 | calibrated threshold pinned to model, manifest and code default; OOS below threshold | unit + real stack | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/relevance/test_bar_pins.py tests/knowledge/relevance/test_real_model_bar.py tests/knowledge/relevance/test_bar.py -q` | ❌ W0 | ⬜ pending |
| 6-09-03 | 09 | 5 | RET-04, RET-02 | — | decision record with measured numbers (incl. OD-2 as an explicit exception to RET-02 wording, the malformed-claim denial, default KNOWLEDGE_SEARCH_MODE=ann and its live-store consequence), no golden query text | static | `.venv/bin/python -c "import pathlib,re; t=pathlib.Path('docs/knowledge-retrieval-decisions.md').read_text(); req=['RET-09','RET-02','OD-1','OD-2','OD-3','OD-4','relaxed_order','KNOWLEDGE_SEARCH_MODE=ann','KNOWLEDGE_SEARCH_MODE=exact','knowledge_search_fallback_total','malformed','abstain']; miss=[r for r in req if r not in t]; assert not miss, miss; assert re.search(r'MRR', t); print('ok')"` | ❌ W0 | ⬜ pending |
| 6-10-01 | 10 | 6 | all | T-6-40, T-6-41 | no new failures vs Phase 5 baseline; Semgrep recorded | full suite | `.venv/bin/python scripts/compare_test_outcomes.py .planning/phases/05-corpus-and-ingestion/05-TEST-FINAL.txt .planning/phases/06-scoped-semantic-search-and-relevance/06-TEST-FINAL.txt` | ✅ (script and baseline exist) | ⬜ pending |
| 6-10-02 | 10 | 6 | all | T-6-39 | code-review gate approved, high/critical fixed | static record | `.venv/bin/python -c "import json; g=json.load(open('.planning/phases/06-scoped-semantic-search-and-relevance/06-SECURITY-GATE.json')); cr=g['code_review']; assert cr['verdict'] in ('APPROVED','APPROVED_WITH_FOLLOW_UPS'), cr['verdict']; assert all(f['disposition'] for f in cr['findings']); assert not [f for f in cr['findings'] if f['severity'] in ('high','critical') and f['disposition']!='fixed']; print('ok')"` | ❌ W0 | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

Each plan's leading tracer task creates its own test scaffolding before the expansion tasks run; no separate Wave 0 plan is needed.

- [ ] `tests/knowledge/search/__init__.py`, `tests/knowledge/search/conftest.py` — FakeQueryEmbedder, seeded_search, token_for, search_app (06-01 Task 1 defines them with a three-chunk seed inside `test_search_api.py`; 06-01 Task 2 creates the package marker and `conftest.py`, moves them there unchanged and grows the seed into the shared role, clinic and generation matrix; reused by 06-04, 06-05, 06-06, 06-07)
- [ ] `tests/knowledge/relevance/__init__.py` — package marker (06-03 Task 1)
- [ ] `tests/knowledge/relevance/conftest.py` — live_eval_store (pytest.fail, never skip, when the live corpus is missing) and golden_set (06-08 Task 1)
- [ ] `tests/knowledge/test_scope.py` — pure resolve_scope table (06-04 Task 2)
- [ ] `langchain-core` installed in `.venv` after the 06-02 blocking-human gate (needed by 06-07)
- [ ] Rebuilt `knowledge` and `knowledge-worker` images carrying the evaluation CLI and `data/golden` (06-09 Task 1, again after calibration in Task 2)

---

## Manual-Only Verifications

| Behavior | Requirement | Why Manual | Test Instructions |
|----------|-------------|------------|-------------------|
| Per-package legitimacy verdicts for the langchain-core tree (incl. meteorjson) and the pin | RET-07 | supply-chain decision; legitimacy gates are never auto-approved | 06-02 Task 1: owner reviews each PyPI/GitHub link and replies with one verdict per package |
| Owner decision if the real model misses the bar | RET-04 | D-36 forbids editing the golden set; floors (A5) change only by owner decision | 06-09 Task 1 stops with a checkpoint showing the numbers |

---

## Validation Sign-Off

- [x] All tasks have `<automated>` verify or Wave 0 dependencies (6-02-01 is the human legitimacy gate)
- [x] Sampling continuity: no 3 consecutive tasks without automated verify
- [x] Wave 0 covers all MISSING references
- [x] No watch-mode flags
- [ ] Feedback latency < 60 s (met for all tasks except the real-model gate and the phase gate, by design)
- [x] `nyquist_compliant: true` set in frontmatter

**Approval:** pending
