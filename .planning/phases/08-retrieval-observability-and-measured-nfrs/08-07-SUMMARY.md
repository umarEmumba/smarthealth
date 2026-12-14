---
phase: 08-retrieval-observability-and-measured-nfrs
plan: 07
subsystem: knowledge retrieval measured NFRs (KNFR-01 to KNFR-04)
tags: [nfr, measurement, live, latency, golden, prometheus, freshness, knfr, ret-06]
requires:
  - phase: 08-retrieval-observability-and-measured-nfrs
    provides: "08-01 registry and doc, 08-02 measurement tools, 08-04 freshness overlap test, 08-05 Prometheus rules, 08-06 stack state"
provides:
  - "08-NFR-MEASUREMENTS.json: owner answer, host state, every run's JSON line, per-NFR verdicts, single samples, clean-up"
  - "docs/knowledge-nfr.md: dated met / not met status, samples, host state and single samples for KNFR-01 to KNFR-04"
  - "tests/loadtest/test_knowledge_nfr_consistency.py: two guards (measured rows name a sample size; every NFR has a measured status)"
affects: [08-08, 08-09]

actuals:
  tokens: 9900
  tasks: 3
  commits: 3

plan_head_before: 2c8391440781051230e993ae68e244dc4597b3eb
plan_head_after: 1feff2810f6fb69b898f55169aba79448e2cab4b

tech-stack:
  added: []
  patterns:
    - "Each live task is one driver script (commands only) that creates a throwaway admin in its own process environment, runs the measurement and deletes the admin from an EXIT trap with a pre-delete row and a remaining-count line"
    - "Verdict rules fixed in the plan before any measurement; a rule that fails is recorded as not met with the number, never reinterpreted"

key-files:
  created:
    - .planning/phases/08-retrieval-observability-and-measured-nfrs/08-NFR-MEASUREMENTS.json
  modified:
    - docs/knowledge-nfr.md
    - tests/loadtest/test_knowledge_nfr_consistency.py

key-decisions:
  - "Owner answered go (items A to F, B2 not approved) on 2026-12-14; recorded in the record before the first measurement (commit 9fd1065). The gateway was not touched."
  - "KNFR-04 is recorded not met on the fixed cadence rule (68 ok full rounds in 24 h against 90 required) even though both freshness samples are inside 120 s; the rule was not reinterpreted."
  - "Item F was started only after the 1-minute load fell below the CPU count (about 25 minutes of waiting for host Spotlight activity); the longer load averages are stated in the doc."

requirements-completed: [RET-06]

status: complete
---

# Phase 8 Plan 07: Measured retrieval NFRs Summary

**All four retrieval NFRs are measured on the real Compose stack and recorded plainly: KNFR-01 search latency met, KNFR-03 ingest throughput met, KNFR-02 live golden relevance not met (hit@3 0.6389, hit@5 0.6944, MRR 0.5542 against 0.85, 0.9, 0.75), KNFR-04 freshness not met on the 24 h cadence condition although the event path (43.8 s) and the overlap case (13.8 s) are inside 120 s. No target, floor or promise was changed.**

## Outcome by NFR

| NFR | Verdict | Numbers (date 2026-12-14) |
|-----|---------|---------------------------|
| KNFR-01 search latency | **met** | 3 valid quiet runs of 480 requests at 4 req/s, k 5, through the gateway: p95 67.8 / 53.2 / 51.0 ms (limit 200), p99 245.2 / 284.5 / 152.5 ms (limit 500), error rate 0 / 0 / 0 (limit 1 percent), no 429, no replacement run. Server-side total p95 36.3 / 24.8 / 24.9 ms (service-only). One labelled single sample during a full sync round: 240 requests, p95 43.8 ms, p99 127.3 ms, 0 errors. |
| KNFR-02 golden relevance, live index | **not met** | Three live runs, identical (index unchanged between them): hit@3 0.6389, hit@5 0.6944, MRR 0.5542 on the 36 in-scope queries; mode ann, ef_search 40, 38,361 active chunks; 17 of 36 in-scope queries abstained. Phase 6 clean-store context (not re-run): 0.889, 0.972, 0.800. |
| KNFR-03 ingest throughput | **met** | 55.1 chunks per embed-second (41,630 chunks over 755 embed-seconds, 144 calls) against 10; 98.5 percent of full rounds within 60 s (about 67 of 68) against 95 percent; full-round p95 29.4 s. Drain executions in the last 24 h (P7.7 idle cost): about 756 (728 idle, 25 ok, 3 busy, 0 failed); Temporal history volume not measured. |
| KNFR-04 freshness | **not met** | Event path 43.8 s and overlap case 13.8 s (full round open at the produce, `ingest-corpus` running, 0 busy drain ticks), both within 120 s; full-round share within allowance 0.98529. But only 68 ok full rounds in the last 24 h against the required 90 of 96: the full Schedule has existed for about 14.2 h (first sample 2026-12-13T17:59Z), so 24 h of cadence cannot be shown. The 960 s scheduled path is labelled derived, not observed end to end. |

Read side by side: every number in the four Status cells of `docs/knowledge-nfr.md` appears in `08-NFR-MEASUREMENTS.json` (percent figures are roundings of the recorded ratios: 0.98529 is 98.5 percent; "about 67 of 68" is 0.98529 times 68.025).

## Task Commits

0. Task 0 (owner go, recorded before any measurement): `9fd1065`
1. Task 1 (tracer): KNFR-01 measured, record, doc row, host state, single sample, sample-size guard: `0bd894b`
2. Task 2: KNFR-02, KNFR-03, KNFR-04, verdicts, clean-up, every-NFR guard: `1feff28`

## Verification

- `.venv/bin/python -m pytest tests/loadtest/test_knowledge_nfr_consistency.py -q`: 15 passed (the only suite run, D-15). Both plan record assertions print `ok` (Task 1: `met`; Task 2: all four verdicts, three golden runs, Prometheus and overlap sections, Schedules unpaused, no golden query text).
- `git diff --stat loadtest/knowledge_nfr.json data/golden/relevance_bar.json services/knowledge/schedules.py`: no change (no target, floor or promise moved).
- Credential check: each driver compared its generated password against every output and log it wrote: 0 matches (both drivers); the record holds no credential material.

## Live interactions (every one)

- **identity_db:** two throwaway admins (`phase8-nfr-throwaway-50bce20e@example.com` Task 1, created 07:49:35Z, deleted 08:00:25Z; `phase8-nfr-throwaway-5a4d3a08@example.com` Task 2, created 08:36:03Z, deleted 08:38:43Z), each INSERT through `insert_admin_user` and DELETE from the EXIT trap, pre-delete rows and `remaining=0` recorded. A final read-only count of `phase8-nfr-throwaway-%` is 0.
- **Gateway:** about 1,440 quiet searches plus 240 during-sync (all 200, no 429), logins; no budget change, no restart (B2 not run).
- **Temporal:** one full Schedule trigger (13.1 s round, 0 generations created); read-only describes and listings; item F's module fixtures triggered the full Schedule several times and its normal-path test pauses and unpauses as designed. Both Schedules end unpaused (checked after F and again at the end).
- **Index (knowledge_db):** item F's module wrote its own entities: one clinic, department and provider, two template PATCHes, two id-only `provider.schedule_changed` Kafka events, and the rounds that followed. Surviving new generations since F started: one active `catalog` generation each for `clinics`, `departments`, `providers` (08:38:25Z, from the round that removed the deactivated clinic). Earlier generations were retired and pruned (keep-0). Rollback for index content is a re-sync.
- **Organization / Provider:** `Freshness Clinic umber yarrow` (8187aa3e-8cf2-4faf-927a-67b79ae24e7a) created 08:36:07Z and deactivated by the module's own test at 08:38:15Z (row checked: `is_active` false); no extra gateway POST was needed. Its department and provider rows stay `is_active` true inside the deactivated clinic, as in Phase 7, and their chunks left the index (the test asserted zero).
- **Read-only:** golden scorer (3 runs, 43 query embeds each, read-only transaction), Prometheus queries, organization_db / provider_db / knowledge_db SELECTs.
- **Not touched:** the gateway container and its budget, any restart or Compose change, other tests or suites, `scripts/pg_backup.sh` (no fresh backup; the Phase 7 backup is the restore point).
- **Leftovers outside the repository:** driver scripts and logs in the session scratchpad `phase8-0807/` (commands and ids only).

## Deviations from Plan

None - plan executed as written. Two judgement calls, both inside the plan's wording:

- Host state for item F: the 1-minute load average was 13 to 16 on 8 CPUs from host Spotlight indexing when the golden and Prometheus items ran (both are timing-independent and the doc labels the host contended for that moment). The executor then waited about 25 minutes until the 1-minute load was 5.44 (below the CPU count) before running item F, once; 5- and 15-minute averages were still 11.27 and 12.57 and are stated in the doc.
- The Task 2 guard `test_every_nfr_has_a_measured_status` was held back until Task 2 so the Task 1 commit stays green, as the plan places it.

## Known Stubs

None.

## Threat Flags

None. T-08-26: verdict rules applied as fixed, raw JSON lines kept, no registry, floor or promise diff. T-08-27: registry rate inside the gateway budget, no B2, measurements serialized. T-08-28: Schedules unpaused (verified twice), this run's clinic deactivated by the module. T-08-29: no query text or credential in the record (asserted).

## Findings for the owner

1. **KNFR-02 is not met on the live index** (0.6389 / 0.6944 / 0.5542). The live ANN-vs-exact overlap (about 0.614) is the leading suspect but is unproven; in-scope abstention is 17 of 36 (0.472) against 0.2222 on the clean store. Exact mode or a REINDEX is the owner decision (D-16); the floors were not touched.
2. **KNFR-04 stays not met until a Schedule has run for 24 h.** It is a duration condition, not a defect: re-reading `scripts/measure_knowledge_nfr.py prom` after the stack has run 24 h with both Schedules unpaused would show whether the cadence holds (69 ok full rounds in 14.2 h so far against about 57 scheduled ticks, the rest test triggers). The 900 s wait itself is still unobserved end to end.
3. **Four older Freshness test clinics are still active** in organization_db (created 2026-12-13 by Phase 7 runs: 6392624e-f677-456e-9703-5c4cdb37b751, 7016b622-7ae1-4a5b-819a-40a9ca82dd00, e454c374-bfe2-4627-9dae-1da23e27331c, 1d0d7d64-18ba-4f5c-a966-c686acab083d) and so remain indexed. They are outside this plan's authority and were only read. Deactivating them is an owner decision.
4. The registry justification for KNFR-03 quotes about 35,160 active chunks; the live index holds 38,361 (a full re-embed at the measured 55.1 chunks per second is about 696 s, still inside one hour).
5. One full round of 68 exceeded the 60 s allowance (its cause was not examined here); the share is 0.98529.
6. `test_deactivated_clinic_leaves_search` passed once (25.0 s). That does not explain its Phase 7 flakiness.

## Self-Check: PASSED

- FOUND: `.planning/phases/08-retrieval-observability-and-measured-nfrs/08-NFR-MEASUREMENTS.json`, `docs/knowledge-nfr.md`, `tests/loadtest/test_knowledge_nfr_consistency.py`
- FOUND commits: `9fd1065`, `0bd894b`, `1feff28`
