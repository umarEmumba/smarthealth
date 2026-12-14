---
phase: 08-retrieval-observability-and-measured-nfrs
plan: 05
subsystem: live KOBS-01 / KOBS-02 proof on the Compose stack
tags: [observability, jaeger, prometheus, grafana, tracing, live-proof, kobs-01, kobs-02]
requires:
  - phase: 08-retrieval-observability-and-measured-nfrs
    provides: "provisioned dashboard (08-01), metrics and trace e2e tests and drill title contract (08-03)"
provides:
  - "08-LIVE-PROOF.json: owner answer, before/after service lists, Jaeger state, one connected trace, Prometheus reload, metrics e2e, Grafana panel data"
affects: [08-08, 08-09]

actuals:
  tokens: 9000
  tasks: 3
  commits: 1

plan_head_before: 4dca493f7aa9b57af3656e4633a3afe1c3d2129f
plan_head_after: 48366a125a2164cf78c21d623a1438f122160b63

tech-stack:
  added: []
  patterns:
    - "Live evidence recorded in one JSON file, owner answer written before the first live action"

key-files:
  created:
    - .planning/phases/08-retrieval-observability-and-measured-nfrs/08-LIVE-PROOF.json
  modified: []

key-decisions:
  - "Task 0 was answered by the owner in-session (go-throwaway: A, B, C2, D1); recorded verbatim, not re-asked."
  - "Provisioning-error criterion read as 'no error line naming the knowledge dashboard file'; one unrelated 2026-12-06 startup line is recorded separately (see Deviations)."

requirements-completed: [KOBS-01, KOBS-02]

status: complete
---

# Phase 8 Plan 05: Live KOBS-01 / KOBS-02 proof Summary

**Jaeger started through its Compose service shows one search as one 21-span trace across gateway, knowledge and embedder; Prometheus loaded the knowledge-consumer job by SIGHUP with no restart and all four knowledge jobs are up; the metrics e2e passes 4 of 4; the provisioned dashboard is served and all 19 panels return data.**

## What was done (all inside the owner's go-throwaway authority)

- **Task 0 (owner answer, recorded first):** option go-throwaway, items A, B, C2, D1, owner the user (Umar Hanif Khan), 2026-12-14, `b_undo_shown` true. Own before-list of running services taken (31 services, Jaeger not among them, admin env unset) and written to `08-LIVE-PROOF.json` before any live action.
- **Item A, Jaeger up:** `docker compose -f infra/docker-compose.yml up -d jaeger`. Query API answered within about 6 s. Only the `jaeger` container was added; the after-list differs from the before-list by exactly `jaeger`. It is left running (D1).
- **Task 1, trace test:** `tests/e2e/test_knowledge_trace.py` 1 passed. `knowledge_trace_id=05921f64b8f353dfcbdb9b0565fa7270 spans=21 services=['smarthealth-embedder','smarthealth-gateway','smarthealth-identity','smarthealth-knowledge']`. The test asserts the embedder hop sits under `knowledge.search.embed`, the three operations exist, `search.*` tag keys are in the allow-list and no tag or log value contains the query text. Research assumptions A1 (embedder context propagation) and A2 (running exporters reconnect without restart) both held; no stop condition was reached. Jaeger services afterwards include smarthealth-gateway, -knowledge, -embedder, -knowledge-worker and others.
- **Throwaway admin (C2):** `trace_admin_predelete id=cf43d84d-77c6-4b9d-8db6-829b30bd935e role=admin created_at=2026-12-14 07:09:31.595860+00:00`; deletion line `email=knowledge-trace-throwaway-7f7567e1@example.com remaining_rows=0`. No secret printed; Mongo audit and Redis token state remain, as in 07-09.
- **Item B, Prometheus reload:** promtool printed SUCCESS, then `docker compose kill -s SIGHUP prometheus` (Compose prints "Killing/Killed" for any `kill -s`; the container was not restarted, `ps` still shows "Up 6 days", startTime unchanged 2026-12-08, `reloadConfigSuccess` true, `lastConfigTime` 2026-12-14T07:09:48Z). The consumer job was in the running config on the first poll and was `up` within about 6 s; targets: knowledge up, embedder up, knowledge-worker 2 up, knowledge-consumer up.
- **Task 2, metrics e2e:** `tests/e2e/test_knowledge_metrics.py` 4 passed (jobs up, 12 KOBS-01 families, no id or text labels, stage values `db`/`embed`/`total`, outcome values `ok`).
- **Grafana:** health 200 on 127.0.0.1:3001; `GET /api/dashboards/uid/smarthealth-knowledge-retrieval` 200 with title "SmartHealth · Knowledge retrieval", `meta.provisioned` true (admin password read from the container environment for that one request, never printed or written). `knowledge_drill.py outage --check-dashboard` exit 0, `drill_titles_ok` true. All 19 panel expressions evaluated as instant queries about one minute after the trace test search: 19 of 19 return series, including the six panels named in the acceptance criteria. `panels_without_data` is empty.
- Only the two named e2e modules were run (D-15). No other service was started, stopped or restarted.

## Task Commits

1. Tasks 0 to 2 (single evidence file, so one commit): `48366a1` test(08-05): live KOBS-01/KOBS-02 proof record

## Deviations from Plan

**1. [Interpretation] Grafana provisioning_errors recorded as 0**
- The Grafana log holds one error line from 2026-12-06T16:26:41Z: provider `smarthealth`, "failed to walk provisioned dashboards", "500 error searching ... context canceled" during an index update at startup. It predates the dashboard file (08-01), does not name it, and the dashboard has since been loaded and is served as provisioned. The plan's check is "no provisioning error or warning naming the new file", so the field is 0 and the line is described in `provisioning_log_note`. Not a regression from this plan; noted for the owner in case they want a clean Grafana log.

**2. [Plan nuance] Trace services include identity**
- The trace has four services, not three (the gateway's auth call to identity is in it). The required three are all present.

Otherwise the plan was executed as written.

## Open items

- Human check (end-of-phase, from the plan): open http://localhost:3001 (the published Grafana port here, not 3000), dashboard "SmartHealth · Knowledge retrieval", last 6 hours; Up, Search, Embedder and Freshness panels draw lines and KNFR threshold lines are visible. Not performed by the executor.
- Search outcome series carries only `ok` so far; non-ok outcome panels will be exercised by the 08-08 drills.
- The Prometheus config reload and Jaeger are live changes to the dev stack. Jaeger stays running (D1). Rollbacks are in the plan table (`docker compose ... stop jaeger`).

## Known Stubs

None.

## Threat Flags

None. T-08-18 (promtool SUCCESS before SIGHUP, no restart), T-08-19 (Jaeger bound to 127.0.0.1, no query text asserted), T-08-20 (throwaway admin deleted with 0-row assertion, no credential printed) and T-08-21 (before and after service lists differ by `jaeger` only) were applied.

## Self-Check: PASSED

- File exists: `.planning/phases/08-retrieval-observability-and-measured-nfrs/08-LIVE-PROOF.json`; both Task verify assertions passed.
- Commit found: `48366a1`.
