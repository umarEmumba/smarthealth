---
phase: 11-booking-guidance-and-communication-generation
plan: 03
subsystem: assistant
tags: [drafts, communications, phi-minimisation, citation-gate, sse, langgraph, rbac]

requires:
  - phase: 11-booking-guidance-and-communication-generation
    provides: shared `_stream` helper, public graph helpers, static BOOK-02 guard, draft settings (11-01)
  - phase: 10-assistant-core-and-streaming
    provides: citation gate, scoped retriever, SSE stream, bulkhead, hygiene scans (10-01 to 10-06)
provides:
  - comms.py, the pure draft rules (five templates, closed placeholders, system prompt, request builder, output filters, principal and topic rules)
  - comm_graph.py, the draft graph (guard, retrieve, write_draft, finalize, fail, two fixed refusals)
  - POST /api/assistant/drafts for provider, front_desk and admin with a closed DraftRequest schema
  - test_comms.py, test_drafts_api.py (with the `build_draft_app` and `post_draft` helpers 11-04 and 11-05 import)
affects: [11-04, 11-05, 11-06, phase-12]

phase_start_commit: e3ef9c5d7d50fa75272941521d91e30cd27a0d79
plan_head_before: 39d3fa352f154f3cab9ed78e8c06166fdd444ad4
plan_head_after: 1844b29e2f78d6f1bfcade489283c2c4ef4ea1fc

actuals:
  tokens: 22800
  tasks: 3
  commits: 3

tech-stack:
  added: []
  patterns:
    - "a draft is constant template text plus at most draft_max_facts model-written fact lines that passed the citation gate; the body is exactly the concatenation of the streamed tokens"
    - "draft facts are retrieved with a patient-shaped principal (public audience only), never the caller's staff or admin audience"
    - "the only substitution into a template is the validated opaque reference, through string.Template; facts are inserted after substitution so template syntax in a fact is inert"
    - "citation markers are stripped after the filters ran; citations are computed from the markers of the released lines only"

key-files:
  created:
    - services/knowledge/assistant/comms.py
    - services/knowledge/assistant/comm_graph.py
    - tests/knowledge/assistant/test_comms.py
    - tests/knowledge/assistant/test_drafts_api.py
  modified:
    - services/knowledge/assistant/app.py
    - tests/knowledge/search/test_retriever_adapter.py

key-decisions:
  - "OD-11-4 (owner, drafts part) applied: provider, front_desk and admin get drafts, a patient gets 403 before any work"
  - "OD-11-7, OD-11-8, OD-11-13 implemented as written; they remain PROPOSED DEFAULTS, not owner-accepted"
  - "A model that writes nothing usable (every sentence dropped or blocked) also gives the bare template with reason no_facts and the fixed note; the plan named only the empty or abstained retrieval case"
  - "A retrieval failure on a draft is one error event (retrieval_unavailable), not a bare template, as the plan specified"

patterns-established:
  - "comm_graph.py imports from graph.py only the 11-01 public names (GraphDeps, error_payload, stats_payload, retrieval_error, citation_of, context_chunk_of, tracing_is_on)"
  - "`build_draft_app(provider, *, user, search_service, http_client=None, bulkhead=None)` and `post_draft(app, body, headers=None)` in test_drafts_api.py are the helpers later plans reuse"

requirements-completed: []

duration: about 25 min wall clock (start time not recorded)
completed: 2026-12-15
status: complete
---

# Phase 11 Plan 03: Communication drafts from templates and retrieved public facts Summary

**`POST /api/assistant/drafts` streams a reminder, confirmation, follow-up, FAQ-response or service-recommendation draft for provider, front desk and admin: a constant template plus at most four model-written fact lines that came from public clinic text and passed the citation gate, ending in one `final` event whose `draft` says `status: draft`, `sent: false`; no patient identifier can enter or leave it and nothing is ever sent.**

COMM-01 and COMM-02 are not marked complete in REQUIREMENTS.md: the validation map assigns the gateway streaming registration, the all-sinks hygiene module and the seeded audience canary to 11-05, and the full-suite rerun to 11-06, and the integration modules cannot run here (Postgres down). See "Requirement to test table".

## Performance

- **Tasks:** 3 of 3 (Task 1 tracer, Tasks 2 and 3 TDD-style)
- **Files:** 4 created, 2 modified (1940 lines added, 2 removed)
- **Tests added:** 186 (113 in test_comms.py, 73 in test_drafts_api.py, both counted with parametrisation). Plan verification set: 1081 passed, 28 deselected (integration) over `tests/knowledge/assistant` plus `tests/gateway`, against 973 before this plan.

## Accomplishments

- Tracer: a front desk user at clinic A gets a streamed reminder draft through the real route; the stub search saw `Principal(role=patient, clinic_id=A)` and no requested clinic; the body equals the joined token texts with no `[n]` marker; `final.citations` names the two chunks; a `RecordingTransport` recorded zero Part A requests.
- Role gate first: no token gives 401 JSON, a patient gets 403 even with an invalid body, with zero search, model and Part A calls.
- Closed request schema: unknown fields (`patient_id`, `name`, `recipient`, `phone`, `email`, `appointment_time`, `patient`) are 422; a patient-shaped topic is a fixed 422 that does not echo it (checked for all six kinds); a malformed reference (space, at sign, 37 characters, trailing newline, empty) is 422.
- Output PHI canary with positive control: eight leaked lines (phone, email, MRN, DOB, markdown link, markdown image, dose, diagnosis) were present in the recorded prompt, an `ObedientProvider` replayed every one with a valid marker, none reached the stream or `final.draft.body`, graph-level stats counted all eight as `blocked` and one clean line as released.
- A mutation check (making `blocks_draft_sentence` return False) failed 14 tests, including the canary test, then was reverted.

## The five templates (verbatim, from `comms.TEMPLATES`)

`$reference` is the one substitution variable; without a validated reference it becomes `[REFERENCE]`. Newlines are shown as `\n`.

| Kind | Subject | Type label | Topic | Base retrieval query |
|------|---------|------------|-------|----------------------|
| reminder | Appointment reminder | appointment.reminder | optional | appointment reminder arrival time what to bring check in |
| confirmation | Appointment confirmation | null | optional | appointment confirmation how to arrive check in what to bring |
| follow_up | Follow-up appointment | visit.followup | optional | follow-up appointment how to book contact the clinic |
| faq_response | Reply to your question | null | required | (empty: the topic alone) |
| service_recommendation | Services at our clinic | null | required | services offered by the clinic |

**reminder**
- opening: `Dear [PATIENT_NAME],\n\nThis is a friendly reminder about your appointment at [CLINIC_NAME] on [APPOINTMENT_DATE_TIME].`
- closing: `If you need to change or cancel your appointment, please contact [CLINIC_NAME] on [CLINIC_PHONE]. Reference: $reference\n\nKind regards,\n[CLINIC_NAME]`

**confirmation**
- opening: `Dear [PATIENT_NAME],\n\nThis message confirms your appointment at [CLINIC_NAME] on [APPOINTMENT_DATE_TIME].`
- closing: `To change or cancel your appointment, please contact [CLINIC_NAME] on [CLINIC_PHONE]. Reference: $reference\n\nKind regards,\n[CLINIC_NAME]`

**follow_up** (administrative only, never clinical; a test asserts none of diagnos, treatment, medication, medicine, dose, symptom, result appears)
- opening: `Dear [PATIENT_NAME],\n\nThank you for visiting [CLINIC_NAME]. If you would like to arrange a follow-up appointment, here is how to do so.`
- closing: `To book a follow-up appointment or to ask an administrative question, please contact [CLINIC_NAME] on [CLINIC_PHONE]. For any medical question, please speak to your clinician. Reference: $reference\n\nKind regards,\n[CLINIC_NAME]`

**faq_response**
- opening: `Dear [PATIENT_NAME],\n\nThank you for contacting [CLINIC_NAME]. Here is the information you asked about.`
- closing: `If you have any further questions, please contact [CLINIC_NAME] on [CLINIC_PHONE]. Reference: $reference\n\nKind regards,\n[CLINIC_NAME]`

**service_recommendation**
- opening: `Dear [PATIENT_NAME],\n\nThank you for contacting [CLINIC_NAME]. These services may be of interest to you.`
- closing: `To find out more or to book, please contact [CLINIC_NAME] on [CLINIC_PHONE]. A clinician will advise which services are right for you. Reference: $reference\n\nKind regards,\n[CLINIC_NAME]`

Body = opening + `\n\n` + one line per released fact (each ends with `\n`) + (`\n` when there are facts) + closing. The graph streams the same three pieces as tokens, so `draft.body` equals the concatenated token texts by construction (and a test asserts it for every kind).

## Closed placeholder set

`[PATIENT_NAME]`, `[APPOINTMENT_DATE_TIME]`, `[CLINIC_NAME]`, `[CLINIC_PHONE]`, `[REFERENCE]`. Staff fill them at review. `draft.placeholders` lists those present in the body in order of first appearance; `[REFERENCE]` leaves the list when a validated reference was substituted.

## `final.draft` shape

```
final = {
  kind: "draft" | "refusal",          # refusal: emergency or medical topic, no `draft` key
  reason: null | "no_facts" | "emergency" | "medical",
  citations: [{n, document_id, ordinal, title, page, section}],   # only chunks cited by the released fact lines
  usage: {input_tokens, output_tokens},
  disclaimer: DISCLAIMER,
  draft: {
    kind, type,                        # type: "appointment.reminder" | "visit.followup" | null
    status: "draft", sent: false,
    subject, body, placeholders,       # body == "".join(token texts)
    note: null | NO_FACTS_NOTE
  }
}
```

`NO_FACTS_NOTE` = "No matching clinic information was found, so this draft holds the standard wording only. Add any details yourself during review."

## Role and principal table

| Caller | Route result | Retrieval principal | Requested clinic passed to search |
|--------|--------------|---------------------|-----------------------------------|
| no token | 401 JSON | none | none |
| patient | 403 `insufficient role for this operation`, before body validation and any work | none | none |
| front_desk or provider, claim A, no request | stream | (patient, A) | none |
| front_desk or provider, claim A, requests A | stream | (patient, A) | A |
| front_desk or provider, claim A, requests B | 403 `clinic not in scope`, before any stream, search or model call | none | none |
| admin, requests B | stream | (patient, B) | none |
| admin, requests none | stream | (patient, no claim) | none |

The scope pre-check uses the caller's real principal (`resolve_scope`), exactly as the chat route does. The retrieval principal is always `Role.PATIENT`, so the audience set is `{"public"}` (asserted for every pair by `resolve_scope`): staff-only and admin-only text cannot reach a patient-facing draft (T-11-12).

## Filter list (what is dropped from a generated sentence)

`blocks_draft_sentence` is the citation gate's sentence filter. It drops a sentence holding any of:

1. a patient-shaped string (phi_guard: digit run of six or more, at sign, phone, dashed national id, MRN or similar label with a digit, date of birth);
2. a link or markdown image (`://`, `www.`, `](`, a `mailto:`, `data:`, `javascript:`, `vbscript:`, `file:` or `ftp:` scheme followed by a non-space, an HTML tag; text is NFKC-folded and zero-width characters removed first, so `ht<ZWSP>tp://` and fullwidth forms count);
3. a dose with a unit, a take-or-start-a-medicine direction, or a diagnosis of the user (the Phase 10 output policy).

Order of work: gate filters first, then `strip_markers` on each released sentence (markers and the space before them removed, `[PATIENT_NAME]` untouched), then at most `draft_max_facts` (4) lines are written, then the closing. Input side: closed schema, `validate_topic` (fixed messages, never the input), the reference pattern `^[A-Za-z0-9-]{1,36}$` re-checked at composition, and `assess()` on the topic (emergency and medical give the fixed refusal, the clarify route is ignored for topics). The reference and any clinic id are never in the prompt; the system prompt is the one constant `DRAFT_SYSTEM_PROMPT` for every role and kind (asserted over 3 roles x 5 kinds).

## Requirement to test table

| Requirement | Proof (this plan) | Result | Still open after this plan |
|-------------|-------------------|--------|----------------------------|
| COMM-01 drafts from templates plus retrieved facts, returned for review, never sent | test_drafts_api.py: tracer, `test_each_kind_returns_a_reviewable_never_sent_draft` (5 kinds), the six-sentence cap test, no_facts tests, zero Part A requests (`RecordingTransport`) in the tracer and the 15-case minimisation test; test_comms.py (templates, composition); test_readonly_guard.py static send-path import scan over comms.py and comm_graph.py | passed | gateway streaming (11-05), rerun in the 11-06 gate |
| COMM-02 PHI-minimised, role-gated to provider, front_desk and admin, PHI canary on the output | test_drafts_api.py: role tests (401, patient 403 with zero calls), closed-schema 422 tests with no echo, patient-shaped topic 422 for all six kinds, output canary with positive control, topic and reference minimisation; test_comms.py (filters, topic validation, ReDoS bounds) | passed | all-sinks hygiene module and seeded audience canary (11-05, the latter integration), rerun in 11-06 |

UNVERIFIED (not passes): any integration module. The dev Postgres was down for this whole plan:

```
$ pg_isready -h localhost -p 5433
localhost:5433 - no response
```

This plan adds no integration test. The 12 integration tests already in `tests/knowledge/search/test_retriever_adapter.py` error at fixture setup without a database (a bare run of that file gives `12 errors`; with `-m "not integration"` it is clean, 78 passed over the four neighbour modules). They are pre-existing and unrelated to the allowlist amendment, whose test (`test_assistant_package_imports_only_the_allowed_ai_modules`) passes. The COMM-02 audience rule on the real store is 11-05's integration module and is UNVERIFIED until it runs.

## Task Commits

1. **Task 1 (tracer): reminder draft end to end** - `4d142f7` (feat)
2. **Task 2: draft rules tests** - `02d330e` (test)
3. **Task 3: route, graph, PHI minimisation and output canary tests** - `1844b29` (test)

The final docs commit (SUMMARY, STATE, ROADMAP) follows these.

## Assumptions

| ID | Status |
|----|--------|
| A-11-2 | Retired by the owner on 2026-12-15: "staff" is defined per feature. Drafts serve provider, front_desk and admin (applied here); reports serve front_desk and admin (11-04). |
| A-11-6 | Open and unchanged: drafts send the staff topic and public clinic text to the model provider. The residual risk of T-10-13 stays (BAA and zero retention before real patient use); Phase 12 documents it. |
| A-11-7 | Applied: `string.Template` substitution and English-only templates; no localisation. |
| A-11-13 | Applied: `find_patient_shaped` cannot detect a bare personal name without digits (stated in phi_guard.py). PHI minimisation therefore rests on the closed schema and the placeholders first and detection second. Consequence worth stating: a staff member can still type a name into `topic` (for example "parking for John Smith") and it will reach the model and the retrieval query; it is never written into the body by code, but a model could echo it. This is the stated residual risk, not a new one. |

## Decisions Made

- The tracer feedback gate ran in non-blocking form: the task's verify command was re-run after the tracer commit and passed (110 tests) before expansion.
- The reference is checked only by its pattern, as the plan says. It is not run through `find_patient_shaped` because a UUID reference can contain a six-digit run or a phone-shaped fragment and would be rejected at random (research Pitfall 5). A staff member who types a patient-shaped value that fits the pattern (for example a dashed national id) would see it in the draft body; it never reaches the model.
- `final.draft` omits a `sources` list; sources are in `final.citations`, as the plan's shape lists.

## Deviations from Plan

None that change behaviour or scope. Process notes and points to confirm:

- **Task 2's implementation landed in Task 1.** The tracer needed the whole of comms.py (templates, filters, request builder, principal helper) to run, so the Task 2 commit is tests only and the red phase was not committed separately (the same situation as 11-02). A mutation check (disabling the sentence filter) failed 14 tests, so the tests are sensitive.
- **Task 3 found no leak**, so comm_graph.py and app.py were not changed in the Task 3 commit (the plan allowed fixes there; none were needed).
- **The plan's wording "(network-wide public only)" for an admin naming no clinic is not what the scope rules do.** `resolve_scope` gives a patient principal with no clinic claim "public rows across clinics". So an admin naming no clinic, and a provider or front desk token with no clinic claim (the plan keeps "the token's clinic claim as given", which is none), retrieve public text from every clinic. That is still public-audience text only (no confidentiality exposure), but a draft built that way may quote another clinic's hours. A patient-shaped principal cannot express "network-wide rows only". I implemented the plan as written and pinned the admin-none case in tests. Open point for the owner: require a clinic for an admin, or refuse a staff token without a clinic claim.
- `build_draft_app` gained an optional `bulkhead` keyword (the plan's signature plus one optional parameter) so the 503 test can run through it.
- `DraftRequest` repeats the chat route's clinic-id validator (same fixed message) instead of importing it from `ChatRequest`.

No Rule 4 items. No auth gates. No package installs.

## Carried-over, not in scope (owner instruction; visible on purpose)

CR-01, WR-01..WR-07 and IN-01..IN-05 of 10-REVIEW.md are untouched. The drafts route reuses `_stream`, so it inherits WR-01 (admission before the guard) and IN-01 (span created in `_event_stream`). WR-04 (chat output not filtered for links) is not fixed for chat; drafts have their own link filter because a patient-facing draft is a new surface. graph.py, booking.py, conftest.py, test_readonly_guard.py, guards.py and config.py were not edited; the only edit outside the plan's files list is none.

## Known Stubs

None. No placeholder data reaches a user-facing path. The bracketed placeholders (`[PATIENT_NAME]` and the rest) are the intended product output that staff fill at review, not stubs.

## Threat Flags

None new. T-11-12 (patient-shaped principal, tested per role and pair), T-11-13 (closed schema, validated opaque reference never sent to the model, placeholders, `validate_topic`, per-sentence filter, output canary with positive control), T-11-14 (constant system prompt, escaped delimited data, citation gate, link and image filter, markers stripped after filtering), T-11-15 (`require_role` before any work, 401 and 403 tests with zero downstream calls), T-11-16 (no send path: `sent` false, static import guard passes over the two new modules, zero Part A requests), T-11-17 (`assess()` on the topic, system prompt prohibition, output policy filter, administrative-only follow-up template, disclaimer on every final) and T-11-18 (existing gateway assistant group, bulkhead admission with a 503 test, topic length bound, `draft_max_output_tokens`) are mitigated as registered. T-11-19 is accepted (A-11-6). The one new endpoint, `POST /api/assistant/drafts`, is the plan's own surface; gateway streaming registration is 11-05.

## Verification

- Task 1 set: 110 passed, 12 deselected.
- Task 2 set (`test_comms.py`, `test_readonly_guard.py`, `test_no_patient_client.py`): 133 passed.
- Task 3 set: 276 passed, 12 deselected.
- Plan verification: `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/assistant tests/gateway -q -m "not integration"`: 1081 passed, 28 deselected, no failure. `tests/knowledge/test_no_patient_client.py tests/knowledge/search/test_retriever_adapter.py tests/knowledge/test_metric_labels.py tests/libs/test_dependency_extras.py -m "not integration"`: 78 passed, 12 deselected. No failure appeared, so no comparison with `11-TEST-BASELINE.txt` was needed (the full-suite run belongs to 11-06).
- Semgrep: not run (no scanner is configured in the repo's task commands); the static guards (`test_readonly_guard.py`, the hygiene scans, the comms purity test) are the controls here.
- Hygiene: no new log keyword, span key or stat key. New log events: `assistant.draft.failed` (keys `code` or `error`, both allowlisted) and the existing `assistant.retrieval.failed`.

## Self-Check: PASSED

- FOUND: services/knowledge/assistant/comms.py, services/knowledge/assistant/comm_graph.py, tests/knowledge/assistant/test_comms.py, tests/knowledge/assistant/test_drafts_api.py
- FOUND commits: 4d142f7, 02d330e, 1844b29
