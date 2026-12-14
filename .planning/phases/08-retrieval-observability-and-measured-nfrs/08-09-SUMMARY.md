---
phase: 08-retrieval-observability-and-measured-nfrs
plan: 09
subsystem: phase 8 close-out (decision record, NFR page, gates, live state)
tags: [close-out, decision-record, semgrep, code-review, live-state, d-15, kobs-01, kobs-02, ret-06, ret-08]
requires:
  - phase: 08-retrieval-observability-and-measured-nfrs
    provides: "08-01 to 08-08 records and summaries (08-LIVE-PROOF.json, 08-RET08-RUN.json, 08-NFR-MEASUREMENTS.json, 08-DRILLS.json)"
provides:
  - "docs/knowledge-retrieval-decisions.md: Phase 8 part P8.1 to P8.6 (decisions, measured results, observability proof, deviations, carried forward, pending owner acceptance)"
  - "docs/knowledge-nfr.md: reconciled with 08-NFR-MEASUREMENTS.json, plus a 'How a failure is localised' section"
  - ".planning/PROJECT.md: Phase 8 Key Decisions rows (planner resolutions read Pending owner acceptance)"
  - "08-SECURITY-GATE.json: targeted tests, Semgrep, code review, final live state, D-15 deviation, evidence classification"
affects: [phase-09]

actuals:
  tokens: 6500
  tasks: 2
  commits: 2

plan_head_before: 12d97406a4bf4a0c6a64e18dd8b74ec40187f5e5
plan_head_after: 8c3bf8df32541edf68b34de768598927f26ff995

tech-stack:
  added: []
  patterns:
    - "Gate record in the 07-SECURITY-GATE.json shape: per-finding dispositions, reviewer coverage note, evidence classification (a)/(b)/(c)"

key-files:
  created:
    - .planning/phases/08-retrieval-observability-and-measured-nfrs/08-SECURITY-GATE.json
  modified:
    - docs/knowledge-retrieval-decisions.md
    - docs/knowledge-nfr.md
    - .planning/PROJECT.md
    - .planning/REQUIREMENTS.md

key-decisions:
  - "Phase 8 closes with two NFRs not met (KNFR-02 live golden relevance, KNFR-04 24 h cadence condition) recorded plainly with numbers; no target, floor or promise was moved."
  - "The D-15 full-suite deviation is recorded in the decision record (P8.4), the gate record and this summary as a known deviation, not a gap."

requirements-completed: [KOBS-01, KOBS-02, RET-06, RET-08]

status: complete
---

# Phase 8 Plan 09: Phase 8 close-out Summary

**Phase 8's decisions, measured results, observability proof, deviations and open items are on record for Phase 9; the gates are recorded (152 targeted tests passed, Semgrep 0 findings over 13 files, code review APPROVED with non-blocking notes) and the live stack is left as found: Schedules unpaused, embedder healthy, no Phase 8 account, the Phase 8 Freshness clinic inactive, Jaeger running (owner answer D1).**

## Task 1 (commit ebf2b20, completed before this resume)

Decision record Phase 8 part (P8.1 to P8.6), title line "Phase 6 to Phase 8", one pointer sentence each in P7.3 and P7.7, NFR page reconciliation plus the "How a failure is localised" section, Phase 8 rows in PROJECT.md Key Decisions. Checked on resume: the Task 1 record assertion prints `ok`; `grep -c "Phase 8" .planning/PROJECT.md` prints 8; `git diff --stat loadtest/knowledge_nfr.json data/golden/relevance_bar.json` shows no change since 12d9740.

Side-by-side number check of the P8.2 table against the 08 records: 96 distinct numbers; 91 appear literally in 08-NFR-MEASUREMENTS.json, 08-LIVE-PROOF.json, 08-RET08-RUN.json or 08-DRILLS.json. The other five are presentation of recorded values: 0.800 is the recorded 0.8; 24.8, 24.9 and 36.3 are the recorded server-side p95 of 0.0248, 0.02489 and 0.03625 seconds expressed in ms; 880 is a substring of the 2,880 a day estimate (a P7.7 figure, not a measurement).

## Task 2 (commit 8c3bf8d): gates and final state

| Gate | Result |
|------|--------|
| Targeted tests (one command, D-15) | `.venv/bin/python -m pytest tests/loadtest/test_knowledge_nfr_consistency.py tests/loadtest/test_measure_knowledge_nfr.py tests/infra/test_grafana_provisioning.py tests/knowledge/test_metric_labels.py tests/knowledge/test_knowledge_drill_script.py tests/knowledge/relevance/test_live_golden_score.py -q`: **152 passed, 0 failed**, 5.35 s |
| Semgrep p/python 1.178.0 | **13 Python files scanned** (every .py changed in the Phase 8 range: 3 scripts, 10 tests), **0 findings, 0 errors**. Raw JSON outside the repository. No Dockerfile changed, so no p/dockerfile scan. |
| Code review (atlas-code-reviewer-agent, read-only claude CLI as in 07-10, no Agent tool available) | **APPROVED**, no blocking, medium or low finding; 3 non-blocking notes (string-built SQL from trusted test ids in `_psql` and two `IN (...)` lists; no second `compose start` attempt in the drill restore, a path never run live) and 3 info items; all dispositioned in the gate record. 15 of 15 in-scope files read in full by the reviewer, the dashboard JSON spot-checked. The reviewer made no edit (git status clean of tracked changes). Executor spot-check of four reviewer claims held. |
| Live state (read-only) | Both Schedules `paused: false` (Temporal describe, 30 s timeout); embedder `running`, health `healthy`; Jaeger `running` (08-05 answer was D1, leave running, so not stopped); identity_db count by the three Phase 8 email patterns **0**; Freshness clinic 8187aa3e (08-07) `is_active` false, deactivated 08:38:15Z. |
| Clean-up | None needed, so no pre-delete SELECT, delete or deactivation was performed in this plan. |

Outside this plan's authority, reported and not touched: four Phase 7 Freshness test clinics are still active in organization_db and so still indexed (6392624e-f677-456e-9703-5c4cdb37b751, 7016b622-7ae1-4a5b-819a-40a9ca82dd00, e454c374-bfe2-4627-9dae-1da23e27331c, 1d0d7d64-18ba-4f5c-a966-c686acab083d). Deactivating them is an owner decision (P8.5 item 3; rollback if the owner does it: one owner-approved UPDATE of is_active and deactivated_at per id).

The Task 2 plan verify assertion prints `ok`.

## Deviations from Plan

**D-15 (known deviation, not a gap):** this plan and the whole phase ran only targeted tests, never the full non-e2e or e2e suites, on the owner's instruction of 2026-12-14; the owner runs one full regression after all remaining work. Recorded in `08-SECURITY-GATE.json` (`full_suites_run` false, `full_suites_reason`), in `docs/knowledge-retrieval-decisions.md` P8.4 and here.

Other notes:

- **Task 2 verify of the plan and 08-DRILLS.json:** the drills were not run (owner no-go at 08-08), so the 08-08 plan's own verify assertions on `08-DRILLS.json` do not pass (null `final_state` fields); this is stated in P8.4 and was not papered over. It does not affect this plan's verify.
- **Code review wording:** the reviewer returned `APPROVED` with non-blocking notes (a value the plan's verify accepts); recorded as returned.
- **Added a P8.5 item 14** to the decision record after the review, summarising the review notes, so the carried-forward list covers them. No other doc content changed in Task 2.
- **Semgrep:** the plan anticipated a possible `avoid-sqlalchemy-text` finding in the live scorer; none was reported, so `findings` is empty.

## Known Stubs

None.

## Threat Flags

None. T-08-34: P8.2 numbers checked against the records (above), unverified qualifiers and the not-shown items listed. T-08-35: no credential or golden query text in the gate record or docs; reviewer checked printed output and the dashboard JSON. T-08-36: Phase 8 account count is 0. T-08-SC: no package installed.

## Findings for the owner

1. **Two NFRs are not met on the live stack:** KNFR-02 (hit@3 0.6389, hit@5 0.6944, MRR 0.5542 against 0.85, 0.9, 0.75; exact mode, a REINDEX or a live-recall gate is the open decision) and KNFR-04 (24 h cadence condition, 68 ok full rounds against 90; event path 43.8 s and overlap 13.8 s are inside 120 s).
2. **Drills not run** (08-08 no-go): the claim that a failure is localised from the dashboard and a trace is shown for the trace and dashboard data (08-05) but not for an induced outage or slow stage.
3. **Human dashboard check pending**: nobody has looked at the rendered Grafana page.
4. **Four older Freshness test clinics remain active and indexed** (ids above).
5. **Full regression** (non-e2e and e2e, including the flaky Phase 7 `test_deactivated_clinic_leaves_search`) is the owner's to run after all remaining work (D-15).
6. Planner resolutions awaiting owner acceptance are listed in P8.6 of the decision record.

## Self-Check: PASSED

- FOUND: `.planning/phases/08-retrieval-observability-and-measured-nfrs/08-SECURITY-GATE.json`, `docs/knowledge-retrieval-decisions.md`, `docs/knowledge-nfr.md`, `.planning/PROJECT.md`
- FOUND commits: `ebf2b20`, `8c3bf8d`
