---
phase: 07-index-freshness
verified: 2026-12-14T01:54:57Z
status: human_needed
score: 5/5 must-haves verified (1 by owner override)
covered_files:
  - .planning/phases/07-index-freshness/07-01-PLAN.md
  - .planning/phases/07-index-freshness/07-01-SUMMARY.md
  - .planning/phases/07-index-freshness/07-02-PLAN.md
  - .planning/phases/07-index-freshness/07-02-SUMMARY.md
  - .planning/phases/07-index-freshness/07-03-PLAN.md
  - .planning/phases/07-index-freshness/07-03-SUMMARY.md
  - .planning/phases/07-index-freshness/07-04-PLAN.md
  - .planning/phases/07-index-freshness/07-04-SUMMARY.md
  - .planning/phases/07-index-freshness/07-05-PLAN.md
  - .planning/phases/07-index-freshness/07-05-SUMMARY.md
  - .planning/phases/07-index-freshness/07-06-PLAN.md
  - .planning/phases/07-index-freshness/07-06-SUMMARY.md
  - .planning/phases/07-index-freshness/07-07-PLAN.md
  - .planning/phases/07-index-freshness/07-07-SUMMARY.md
  - .planning/phases/07-index-freshness/07-08-PLAN.md
  - .planning/phases/07-index-freshness/07-08-SUMMARY.md
  - .planning/phases/07-index-freshness/07-09-PLAN.md
  - .planning/phases/07-index-freshness/07-09-SUMMARY.md
  - .planning/phases/07-index-freshness/07-10-PLAN.md
  - .planning/phases/07-index-freshness/07-10-SUMMARY.md
  - docs/knowledge-retrieval-decisions.md
  - services/knowledge/activities/sync.py
  - services/knowledge/consumer.py
  - services/knowledge/repository/dirty.py
  - services/knowledge/schedules.py
  - services/knowledge/worker.py
  - services/knowledge/workflows/sync.py
  - tests/e2e/test_knowledge_freshness.py
covered_digest: "v2:sha256:ac005234b11bcefb22bc076b7ee87608296485b64e4ce3c10760b388a9c355d7"
behavior_unverified: 0
overrides_applied: 1
gaps:
  - truth: "07-10 must-have 1: the full non-e2e and e2e suites show no test failing or erroring that did not fail at the Phase 6 baseline (compare_test_outcomes.py exits 0)"
    status: failed
    reason: "compare_test_outcomes.py exits 1. One id outside the baseline: tests/e2e/test_knowledge_freshness.py::test_deactivated_clinic_leaves_search (a Phase 7 acceptance test, intermittent, cause not established). The non-e2e section is clean (the same 15 baseline failures, none in knowledge)."
    artifacts:
      - path: "tests/e2e/test_knowledge_freshness.py"
        issue: "The control search before the deactivation (lines 675-680) sometimes does not return the entity for its own indexed text. The deactivation assertions themselves were not reached in the failing runs."
    missing:
      - "An owner decision on record (override or follow-up): accept as a known-flaky live test (carry-forward) or investigate until the new assertion message (d76d8aa) shows the cause. Recommended disposition: carry-forward, see 'Open item 3' below. This is a plan-gate gap, not a failure of a roadmap success criterion."
overrides_suggested_not_applied:
  - must_have: "The full non-e2e and e2e suites show no test failing or erroring that did not fail at the Phase 6 baseline (compare_test_outcomes.py exits 0)"
    reason: "One intermittent live e2e control-search failure, consistent with the owner-acknowledged Phase 6 live HNSW recall limitation; deactivation behaviour itself proven by deterministic integration tests and 3 of 4 live e2e runs. Cause not proven."
    accepted_by: "umar.hanif@emumba.com (answered 'carry it forward' to the orchestrator in chat)"
    accepted_at: "2026-12-14"
    applied: true
    follow_up: "Carry forward as a known-flaky live e2e; investigate in Phase 8 or when live HNSW recall is addressed (see human_verification)."
deferred:
  - truth: "Freshness delay is measured as a retrieval NFR (including the unobserved 900 s scheduled wait and search latency during a sync round)"
    addressed_in: "Phase 8"
    evidence: "Phase 8 success criterion 3: 'retrieval NFRs ... search p95 and p99 latency, ... ingest throughput, and freshness delay. Each is measured on the real Compose stack' (RET-06)"
coincidental_reliance_items:
  - truth: "SC3: an availability-template edit is searchable within the documented 120 s delay via the consumer"
    reason: fixture-only
    harden: "The event-path e2e pauses the full Schedule and waits for idle rounds before measuring (07-09 deviation 2). Production has the full Schedule running; a drain tick that finds ingest-corpus open is 'busy' and defers a tick, and event_delay_bound_seconds() (115 s) has no term for that. Either add the term or measure once with Schedules unpaused."
human_verification:
  - test: "Owner disposition of the flaky e2e (gap above): accept as known-flaky/carry-forward, or investigate"
    expected: "A recorded owner answer (override with accepted_by/accepted_at, or a follow-up item in STATE/ROADMAP). Do not mark Phase 7 complete without it."
    why_human: "Cause is unestablished; accepting a flaky acceptance test is a risk call, not something code inspection can settle."
  - test: "Provider API -> outbox -> Debezium -> Kafka -> knowledge-index leg (OD-7-3)"
    expected: "After Debezium is repaired (a Phase 3 carry-over), a real PATCH of an availability template through the gateway reaches the index within 120 s with no hand-produced event. Until then the real-world delay for template edits is the scheduled path (up to about 960 s derived)."
    why_human: "Debezium is down on this stack (all four connector tasks failed, slots lost). No Phase 7 evidence covers this leg. Repair needs the owner."
  - test: "Event-path delay with the full Schedule running (overlap case)"
    expected: "A template-edit event arriving while a full round is in progress is still searchable within 120 s, or the promise wording is changed."
    why_human: "Derived bound omits the busy-defer; not measured. Needs a live run with Schedules unpaused."
  - test: "Live HNSW recall (RET-03 limitation, Phase 6 follow-up) as it bears on 'searchable'"
    expected: "Owner decides whether to leave KNOWLEDGE_SEARCH_MODE=ann (live overlap 0.614), try exact mode, or REINDEX CONCURRENTLY, and whether a live-recall gate is added. No roadmap phase currently owns this."
    why_human: "Trade-off already acknowledged by the owner for Phase 6; Phase 7 measurements do not close it."
  - test: "Planner resolutions OD-7-2 and OD-7-3 to OD-7-8 'pending owner acceptance'"
    expected: "Owner answers recorded in a plan summary or the decision record."
    why_human: "Seven planner resolutions have no owner answer on record (docs/knowledge-retrieval-decisions.md, 'Pending owner acceptance')."
  - test: "Leftover test artefacts from 07-10's killed runs"
    expected: "Throwaway admin phase7-e2e-throwaway-6b622e2f@example.com (identity_db), six p3test.* Kafka topics, one dirty_sources marker and the active 'Freshness ...' entities from failed runs are removed or consciously kept."
    why_human: "These touch live stores; deleting them needs owner approval and, for the admin account, the IT/security channel (SolarWinds Service Desk emumba.samanage.com or it.ops@emumba.com). The leftover active near-duplicate 'Freshness ...' entities are also a candidate contributor to the flaky control search (unproven)."
---

# Phase 7: Index Freshness Verification Report

**Phase Goal:** When operational data changes, it is re-chunked, re-embedded and searchable within a documented delay, without one embed call per event. Clinic, department and provider edits are caught by a scheduled catalog sync. Availability changes are caught by an idempotent consumer of `provider.schedule_changed`.
**Verified:** 2026-12-14T01:54:57Z
**Status:** gaps_found (one plan-gate gap; the four roadmap success criteria are VERIFIED with the caveats below)
**Re-verification:** No, initial verification

Method note. This pass was read-only. I read the code, the ten PLAN/SUMMARY pairs, the JSON records, 07-SECURITY-GATE.json and 07-TEST-FINAL.txt. I ran `pytest --collect-only` over the Phase 7 test modules (63 tests collected) and 7 pure tests that touch no store (schedule bounds, consumer subscription and catalog registration, handler import guard): 7 passed. I did NOT re-run the DB-backed integration tests (they create per-test schemas in the live Postgres) or any live e2e, so "tests pass" below means "recorded as passing by the executor in 07-TEST-FINAL.txt / the SUMMARYs and consistent with the code I read", not "re-run by me". I did not re-run Semgrep.

## Goal Achievement

### Observable Truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| SC1 | After an edit to a provider's specialties or a clinic's details, the next scheduled sync makes the new text searchable; only changed-hash records are re-embedded; a no-change sync embeds nothing | VERIFIED | Code: `CatalogSyncWorkflow` (workflows/sync.py) runs the Phase 5 `IngestCorpusWorkflow` as child with the catalog included; hash diff reused (`diff_chunks`, activities/ingest.py:848). Full Schedule `knowledge-catalog-sync-full` every 900 s with `ScheduleOverlapPolicy.SKIP` (schedules.py:138,151), registered by the worker before polling, failed registration exits 1 (worker.py:179-186). Tests: test_catalog_sync.py (specialty, no-change, clinic and department detail edits) recorded passing. Live: three full rounds embedded 0 on unchanged data (07-ROUNDS.json); specialty edit searchable 54.8 s and 79.4 s after a Schedule trigger (e2e). Clinic-detail edits are proven by integration test only, not live. |
| SC2 | After a clinic, department or provider is deactivated, it stops appearing in search once the sync has run | VERIFIED (caveat: flaky live precondition) | Deterministic: test_deactivation_hidden.py (3 tests) at the search statement, recorded passing in the non-e2e run (not among the 15 baseline failures). Live: e2e deactivation passed in two 07-09 runs (22.0 s each, clinic, department and provider gone from search and active chunks) and in 07-10 module re-run 2. It FAILED in the 07-10 full e2e run and module re-run 1 at the control search, before any deactivation (see Open item 3). |
| SC3 | A template edit becomes searchable within the documented delay through the consumer; replaying the same event changes nothing; a burst for one provider costs one re-embed, not one per event | VERIFIED from Kafka onward; Provider-to-Kafka leg UNCERTAIN (human item) | Code: consumer.py `claim_event` plus `mark_dirty` in one transaction (lines 94-97); dirty.py upsert keeps one row per provider with `event_count` + 1; `clear_up_to(t0)` clears by time, never by key. Live: tracer cleared 59 s after the produce (07-07), e2e 54.4 s and 51.7 s (a third 64.4 s in 07-10) against a 120 s promise. Replay: one `processed_events` row, marker unchanged (e2e). Burst: 10 events leave one row with `event_count` +10 (live); one embed call of one text for 25 events (integration `test_burst_coalescing`, recorded passing). Caveats: events were produced by a script (OD-7-3); the e2e pauses the full Schedule while timing the event path (see coincidental_reliance_items); the live burst test does not count embed calls, the integration test does. |
| SC4 | A malformed `provider.schedule_changed` goes to the knowledge DLQ topic and the consumer carries on | VERIFIED | `smarthealth.dlq.knowledge-index` registered (libs/events/catalog.py) and created on the live broker with 3 partitions (07-07). `test_consumer_dlq.py` (7 tests, collected) covers undecodable, invalid payload after one attempt, transient retry not dead-lettered, header content types only. Live: garbage on a per-test topic dead-lettered with `dlq.error_type` DeserializationError, then the next valid event processed (e2e, topics deleted and verified). A poison message on the real live topic was deliberately not sent. |
| G10 | 07-10 plan gate: compare_test_outcomes.py exits 0 against the Phase 6 baseline | FAILED (plan-level gate; not a roadmap SC) | 07-TEST-FINAL.txt: non-e2e 15 failed / 3144 passed (the same 15 ids as baseline, all trace or span tests, none in knowledge); e2e 34 failed / 21 errors / 59 passed vs baseline 33 / 21 / 53, one id outside baseline. Exit 1 recorded honestly in 07-10-SUMMARY (status: partial) and 07-SECURITY-GATE.json (`gate_met: false`). |

**Score:** 4/5 truths verified (0 present, behavior-unverified).

### Deferred Items

| # | Item | Addressed In | Evidence |
|---|------|--------------|----------|
| 1 | Measured freshness-delay NFR (the 900 s scheduled wait is derived, never observed; search latency during a sync round unmeasured) | Phase 8 | Phase 8 SC3 and RET-06 name freshness delay and p95/p99 latency measured on the real stack |

Not deferred, because no later phase names it: live HNSW recall (see item 5).

### Required Artifacts

| Artifact | Expected | Status | Details |
|----------|----------|--------|---------|
| services/knowledge/consumer.py | claim plus marker in one txn, DLQ via shared base | VERIFIED | 163 lines, read in full; handler never calls embedder or Temporal (test_handler_never_imports_the_embedder_or_temporal passed in my run) |
| services/knowledge/repository/dirty.py | one marker per provider, clear by t0 | VERIFIED | read in full; SQL is bound `text()`; database clock used |
| services/knowledge/workflows/sync.py | begin, idle short-circuit, one child under `ingest-corpus`, finish | VERIFIED | read in full; busy and failed paths keep markers |
| services/knowledge/activities/sync.py | t0, due count, clear on ok only, bounded metric labels | VERIFIED | read in full |
| services/knowledge/schedules.py | drain 30 s and full 900 s, SKIP, pinned inputs, single-sourced promise | VERIFIED | read in full; 4 pure tests passed in my run |
| services/knowledge/worker.py | registers workflows, activities, Schedules | VERIFIED | grep: `SYNC_WORKFLOWS`, `SyncActivities`, `ensure_schedules`, exit on failure |
| infra/docker-compose.yml `knowledge-consumer` | no port, no patient setting, 192 MiB cap, budget 260/297 | VERIFIED (static) | lines 889-925 read; pinned by tests/knowledge/test_compose_knowledge.py (recorded passing) |
| tests/e2e/test_knowledge_freshness.py | live e2e, 7 tests | VERIFIED exists and substantive; one test flaky | 692 lines, 7 tests collected; no skip/xfail/deselect added in 07-10 (commit d76d8aa changed only the assertion message) |
| 07-SECURITY-GATE.json, 07-TEST-FINAL.txt | recorded gate results | VERIFIED exists | contents consistent with 07-10-SUMMARY |

### Key Link Verification

| From | To | Via | Status |
|------|----|-----|--------|
| worker.py | schedules.py `ensure_schedules` | called after connect, before polling | WIRED |
| Schedules | `CatalogSyncWorkflow` | `ScheduleActionStartWorkflow(CATALOG_SYNC_WORKFLOW, SyncInput(...))` on `knowledge-tq` | WIRED |
| `CatalogSyncWorkflow` | `IngestCorpusWorkflow` | child under `CORPUS_WORKFLOW_ID` (single writer) | WIRED |
| consumer.py | dirty.py `mark_dirty` | same transaction as `claim_event` | WIRED |
| activities/sync.py `finish` | dirty.py `clear_up_to(t0)` | on outcome ok only | WIRED |
| Provider `record_schedule_change` | Kafka topic | outbox then Debezium | Provider side wired (provider_repo.py:276,392,418; tests/provider/test_outbox.py); Debezium relay DOWN on the live stack, not verified by Phase 7 |

### Data-Flow Trace (Level 4)

Indexed text comes from the Phase 4 export routes via `catalog_client` and the renderers, never from an event payload (consumer reads only `provider_id` and `aggregate_id`; test_extra_payload_fields_never_reach_the_marker; the e2e edits the window through the gateway before producing an id-only event). FLOWING.

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Phase 7 tests exist | `pytest tests/knowledge/sync tests/knowledge/consumer tests/knowledge/store/test_dirty_queue.py tests/e2e/test_knowledge_freshness.py --collect-only -q` | 63 collected | PASS |
| Delay bounds, defaults, consumer subscription, DLQ catalog, handler import guard | 7 named pure tests (no store) | 7 passed in 0.54 s | PASS |
| DB-backed and live tests | not run by me (would write to live stores) | n/a | SKIP |

### Probe Execution

None declared. Step 7c: SKIPPED.

### Requirements Coverage

| Requirement | Source plans (PLAN frontmatter) | Status | Evidence |
|-------------|--------------------------------|--------|----------|
| FRESH-01 | 07-02, 07-03, 07-05, 07-06, 07-07, 07-08, 07-09, 07-10 | SATISFIED | SC1 and SC2 above; live Schedules and rounds recorded in 07-07 and 07-09 |
| FRESH-02 | 07-01, 07-04, 07-05, 07-06, 07-07, 07-09, 07-10 | SATISFIED for "consumer handles the event idempotently, DLQ, no per-event embed, documented delay"; the Provider-to-Kafka source leg is NOT demonstrated | SC3 and SC4; OD-7-3 |

No orphaned requirement IDs: REQUIREMENTS.md maps only FRESH-01 and FRESH-02 to Phase 7 and both appear in plan frontmatter.

**Traceability status (item 2).** REQUIREMENTS.md marks both `[x]` / "Complete" (lines 31-32, 104-105). That was set in 07-05 (commit 5dba6e5), before 07-06 added the worker registration and Schedules and before anything ran live; 07-06's own SUMMARY said it should be treated as "implemented in code, unproven live" until 07-07 and 07-09. Those two plans have since delivered live evidence (Schedules described and running, tracer 59 s, e2e event path 51.7 to 54.4 s, scheduled-path round 54.8 and 79.4 s, deactivation 22 s). The final Complete status is therefore justified in substance, but it was premature when written and rests on two qualifications that the traceability table does not show: (a) FRESH-02 is proven from the Kafka topic onward only; (b) 07-10's regression gate is not green. Recommendation: keep Complete only after the owner records disposition of the gap above, and add a one-line note under FRESH-02 pointing to OD-7-3. Verify against the requirement text with the owner.

### Anti-Patterns Found

None blocking. `TBD|FIXME|XXX|TODO|HACK|PLACEHOLDER` grep over the 52 non-JSON files changed since 5293a18 (services, libs, scripts, infra, tests, docs): no matches. Git working tree shows only untracked non-code files.

### Prohibitions (ADR-550)

| Prohibition (plan) | Tier | Disposition |
|--------------------|------|-------------|
| 07-10: MUST NOT silence, skip or deselect a regression to pass the gate | test | Held. The FAILED line is kept in 07-TEST-FINAL.txt; commit d76d8aa changes only the assertion message (diff read); no skip/xfail added. |
| 07-09: MUST NOT let a clinic deactivated through the gateway stay searchable after a full round | test | Enforcement wired (integration test_deactivation_hidden and the live e2e). The live e2e is intermittent at its precondition, so enforcement on the live stack is partially evidenced. |
| 07-09: MUST NOT surface text that came from an event payload | test | Enforcement wired (test_extra_payload_fields_never_reach_the_marker; e2e edits via the gateway first). |
| 07-09: MUST NOT present the produced-event shortcut as a Provider-API-to-index proof | judgment | Non-authoritative judge verdict: held. The decision record (P7.7, P7.1 row 5, OD-7-3) and 07-07/07-09 SUMMARYs state the leg is unverified. `unverified-prohibition: human review recommended`. |

## Open items the caller asked about

### 1. FRESH-01 and FRESH-02: implemented and proven live?

Implemented in code: yes, all links read and wired. Proven on the live stack:
- FRESH-01: yes for the scheduled round, hash-diff no-op (three full rounds embedded 0), specialty edit, deactivation (22 s, but see item 3). The 900 s scheduled wait was never observed; the e2e triggers the Schedule, so the 960 s figure is derived (acknowledged in the decision record P7.3). The 07-07 rounds that were timed were no-change rounds (10.6 to 11.6 s), light for the memory claim; the heaviest round observed was the 1,649-chunk tracer drain (33.8 s, cgroup peak 249.0 MiB of 384 MiB).
- FRESH-02: yes from the Kafka topic onward. Tracer 59 s, e2e 51.7 and 54.4 s (and 64.4 s in 07-10), all inside 120 s, each a single sample on a dev machine. The Provider outbox to Kafka leg is unverified by design (OD-7-3, Debezium down); the owner acceptance of OD-7-3 is not on record.
- Additional unmeasured case: the 115 s bound formula (`event_delay_bound_seconds`) has no term for a drain tick that returns `busy` because a full round or CLI run holds `ingest-corpus` (workflows/sync.py busy path). The e2e pauses the full Schedule to time the event path, so the overlap case was never measured. Derived from the code, not observed: with a full round of 55 to 80 s in progress, a worst case above 120 s is plausible.

### 3. The flaky `test_deactivated_clinic_leaves_search`: blocker or carry-forward?

Judgment: **carry-forward, not a blocker of the roadmap goal, but it needs an owner decision on record before Phase 7 is marked complete** (hence status gaps_found on the plan-level gate, with an override ready for the owner to sign).

Reasons it does not falsify SC2:
- The failing assertion is the pre-deactivation control search (lines 675-680): the entity's own active chunk exists (the test asserts that via SQL one step earlier) but the 20-hit search result does not cite it. The deactivation and removal assertions are never reached in the failing runs, so the failure says nothing about whether deactivated entities leave search.
- SC2 is independently proven by deterministic integration tests at the search statement and by three passing live runs (22.0 s, 22.0 s, and module re-run 2).
- The mechanism fits an existing, owner-acknowledged limitation: an ANN miss on an existing active vector (live overlap 0.614; Phase 6 UAT test 1; STATE.md line 193). The read-only probes returned the entity at rank 1, distance 0, which a point-in-time probe cannot rule out as an intermittent ANN miss on a different run, but it also does not prove it. Near-duplicate "Freshness ..." entities left active by earlier failed runs are a candidate aggravator (Phase 6 notes near-duplicates stop the iterative scan early, decision record line 76); unproven.

Reasons it still needs a decision:
- Cause is unestablished (07-10 says so), so "carry-forward" is a judgment, not a finding.
- It is a Phase 7 acceptance test in a gate that now exits 1.
- A separate hang of about 1.5 h in `test_replaying_the_same_event_changes_nothing` (module re-run 3, after `event_path_seconds=64.4`) is unexplained. `_psql` has a 120 s timeout and `_poll` loops are bounded, but `_temporal_run` (`Client.connect`, `describe`, `list_workflows`) has no timeout in the test code I read; that is a candidate, not a finding. A consumer stall would have tripped `_wait_committed_past`'s 60 s bound rather than hang, which weakly argues against a product-side cause. Unproven.

Owner options: (a) accept as known-flaky and sign the override in the frontmatter, with a follow-up added to the Phase 8 plan or STATE; (b) run the module until the new assertion message fires and diagnose. I did not edit the test.

### 4. Catalog render failures (592 clinics, 492 departments, 607 providers)

Predates Phase 7 and does not undermine FRESH-01.
- Origin: `render_catalog` in services/knowledge/records/renderers.py emits `RecordFailure(..., "UnsafeField")` when a name fails the safety check (A9, owner-confirmed A24: no patient-shaped digit runs, `@`, phone). A failing clinic or department also fails every provider and department beneath it (renderers.py around lines 440-475, `department_ok[...] and clinic_ok[...]`), which is why the three counts are of the same order.
- It predates Phase 7: Phase 5's 05-08 SUMMARY recorded "1,388 entities failing the name safety checks are absent and are reported per id" and the A23 identity `entities_active - entities_stored == failed_count`. `git diff 5293a18..HEAD` is empty for services/knowledge/records, activities/ingest.py, chunking, search and phi_guard.py, so Phase 7 did not touch it. The total grew from 1,388 to 1,691 (592 + 492 + 607) between Phase 5 and 07-07; the likely cause is more load-test or e2e entities with unsafe names (unverified).
- FRESH-01 effect: none. Failures are a deliberate PHI safeguard; the sync diffs the rendered set, so an entity that becomes unsafe is removed and one that becomes safe is added. Side effect to be aware of: renaming a clinic to an unsafe name silently drops it and all its departments and providers from search, visible only in per-id logs. The 07-09 e2e uses plain-word names so it never exercises this.
- Documentation correction: docs/knowledge-retrieval-decisions.md line 387 and 07-07/07-09 say "whether this predates Phase 7 was not established". It can now be stated as established from Phase 5 records and the empty diff. I did not edit the doc.

### 5. 07-08 AFTER versus BEFORE and the name-only search finding

Do not contradict the phase goal, but they qualify what "searchable" means in practice.
- The retention change (keep-0 for catalog) did what it was meant to: retired rows are gone, all-rows recall@10 0.4987 to 0.6312, live ANN-vs-exact overlap 0.4512 to 0.614, short results and fallbacks 1/1 to 0/0. These are single read-only measurements, no threshold claimed.
- Active-only recall went down, 0.7275 to 0.7075; reason not established. 07-08 offers candidates (query-vector sampling noise, the 244 remaining retired document rows) but none was measured. The recall script builds fresh TEMP indexes so it measures data shape, not the live graph.
- An overlap of 0.614 means the live ANN leg misses a large share of exact top-10 neighbours. Phase 7 did not change the search code (empty `git diff` for services/knowledge/search), so this is a Phase 6 limitation the owner already acknowledged (UAT test 1, `KNOWLEDGE_SEARCH_MODE=ann` kept).
- Consequence for Phase 7: records are present, active and embedded after a sync (verified by SQL and by full-record queries), but a freshly indexed provider searched by name alone abstained in 07-09; the e2e therefore queries with the whole rendered record. That shows retrieval quality limits, not a freshness defect: 07-09 did not establish that older providers are found by name alone, so the problem is not shown to be specific to fresh records. It is the most likely contributor to the flaky test in item 3.
- Open follow-up with no owner in the roadmap: Phase 8 SC3 names golden-set hit@k and MRR (measured on the eval store, which is near-exact) and freshness delay, not live-graph recall. STATE.md line 193 lists "add a test gate for live recall; consider exact mode or index maintenance" as still to do. Decision needed (human item above).

### 6. Full-suite regression at orchestrator level

Recorded as a known deviation, not a gap, per your instruction. Facts: the orchestrator skipped its own full-suite gate by user instruction (full runs once at the very end of all remaining work); 07-10 ran non-e2e twice in full (the second after fix 42d57c3, which is the recorded one) and e2e once in full, aborted a second e2e pass at about 63 percent, and re-ran only the freshness module four times (one hung). That is more than "run once, re-run affected" by one non-e2e run and one aborted e2e pass, as 07-10-SUMMARY discloses. The G10 FAILED row above concerns the single new e2e id, not this deviation.

## Security gate (07-SECURITY-GATE.json) summary

- Semgrep (p/python, 86 files; p/dockerfile, 1 file): 15 findings, all `avoid-sqlalchemy-text`, 0 errors; Dockerfile 0 findings. Each has a recorded disposition. 12 are in Phase 6 files unchanged by Phase 7 (evaluation/runner.py, evaluation/store.py, search/repository.py; the store.py disposition correctly notes the only interpolated identifier is the self-generated `eval_<uuid4 hex>` schema name guarded by a prefix check). 3 are new in tests (DDL on self-generated schema names, a count over hard-coded table literals). I read the dispositions and they are plausible; I did not re-run Semgrep. They are executor-recorded and reviewer-endorsed, not independently re-derived.
- atlas-code-reviewer-agent: APPROVED, 0 findings, 3 info observations; ran through the `claude` CLI (no Agent tool), read-only. Coverage limits are stated in the JSON (not read: sync/ingest conftests, phase3_stack.py, the rest of the e2e file beyond line 399, docs). Treat as one reviewer's assessment with those limits, not as an audit result.
- Plan-07-10 evidence classification for any ISO 27001 / SOC 2 / HIPAA mapping (this record does not assert any control is in place): (a) standard requirements: not assessed here; (b) general practice: archive-first purge, no-PHI logging, id-only events, least-privilege consumer (no client secret, no Patient settings) were implemented in code and pinned by tests; (c) what Emumba actually operates (retention and access on `/Users/emumba/smarthealth-backups/`, which holds full-dataset backups and a catalog archive; throwaway admin cleanup) is UNVERIFIED and belongs to the control owner. The decision record states all data is synthetic.

## Gaps Summary

One gap, plan-level: the 07-10 regression gate does not exit 0 because of one intermittent live e2e. The roadmap's four success criteria are backed by code and recorded evidence. My judgment is that this is a carry-forward rather than a blocker, but I cannot record the owner's acceptance, so I have not applied the override. Once the owner signs the override (or closes the cause), status becomes human_needed because the Debezium leg, the busy-overlap delay case, live HNSW recall, the pending ODs and live-store leftovers still need human decisions. Nothing here claims those are working.

---

_Verified: 2026-12-14T01:54:57Z_
_Verifier: Claude (gsd-verifier)_
