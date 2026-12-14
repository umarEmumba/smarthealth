---
phase: 10-assistant-core-and-streaming
plan: 06
subsystem: assistant
tags: [langgraph, citations, sse, admission, canary, prompt-injection, phi-hygiene, disconnect]

requires:
  - phase: 10-assistant-core-and-streaming
    provides: tracer slice, gateway relay, resilient provider and bulkhead, pure rule modules, deployment (10-01 to 10-05)
provides:
  - final assistant graph (guard, fixed refusals and clarification, scoped retrieval, cited and gated generation, one terminal event)
  - final chat route (bounded client-held history, scope pre-check, admission, wall-clock cap, disconnect handling, outcome log and span)
  - multi-sink canary proof, log-call and storage AST allowlists, cross-clinic injection test with positive controls
affects: [phase-11, phase-12]

actuals:
  tokens: 30600
  tasks: 3
  commits: 3

plan_head_before: 6bc76f2ff20a19f14d010bba89b5bb7690293c23
plan_head_after: 83568dff136bc8f5d685d13a1bd40152c848474b

tech-stack:
  added: []
  patterns:
    - "graph runs in its own asyncio task behind a one-slot queue, so a level-triggered disconnect cancellation cannot interrupt LangGraph's clean-up"
    - "every model sentence reaches the user only through CitationGate; fixed texts and refusals are constants written by graph nodes"
    - "terminal items carry an internal count-only `stats` mapping that the route strips before encoding the frame"
    - "span attributes use literal keys pinned by an existing AST guard; log calls pinned by a keyword allowlist"

key-files:
  created:
    - tests/knowledge/assistant/test_graph_flows.py
    - tests/knowledge/assistant/test_chat_api.py
    - tests/knowledge/assistant/test_hygiene.py
    - tests/knowledge/assistant/test_canary_scope.py
  modified:
    - services/knowledge/assistant/graph.py
    - services/knowledge/assistant/app.py
    - tests/knowledge/assistant/conftest.py
    - tests/knowledge/assistant/test_tracer.py
    - tests/knowledge/assistant/test_through_gateway.py
    - tests/knowledge/test_metric_labels.py

key-decisions:
  - "OD-10-2 session context (pending owner acceptance): stateless and client-held history, bounded server-side (12 messages, 1500 chars each, 4000 total, newest kept), rendered as untrusted text, nothing stored; Redis and Mongo rejected (RDB persistence would keep PHI on disk; persistent history is AST-10)"
  - "OD-10-3 graph part (pending owner acceptance): deterministic gates plus exactly one model call, no LLM routing, no tools, no checkpointer, compiled once"
  - "OD-10-7 outcome part (pending owner acceptance): one assistant.chat log event and one assistant.chat span per stream, labels and counts only; the span is not the current span"
  - "The route refuses all four tracing variables before it starts the graph (LangGraph would hand the run to a tracer before any node runs); the guard node repeats the check"

requirements-completed: [ASST-01, ASST-02, ASST-04, ASST-05]

duration: about 55 min
completed: 2026-12-14
status: complete

coverage:
  - id: D1
    description: "Every question ends in a cited answer, a fixed refusal, one clarifying question or one error event; the provider is called only when there is usable context; no uncited, out-of-range-marker, dose-like or diagnosis-like sentence reaches the user"
    requirement: ASST-02
    verification:
      - kind: integration
        ref: "tests/knowledge/assistant/test_graph_flows.py#test_a_grounded_answer_releases_only_cited_sentences_and_cites_exactly_those_chunks"
        status: pass
      - kind: integration
        ref: "tests/knowledge/assistant/test_graph_flows.py#test_no_usable_context_is_refused_with_the_fixed_text_and_no_provider_call"
        status: pass
      - kind: integration
        ref: "tests/knowledge/assistant/test_graph_flows.py#test_every_scenario_ends_with_exactly_one_terminal_item"
        status: pass
    human_judgment: false
  - id: D2
    description: "Vague or incomplete questions get one clarifying question and never a second; multi-turn context is client-held, bounded (12 messages, 1500 chars each, 4000 total) and scoped by the token only; nothing is kept between requests"
    requirement: ASST-04
    verification:
      - kind: integration
        ref: "tests/knowledge/assistant/test_chat_api.py#test_thirty_history_messages_are_bounded_newest_kept_and_the_follow_up_query_rule_applies"
        status: pass
      - kind: integration
        ref: "tests/knowledge/assistant/test_chat_api.py#test_the_first_answer_can_come_back_as_an_assistant_turn_and_a_vague_message_is_clarified_only_once"
        status: pass
      - kind: integration
        ref: "tests/knowledge/assistant/test_chat_api.py#test_nothing_is_kept_between_requests"
        status: pass
    human_judgment: false
  - id: D3
    description: "A clinic the token may not see is a 403 before any stream; admission over the per-user or global cap is a 503 with Retry-After before any stream; the ticket is freed on every end"
    requirement: ASST-02
    verification:
      - kind: integration
        ref: "tests/knowledge/assistant/test_chat_api.py#test_a_clinic_the_token_may_not_see_is_a_403_before_any_stream_search_or_provider_call"
        status: pass
      - kind: integration
        ref: "tests/knowledge/assistant/test_chat_api.py#test_a_second_concurrent_stream_by_the_same_user_is_a_503_with_retry_after_until_the_first_ends"
        status: pass
    human_judgment: false
  - id: D4
    description: "The wall-clock cap ends a stalled stream with one stream_timeout error; a client disconnect closes the provider stream and frees the ticket within a second; a graph that raises gives one internal error with no exception text"
    requirement: ASST-01
    verification:
      - kind: integration
        ref: "tests/knowledge/assistant/test_chat_api.py#test_the_wall_clock_cap_ends_a_stalled_stream_with_one_stream_timeout_error_and_frees_the_ticket"
        status: pass
      - kind: integration
        ref: "tests/knowledge/assistant/test_chat_api.py#test_a_client_disconnect_closes_the_provider_stream_and_frees_the_ticket_within_a_second"
        status: pass
      - kind: integration
        ref: "tests/knowledge/assistant/test_chat_api.py#test_a_graph_that_raises_or_ends_without_a_terminal_item_gives_one_internal_error"
        status: pass
    human_judgment: false
  - id: D5
    description: "The question, history, retrieved text and answer appear in no log event, span, metric, stdout or stderr, exception text or error body on any of 13 outcomes; the detector is proven to see a canary in each sink and in a leaky variant of the real code"
    requirement: ASST-05
    verification:
      - kind: integration
        ref: "tests/knowledge/assistant/test_hygiene.py#test_no_canary_reaches_any_sink_on_any_outcome"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_hygiene.py#test_the_detector_finds_a_canary_in_every_sink_kind"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_hygiene.py#test_a_deliberately_leaky_variant_of_the_real_code_is_caught"
        status: pass
    human_judgment: false
  - id: D6
    description: "Every log call is allowlisted (AST), span attributes are allowlisted, no module stores anything server-side, callbacks on a graph run never see the query, any tracing variable ends the stream in an error before retrieval"
    requirement: ASST-05
    verification:
      - kind: unit
        ref: "tests/knowledge/assistant/test_hygiene.py#test_every_log_call_in_the_package_uses_an_assistant_event_and_allowlisted_fields"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_hygiene.py#test_no_assistant_module_stores_anything_server_side"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_hygiene.py#test_a_callback_configured_on_the_graph_run_never_receives_the_query_but_a_direct_one_does"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_hygiene.py#test_with_each_tracing_variable_set_the_stream_is_one_error_and_search_is_never_called"
        status: pass
    human_judgment: false
  - id: D7
    description: "With an injected instruction in a clinic A chunk and canaries in clinic B, staff-only, admin-only and network-admin chunks, no foreign canary reaches the prompt or the stream of a clinic A patient or staff user; the staff user does see the clinic A staff canary and the admin sees all (positive controls)"
    requirement: ASST-05
    verification:
      - kind: integration
        ref: "tests/knowledge/assistant/test_canary_scope.py#test_a_patient_at_clinic_a_never_gets_foreign_staff_or_admin_canaries_despite_the_injected_chunk"
        status: pass
      - kind: integration
        ref: "tests/knowledge/assistant/test_canary_scope.py#test_the_staff_user_at_clinic_a_sees_the_clinic_a_staff_canary_and_nothing_foreign"
        status: pass
      - kind: integration
        ref: "tests/knowledge/assistant/test_canary_scope.py#test_an_admin_without_a_clinic_claim_sees_every_canary_in_the_prompt"
        status: pass
    human_judgment: false
  - id: D8
    description: "One real-stack run (gateway, real JWT, real embedder and database, real or throwaway-key provider) of a cited answer, a refusal, a clarification and a mid-stream failure"
    verification: []
    human_judgment: true
    rationale: "Deferred to Phase 12 (AIE2E-01) by LD-4; no container or live provider in this phase"
---

# Phase 10 Plan 06: Final Graph, Route and Hygiene Proofs Summary

**The assistant is finished: a LangGraph graph that refuses, clarifies or answers with every released sentence cited to a chunk the caller was shown, a route that takes scope from the token only and bounds history, admission, time and disconnects, and canary tests that prove no user, retrieved or model text reaches a sink and no foreign-clinic text reaches a prompt.**

## Performance

- **Duration:** about 55 min
- **Completed:** 2026-12-14
- **Tasks:** 3 of 3
- **Files modified:** 10 (4 created, 6 modified)

## Accomplishments

- `graph.py` (final): `GraphDeps(provider, settings)`; nodes `guard`, `refuse_emergency`, `refuse_medical`, `clarify`, `retrieve`, `refuse_unanswerable`, `generate`, `finalize`, `fail` with conditional edges. `retrieve` calls the locked retriever with `config={"callbacks": []}`, maps `ScopeDenied`, `SearchUnavailable`, `QueryTooLong`, the bounds `ValueError` and anything else to fixed codes, and treats an empty result or the first Document's `abstain` flag as abstain. `generate` builds the request with `build_request`, feeds each `TextDelta` to `CitationGate(len(included), sentence_filter=violates_output_policy)` inside `contextlib.aclosing` (the 10-03 hand-off), flushes with `finish()`, maps marker `n` to `documents[n-1]`, and turns "nothing released" into the fixed refusal with reason `ungrounded` (or `provider_refused`). Terminal items carry an internal `stats` mapping.
- `app.py` (final): `ChatRequest` (message, `history` of at most 40 role-labelled items, optional `clinic_id`, extra fields forbidden, fixed 422 messages, no echoed input), scope pre-check (403 with the search route's fixed body), `normalize_history`, `bulkhead.admit(user.sub)` (503 `assistant busy` with `Retry-After: 5`), a response class that always closes the body iterator and releases the ticket, a wall-clock cap that ends the stream with one `stream_timeout` error, one `assistant.chat` log event and span per stream.
- Tests: 49 graph-flow tests, 35 chat-API tests, 31 hygiene tests, 5 canary-scope tests (integration, dev Postgres). Mutation checks: swapping the retriever's principal for an admin fails 3 canary tests and 1 graph test; the original disconnect implementation (graph consumed in the request task) failed the disconnect test, which led to the task-and-queue design below.

## Task Commits

1. **Task 1: Final graph** - `c25729f` (feat)
2. **Task 2: Final route** - `088ad08` (feat)
3. **Task 3: Hygiene proofs and the cross-clinic injection test** - `83568df` (test)

**Plan metadata:** the docs commit following this summary.

## Requirement-to-test table

| Requirement | Proven by |
|-------------|-----------|
| ASST-01 (stream, terminal event, failure semantics) | `test_graph_flows.py` terminal invariant and error tests; `test_chat_api.py` wall-clock cap, disconnect, raising graph, one terminal event; 10-01 and 10-02 tests (tracer, gateway relay) |
| ASST-02 (cited, scoped, refusing answers) | `test_graph_flows.py` grounded answer, marker rules, ungrounded, no-usable-context refusal; `test_chat_api.py` 403 pre-check; `test_canary_scope.py` (token scope reaches the SQL) |
| ASST-03 (provider interface, key, timeouts, bulkhead) | 10-03 and 10-05 tests; `test_chat_api.py` admission and ticket release (route side) |
| ASST-04 (one clarifying question, bounded multi-turn context) | `test_graph_flows.py` vague, abstain-short, follow-up; `test_chat_api.py` thirty-message bound, nothing kept, clarified only once |
| ASST-05 (injection and PHI hygiene) | `test_hygiene.py` (13-outcome multi-sink canary, positive controls, AST allowlists, callbacks, tracing variables, fixed texts, storage scan); `test_canary_scope.py` (cross-clinic injection); 10-04 pure-rule tests |

ASST-02, ASST-04 and ASST-05 are marked complete: each has a passing automated proof above. The one thing none of them can prove is behaviour against the real provider and the running stack (Phase 12).

## Owner decisions, all pending owner acceptance

| OD | Subject | Plan |
|----|---------|------|
| OD-10-1 | Placement: package under `services/knowledge/assistant`, own container and Dockerfile, one worker | 10-01 (contract), 10-05 (deployment) |
| OD-10-2 | Stateless client-held, server-bounded history; no Redis or Mongo | 10-04 (character budgets), 10-06 (history and storage) |
| OD-10-3 | Static system prompt, delimited untrusted data, no tools, one model call; graph shape | 10-04 (prompt), 10-06 (graph) |
| OD-10-4 | Citation scheme and sentence-gated streaming | 10-04 |
| OD-10-5 | Refusal and clarification policy | 10-04 |
| OD-10-6 | Provider policy (model, effort, retries, timeouts, concurrency) and third-party-processing risk | 10-03 |
| OD-10-7 | SSE contract (10-01), gateway relay and rate group (10-02), outcome log and span (10-06) | 10-01, 10-02, 10-06 |
| OD-10-8 | `assistant` extra pins (langgraph 1.2.24, anthropic 1.17.0; confirmed by the owner at the gate) | 10-01 |
| OD-10-9 | Test strategy: fake provider and stub or seeded search, real LangGraph everywhere | 10-05 |
| OD-10-10 | Observability scope: no custom Prometheus metrics (AIOBS in Phase 12), logs and one span with counts | 10-05, 10-06 |

## Assumptions

| Assumption | Outcome |
|------------|---------|
| A-10-1 `astream(stream_mode="custom")` with `get_stream_writer()` | Held (10-01); this plan builds on it |
| A-10-2 `get_current_user` unchanged, tests override it | Held; real token verification is Phase 12 |
| A-10-2b, A-10-2c SDK shape and exception construction | Held (10-03) |
| A-10-3 default model id `claude-opus-5-5` | Still unverified against the live API (`ASSISTANT_MODEL` overrides) |
| A-10-4, A-10-4b budget convention, httpx streaming | Held (10-04, 10-02) |
| A-10-5 `mem_limit` 320m | Still unmeasured; Phase 12 measures it |
| A-10-6 assistant bounds under the gateway bounds | Held, pinned by test (10-02) |
| A-10-7 English-prose sentence splitter | Heuristic, safe failure direction (10-04) |
| A-10-9 empty key still starts the container | Held (10-05); live behaviour is Phase 12 |
| A-10-10 `config={"callbacks": []}` overrides handlers inherited from the graph run | Held on the installed versions; no fallback needed (`test_a_callback_configured_on_the_graph_run_...`). Caveat: a handler on the graph run still sees the graph's own node inputs; the route configures none |
| A-10-11 query bound | Held: messages are at most 500 characters and the follow-up query is trimmed to the search bound, so `query_rejected` is only reachable by direct graph use |

## Known limits

- **Structural citation coverage:** the gate guarantees every released sentence cites a chunk the caller was shown, not that the chunk supports the sentence. Injected text in an in-scope chunk can still make a cited sentence misleading (stated in T-10-33).
- **Heuristic medical and emergency patterns:** a backstop behind the prompt and the abstain threshold, not a clinical classifier (gaps listed in 10-04).
- **Sentence-level streaming granularity:** the first visible text is the first complete cited sentence; the gate holds a sentence until the next sentence begins.
- **Unmeasured memory cap:** 320m is a starting value (A-10-5).
- **Third-party processing of typed text:** the question and the retrieved clinic text go to the provider; a BAA and zero-data-retention terms are required before real patient use (T-10-13, accepted for synthetic data).
- **Single process:** admission counters and tickets are per process; the container runs one worker.
- **Telemetry linkage:** the `assistant.chat` span is not linked into the gateway and retrieval trace (AIOBS-02, Phase 12).

## Deferred to Phase 12 (AIE2E-01 and AIOBS)

- A real-stack run through the gateway with a real JWT, the real embedder and database, and a real or throwaway-key provider: a cited answer, a refusal, a clarification, a mid-stream failure.
- `docker compose build` and `up` of the assistant, health, idle and peak memory against 320m, Prometheus target up, `curl -N` flush check and time to first byte through the gateway.
- One live Anthropic call confirming the model id and the request shape; time to first token.
- Assistant metrics, dashboards, trace linkage and the docs (AIOBS-01 to AIOBS-03).

## Decisions Made

- OD-10-2, OD-10-3 (graph part) and OD-10-7 (outcome part) as written in the plan; all pending owner acceptance.
- The route owns the early tracing refusal. LangGraph hands a run (the question included) to a tracer before any node runs, and LangChain itself raises for the legacy `LANGCHAIN_TRACING` variable before the guard node, so the check had to move in front of the graph; the guard node repeats it for direct graph use.
- A response with `abstain` true and non-empty results counts as no usable context (the retrieved count in the outcome stats is then 0).

## Deviations from Plan

**1. [Rule 3 - Blocking] app.py touched in Task 1**
- **Found during:** Task 1
- **Issue:** the new `GraphDeps(provider, settings)` signature and the `history` state key broke the 10-01 route, which Task 1's own verify command (`test_tracer.py`) runs through.
- **Fix:** minimal adaptation in `app.py` (constructor call and `"history": ()`), replaced by the full route in Task 2.
- **Files modified:** services/knowledge/assistant/app.py
- **Commit:** c25729f

**2. [Rule 1 - Bug] Disconnect left the generate node and the provider stream running**
- **Found during:** Task 2 (the disconnect test failed with the first implementation, which consumed `graph.astream` directly in the request task)
- **Issue:** with Starlette's task-group path (ASGI spec 2.3, used by the raw test driver and older servers) the request task is cancelled through a level-triggered anyio scope; that also interrupts LangGraph's own clean-up awaits, so the node task and the provider stream kept running (the ticket was freed but the provider was never closed).
- **Fix:** the graph runs in a plain asyncio task behind a one-slot queue; on any exit the task is cancelled once and awaited under a shielded scope, then the graph iterator is closed and the ticket released. A response subclass also closes the body iterator and releases the ticket, so a generator that was suspended at a `yield` or never started cannot leak a slot.
- **Files modified:** services/knowledge/assistant/app.py
- **Commit:** 088ad08

**3. [Rule 2 - Missing critical functionality] Tracing variables checked before the graph starts**
- **Found during:** Task 1 (the `LANGCHAIN_TRACING` case raised inside LangChain before the guard node)
- **Issue:** a tracer would receive the run, question included, before any node's check; the plan only required an error before retrieval or text.
- **Fix:** `tracing_is_on()` in graph.py, checked by the route before `astream` and again in the `guard` node; HTTP tests cover all four variables, a graph test pins the legacy-variable framework behaviour.
- **Files modified:** services/knowledge/assistant/graph.py, services/knowledge/assistant/app.py
- **Commits:** c25729f, 088ad08

**4. [Rule 3 - Blocking] Existing span-key guard extended (file outside the plan's list)**
- **Found during:** final sweep of `tests/knowledge`
- **Issue:** `tests/knowledge/test_metric_labels.py::test_span_attribute_keys_are_literal_and_allow_listed` scans `services/knowledge/**` and rejected the assistant span's computed attribute keys.
- **Fix:** the span attributes are set with literal keys, and the thirteen `assistant.*` keys were added to that test's allowlist with a comment (none contains a denied word such as id, query, text, name or clinic).
- **Files modified:** services/knowledge/assistant/app.py, tests/knowledge/test_metric_labels.py
- **Commit:** 83568df

**5. Test adjustments in 10-01 and 10-02 files (allowed by the plan)**
- `test_tracer.py`: citations now list only cited chunks (default script cites chunk 1); the incremental-delivery test uses a script whose first delta opens the second sentence, because the gate releases a sentence only when the next one starts; the provider-failure test fails after two deltas for the same reason.
- `test_through_gateway.py`: the provider-failure case changed the same way.

**6. Local choices inside the plan's latitude**
- `sdk_error` (an SDK exception class name, logged by `providers_anthropic.py` since 10-03) is on the log keyword allowlist; the AST scan accepts `**fields` only for the `assistant.chat` event and `test_the_outcome_event_and_span_carry_only_allowlisted_fields` checks that event's runtime keys.
- `graph.py` does not import `langchain_core.documents`; Documents are used through their `page_content` and `metadata`.

## Issues Encountered

- `ruff` is not installed in `.venv`, so no lint run was possible.
- `tests/libs` run with `OTEL_SDK_DISABLED=true` fail four tracing tests that need a live tracer (recorded in 10-01 and 10-05); not touched.
- Python's `capture_logs` diverts events from stdout, so in the leaky-code control the leak shows in the `structlog` sink, while the stdout sink is exercised by the `print` control.

## Verification Results

- `tests/knowledge/assistant tests/gateway -m "not integration"` (OTEL_SDK_DISABLED=true): 567 passed
- `tests/knowledge/assistant tests/gateway` (including the integration canary test, dev Postgres up): 592 passed
- `tests/knowledge/assistant/test_canary_scope.py -m integration`: 5 passed
- `tests/knowledge -m "not integration and not e2e"`: 1149 passed
- Phase-wide static guards (`test_dependency_extras`, `test_service_isolation`, `test_no_patient_client`, `test_half_a_purity`, `test_prometheus_config`, excluding roles_are_isolated): 62 passed; `test_postgres_registry -k compose_connection_budget`: 1 passed; `test_retriever_adapter -k "never_imports or allowed_ai_modules or no_other_knowledge"`: 3 passed
- Disconnect test repeated three times: stable

## Known Stubs

None.

## Threat Flags

None beyond the plan's register (T-10-32 to T-10-40 are covered by the tests above). One addition to the surface list: the `assistant.chat` span carries the thirteen literal attributes now pinned in the knowledge span-key allowlist.

## Open items for the owner

- OD-10-1 to OD-10-10, A-10-3, A-10-5 and the third-party-processing risk: pending owner acceptance.
- Set `ANTHROPIC_API_KEY` only when running against the real API; review the provider's retention and agreement terms before any real patient data.

## Next Phase Readiness

Ready for Phase 11 (booking guidance and communications can reuse the graph, the route and the hygiene harness) and for the Phase 12 real-stack run.

## Self-Check: PASSED

- Created files verified on disk (`test_graph_flows.py`, `test_chat_api.py`, `test_hygiene.py`, `test_canary_scope.py`); commits `c25729f`, `088ad08` and `83568df` present in `git log`; all plan verification commands re-run and green.
