---
phase: 08-retrieval-observability-and-measured-nfrs
plan: 08
subsystem: knowledge retrieval observability drills (D-07), no-go path
tags: [drills, diagnosability, embedder, outage, no-go, not-shown, kobs]
requires:
  - phase: 08-retrieval-observability-and-measured-nfrs
    provides: "08-03 dashboard, 08-05 Jaeger and rules, 08-07 measured NFRs, scripts/knowledge_drill.py"
provides:
  - "08-DRILLS.json: owner no-go recorded, outage and slow drills recorded as not shown (owner declined), read-only stack state"
affects: [08-09]

actuals:
  tokens: 2500
  tasks: 1
  commits: 1

plan_head_before: 7b25937
plan_head_after: 0c00c4f

key-files:
  created:
    - .planning/phases/08-retrieval-observability-and-measured-nfrs/08-DRILLS.json

key-decisions:
  - "Owner answered no-go on 2026-12-14 (verbatim: no-go) after the live-actions table was shown. No live action of any kind was taken."
  - "Diagnosability evidence for roadmap criterion 2 is recorded as NOT SHOWN, never as met. KOBS-01 and KOBS-02 were not marked complete on the basis of this plan."

requirements-completed: []

status: complete
---

# Phase 8 Plan 08: Embedder drills (no-go path) Summary

**The plan completed on its no-go path. The owner declined the embedder outage and slow-stage drills, so nothing was stopped, paused or probed, and "an embedder outage or a slow search stage can be traced to its stage from the dashboard and the trace" is NOT SHOWN by this plan.**

## What happened

- Task 0 (owner go) was answered by the owner (Umar Hanif Khan) on 2026-12-14 with the verbatim reply "no-go", after the live-actions table (A outage, B1 slow pause, B2, C admin) was shown. The answer is in `08-DRILLS.json` `owner_answer`.
- Task 1 (outage drill) was not run. Task 2 (slow-stage drill) was not run and no natural slow stage was cited (B2 was not chosen). Both are recorded as `{executed: false, diagnosed: false, status: "not shown", reason: "owner declined"}`.
- Docker actions taken: none. No `knowledge_drill.py --execute`, no stop/start/pause/unpause, no admin created, no search sent.
- Read-only checks only (2026-12-14 about 09:32Z): dry-run output of `knowledge_drill.py outage` and `slow` (planned steps printed, `executed: false`); `docker compose ps` shows the embedder running and healthy (Up 6 days), 32 services running; Jaeger UI on 16686 answers 200.

## What is unproven

- That an embedder outage shows on the dashboard's own panel expressions (up for smarthealth-embedder 0, unavailable outcome rising, client-side embed stage at about the 2 s timeout) and as a `knowledge.search.embed` ERROR span in Jaeger (D-07).
- That a slow embed stage points at the embed stage rather than the db stage on the dashboard and in a trace.
- The count of sync rounds that fail during an outage (marker retry behaviour is a Phase 7 design property, not re-demonstrated here).
- The 08-DRILLS.json `final_state` fields `search_status`, `schedules_unpaused` and `running_services_unchanged` are null (not probed). The plan's own Task 1 and Task 2 verify assertions therefore do not pass; that is the honest no-go state, not a failure to execute.

Requirements KOBS-01 and KOBS-02 are not marked complete by this plan. Their dashboard, trace and rule deliverables come from 08-01 to 08-05; only the live diagnosability demonstration is missing.

## What a future owner go would need to run

Preconditions: at least 5 minutes after any load, embedder healthy, Jaeger up, both Schedules unpaused, admin credentials supplied by `SMARTHEALTH_E2E_ADMIN_EMAIL` and `SMARTHEALTH_E2E_ADMIN_PASSWORD` (never echoed) or a throwaway admin created and deleted by a driver's EXIT trap as described in 08-08-PLAN.md. Record the failed-round counter (`knowledge_sync_rounds_total` outcome failed) before and after.

1. Outage drill (embedder stopped at most 120 s; searches answer 503 with Retry-After 5; a sync round needing embeddings in that window fails and keeps its markers):
   `.venv/bin/python scripts/knowledge_drill.py outage --execute`
   Rollback if the script dies: `docker compose -f infra/docker-compose.yml start embedder`, wait for `docker compose -f infra/docker-compose.yml ps embedder` to show healthy, confirm one search answers 200.
2. Slow-stage drill by pause (8 cycles of about 1 s embedder stalls; in-flight embed calls including an ingest round's stall):
   `.venv/bin/python scripts/knowledge_drill.py slow --execute`
   Rollback: `docker compose -f infra/docker-compose.yml unpause embedder`.
   Alternative (no live action): cite the slowest stage from 08-NFR-MEASUREMENTS.json, labelled single or multi sample.
3. Wait at least 5 minutes between drills; afterwards confirm the embedder is healthy, one gateway search answers 200, both Schedules are unpaused, and `docker compose -f infra/docker-compose.yml ps --services --status running` equals the pre-drill list (32 services at 2026-12-14 09:32Z). Delete any throwaway admin and record its pre-delete row.
4. Write the results into `08-DRILLS.json` (outage, slow, final_state) and only then update KOBS/criterion 2 status.

## Deviations from Plan

None - plan executed on its no-go path exactly as the plan's Task 2 specifies ("For no-go, write outage and slow as {executed false, reason owner declined}"). `final_state` search, Schedule and service-comparison fields are null rather than asserted, because those probes would be live actions or were not taken.

## Known Stubs

None.

## Threat Flags

None (no code or surface changed; only a JSON record added).

## Self-Check: PASSED

- 08-DRILLS.json exists and holds owner_answer no-go (commit 0c00c4f).
- Embedder confirmed running and healthy read-only; no container was touched.
