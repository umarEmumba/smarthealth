---
phase: 07-index-freshness
plan: 09
subsystem: knowledge-service / live e2e and decision record
tags: [e2e, freshness, kafka, temporal-schedules, gateway, dlq, decision-record, od-7-3, od-7-4]
requires:
  - phase: 07-index-freshness
    provides: "07-07 live rollout (consumer, Schedules, emit script); 07-08 skip-purge record and the unmet gateway search check"
provides:
  - "tests/e2e/test_knowledge_freshness.py: live e2e of the event path, replay, burst, scheduled path, deactivation and DLQ on per-test topics, plus a gateway search smoke"
  - "Schedule pause fixture for the Phase 5 ingest e2e"
  - "Phase 7 section of docs/knowledge-retrieval-decisions.md and Phase 7 Key Decisions rows in PROJECT.md"
  - "Gateway POST /api/knowledge/search 200 with 5 results recorded in 07-PURGE.json (07-08's unmet check)"
affects: [07-10, 08]

actuals:
  tokens: 15000
  tasks: 3
  commits: 3

plan_head_before: f927537073bdbab9912377850bafdbd756341b3e
plan_head_after: 13774c0ae776a9f0876a24b91b307257a5d12094

tech-stack:
  added: []
  patterns:
    - "Sync e2e tests with a module-scoped admin session; Temporal and Kafka driven from helpers, one throwaway admin account created and deleted by a fixture or supplied by the caller"
    - "Pause a Schedule in a context manager that always unpauses and asserts paused False"

key-files:
  created:
    - tests/e2e/test_knowledge_freshness.py
  modified:
    - tests/e2e/test_knowledge_ingest.py
    - docs/knowledge-retrieval-decisions.md
    - .planning/PROJECT.md
    - .planning/phases/07-index-freshness/07-PURGE.json
    - .planning/WINDOWS.md

key-decisions:
  - "The e2e queries with the whole rendered provider record and asserts on the returned text, because partial queries (name only, or name with department and clinic) abstained and did not return a freshly indexed provider on the live stack"
  - "The event-path test holds the full Schedule paused so a 15-minute tick cannot index the edit by itself; the burst test pauses both Schedules; both unpause in finally blocks"
  - "The wave gate ran the Phase 5 ingest e2e live too, with the one throwaway admin account, so no further admin account was created"

requirements-completed: [FRESH-01, FRESH-02]

coverage:
  - id: D1
    description: "A window edit through the gateway plus one produced provider.schedule_changed event is searchable within the 120 s promise; the marker is cleared afterwards"
    requirement: "FRESH-02"
    verification:
      - kind: e2e
        ref: "tests/e2e/test_knowledge_freshness.py::test_template_edit_event_reaches_search_within_the_promise (event_path_seconds=54.4 dedicated run, 51.7 wave gate)"
        status: pass
    human_judgment: false
  - id: D2
    description: "Replaying the same event id leaves one processed_events row and the provider's dirty_sources state unchanged"
    requirement: "FRESH-02"
    verification:
      - kind: e2e
        ref: "tests/e2e/test_knowledge_freshness.py::test_replaying_the_same_event_changes_nothing"
        status: pass
    human_judgment: false
  - id: D3
    description: "Ten distinct events with both Schedules paused leave one dirty_sources row with event_count grown by exactly 10; unpausing clears it within the promise"
    requirement: "FRESH-02"
    verification:
      - kind: e2e
        ref: "tests/e2e/test_knowledge_freshness.py::test_a_burst_leaves_one_marker (burst_event_count=10 base=0)"
        status: pass
    human_judgment: false
  - id: D4
    description: "A specialty edit is searchable after a full Schedule run; a deactivated clinic leaves search and the active chunks of the clinic, department and provider"
    requirement: "FRESH-01"
    verification:
      - kind: e2e
        ref: "test_specialty_edit_is_searchable_after_the_full_schedule_runs (54.8 s, 79.4 s) and test_deactivated_clinic_leaves_search (22.0 s, 22.0 s)"
        status: pass
    human_judgment: false
  - id: D5
    description: "A garbage message on per-test topics is dead-lettered with dlq.error_type DeserializationError and the next valid event is processed"
    requirement: "FRESH-02"
    verification:
      - kind: e2e
        ref: "tests/e2e/test_knowledge_freshness.py::test_malformed_message_is_dead_lettered_on_per_test_topics"
        status: pass
    human_judgment: false
  - id: D6
    description: "The Phase 5 ingest e2e cannot be interleaved with a sync round, and both Schedules end unpaused"
    requirement: "FRESH-01"
    verification:
      - kind: e2e
        ref: "wave gate: freshness plus ingest e2e, 10 passed in 373 s; Schedules described paused False afterwards"
        status: pass
    human_judgment: false
  - id: D7
    description: "A gateway search answers 200 with results on the current live stack"
    requirement: "FRESH-01"
    verification:
      - kind: e2e
        ref: "test_gateway_search_answers_200_with_results: status 200, 5 results; recorded in 07-PURGE.json"
        status: pass
    human_judgment: false
  - id: D8
    description: "The Provider-API-to-index path (Provider outbox, Debezium, Kafka) works on this stack"
    requirement: "FRESH-02"
    verification: []
    human_judgment: true
    rationale: "Debezium is down (OD-7-3); the e2e produces the event itself. The outbox-to-Kafka leg stays unverified"
  - id: D9
    description: "The scheduled-path promise (one full interval plus one round, 960 s) as a wait"
    requirement: "FRESH-01"
    verification: []
    human_judgment: true
    rationale: "The e2e triggers the full Schedule; the 900 s wait itself was not observed"

duration: about 35 min (2026-12-13T18:20Z to 18:50Z by the host clock), of which about 11 min of live test time
completed: 2026-12-13
status: complete
---

# Phase 7 Plan 09: Live freshness e2e and Phase 7 decision record Summary

**On the live Compose stack, through the gateway, a window edit plus one produced event became searchable in 54.4 s and 51.7 s (promise 120 s), a replay changed nothing, ten events left one marker with event_count 10, a specialty edit and a clinic deactivation reached search after a full Schedule trigger (54.8 / 79.4 s and 22.0 s), poison went to the DLQ with the next event processed, and the Phase 7 decisions, measured numbers and gaps are on record. The Provider-outbox-to-Kafka leg remains unverified (OD-7-3).**

## Test results (live)

| Run | Result |
|-----|--------|
| Task 1 verify (template edit, replay, burst) | 3 passed in 192 s; `event_path_seconds=54.4`, `burst_event_count=10 base=0` |
| Task 2 verify (specialty, DLQ, deactivation) | 3 passed in 102 s; `scheduled_path_round_seconds=54.8`, `deactivation_round_seconds=22.0` |
| **Wave gate** (freshness + Phase 5 ingest e2e, plan `<verification>`) | **10 passed, 0 failed** in 373 s; `event_path_seconds=51.7`, `scheduled_path_round_seconds=79.4`, `deactivation_round_seconds=22.0`, `search_smoke status=200 results=5` |
| Collect-only of both modules | 10 tests collected |
| Task 3 verify (decision record assertion) | `ok` |

Both knowledge Schedules were described with `paused=False` after the Task 1 run, after the gate and again before the session ended. The freshness fixtures assert this in `finally` blocks and in module teardown. Acceptance greps: `_wait_for_no_marker(` appears 7 times outside comments (needs 4 or more); `grep -c "Phase 7"` is 8 in the decision record and 11 in PROJECT.md; `Pending owner acceptance` is 8 in PROJECT.md.

Numbers in the decision record: every figure in the new section was read side by side against 07-03, 07-07, 07-08, `07-ROUNDS.json`, `07-ROLLOUT.json` and the 07-09 run output above; the derived bounds (115, 215, 960 s) are arithmetic from `services/knowledge/schedules.py` and 2,880 is 86,400 / 30.

## Admin account (owner authorization of 2026-12-13)

- **Username:** `phase7-e2e-throwaway-84c6919b@example.com`, role admin, random password held in the environment of one session process only (never printed, never written).
- **Created:** 2026-12-13T18:22:45Z with `tests.conftest.insert_admin_user` (one row in identity_db `users`). **Exactly one account** was created; the Phase 5 ingest e2e reused it through `SMARTHEALTH_E2E_ADMIN_EMAIL` and `_PASSWORD` instead of inserting its own.
- **Deleted:** 2026-12-13T18:45:37Z in the session's exit trap; the delete returned 0 remaining rows and an independent `psql` SELECT reported `count(*) = 0`, repeated by me afterwards (also 0 for the pattern `phase7-e2e-throwaway-%`).
- **Rows left behind that I did not delete (not tampered with):** `users` has no dependent table in Identity. Expected, **unverified** (I did not read the Mongo or Redis stores): audit entries in Organization and Provider for the creates, updates and deactivations done as this account, login or refresh-token state in Redis that expires by its TTL, and Provider `outbox` rows from the template and provider writes (Debezium is down, so they are not relayed). The account's own login or token events, if Identity audits them, would also remain.
- The fixture in the committed test creates and deletes its own throwaway account (verified by SELECT in teardown) when no credentials are supplied, so a normal run no longer leaves an admin behind. No secret or token is in the repository, this SUMMARY or the logs I kept.

## 07-08's unmet check

Gateway `POST /api/knowledge/search` with the throwaway admin token: **200, 5 results** (k 5, count only). Recorded in `07-PURGE.json` (`search_smoke_status` "passed", `search_smoke_status_code` 200, `search_smoke_result_count` 5, history note kept). `.planning/WINDOWS.md` entry 1 (unrun-verify) was resolved with `gsd-tools windows fixed 1`; the ledger now reads open_count 0, fixed_count 1.

## Deviations from Plan

1. **[Rule 1 - Bug, found live] Partial queries do not find a freshly indexed provider.** The plan's fixture polls "an admin search for the provider's name"; on the live stack a search for the name, or for the name with the department and clinic, returned 20 other chunks and abstained, while the provider's chunk existed, was active, had an embedding and was returned first for a query that mirrors the whole record (read-only diagnostics on my own entities: exact and HNSW scans both find the chunk by its own vector; five older providers found at position 0 with their full text). The tests therefore query with the whole rendered record built from what Provider stores and assert on the returned text (the stale record carries the old end time or specialty list, so the assertion still proves re-indexing). Cause unproven (ANN recall versus query embedding); it matches the Phase 6 live HNSW recall follow-up. Commit `dc52c5a`.
2. **[Rule 2 - test integrity] The event-path test pauses the full Schedule** (and waits for no open `CatalogSyncWorkflow`), so a 15-minute tick cannot index the edit by itself and the measured seconds are the event path's. It also asserts the new window is not searchable between the PATCH and the produce. `dc52c5a`.
3. **[Rule 1 - Bug, found live] Kept-alive gateway connections failed** a poll with "Server disconnected without sending a response"; the test client disables keep-alive. `dc52c5a`.
4. **The replay test produces its own original event** (waits for its claim, its marker clear, then replays the same record) rather than reusing test 1's event, so it works alone and in any order; it still replays an identical event id. `dc52c5a`.
5. **Seventh test added** (`test_gateway_search_answers_200_with_results`) for the 07-08 check; the plan lists six. `dc52c5a`.
6. **Deactivation test** takes each entity's own indexed text as its query and asserts the control search finds the entity before the deactivation, so "no hit afterwards" is not vacuous. `dc52c5a`.
7. **Ingest e2e reuses a supplied admin** (`_ensure_seed` reads the two environment variables), so running it created no extra account. `6a30247`.
8. **DLQ test** creates its two per-test topics explicitly (the plan says three; I found only the topic and its DLQ to create) and deletes both, verified by listing. Its valid record is processed by the real handler, so one marker for a random, non-existent provider id was written to the live `dirty_sources` and cleared by the next drain (the table was empty at the end), and one `processed_events` row per test event id remains (idempotency rows, not deleted).

Nothing under Rule 4 arose. The fix-attempt limit was not reached: three failed live runs (wrong `-k` expression in my runner, partial queries, keep-alive) each had a distinct cause.

## Live interactions (every one)

- **identity_db:** one INSERT and one DELETE of the throwaway admin (above); SELECT counts. Nothing else in identity_db.
- **Gateway (localhost:8000):** health, logins (token refresh every 240 s), about 150 search calls (smoke, polls, three diagnostic searches with queries for one of my own entities, an exact-text control for five older providers whose text I read from knowledge_db and did not print), creation of five clinic/department/provider/template sets named `Freshness ... <two plain words>` (maple lagoon, zephyr birch, ivory dune, harbor cedar, quartz garnet), PATCHes of templates and specialties, clinic deactivations. Three clinics from runs that failed before their deactivation test were deactivated at the end through the gateway; all five are inactive in Organization. Their chunks leave the index at the next full run (up to 15 minutes); I did not re-check that.
- **Kafka:** about 39 valid id-only `provider.schedule_changed` events (13 per run of the three event-path tests, three runs) for my own provider ids, to `smarthealth.provider.events`; on per-test topics `p3test.knowledge.<hex>` and `p3test.dlq.knowledge.<hex>` one garbage message, one valid event and one DLQ record per run (two runs), all topics deleted. A read-only consumer with group `knowledge-index` and no subscription read committed offsets.
- **Temporal (localhost:7233):** `describe`, `trigger` (the full Schedule, many times), `pause` and `unpause` of the full Schedule (event test) and of both (burst test, Phase 5 ingest module), `list_workflows`. The Phase 5 ingest e2e also ran a full corpus CLI ingest inside `knowledge-worker` and the seed (created 0 entities).
- **knowledge_db:** SELECTs (`dirty_sources`, `processed_events`, `chunks`, `generations`, one read-only diagnostic transaction with `SET LOCAL` planner settings). Writes only by the services: markers and claims from the produced events.
- **Not touched:** purge, restore, VACUUM, REINDEX, Debezium, any container or Compose state, any mem_limit.
- **Leftovers outside the repository:** the session scripts and logs in `/tmp/phase7-e2e-session/` (no secrets; my `rm -rf` of that directory was denied by the permission system and I did not retry).

## Findings for the owner

1. **Retrieval on partial queries (see deviation 1).** A user who searches a provider by name gets no hit and `abstain: true` on this stack. This predates the Phase 7 write path but is user-visible and bears on Phase 8.
2. **Catalog entities failing to render** (592 clinics, 492 departments, 607 providers at 07-07): unchanged and still not investigated. My entities used plain-word names and rendered.
3. **Jaeger not running:** the OTLP export noise is expected; nothing here depends on it.
4. **Timing is a handful of single samples.** The event path varied 51.7 to 59 s across three measurements; the scheduled path round varied 54.8 to 79.4 s.

## Known Stubs

None.

## Threat Flags

None new beyond the register. T-07-33: garbage went only to per-test topics, deleted and verified by listing. T-07-34: both Schedules asserted unpaused after each run and described unpaused at the end. T-07-35: the decision record lists the Debezium leg and the scheduled-path wait as unverified and cites measured numbers only. Note: the e2e now creates and deletes an admin account in identity_db by design when no credentials are supplied; that is test-only code, not a service path.

## Self-Check: PASSED

`tests/e2e/test_knowledge_freshness.py`, `docs/knowledge-retrieval-decisions.md` (Phase 7 section), `.planning/PROJECT.md` rows and `07-PURGE.json` update exist; commits `dc52c5a`, `6a30247` and `13774c0` exist in `git log`.
