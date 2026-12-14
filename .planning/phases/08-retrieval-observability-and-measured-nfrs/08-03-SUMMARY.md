---
phase: 08-retrieval-observability-and-measured-nfrs
plan: 03
subsystem: knowledge retrieval observability checks and drill tooling
tags: [observability, prometheus, jaeger, tracing, cardinality, drill, kobs-01, kobs-02]
requires:
  - phase: 08-retrieval-observability-and-measured-nfrs
    provides: "dashboard panel-title contract (08-01), measurement tools (08-02)"
  - phase: 06-retrieval
    provides: "services.knowledge.search.metrics STAGES/OUTCOMES, SearchService spans"
provides:
  - "tests/knowledge/test_metric_labels.py: AST-based bounded label, span name and span attribute checks over services/knowledge and services/embedder"
  - "tests/e2e/test_knowledge_metrics.py: read-only live KOBS-01 Prometheus checks (4 tests)"
  - "tests/e2e/test_knowledge_trace.py: one search is one connected trace across gateway, knowledge and embedder (Jaeger)"
  - "scripts/knowledge_drill.py: guarded embedder outage and slow-stage drills with evidence collection, plus unit tests"
affects: [08-05, 08-08]

actuals:
  tokens: 19400
  tasks: 3
  commits: 3

plan_head_before: 9d0ecceed647f003fa99c69a88c22bc624ef9839
plan_head_after: 553b4867491832f6766f10c898ee0ca862aed751

tech-stack:
  added: []
  patterns:
    - "Static AST scan of metric declarations and span calls, with the scanner itself tested against synthetic bad sources so a green run means something"
    - "Forwarding span wrapper recognised: the wrapper's inner call is skipped and every call TO the wrapper must pass a string literal"
    - "Drill tool with injectable Deps (HTTP client, compose, health, clock) so restore-in-finally is unit tested against a fake stack"
    - "Panel expressions looked up by exact title from the dashboard JSON and evaluated against Prometheus, so the drill evidence is what the dashboard itself would show"

key-files:
  created:
    - tests/knowledge/test_metric_labels.py
    - tests/e2e/test_knowledge_metrics.py
    - tests/e2e/test_knowledge_trace.py
    - scripts/knowledge_drill.py
    - tests/knowledge/test_knowledge_drill_script.py
  modified: []

key-decisions:
  - "SearchService._span(name) passes its own parameter to start_as_current_span, which the plan's literal-name rule would flag; the scanner treats a function that forwards one of its own parameters to a span opener as a wrapper, skips that inner call and requires every call to the wrapper to pass a string literal. No span name escapes the check (tested with a bad wrapper call)."
  - "The outage drill reads the failed search's Jaeger trace AFTER the embedder is restored, so the 120 s outage cap covers only the observations that need the embedder down (up reaching 0, five searches, the scrape wait, the panel evaluation)."
  - "The drill reads embedder health with one extra read-only argv (docker compose ps -a --format json embedder) that is not one of the four mutating actions; compose_argv still refuses everything but stop, start, pause and unpause on the embedder."
  - "A drill that finishes with the embedder restored exits 0 even when diagnosed is false (diagnosed is evidence for 08-08 to judge); an error or a failed restore exits 1; a refusal before any action exits 2."

requirements-completed: [KOBS-01, KOBS-02]

status: complete
---

# Phase 8 Plan 03: Observability checks and drill tooling Summary

**A static bounded-label and span-attribute test, three read-only live KOBS-01 Prometheus checks, a Jaeger trace test for one search across gateway, knowledge and embedder, and a guarded drill script for the embedder outage and slow-stage drills.**

## Accomplishments

- `tests/knowledge/test_metric_labels.py` (16 tests): AST scan of `services/knowledge` and `services/embedder`. It found 20 metric declarations. Label names found: `dim`, `entity_type`, `error_type`, `mode`, `model`, `outcome`, `revision`, `role`, `stage`, `status`. That is exactly the plan's proposed allow-list, so it was pinned unchanged, and nothing needed a deny-list exception. Span names found: `knowledge.search`, `knowledge.search.embed`, `knowledge.search.db`. Span attribute keys found: `search.k`, `search.result_count`, `search.mode`, `search.fallback`, `search.role`, `search.outcome`, `error.type`; this is exactly `ALLOWED_SPAN_KEYS` of `test_filtered_hnsw.py`, so no extra count or enum keys were added. Only `services/knowledge/search/service.py` opens spans; the embedder opens none itself (its server span comes from the FastAPI instrumentation). Separate tests feed the scanner synthetic bad sources (id-like label, non-literal label list, f-string span name, non-literal and free-text attribute keys, a wrapper called with a variable) and assert they are flagged.
- `tests/e2e/test_knowledge_metrics.py` (4 tests, read-only Prometheus): jobs up with the worker on 9100 and 9464 and `kafka_consumer_lag{group="knowledge-index"}` on the consumer job; every KOBS-01 family has a series on its job (12 families on 3 jobs, waiting up to 120 s, failing with the family name); no knowledge series carries one of 11 id or text labels; search `stage` and `outcome` values are inside `STAGES` and `OUTCOMES`. The module fails rather than skips under `SMARTHEALTH_E2E_REQUIRE_STACK=1` when Prometheus is unreachable.
- `tests/e2e/test_knowledge_trace.py` (1 test, Jaeger): sends one golden query through the gateway with a test `traceparent`; requires one trace with the three services and three operations, every non-entry span a `CHILD_OF` of a span in the trace (entry spans must belong to the gateway), every embedder span descending from `knowledge.search.embed`, `search.*` tag keys inside the allow-list and no tag or log value containing the query text. Uses an env-supplied admin, else one throwaway admin deleted in teardown with a pre-delete record and a 0-row assertion (own local helper; the freshness module is not imported). Prints only trace id, span count and service names.
- `scripts/knowledge_drill.py` (40 unit tests): `outage` and `slow` subcommands, dry run by default, `--check-dashboard`, `REQUIRED_PANEL_TITLES` constant. Compose actions are limited to stop, start, pause and unpause on the embedder; start and unpause happen in `finally` on every path including `KeyboardInterrupt`; the outage waits are capped by `OUTAGE_CAP_SECONDS` (120). Evidence is one sorted JSON line: statuses, panel series (job, outcome, stage, mode labels and value only) and the trace (services, embed span status and error type, embed and db durations).

## Task Commits

1. Task 1 (tracer): bounded-label static test and live KOBS-01 Prometheus checks: `76d5b02`
2. Task 2: one search is one connected trace: `b83ebc6`
3. Task 3: guarded outage and slow-stage drill script: `553b486`

## Verification

- `.venv/bin/python -m pytest tests/knowledge/test_metric_labels.py tests/knowledge/test_knowledge_drill_script.py -q`: 56 passed (16 + 40). The drill tests were run red first (import error: script missing) and then went green. Targeted tests only (D-15); no full suite run.
- Task 1 live, read-only against the running Prometheus: `SMARTHEALTH_E2E_REQUIRE_STACK=1 OTEL_SDK_DISABLED=true pytest tests/e2e/test_knowledge_metrics.py -m e2e -q -k "not four_knowledge_jobs"`: 3 passed, 1 deselected. 12 KOBS-01 families present; search stage values `db`, `embed`, `total`, outcome values `ok` only (so far no other outcome has been recorded on the live stack). The four-jobs test is deselected until the 08-05 Prometheus reload (consumer job); it only collects here.
- Tracer gate: the Task 1 offline verify and the live read-only run both passed before Task 2 began.
- Task 2: `--collect-only` lists 1 test; the AST content check passes; `grep -nE "print\(.*(token|password|query)"` shows no line. The module has not been run live (Jaeger is not up, D-04); the ancestry helper was smoke-checked offline on a canned span set (CHILD_OF accepted, FOLLOWS_FROM rejected).
- Task 3: default `outage` run prints one JSON line with `executed` false; `slow --check-dashboard` against the real `smarthealth-knowledge-retrieval.json` from 08-01 exits 0 with all five titles present. The script was never run with `--execute`; Docker was never touched.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Span-name check vs the forwarding wrapper**
- **Found during:** Task 1
- **Issue:** `SearchService._span(name)` calls `start_as_current_span(name, ...)` with a parameter, so a naive literal-name check fails on current, correct code.
- **Fix:** The scanner recognises a function that forwards one of its own parameters to a span opener, skips that inner call, and requires every call to the wrapper to pass a string literal. The three real span names are all checked. Nothing in the allow-list or deny list was weakened; the three call sites in `service.py` are literal.
- **Files modified:** `tests/knowledge/test_metric_labels.py`
- **Commit:** `76d5b02`

**2. [Plan nuance] Trace read after restore**
- The plan lists the trace fetch inside the outage sequence; it runs after the embedder is restored so the 120 s cap is not consumed by Jaeger polling. Same evidence, safer outage window.

Otherwise the plan was executed as written.

## Known Stubs

None.

## Threat Flags

None. No new endpoints, auth paths or schema; the drill touches only the embedder through four fixed Compose actions (T-08-10, T-08-11 mitigations are in place and unit tested).

## Notes for later plans

- 08-05: reload Prometheus, then run `test_the_four_knowledge_jobs_are_scraped_and_up` and `tests/e2e/test_knowledge_trace.py` (needs Jaeger up and the owner's decision on a throwaway admin); the trace test's entry-span rule assumes the gateway span is the only one whose parent lies outside the trace.
- 08-08: run `scripts/knowledge_drill.py <outage|slow> --check-dashboard` first, then with `--execute` only after owner approval. Embedder health for `restored` uses `docker compose ps`.

## Self-Check: PASSED

- Files exist: `tests/knowledge/test_metric_labels.py`, `tests/e2e/test_knowledge_metrics.py`, `tests/e2e/test_knowledge_trace.py`, `scripts/knowledge_drill.py`, `tests/knowledge/test_knowledge_drill_script.py`.
- Commits found: `76d5b02`, `b83ebc6`, `553b486`.
