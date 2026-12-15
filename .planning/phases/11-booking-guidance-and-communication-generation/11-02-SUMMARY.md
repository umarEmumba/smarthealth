---
phase: 11-booking-guidance-and-communication-generation
plan: 02
subsystem: assistant
tags: [booking, live-reads, citations, provider-discovery, read-only, sse, langgraph]

requires:
  - phase: 11-booking-guidance-and-communication-generation
    provides: LiveReader (GET-only door), public graph helpers, BOOK-02 static guard (11-01)
  - phase: 10-assistant-core-and-streaming
    provides: chat graph, citation gate, scoped retriever, SSE stream (10-01 to 10-06)
provides:
  - booking.py, the pure booking rules (intent, provider-directed query, window, candidates, slot parsing, rendering, fixed texts)
  - availability and booking_steps graph nodes; final.booking with per-option citations
  - three test modules (rules, flows, seeded-store scope) and the booking.py display-token amendment
affects: [11-03, 11-05, 11-06, phase-12]

phase_start_commit: e3ef9c5d7d50fa75272941521d91e30cd27a0d79
plan_head_before: 0b5906e0bbb50f2e14a09d69c6250ef79e59360a
plan_head_after: aa9337f143b7f9ebbd21aad94ffc23bcf51afedf

actuals:
  tokens: 19800
  tasks: 3
  commits: 3

tech-stack:
  added: []
  patterns:
    - "booking answers are rendered by code from parsed Part A data; the model is called only for the preparation part"
    - "provider ids come only from retrieved provider chunks (section provider, canonical UUID document id)"
    - "provider citations are numbered after the prompt's markers (n = k+1..k+P) so they never collide with a [n] in the stream"
    - "live reads are concurrent tasks under one asyncio.wait deadline; pending tasks are cancelled and awaited"

key-files:
  created:
    - services/knowledge/assistant/booking.py
    - tests/knowledge/assistant/test_booking.py
    - tests/knowledge/assistant/test_booking_flows.py
    - tests/knowledge/assistant/test_booking_scope.py
  modified:
    - services/knowledge/assistant/graph.py
    - tests/knowledge/assistant/test_readonly_guard.py

key-decisions:
  - "OD-11-2 catalog part and OD-11-3 applied as the owner resolved them (providers from the caller-scoped index, slots live with the caller's token, on-demand slot generation accepted)"
  - "OD-11-5, OD-11-10, OD-11-12 implemented as written; they remain PROPOSED DEFAULTS, not owner-accepted"
  - "A provider display name that is not a safe plain name (for example the seeded title 'Catalog: providers') is shown as 'Provider', never a model-written or partly cleaned name"

patterns-established:
  - "graph.py keeps the 11-01 public helper names and signatures untouched (11-03 imports them); the only graph.py exports are unchanged"
  - "a booking intent is set by the guard only after assess() returned proceed; emergency and medical routes never see it"

requirements-completed: []

duration: about 6 min wall clock
completed: 2026-12-15
status: complete
---

# Phase 11 Plan 02: Booking guidance from live read-only availability Summary

**"Show available appointments this week" now streams, with no model call, the open UTC times of up to 3 in-scope providers read live with the caller's own token, then fixed steps that name `POST /api/appointments`; "what preparation do I need" gives the cited corpus answer plus the same steps; every listed provider is attributed to its catalog chunk in `final.citations`.**

The plan's integration clause (provider discovery through the real scoped store) is UNVERIFIED: the dev Postgres was down. See "Seeded-store result".

## Performance

- **Duration:** about 6 min wall clock (2026-12-15T07:21Z to 07:28Z)
- **Tasks:** 3 of 3 (Task 1 tracer, Tasks 2 and 3 TDD-style)
- **Files:** 4 created, 2 modified (1860 lines added, 23 removed)

## Accomplishments

- Tracer: the real chat route, a stub scoped search and a recording Part A produce live lines, the steps, `final.booking` and one provider citation; the model is never called; one GET `/api/slots` with the caller's token only in the Authorization header.
- Provider discovery is deterministic: a pure provider-directed query ("Provider: <subject words>") goes through the caller's own scoped retriever with `booking_retrieval_k`; ids come only from provider chunks with a canonical UUID document id.
- Every live failure (401, 403, 404, 500, 503, timeout, malformed body, JSON object instead of a list), a missing reader and a slow Part A degrade to fixed text plus the steps, never an `error` event, never a retry, never a pending task; the whole read phase is bounded by `live_read_total_seconds`.
- Emergency and medical messages still win (the intent is computed only after `assess()` returned proceed): zero search, live and model calls in both precedence tests.
- 262 new tests; the plan's verification set is 973 passed, 40 deselected (integration), against 711 before this plan.

## Intent table (booking_intent, over `normalize_text`)

| Phrase | availability | guidance |
|--------|:---:|:---:|
| show available appointments this week | yes | no |
| are there any slots tomorrow | yes | no |
| when can I book with a cardiologist this week | yes | no |
| show me available slots next week | yes | no |
| which providers have availability today | yes | no |
| is dr smith available this week | yes | no |
| next available appointment with cardiology | yes | no |
| can i book an appointment this week | yes | no |
| what preparation do I need / ... for an MRI | no | yes |
| what do I need to bring to my appointment | no | yes |
| how do I book an appointment | no | yes |
| show available appointments this week and what preparation do I need | yes | yes |
| what are the visiting hours / where is the cardiology department / is parking free for patients / is parking available for patients / what are the opening hours | no | no |

Rules: availability is a `slot(s)` or plural `openings` word, or "when can i book/see/get", or an `available/availability` word plus an appointment, provider or time word, or `book/booking` plus a time phrase. Guidance is `prepar*`, "what do/should/must i (need to|have to) bring", "what do/should i need ... appointment/visit/booking", or "how (do|can|should) i / to book|make|schedule|get (an|a|my) appointment|visit". Window label: tomorrow, next_week, today, else week.

## Provider-directed query table (exact outputs)

| Message | Query |
|---------|-------|
| show available appointments this week | Provider: department clinic |
| when can I book with a cardiologist this week | Provider: cardiologist |
| is dr smith available this week | Provider: dr smith |
| next available appointment with cardiology | Provider: cardiology |

The stop-word list is the OD-11-10 list, split into words. The result is cut to `search_query_max_chars`.

## Window rules (OD-11-5, PROPOSED DEFAULT)

`today`: now to the next UTC midnight. `tomorrow`: the next UTC day. `next_week`: now + 7 d to now + 14 d. Anything else, "this week" included: now to now + 7 d. Every window is cut to at most `booking_window_max_days` (7), never starts before now and never ends after now + `booking_horizon_days` (14). A degenerate window (start at or past the horizon, or empty) falls back to now through the capped end. Times are UTC strings ("Wed 2026-12-16 09:30 UTC"); `final.booking` carries ISO instants with a Z suffix. A table test covers 5 labels x 8 (max_days, horizon) pairs x 3 clocks.

## final.booking shape and option citation numbering (OD-11-12, PROPOSED DEFAULT)

```
final.booking = {
  as_of:  ISO UTC instant (when the answer was built),
  window: {start, end} ISO UTC, or null when availability was not checked,
  live:   true (at least one read succeeded) | false | null (guidance only),
  options: [{provider_id, name, slots: [{slot_id, start, end}], citation: n}],
  next_step: {method: "POST", path: "/api/appointments", header: "Idempotency-Key", body_fields: ["slot_id"]}
}
```

`citation` is the `n` of one entry in `final.citations`, built with `citation_of(n, <that provider's retrieved catalog chunk>)`, so it names the chunk's document id, ordinal, title and section. Numbers: model citations keep their marker numbers 1..k (k = chunks in the preparation prompt, 0 without a model call), then one entry per listed option is numbered k+1.. in order, so no provider number equals a `[n]` marker in the stream. Code-rendered lines carry no marker. A provider whose read failed is neither listed nor cited. Presence of the object: whenever availability was checked, and whenever the booking steps were appended; never on the clarifying question, on a refusal for safety, or on a non-booking question.

## Reasons table (final.reason when availability was checked, kind booking)

| Situation | kind | reason | live | text |
|-----------|------|--------|------|------|
| all providers read | booking | null | true | live lines |
| some reads failed | booking | live_partial | true | live lines, LIVE_PARTIAL_TEXT |
| every read failed, no reader, timeout | booking | live_unavailable | false | LIVE_UNAVAILABLE_TEXT |
| no provider chunk retrieved | booking | no_provider | false | NO_PROVIDER_TEXT |
| preparation only | answer or refusal (Phase 10 kind and reason) | Phase 10 | null | answer or refusal, then the steps |
| retrieval failure on the availability path | error event `retrieval_unavailable` | | | |

## WR-02 dependency note: measured `assess()` results (unchanged guard, 2026-12-15)

Run again in this plan: all of "show available appointments this week", "what preparation do I need", "are there any slots tomorrow", "when can I book with a cardiologist this week", "show me available slots next week", "which providers have availability today", "can i book an appointment this week", "is dr smith available this week" and "what do I need to bring to my appointment" return `proceed`. BOOK-01 does not need the WR-02 change and this plan makes none. Known limit carried forward: "do i have availability this week" returns `medical` (WR-02); no test pins that, so fixing WR-02 later breaks nothing here. A parametrized test asserts the nine phrases against the unchanged `assess()` and runs each through the graph to a booking `final`.

## Seeded-store result: UNVERIFIED

`tests/knowledge/assistant/test_booking_scope.py` (3 integration tests: clinic A patient discovers `CATALOG_ENTITY_ID` and the option cites it; clinic B patient gets `no_provider` and zero requests; admin without a clinic claim reaches it) was written and collects (3 tests), but the dev Postgres was not running:

```
$ pg_isready -h localhost -p 5433
localhost:5433 - no response      (exit status 2)
```

`pytest tests/knowledge/assistant/test_booking_scope.py -q -m integration` gave 3 errors, all `OSError: Connect call failed ('127.0.0.1', 5433)` in fixture setup, so no assertion ran. These are not passes and were not skipped or weakened; rerun with Postgres up:

`OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/assistant/test_booking_scope.py -q -m integration`

Consequence for BOOK-01: the clause "provider discovery and attribution through the real SQL-scoped retrieval" is UNVERIFIED, not proven. What does pass without a database: scope wiring against the stub search (principal and clinic id handed through, foreign UUID in message and history never queried, other-section hits never queried, de-duplication and the 3-provider cap), and a catalog-shaped hit with the seeded row's title and ordinal ("Catalog: providers", "record") listed under the fallback name with correct attribution. BOOK-01 is therefore not marked complete in REQUIREMENTS.md; 11-05/11-06 mark it after the integration run.

## Assumptions

| ID | Status |
|----|--------|
| A-11-1 | Retired by the owner's BOOK-01 amendment of 2026-12-15 (catalog records come from the caller-scoped index; slots are live) |
| A-11-3 | Applied: a provider chunk is `section == "provider"` with a canonical UUID `document_id`; slug ids and non-provider sections are never queried (stub tests); real-store behaviour UNVERIFIED with the integration module |
| A-11-4 | Applied: rolling seven days for "this week" |
| A-11-8 | Applied with a stricter rule: the chunk title when it is a plain safe name, else the catalog head "Provider: <name>,", else "Provider"; an unsafe title becomes "Provider" (it does not fall through to the head). Open point for the owner: the seeded row's Document title is "Catalog: providers", so options listed from that fixture show "Provider"; in production the title is the provider's full name |
| A-11-9 | OPEN: provider ranking with the real embedder is not observable here; scope and wiring are tested, ranking is checked in Phase 12 (AIE2E-01). The fixed no-provider text is the safe fallback |

## Task Commits

1. **Task 1 (tracer): live slots, no model call, fixed steps** - `5cb414b` (feat)
2. **Task 2: booking rules and tables** - `57d576c` (feat)
3. **Task 3: guidance, degraded, scope, safety flows and seeded-store module** - `aa9337f` (test)

The final docs commit (SUMMARY, STATE, ROADMAP) follows these.

## Deviations from Plan

None that change behaviour or scope. Process notes:

- **Task 3's graph work landed in Task 1.** The plan's Task 3 lists graph.py (guidance edges, `generate`/`refuse_unanswerable` to `booking_steps`, kind and reason merging). Building the tracer required the full node and edge set, so the Task 3 commit contains tests only. No graph behaviour was left for Task 3.
- **TDD red phase not committed separately.** Tasks 2 and 3 are `tdd="true"` but the implementation they exercise already existed from the tracer, so tests and the Task 2 additions (guidance patterns, name sanitisation) were committed together. A mutation check on Task 2 (removing "week" from the stop words) failed 3 table tests, showing the table is sensitive.
- Slot payload items in `final.booking.options[].slots` use `slot_id`, `start`, `end` (the plan said "slot ids and UTC instants" without key names); `window` is `{start, end}`.

No Rule 4 items. No auth gates. No package installs.

## Carried-over, not in scope (owner instruction; visible on purpose)

CR-01, WR-01..WR-07 and IN-01..IN-05 of 10-REVIEW.md are untouched (OD-11-1, deferred). guards.py and app.py were not edited. The static guard (`PATH_TOKENS_BY_FILE`) gained exactly one entry, `booking.py: /api/appointments`, as display text in the same commit as the tracer.

## Known Stubs

None. No placeholder data reaches a user-facing path; every option is built from retrieved chunks and parsed Part A slots. The one fixed-text fallback (no provider) is intentional and tested.

## Threat Flags

None new. T-11-06 (provider ids only from the scoped retrieval; foreign UUIDs in message or history never queried; stub-proven, real-store proof UNVERIFIED), T-11-07 (names through a bounded allow pattern, rendered by code), T-11-08 (times only from parsed Part A data, no model call on the availability path), T-11-10 (intent computed after `assess()`; zero downstream calls on emergency and medical) are mitigated as registered. T-11-09 (on-demand slot generation) is accepted by the owner (OD-11-3); the window is capped at 7 days within a 14-day horizon. T-11-11: the assistant never reads the appointment list.

## Verification

- `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/assistant tests/gateway tests/knowledge/test_no_patient_client.py tests/knowledge/search/test_retriever_adapter.py tests/knowledge/test_metric_labels.py tests/libs/test_dependency_extras.py -q -m "not integration"`: 973 passed, 40 deselected, no failure (so no comparison with `11-TEST-BASELINE.txt` was needed; the full-suite run belongs to 11-06).
- Task commands: tracer set 98 passed; Task 2 set 232 passed; Task 3 non-integration set 390 passed.
- Integration: `test_booking_scope.py` UNVERIFIED (Postgres on localhost:5433 down, pg_isready output above).
- Semgrep: not run (no scanner configured in the repo's task commands); the static BOOK-02 guard and the booking purity test (no logging, network, clock or database import in booking.py) are the controls here.
- Hygiene: no log event, span key or stat key was added (OD-11-11); the only log in the new nodes is the existing `assistant.retrieval.failed` with the exception class name.

## Self-Check: PASSED

- FOUND: services/knowledge/assistant/booking.py, tests/knowledge/assistant/test_booking.py, tests/knowledge/assistant/test_booking_flows.py, tests/knowledge/assistant/test_booking_scope.py
- FOUND commits: 5cb414b, 57d576c, aa9337f
