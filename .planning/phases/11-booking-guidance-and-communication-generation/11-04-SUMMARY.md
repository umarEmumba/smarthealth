---
phase: 11-booking-guidance-and-communication-generation
plan: 04
subsystem: assistant
tags: [reports, analytics, numeric-grounding, sse, langgraph, rbac, live-reads]

requires:
  - phase: 11-booking-guidance-and-communication-generation
    provides: shared `_stream` helper, caller-token `LiveReader` with the two analytics paths, report settings (11-01); citation gate, `has_link`, `strip_markers`, graph helpers (10-xx, 11-03)
  - phase: 10-assistant-core-and-streaming
    provides: citation gate, SSE stream, bulkhead, hygiene scans (10-01 to 10-06)
provides:
  - reports.py, the pure report rules (parsing, windows, utilisation rate, rendering, numeric grounding gate, request builder)
  - build_report_graph in comm_graph.py (guard, fetch, render, narrate, finalize, fail)
  - POST /api/assistant/reports for front_desk and admin with a closed ReportRequest schema
  - test_reports.py and test_reports_api.py (with the `build_report_app` and `post_report` helpers 11-05 imports)
affects: [11-05, 11-06, phase-12]

phase_start_commit: e3ef9c5d7d50fa75272941521d91e30cd27a0d79
plan_head_before: 23416f9f4c09714ef600c8079872c46374a74cd1
plan_head_after: 61bef4f51889470a30cc13f7d4308d244c9fbcfa

actuals:
  tokens: 21700
  tasks: 3
  commits: 3

tech-stack:
  added: []
  patterns:
    - "figure lines are rendered by code from parsed analytics aggregates and streamed first; the model only narrates"
    - "a narrative sentence is released only when every number in it is printed in the figure lines and it holds no link, patient-shaped string, identifier-shaped value, dose or diagnosis"
    - "concurrent live reads as tasks under one total deadline, FIRST_EXCEPTION, pending reads cancelled and awaited, mapped to fixed error codes"

key-files:
  created:
    - services/knowledge/assistant/reports.py
    - tests/knowledge/assistant/test_reports.py
    - tests/knowledge/assistant/test_reports_api.py
  modified:
    - services/knowledge/assistant/comm_graph.py
    - services/knowledge/assistant/app.py

key-decisions:
  - "OD-11-4 (owner, reports part) applied: front_desk and admin only; patient and provider get 403 before any work"
  - "OD-11-6 (owner) applied: clinic-level utilisation report that states the department limitation in its text and in final.report.limitations"
  - "OD-11-9 and OD-11-14 implemented as written; they remain PROPOSED DEFAULTS, not owner-accepted"

patterns-established:
  - "`build_report_app(provider, *, user, http_client=None, bulkhead=None)` and `post_report(app, body, headers=None)` in test_reports_api.py are the helpers 11-05 reuses"
  - "comm_graph.py imports from live_reads.py only constants and the LiveDataUnavailable type; no HTTP client"

requirements-completed: []

duration: about 30 min wall clock (start time not recorded)
completed: 2026-12-15
status: complete
---

# Phase 11 Plan 04: Analytics reports with code-rendered figures and a grounded narrative Summary

**`POST /api/assistant/reports` streams a daily appointment summary or a clinic-level utilisation report for front desk and admin: figures read from Part A analytics with the caller's own token and rendered by code, then a short narrative in which every number must be one of the printed figures, ending in one `final` event of kind `report`; a utilisation report states in its text and in `final.report.limitations` that a department breakdown is not available.**

COMM-03 is not marked complete in REQUIREMENTS.md: the validation map assigns gateway streaming of the route to 11-05 and the rerun gate to 11-06, as for COMM-01 and COMM-02 in 11-03. See "Requirement to test table".

## Performance

- **Tasks:** 3 of 3 (Task 1 tracer, Tasks 2 and 3 TDD-style)
- **Files:** 3 created, 2 modified (1880 lines added, 5 removed)
- **Tests added:** 179 (102 in test_reports.py, 77 in test_reports_api.py, counted with parametrisation). Plan verification set: 1260 passed, 28 deselected (integration) over `tests/knowledge/assistant` plus `tests/gateway`, against 1081 before this plan.

## Accomplishments

- Tracer: a front desk user at clinic A gets a streamed daily summary. Exactly one `GET http://analytics:8000/api/analytics/summary` is recorded with `from` and `to` equal to the day, `clinic_id` equal to clinic A, and `Bearer <canary>` only in the Authorization header. The tokens are the rendered lines, then the narrative sentence without its marker. The recorded provider prompt holds the rendered figures and no UUID.
- Role gate first: no token gives 401, a patient or provider gets 403 even with an invalid body, with zero analytics and zero model calls.
- Scope gate mirrors Part A's `resolve_clinic` before any stream: front desk with no claim, a malformed claim or an empty claim gets 403; front desk naming another clinic gets 403; admin may name any clinic or none.
- Utilisation reads three aggregates concurrently (a test shows about 0.3 s, not 0.9 s) and fails the whole report the same way as a failing summary.
- Mutation checks, each reverted: making the numeric gate skip the number check failed 5 tests in test_reports.py; dropping the body-clinic comparison in the route failed 2 tests; disabling the two series reads failed 14 tests.

## Rendered lines on the canned data (`CANNED_SUMMARY`, window 2026-12-14 for daily)

Daily summary, front desk (scope label "your clinic"):

```
Daily appointment summary for 2026-12-14 (your clinic)
Appointments booked: 48
Visits completed: 40
Cancellation rate: 12.5%
Average wait: 9.0 minutes
Total patients: 120
```

Utilisation, front desk, window 2026-12-08 to 2026-12-14, with the series used in the tests (booked 18, 20, 10 and completed 15, 17, 8 on the first three days):

```
Clinic-level utilisation report for 2026-12-08 to 2026-12-14 (your clinic)
Appointments booked: 48
Visits completed: 40
Completion rate: 83.3%
Cancellation rate: 12.5%
Average wait: 9.0 minutes
2026-12-08: booked 18, completed 15
2026-12-09: booked 20, completed 17
2026-12-10: booked 10, completed 8
Department breakdown is not available from analytics; figures are for the clinic as a whole.
```

Scope labels: front desk "your clinic"; admin naming a clinic "the selected clinic"; admin naming none "all clinics". The clinic id is never printed. A missing rate or wait prints "not available". Counts print with thousands separators (see Deviations). Each line is one `token` event ending in a newline; the narrative follows as one token per released sentence, the first prefixed by a blank line.

## `final` shape

```
final = {
  kind: "report",
  reason: null | "narrative_unavailable",
  citations: [],
  usage: {input_tokens, output_tokens},
  disclaimer: DISCLAIMER,
  report: {
    kind: "daily_summary" | "utilisation",
    window: {start, end},                       # ISO dates, inclusive; start == end for a daily summary
    scope: "clinic" | "all_clinics",
    figures: {total_patients, appointments_booked, completed_visits, cancellation_rate,
              average_wait_seconds, completion_rate?},   # completion_rate only for utilisation, null when nothing was booked
    series: [] | [{day, booked, completed}],    # utilisation only
    limitations: [] | [DEPARTMENT_LIMITATION],  # the constant, utilisation only
    narrative: true | false
  }
}
```

`final.report` has no department key and no per-department figure (asserted: the word "department" appears exactly once in the serialised report, inside the limitation sentence).

## Error-code table (OD-11-9; no model call in any of these)

| Cause | `error.code` | retryable |
|-------|--------------|-----------|
| analytics answers 401 or 403 (any of the reads) | analytics_denied | false |
| analytics 5xx or any other non-200, connect error, read timeout, or the total deadline `live_read_total_seconds` passing | analytics_unavailable | true |
| not JSON, over the byte cap, not a dict (summary) or not a list (series), missing or out-of-range figure | analytics_malformed | false |
| tracing variable set, no reader, or an unexpected exception type | internal | false |

A narrative failure after the figures were streamed is not an error: the stream ends with `final`, `reason: "narrative_unavailable"`, `report.narrative: false`, the figures complete. A fast failure does not wait for a slow sibling read (FIRST_EXCEPTION), and cancelling the stream leaves no pending read task (tested).

## Role and clinic table

| Caller | Result | `clinic_id` sent to analytics |
|--------|--------|-------------------------------|
| no token | 401 JSON | none (no request) |
| patient, provider | 403 `insufficient role for this operation`, before body validation | none (no request) |
| front_desk, no usable clinic claim (absent, malformed, empty) | 403 `clinic not in scope`, before any stream | none |
| front_desk, claim A, names B | 403 `clinic not in scope`, before any stream | none |
| front_desk, claim A, names nothing or A | stream | A |
| admin, names B (any claim) | stream, scope `clinic` | B |
| admin, names nothing | stream, scope `all_clinics` | omitted |

Part A re-applies the same checks to the caller's token.

## Numeric gate rules (`blocks_report_sentence`) and known limit

`allowed = numbers_in(rendered figure lines)`. A sentence is dropped when any one of these holds:

1. a number that is not in `allowed`. `numbers_in` ignores citation markers, removes thousands commas and leading zeros, converts digits of any script to ASCII, and keeps a trailing zero ("12.50" is not "12.5", "9" is not "9.0": the safe direction; the prompt asks for numbers exactly as printed);
2. a link, markdown image or HTML tag (`has_link`);
3. a patient-shaped string (`find_patient_shaped`);
4. a UUID-shaped value;
5. a dose or a diagnosis of the user (`violates_output_policy`).

Markers are stripped only after the filters ran. Work is linear: a 100,000-character adversarial input finishes within the 0.2 s guard bound for eight shapes.

**Known limit A-11-15:** a number spelled out in words ("twelve") is not caught; the system prompt asks for digits only. A second, related limit: date parts and small integers printed in the figure lines (for example "12" and "14" from "2026-12-14") are allowed numbers, so the gate proves "no invented figure", not "every number is used correctly". The guarantee is structural, as with the citation gate (T-10-25).

## Requirement to test table

| Requirement clause (COMM-03 as amended 2026-12-15) | Proof (this plan) | Result | Still open after this plan |
|----------------------------------------------------|-------------------|--------|----------------------------|
| "Front desk or admin (the roles the analytics service serves)" | test_reports_api.py: no token 401, patient and provider 403 (even with an invalid body, zero analytics and model calls), front_desk and admin served for both kinds, clinic scope table (front desk without a claim, naming another clinic, own clinic; admin any or none) | passed | gateway refusal of providers (11-05) |
| "a daily appointment summary" | tracer, default-window test, daily path in the role, scope and prompt tests; test_reports.py `render_daily` exact lines | passed | gateway streaming (11-05) |
| "a clinic-level utilisation report ... the report states that limitation" | `test_utilisation_reads_three_aggregates_with_one_window_and_states_the_department_limitation` (limitation streamed exactly, in `final.report.limitations`, no department key), `test_render_utilisation_prints_...`, failed-provider test (limitation still present), test_reports.py `DEPARTMENT_LIMITATION` constant | passed | rerun in 11-06 |
| "from existing analytics aggregates" | recorded GET paths and params (summary, timeseries per metric), concurrency test, `parse_summary` and `parse_series` tables, malformed-answer cases | passed | none |
| "delivered as a stream" | every route test parses SSE; one terminal event for every scenario (six scenarios, both kinds) | passed | through-gateway stream equals direct (11-05) |
| "with no row-level patient data in the prompt" | `test_the_prompt_holds_only_the_rendered_figures_and_the_kind` (2 kinds x 3 caller shapes): system equals `REPORT_SYSTEM_PROMPT`, no UUID, no clinic id, no token, nothing `find_patient_shaped` flags, an extra canary key and a `patient_id` in Part A's answer never reach the prompt or the stream; source is aggregates only (A-11-14) | passed | none |
| narrative held to the figures (OD-11-14, T-11-21) | ungrounded-number, link, image, email, id, UUID, dose and diagnosis cases; blocked count through `run_graph`-style graph runs; the model cannot write a figure | passed | rerun in 11-06 |

UNVERIFIED (not passes): any integration module. The dev Postgres was down for this whole plan:

```
$ pg_isready -h localhost -p 5433
localhost:5433 - no response
```

This plan adds no integration test. The 12 integration tests in `tests/knowledge/search/test_retriever_adapter.py` need a database and were deselected with `-m "not integration"`; they are pre-existing and unrelated. No clause of COMM-03 depends on an integration module.

## Task Commits

1. **Task 1 (tracer): daily summary end to end** - `8fac215` (feat)
2. **Task 2: report rules tests** - `de9c1c8` (test)
3. **Task 3: utilisation, gates, failures, narrative and prompt-contract tests** - `61bef4f` (test)

The final docs commit (SUMMARY, STATE, ROADMAP) follows these.

## Assumptions

| ID | Status |
|----|--------|
| A-11-14 | Applied: analytics returns aggregates only, so no row-level data exists to send; the prompt test also proves it. |
| A-11-15 | Applied and stated above: spelled-out numbers are not caught. |

## Decisions Made

- The tracer feedback gate ran in non-blocking form: the task's verify command was re-run after the tracer commit and passed (148 tests) before expansion.
- `ReportRequest` validates the window at the schema level (with the clock only to build the default window, which is always valid) and the route resolves it again with the real date; a date change between the two returns a fixed 422 instead of a 500.
- Figures and per-day lines print with thousands separators so a clinic with 100,000 or more of anything never prints a six-digit run (which the patient-shaped rule would flag); `numbers_in` removes the commas so the gate compares plain values.
- `figures.total_patients` is present in both kinds, `completion_rate` only in utilisation.

## Deviations from Plan

None that change behaviour or scope. Points to confirm:

- **Task 2's implementation landed in Task 1.** The tracer needed the whole of reports.py, so the Task 2 commit is tests only and the red phase was not committed separately (the same situation as 11-02 and 11-03). The mutation check on the numeric gate failed 5 tests, so the tests are sensitive.
- **Task 3 found no leak**, so comm_graph.py and app.py were not changed in the Task 3 commit.
- **`reason: narrative_unavailable` also covers a model that wrote nothing usable** (every sentence dropped or blocked, `narrative` false), not only a provider failure; the plan named only the failure case. The user sees the same thing: complete figures, no narrative.
- **A UUID-shaped check was added to the gate** beyond the plan's list, because a UUID can be built from digits that are individually allowed numbers.
- **Plan wording adjusted:** `build_report_request` gained an optional `context_max_chars` keyword (default 6000; the graph passes `settings.context_max_chars`), and reports.py exports two small helpers the plan did not name (`merge_series`, `figures_payload`).
- **The admin scope label "the selected clinic"** is mine; the plan named only "your clinic" and "all clinics".
- The project has no ruff in `.venv`, so no lint run is recorded.

No Rule 4 items. No auth gates. No package installs.

## Carried-over, not in scope (owner instruction; visible on purpose)

CR-01, WR-01..WR-07 and IN-01..IN-05 of 10-REVIEW.md are untouched. The reports route reuses `_stream`, so it inherits WR-01 (admission before the guard) and IN-01 (span created in `_event_stream`). graph.py, comms.py, live_reads.py, conftest.py, test_readonly_guard.py, guards.py and config.py were not edited.

## Known Stubs

None. No placeholder data reaches a user-facing path.

## Threat Flags

None new. T-11-20 (scope pre-check mirrors Part A, tested per role and clinic, Part A re-checks with the caller's token), T-11-21 (figures rendered by code, numeric gate, tests with ungrounded numbers), T-11-22 (aggregates only, prompt test for UUIDs, clinic ids, patient-shaped text and unprinted keys), T-11-23 (`require_role` before any work, zero downstream calls on 403), T-11-24 (live-read bounds, concurrent reads under one timeout, no retries, fixed retryable code, cancellation test) and T-11-25 (link filter, constant system prompt, escaped delimited data) are mitigated as registered. T-11-SC accepted (no installs). The one new endpoint, `POST /api/assistant/reports`, is the plan's own surface; gateway registration is 11-05.

## Verification

- Task 1 set: 148 passed, 12 deselected.
- Task 2 set (`test_reports.py`, `test_readonly_guard.py`): 115 passed.
- Task 3 set: 312 passed.
- Plan verification: `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/assistant tests/gateway -q -m "not integration"`: 1260 passed, 28 deselected, no failure. `tests/knowledge/test_no_patient_client.py tests/knowledge/search/test_retriever_adapter.py tests/knowledge/test_metric_labels.py -m "not integration"`: 53 passed, 12 deselected. No failure appeared, so no comparison with `11-TEST-BASELINE.txt` was needed (the full-suite run belongs to 11-06).
- Semgrep: not run (no scanner is configured in the repo's task commands); the static guards (`test_readonly_guard.py`, the hygiene scans, the reports purity test) are the controls here.
- Hygiene: no new log keyword, span key or stat key. New log event: `assistant.report.failed` (keys `code` or `error`, both allowlisted).

## Self-Check: PASSED

- FOUND: services/knowledge/assistant/reports.py, tests/knowledge/assistant/test_reports.py, tests/knowledge/assistant/test_reports_api.py (modified: comm_graph.py, app.py)
- FOUND commits: 8fac215, de9c1c8, 61bef4f
