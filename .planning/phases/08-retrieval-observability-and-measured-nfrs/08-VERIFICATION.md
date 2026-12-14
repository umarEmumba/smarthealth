---
phase: 08-retrieval-observability-and-measured-nfrs
verified: 2026-12-14T10:30:00Z
status: passed
score: 5/5 must-haves verified (1 by owner override)
covered_files:
  - .planning/phases/08-retrieval-observability-and-measured-nfrs/08-01-PLAN.md
  - .planning/phases/08-retrieval-observability-and-measured-nfrs/08-01-SUMMARY.md
  - .planning/phases/08-retrieval-observability-and-measured-nfrs/08-02-PLAN.md
  - .planning/phases/08-retrieval-observability-and-measured-nfrs/08-02-SUMMARY.md
  - .planning/phases/08-retrieval-observability-and-measured-nfrs/08-03-PLAN.md
  - .planning/phases/08-retrieval-observability-and-measured-nfrs/08-03-SUMMARY.md
  - .planning/phases/08-retrieval-observability-and-measured-nfrs/08-04-PLAN.md
  - .planning/phases/08-retrieval-observability-and-measured-nfrs/08-04-SUMMARY.md
  - .planning/phases/08-retrieval-observability-and-measured-nfrs/08-05-PLAN.md
  - .planning/phases/08-retrieval-observability-and-measured-nfrs/08-05-SUMMARY.md
  - .planning/phases/08-retrieval-observability-and-measured-nfrs/08-06-PLAN.md
  - .planning/phases/08-retrieval-observability-and-measured-nfrs/08-06-SUMMARY.md
  - .planning/phases/08-retrieval-observability-and-measured-nfrs/08-07-PLAN.md
  - .planning/phases/08-retrieval-observability-and-measured-nfrs/08-07-SUMMARY.md
  - .planning/phases/08-retrieval-observability-and-measured-nfrs/08-08-PLAN.md
  - .planning/phases/08-retrieval-observability-and-measured-nfrs/08-08-SUMMARY.md
  - .planning/phases/08-retrieval-observability-and-measured-nfrs/08-09-PLAN.md
  - .planning/phases/08-retrieval-observability-and-measured-nfrs/08-09-SUMMARY.md
  - docs/knowledge-nfr.md
  - infra/grafana/dashboards/smarthealth-knowledge-retrieval.json
  - loadtest/knowledge_nfr.json
  - scripts/knowledge_drill.py
  - scripts/live_golden_score.py
  - scripts/measure_knowledge_nfr.py
  - tests/e2e/test_knowledge_freshness.py
  - tests/e2e/test_knowledge_ingest.py
  - tests/e2e/test_knowledge_metrics.py
  - tests/e2e/test_knowledge_trace.py
covered_digest: "v2:sha256:515f3360a4406844c654ff4be88527a33ca347555b98e5872982098688f6796d"
behavior_unverified: 0
overrides_applied: 1
overrides:
  - must_have: "An embedder outage or a slow search stage can be traced to its stage from the dashboard and the trace"
    reason: "Owner chose to skip the embedder outage and slow-stage drills on the dev stack (08-08); diagnosability is shown for the healthy-path trace and dashboard data only"
    accepted_by: "owner (umar.hanif@emumba.com), in session"
    accepted_at: "2026-12-14"
owner_resolutions:
  - "Dashboard: owner checked Grafana 'SmartHealth · Knowledge retrieval'; visible and showing data (2026-12-14)"
  - "Drills: skipped by owner; override above"
  - "Full regression (D-15): deferred by owner until after the week 5 work; still unverified"
behavior_unverified_items:
  - truth: "An embedder outage or a slow search stage can be traced to its stage from the dashboard and the trace (ROADMAP Phase 8 criterion 2, second sentence; D-07)"
    test: "Run the owner-gated drills of 08-08 (scripts/knowledge_drill.py outage --execute, then slow --execute) with Jaeger up and both Schedules unpaused"
    expected: "Up for smarthealth-embedder drops to 0 and the unavailable outcome rises on 'Search · requests by outcome'; a Jaeger trace shows knowledge.search.embed marked as an error; a slow embed stage shows on the embed panel and span, not the db stage"
    why_human: "The stage metrics, stage spans and error-marking code are present and wired, and a healthy-path trace was seen, but no outage or slow-stage condition was ever induced (08-DRILLS.json: executed false, owner declined). Presence checks cannot show the failure path is diagnosable."
coincidental_reliance_items:
  - truth: "RET-08: staff user gets the expected staff documents cited through the gateway"
    reason: undeclared-precondition
    harden: "The test asserts specific expected staff documents are cited, which depends on live ANN recall (live overlap about 0.614, KNFR-02 below its floors). One live pass (08-RET08-RUN.json run 1) does not show the assertion is stable; declare the recall precondition or re-run several times when the owner settles the HNSW mode."
human_verification:
  - test: "Open Grafana (http://localhost:3001), dashboard 'SmartHealth · Knowledge retrieval', last 6 hours"
    expected: "Up, Search, Embedder, Ingest and Freshness rows draw lines; KNFR threshold lines (200 ms, 500 ms, 60 s, 120 s, 960 s, 10 chunks per second) are visible; no 'No data' panel"
    why_human: "Rendered appearance cannot be checked programmatically. Panel expressions were evaluated as instant queries (19 of 19 returned series, 08-LIVE-PROOF.json) but nobody has looked at the page. The dashboard API needs credentials, so this verifier got 401 and did not repeat it."
  - test: "Decide on the embedder outage and slow-stage drills (08-DRILLS.json): either run them (owner go) or record an explicit override accepting that criterion 2 diagnosability is shown for the healthy trace and dashboard data only"
    expected: "Either the drill evidence recorded in 08-DRILLS.json, or an owner-signed override in this file's frontmatter"
    why_human: "Only the owner can authorise stopping the embedder on the dev stack, or accept the deviation. The earlier 'no-go' declined the drills; it did not state that roadmap criterion 2 is accepted as met."
  - test: "Run the one full non-e2e and e2e regression (D-15), including the carried-forward flaky tests/e2e/test_knowledge_freshness.py::test_deactivated_clinic_leaves_search"
    expected: "No new failures against the Phase 4 baseline failure lists; the flaky test result stated as it was"
    why_human: "D-15 is an owner instruction not to run the full suites in Phase 8. This verifier ran only the 152 targeted tests, so regression across the wider repo is unverified."
---

# Phase 8: Retrieval Observability and Measured NFRs Verification Report

**Phase Goal:** A failure anywhere in the retrieval pipeline can be diagnosed from metrics, traces and a Grafana dashboard. The retrieval layer's quantified NFRs are measured on the real stack and stated plainly as met or not met. One end-to-end test proves the full path through the gateway.
**Verified:** 2026-12-14T10:30:00Z
**Status:** human_needed
**Re-verification:** No, initial verification

## Goal Achievement

The code, dashboard, NFR registry, measurement tools and RET-08 test exist, are substantive and are wired to real metrics. Two of the four NFRs are recorded as not met, honestly, which satisfies the roadmap wording for criterion 3. The one part of the goal that is not demonstrated is the failure-path half of criterion 2 (diagnosing an induced outage or slow stage); it is present but behaviorally unproven, so it routes to the owner rather than to a code gap.

### Observable Truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | SC1: Prometheus shows knowledge API, worker and embedder up; metrics exist for search latency by stage, top-score, empty rate, ingest stage time, dirty backlog, freshness, embedder latency; one search is one connected trace across gateway, knowledge and embedder; spans carry counts and ids only | VERIFIED | Independent read-only checks on the live stack today: Prometheus `up` returns 1 for `knowledge:8000`, `embedder:8000`, `knowledge-worker:9100` and `:9464`, `knowledge-consumer:9100`; series exist for `knowledge_search_stage_seconds_bucket` (39) and `embedder_embed_seconds_bucket` (26). Metric definitions read in `services/knowledge/search/metrics.py`, `services/embedder/app.py`, `services/knowledge/activities/sync.py` (`knowledge_sync_dirty_backlog`, `knowledge_sync_dirty_oldest_seconds`, `knowledge_sync_last_success_timestamp_seconds`) and `activities/ingest.py` (`knowledge_ingest_stage_seconds`). Recorded trace `05921f64...` fetched from Jaeger: 21 spans, services embedder, gateway, identity, knowledge; operations `knowledge.search`, `knowledge.search.embed`, `knowledge.search.db`; knowledge span tags are `search.k/mode/outcome/result_count/role/fallback` only, no query text. `tests/knowledge/test_metric_labels.py` (static AST scan of labels and span keys) passes. |
| 2a | SC2 first sentence: a Grafana dashboard provisioned from files shows those metrics | VERIFIED (rendering pending human) | `infra/grafana/dashboards/smarthealth-knowledge-retrieval.json`: uid `smarthealth-knowledge-retrieval`, 19 timeseries panels, every expression uses a metric name that exists in code (checked against the code list above). `tests/infra/test_grafana_provisioning.py` passes (expects five dashboards, thresholds equal the registry). 08-LIVE-PROOF.json: 19 of 19 panels returned series, `provisioned` true. Grafana health 200 and Jaeger 200 re-checked today. Visual check is human item 1. |
| 2b | SC2 second sentence: an embedder outage or a slow search stage can be traced to its stage from the dashboard and the trace | PRESENT_BEHAVIOR_UNVERIFIED | Capability is present: separate `embed` and `db` stage histograms and spans, `_fail_span` marks the embed span with `error.type` and raises `SearchUnavailable("embedder")`, dashboard has up, outcome and embed-stage panels, and `docs/knowledge-nfr.md` has a "How a failure is localised" section. But no outage or slow stage was ever induced: `08-DRILLS.json` shows `executed: false` for both, owner answer "no-go", and `scripts/knowledge_drill.py` has never run live. Not FAILED (nothing is missing in code); not VERIFIED (behavior unexercised). |
| 3 | SC3: retrieval NFRs defined with justification in one source that docs and tests read (search p95/p99, hit@k and MRR floors, ingest throughput, freshness delay); each measured on the real stack and recorded met or not met plainly | VERIFIED | `loadtest/knowledge_nfr.json` has targets, references (floors and freshness numbers referenced, not copied), units, per-key justification, demand model. `tests/loadtest/test_knowledge_nfr_consistency.py` passes. `08-NFR-MEASUREMENTS.json` verdicts: KNFR-01 met (p95 67.8/53.2/51.0 ms, p99 245.2/284.5/152.5 ms, 3 x 480 requests, error 0), KNFR-02 NOT MET (hit@3 0.6389 vs 0.85, hit@5 0.6944 vs 0.9, MRR 0.5542 vs 0.75), KNFR-03 met (55.1 chunks per embed-second vs 10; 98.5 percent of full rounds within 60 s), KNFR-04 NOT MET (event 43.8 s and overlap 13.8 s inside 120 s, but 68 of 90 required ok full rounds in 24 h; scheduled 960 s derived, not observed). `docs/knowledge-nfr.md` rows match those numbers line for line; targets and floors unchanged since 12d9740 (08-09 `git diff` check). The criterion asks that each NFR be recorded met or not met as plainly as Part A, and that is done; a "not met" result does not fail the criterion. |
| 4 | SC4: one e2e test on the real Compose stack ingests the synthetic corpus and, through the gateway, returns a cited, correctly scoped answer for a staff user and a public user; the public user never sees a staff-only chunk | VERIFIED | `tests/e2e/test_knowledge_ingest.py::test_staff_and_public_users_get_cited_correctly_scoped_answers_through_the_gateway` read in full: seeds and runs the ingest CLI, creates (and always deletes) a staff and a patient account, asserts citation and numeric score on every hit, asserts the staff hits include the expected staff documents and never clinic-a or admin documents, and for the public user asserts no restricted document id and no restricted chunk text SHA-256 (fingerprints read live from `knowledge_db`, first proven present for staff, so the check is not vacuous). `08-RET08-RUN.json`: passed on one live run (`staff_hits=20`, `public_hits=40`, `public_restricted_cited=0`, accounts deleted, Schedules unpaused after). Not re-executed here because it writes accounts to the live identity database; see coincidental-reliance note. |

**Score:** 4/5 truths verified (1 present, behavior-unverified)

### Judgment of the known deviations

| Item | Judgment | Why |
|------|----------|-----|
| Embedder drills not run (08-08, owner no-go) | Honest record, but an open item for the owner, not an accepted deviation | The record says "NOT SHOWN" everywhere (08-DRILLS.json, 08-08-SUMMARY, REQUIREMENTS note, 08-09). CONTEXT D-07 anticipated this path ("if a drill cannot be run, say so"). But the owner declined an action; no one has accepted roadmap criterion 2 as satisfied. Verifier cannot sign an override for the owner. Routed to human item 2. |
| KNFR-02 not met | Honest record, not a Phase 8 gap | Criterion 3 requires measuring and recording, which was done with no floor moved (D-11). The shortfall itself (live ANN overlap about 0.614; exact mode, REINDEX or a live-recall gate) is an owner decision carried forward (D-16). It is a product-quality risk for Phase 9 PRD wording and for any Week 5 answer quality, not a missing deliverable. |
| KNFR-04 not met | Honest record, not a Phase 8 gap | Not met only on the 24 h cadence rule because the full Schedule had run about 14.2 h; the latency samples are inside the promise. Re-measure after 24 h unpaused. The scheduled 960 s path is correctly labelled derived, not observed. |
| Full suites not run (D-15) | Accepted deviation | Explicit owner instruction in CONTEXT D-15, to be recorded as a known deviation, not a gap. Phase 8 has no criterion requiring the suite. It remains unverified, so it is listed as human item 3. |

### Suggested override (NOT applied)

The drill deviation looks intentional. If the owner accepts it, add to this file's frontmatter, then re-run verification:

```yaml
overrides:
  - must_have: "An embedder outage or a slow search stage can be traced to its stage from the dashboard and the trace"
    reason: "Owner declined the embedder stop and pause drills on the dev stack (08-08); diagnosability is shown for the healthy-path trace and dashboard data only"
    accepted_by: "{owner}"
    accepted_at: "{ISO timestamp}"
```

### Required Artifacts

| Artifact | Expected | Status | Details |
|----------|----------|--------|---------|
| `loadtest/knowledge_nfr.json` | NFR registry | VERIFIED | 90 lines; targets, references, units, justification, nfr_ids KNFR-01..04; read by the consistency test and the measurement script |
| `docs/knowledge-nfr.md` | NFR page with status per NFR | VERIFIED | Rows for all four NFRs with numbers matching `08-NFR-MEASUREMENTS.json`; known limits and single samples listed |
| `infra/grafana/dashboards/smarthealth-knowledge-retrieval.json` | KOBS-02 dashboard | VERIFIED | 19 panels, real metric names, thresholds pinned by test |
| `scripts/measure_knowledge_nfr.py`, `scripts/live_golden_score.py` | Measurement tools | VERIFIED | Used to produce the recorded numbers; unit tests pass |
| `scripts/knowledge_drill.py` | Guarded drill tool | VERIFIED (unused live) | 564 lines, tested with injected failures; never run against the stack |
| `tests/e2e/test_knowledge_{ingest,trace,metrics,freshness}.py` | Live proofs | VERIFIED | Substantive; skips only when the stack is absent and `REQUIRE_STACK` is unset |
| `tests/loadtest/test_knowledge_nfr_consistency.py`, `tests/infra/test_grafana_provisioning.py`, `tests/knowledge/test_metric_labels.py` | Drift and label gates | VERIFIED | Pass |

### Key Link Verification

| From | To | Via | Status | Details |
|------|----|-----|--------|---------|
| consistency test | `data/golden/relevance_bar.json`, `services/knowledge/schedules.py` | `load_relevance_bar`, `scheduled_delay_bound_seconds` | WIRED | Part of the 152 passing tests |
| dashboard expressions | service metrics | metric names | WIRED | All 15 metric names in expressions exist in code and have live series (search stage and embedder histograms confirmed today) |
| `infra/prometheus.yml` | four knowledge jobs | scrape config | WIRED | Jobs present; five targets up today |
| `knowledge.search` | `knowledge.search.embed` and `.db` | stage spans | WIRED | Seen in the recorded Jaeger trace |

### Data-Flow Trace (Level 4)

| Artifact | Data Variable | Source | Produces Real Data | Status |
|----------|---------------|--------|--------------------|--------|
| Dashboard | 19 panel expressions | Prometheus series from the running services | Yes (19 of 19 returned series at 07:10Z per 08-LIVE-PROOF.json; stage and embedder series re-confirmed today) | FLOWING |
| `docs/knowledge-nfr.md` | verdict numbers | `08-NFR-MEASUREMENTS.json` | Yes (08-09 matched 91 of 96 numbers literally, 5 are unit conversions) | FLOWING |

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Phase 8 targeted tests | `.venv/bin/python -m pytest tests/loadtest/test_knowledge_nfr_consistency.py tests/loadtest/test_measure_knowledge_nfr.py tests/infra/test_grafana_provisioning.py tests/knowledge/test_metric_labels.py tests/knowledge/test_knowledge_drill_script.py tests/knowledge/relevance/test_live_golden_score.py -q` | 152 passed in 5.42 s | PASS |
| Knowledge scrape jobs up | read-only Prometheus instant query on `up` | 5 targets, all value 1 | PASS |
| Stage and embedder series exist | read-only Prometheus `count()` | 39 and 26 series | PASS |
| Recorded trace is connected | read-only Jaeger fetch of trace id from 08-LIVE-PROOF.json | 21 spans, 4 services, stage spans present, no query text in tags | PASS |
| Dashboard renders | Grafana dashboard API | 401 without credentials | SKIP (human item 1) |

### Probe Execution

Step 7c: no `probe-*.sh` declared by any Phase 8 plan and none found under `scripts/`. SKIPPED.

### Requirements Coverage

| Requirement | Source Plan | Description | Status | Evidence |
|-------------|-------------|-------------|--------|----------|
| KOBS-01 | 08-03, 08-05, 08-08, 08-09 | Scrape knowledge API, worker, embedder; metrics and counts-and-ids-only spans so a retrieval failure can be diagnosed | SATISFIED for scrape, metrics and spans; diagnosability of an induced failure NEEDS HUMAN | Truths 1 and 2b. REQUIREMENTS.md ticks it with a recorded gap note; that note is accurate. |
| KOBS-02 | 08-01, 08-03, 08-05, 08-08, 08-09 | Provisioned Grafana dashboard shows those metrics | SATISFIED in file and data; visual check NEEDS HUMAN | Truth 2a |
| RET-06 | 08-01, 08-02, 08-04, 08-07, 08-09 | NFRs defined, single-sourced, measured on the real stack, recorded met or not met | SATISFIED | Truth 3 (2 met, 2 not met, recorded plainly) |
| RET-08 | 08-04, 08-06, 08-09 | One e2e test on the real stack for a staff and a public user | SATISFIED (one live run) | Truth 4 |

No orphaned requirements: REQUIREMENTS.md maps only KOBS-01, KOBS-02, RET-06 and RET-08 to Phase 8, and all four are claimed by plans.

### Decision Coverage (non-blocking)

Checked by hand against CONTEXT D-01 to D-16 (the automated handler was not run). 15 of 16 honoured in shipped artifacts. D-07 (live drills) not honoured, by owner decision, recorded as such. D-15 honoured (no full suite run). D-16 honoured (flaky test and HNSW decision left alone and listed).

### Test Quality Audit

| Test File | Linked Req | Active | Skipped | Circular | Assertion Level | Verdict |
|-----------|-----------|--------|---------|----------|-----------------|---------|
| `tests/e2e/test_knowledge_ingest.py` (RET-08 test) | RET-08 | yes | only when stack absent | no, fingerprints come from `knowledge_db`, expected docs from the golden set | Behavioral | OK |
| `tests/e2e/test_knowledge_trace.py`, `test_knowledge_metrics.py` | KOBS-01 | yes | only when stack absent | no | Behavioral | OK |
| `tests/loadtest/test_knowledge_nfr_consistency.py` | RET-06 | yes | 0 | no | Value | OK |

Disabled tests on requirements: 0. Circular patterns: 0. Insufficient assertions: 0.

### Anti-Patterns Found

| File | Line | Pattern | Severity | Impact |
|------|------|---------|----------|--------|
| all Phase 8 files | - | TBD/FIXME/XXX/TODO/HACK scan | none found | - |
| `tests/e2e/test_knowledge_ingest.py` | 139-158, 605-611, 767-778 | SQL built by f-string from test-controlled ids | Info | Test-only, synthetic data; recorded and accepted in 08-SECURITY-GATE.json |
| `scripts/knowledge_drill.py` | 370-385 | no second `compose start` attempt after a failed restore | Warning | Path never exercised live; the outage is capped at 120 s and failure is reported. Fix before any owner go on the drills. |
| `.planning/ROADMAP.md` | 240-253 | Phase 8 still `[ ]` in the phase list, "Plans: TBD" and a stale "TBD (run /gsd-plan-phase 8)" line | Info | Bookkeeping only; update on phase completion |

### Human Verification Required

1. **Rendered dashboard.** Open http://localhost:3001, dashboard "SmartHealth · Knowledge retrieval", last 6 hours. Expected: all five rows draw lines, KNFR thresholds visible, no "No data". Why human: appearance.
2. **Drill decision.** Owner either authorises the outage and slow-stage drills (`scripts/knowledge_drill.py outage --execute`, then `slow --execute`, per the steps in 08-08-SUMMARY.md) or signs the override above. Why human: stopping the embedder is an owner-gated live action, and acceptance of a roadmap criterion is the owner's call.
3. **Full regression (D-15).** Owner runs one full non-e2e and e2e regression and states the flaky `test_deactivated_clinic_leaves_search` result. Why human: owner instruction; not run by the phase or by this verification.

### Gaps Summary

No code or artifact gaps were found. The phase delivers its metrics, dashboard, NFR registry, measurement tools and RET-08 test, and its live records are honest about what failed.

Open, non-blocking items for the owner (carried forward, none fixed in Phase 8):

- Criterion 2 failure-path diagnosability is not demonstrated (human item 2).
- KNFR-02 not met on the live index: hit@3 0.6389, hit@5 0.6944, MRR 0.5542 against 0.85, 0.9, 0.75. Decide exact mode, REINDEX CONCURRENTLY or a live-recall gate. Phase 9's PRD must quote this result as measured.
- KNFR-04 not met on the 24 h cadence rule; re-measure after 24 h with Schedules unpaused. The 960 s scheduled path remains derived.
- RET-08 passed on a single live run and depends on live ANN recall (coincidental-reliance advisory); repeat after the HNSW decision.
- Four Phase 7 "Freshness" test clinics (6392624e..., 7016b622..., e454c374..., 1d0d7d64...) remain active and indexed; deactivation is an owner decision.
- Planner resolutions awaiting owner acceptance are listed in P8.6 of `docs/knowledge-retrieval-decisions.md`; Phase 7's `human_needed` status is still carried forward.
- Control mappings (ISO 27001, HIPAA) in the code-review record are draft and unverified; what Emumba actually operates (log retention, Jaeger retention, who may run drills) is unverified and belongs to the control owner.

---

_Verified: 2026-12-14T10:30:00Z_
_Verifier: Claude (gsd-verifier)_
