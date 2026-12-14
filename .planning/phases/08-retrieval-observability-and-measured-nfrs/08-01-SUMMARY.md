---
phase: 08-retrieval-observability-and-measured-nfrs
plan: 01
subsystem: knowledge retrieval NFR registry and Grafana dashboard
tags: [nfr, registry, grafana, dashboard, prometheus, drift-test, knfr, kobs-02, ret-06]
requires:
  - phase: 06-retrieval
    provides: "data/golden/relevance_bar.json floors; knowledge_search_* metrics"
  - phase: 07-index-freshness
    provides: "services/knowledge/schedules.py bounds; knowledge_sync_* gauges; the known limits recorded in 07-VERIFICATION.md"
provides:
  - "loadtest/knowledge_nfr.json: the one registry of the retrieval NFRs (8 targets, 6 references, units, justification, nfr_ids KNFR-01..04, demand_model)"
  - "docs/knowledge-nfr.md: demand model, KNFR-01..04 requirements table (status placeholders until 08-07), machine-readable table, known limits"
  - "tests/loadtest/test_knowledge_nfr_consistency.py: drift, copy, headline-target and status-row guards"
  - "infra/grafana/dashboards/smarthealth-knowledge-retrieval.json: file-provisioned read-only dashboard, 19 panels, no new metric"
  - "tests/infra/test_grafana_provisioning.py: five-dashboard expectation, up allowance, knowledge threshold pins, KOBS-01 coverage"
affects: [08-02, 08-07, 09]

actuals:
  tokens: 14200
  tasks: 2
  commits: 2

plan_head_before: d73c458ef956eb614b8cf3cf1ee58de08ee0fdd4
plan_head_after: 21bdf7d42d8da10823f606740e9d6f113f26f00b

tech-stack:
  added: []
  patterns:
    - "Registry with referenced (not copied) numbers, resolved in the test through an explicit table (no eval, no dynamic import)"
    - "Dashboard threshold lines pinned to the registry and to the owning constants in services/knowledge/schedules.py"

key-files:
  created:
    - loadtest/knowledge_nfr.json
    - docs/knowledge-nfr.md
    - tests/loadtest/test_knowledge_nfr_consistency.py
    - infra/grafana/dashboards/smarthealth-knowledge-retrieval.json
  modified:
    - tests/infra/test_grafana_provisioning.py

key-decisions:
  - "nfr_ids shape is {KNFR-0N: {name, keys[]}} (the plan fixed the grouping, not the JSON shape); every registry key sits under exactly one id"
  - "The dashboard has no row panels; sections are the title prefix (Up, Search, Embedder, Ingest, Freshness) and gridPos order"
  - "The synthetic Prometheus series up is accepted by the emitted-metric test through _is_known_metric rather than by adding a code metric"

requirements-completed: [RET-06, KOBS-02]

status: complete
---

# Phase 8 Plan 01: Retrieval NFR registry and dashboard Summary

**Single registry `loadtest/knowledge_nfr.json` with a drift test and an NFR page, plus a file-provisioned 19-panel Grafana dashboard whose threshold lines are read from the registry and from `schedules.py`, using only metrics the code already emits.**

## Performance

- **Duration:** about 20 minutes
- **Tasks:** 2 of 2
- **Files:** 4 created, 1 modified

## Accomplishments

- RET-06: the retrieval NFRs (KNFR-01 search latency, KNFR-02 live golden relevance, KNFR-03 ingest, KNFR-04 freshness) are defined once, each key with a unit and a one-line justification. Numbers owned elsewhere (golden floors, event promise 120 s, round allowance 60 s, scheduled bound 960 s) are references resolved by the test, so they cannot drift or be copied.
- `docs/knowledge-nfr.md` states the demand model (labelled an estimate), the how-measured column, the known limits (live ANN overlap about 0.614, the 1,691 name-safety failures, the flaky `test_deactivated_clinic_leaves_search`, the unverified Debezium leg, the 5 req/s gateway cap) and the never-lowered rule. All four statuses read "Not yet measured (plan 08-07 measures it)".
- KOBS-02: `smarthealth-knowledge-retrieval` is picked up by the existing file provider. Panels: Up, Search (stage latency, KNFR-01 p95 and p99, requests by outcome, client-side embed stage, empty rate, top score), Embedder, Ingest (stage time, KNFR-03 throughput floor, round time, failed records), Freshness (backlog, oldest marker, index age, rounds, consumer lag). An embedder outage stays visible on up, requests by outcome and the client-side embed stage.

## Task Commits

1. Task 1 (tracer): registry, drift test, NFR page: `408a86b`
2. Task 2: dashboard and provisioning tests: `21bdf7d`

## Verification

- `.venv/bin/python -m pytest tests/loadtest/test_knowledge_nfr_consistency.py tests/infra/test_grafana_provisioning.py -q`: 55 passed.
- `.venv/bin/python -m pytest tests/docs/test_phase3_docs.py -q -k dashboards_the_docs_name_exist`: 1 passed.
- Registry shape assertion from the plan and the dashboard acceptance one-liners (first key uid, editable false, 19 panels, zero row panels): ok.
- Tests were written first and run red (13 failed; then 2 failed and 9 errors) before the files were created. Targeted tests only (D-15); no full suite run.
- Tracer gate: the Task 1 verify (offline pytest) re-run passed end to end before Task 2.

## Deviations from Plan

None - plan executed as written. The one choice the plan left open (JSON shape of `nfr_ids`) is recorded under key-decisions.

## Known Stubs

Intentional and tracked: the Status ("Not yet measured (plan 08-07 measures it)") and Samples ("none yet") cells in `docs/knowledge-nfr.md` and the empty "Single samples" section are placeholders by design; plan 08-07 fills them from live measurement. No code stub.

## Threat Flags

None. No new network endpoint, auth path or schema; the dashboard reads existing Prometheus series, uses no id-like label and carries no golden query text (guarded by test).

## Issues Encountered

None.

## Self-Check: PASSED

- FOUND: loadtest/knowledge_nfr.json, docs/knowledge-nfr.md, tests/loadtest/test_knowledge_nfr_consistency.py, infra/grafana/dashboards/smarthealth-knowledge-retrieval.json
- FOUND commits: 408a86b, 21bdf7d
