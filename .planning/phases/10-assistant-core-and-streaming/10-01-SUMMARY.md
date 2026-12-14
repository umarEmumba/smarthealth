---
phase: 10-assistant-core-and-streaming
plan: 01
subsystem: assistant
tags: [langgraph, anthropic, sse, fastapi, retriever, supply-chain]

requires:
  - phase: 06-scoped-semantic-search-and-relevance
    provides: ScopedKnowledgeRetriever, SearchService, scope module, langchain-core extra
provides:
  - assistant extra (langgraph==1.2.24, anthropic==1.17.0) with owner verdicts recorded
  - services/knowledge/assistant package (config, providers, graph, app) streaming chat over SSE
  - tests/asgi_stream.py raw ASGI driver and parse_sse, reused by later plans
  - amended AI import guards (per-file allowlist, API-process probe covers langgraph and anthropic)
affects: [10-02, 10-03, 10-04, 10-05, 10-06, phase-11, phase-12]

actuals:
  tokens: 13100
  tasks: 3
  commits: 2

plan_head_before: 053873f5544cca6e39fb12fedbe8dbde9551ac23
plan_head_after: 25adcff3941f8889636734e315b0134bd6545aee

tech-stack:
  added: [langgraph 1.2.24, anthropic 1.17.0]
  patterns:
    - "graph.astream(state, stream_mode='custom') with get_stream_writer() inside async nodes drives a StreamingResponse"
    - "exactly one terminal SSE event (final or error); the route synthesises an internal error if the graph ends without one"
    - "provider seam (LLMProvider protocol, closed ProviderError family with fixed code and retryable) with a deterministic FakeProvider"
    - "key bound to ANTHROPIC_API_KEY only, SecretStr, dropped from the dotenv source"

key-files:
  created:
    - services/knowledge/assistant/__init__.py
    - services/knowledge/assistant/config.py
    - services/knowledge/assistant/providers.py
    - services/knowledge/assistant/graph.py
    - services/knowledge/assistant/app.py
    - tests/asgi_stream.py
    - tests/knowledge/assistant/__init__.py
    - tests/knowledge/assistant/conftest.py
    - tests/knowledge/assistant/test_tracer.py
  modified:
    - pyproject.toml
    - tests/libs/test_dependency_extras.py
    - tests/knowledge/search/test_retriever_adapter.py

key-decisions:
  - "OD-10-1 (pending owner acceptance): assistant is a package under services/knowledge/assistant run as its own container (image built in 10-05), not inside the knowledge API process and not a new top-level service"
  - "OD-10-7 SSE contract part (pending owner acceptance): events token, final, error; exactly one terminal event; no sse-starlette"
  - "OD-10-8 (pending owner acceptance): pins langgraph 1.2.24 and anthropic 1.17.0, owner confirmed them at the gate"
  - "AssistantSettings drops ANTHROPIC_API_KEY from the dotenv source so a .env file can never supply the key"

requirements-completed: [ASST-01, ASST-03]

duration: 5 min (after the Task 1 gate was resolved by the owner)
completed: 2026-12-14
status: complete

coverage:
  - id: D1
    description: "assistant extra holds exactly the approved pins; no base, knowledge or retriever change; no service Dockerfile installs it"
    requirement: ASST-01
    verification:
      - kind: unit
        ref: "tests/libs/test_dependency_extras.py#test_the_assistant_extra_is_exactly_the_approved_pins"
        status: pass
      - kind: unit
        ref: "tests/libs/test_dependency_extras.py#test_no_service_dockerfile_installs_the_assistant_extra"
        status: pass
    human_judgment: false
  - id: D2
    description: "AI libraries are confined to services/knowledge/assistant (per-file allowlist with positive control) and never imported by the knowledge API process"
    requirement: ASST-01
    verification:
      - kind: unit
        ref: "tests/knowledge/search/test_retriever_adapter.py#test_assistant_package_imports_only_the_allowed_ai_modules"
        status: pass
      - kind: unit
        ref: "tests/knowledge/search/test_retriever_adapter.py#test_the_knowledge_api_process_never_imports_langchain"
        status: pass
    human_judgment: false
  - id: D3
    description: "An authenticated chat streams token events then exactly one final event (kind, citations, usage, disclaimer); a provider failure after the first token ends with one error event"
    requirement: ASST-01
    verification:
      - kind: integration
        ref: "tests/knowledge/assistant/test_tracer.py#test_stream_shape_tokens_then_exactly_one_final"
        status: pass
      - kind: integration
        ref: "tests/knowledge/assistant/test_tracer.py#test_provider_failure_after_the_first_token_ends_with_one_error_event"
        status: pass
    human_judgment: false
  - id: D4
    description: "Tokens reach the HTTP client incrementally (first token frame seen while the provider is held open)"
    requirement: ASST-03
    verification:
      - kind: integration
        ref: "tests/knowledge/assistant/test_tracer.py#test_the_first_token_reaches_the_client_before_the_answer_is_complete"
        status: pass
    human_judgment: false
  - id: D5
    description: "Retrieval scope comes from the verified token only; 401 without or with a malformed token and the body is never echoed"
    requirement: ASST-01
    verification:
      - kind: integration
        ref: "tests/knowledge/assistant/test_tracer.py#test_retrieval_uses_a_principal_from_the_token_only"
        status: pass
      - kind: integration
        ref: "tests/knowledge/assistant/test_tracer.py#test_unauthenticated_chat_is_401_and_never_echoes_the_request"
        status: pass
    human_judgment: false
  - id: D6
    description: "Provider key is a SecretStr with no default, never read from .env; fake refused in production; app boots with no key and answers with provider_not_configured"
    requirement: ASST-01
    verification:
      - kind: unit
        ref: "tests/knowledge/assistant/test_tracer.py#test_the_api_key_is_a_secret_with_no_default_and_the_fake_is_refused_in_production"
        status: pass
      - kind: integration
        ref: "tests/knowledge/assistant/test_tracer.py#test_an_unconfigured_provider_answers_with_one_error_event"
        status: pass
    human_judgment: false
  - id: D7
    description: "Real Anthropic call, container build and stream through the running gateway"
    verification: []
    human_judgment: true
    rationale: "Deferred to Phase 12 (AIE2E-01) by LD-4; no key and no container in this plan"
---

# Phase 10 Plan 01: Assistant Core Tracer Summary

**Gated langgraph/anthropic extra plus a production-structure SSE chat slice: authenticated question, scoped retriever, LangGraph graph, provider seam with a deterministic fake, one terminal event per stream.**

## Performance

- **Duration:** about 5 min of execution after the owner resolved the Task 1 gate
- **Completed:** 2026-12-14T16:35:00Z
- **Tasks:** 3 (Task 1 resolved by the owner, Tasks 2 and 3 committed)
- **Files modified:** 12 (9 created, 3 modified)

## Task 1: Supply-chain gate (blocking-human), resolved by the owner

Recorded verbatim from the owner (2026-12-14, dry run done):

```
pins: langgraph=1.2.24 anthropic=1.17.0
verdicts: langgraph=approved langgraph-checkpoint=approved langgraph-prebuilt=approved langgraph-sdk=approved ormsgpack=approved anthropic=approved jiter=approved docstring-parser=approved
```

Resolved tree from the dry run: anthropic-1.17.0 docstring_parser-0.18.0 jiter-0.19.0 langgraph-1.2.24 langgraph-checkpoint-4.3.2 langgraph-prebuilt-1.1.3 langgraph-sdk-0.4.17 ormsgpack-1.13.1. `httpx2` was NOT in the resolved tree (nothing to approve); `xxhash` was already approved at 06-02. `ormsgpack` was not in the plan's list and was approved by the owner.

**Installed versions (pip freeze before and after, `.venv`, not `.venv.broken-homebrew`):** the install added exactly eight packages, identical to the approved tree: anthropic 1.17.0, docstring_parser 0.18.0, jiter 0.19.0, langgraph 1.2.24, langgraph-checkpoint 4.3.2, langgraph-prebuilt 1.1.3, langgraph-sdk 0.4.17, ormsgpack 1.13.1. Nothing else changed; `pip check` reports no broken requirements. The verdict block is recorded in the pyproject.toml comment above the `assistant` extra.

## Accomplishments

- `assistant` extra pinned exactly (`langgraph==1.2.24`, `anthropic==1.17.0`); base, knowledge, corpus, embedder and retriever extras untouched; no Dockerfile edited.
- Static guards amended, not deleted: FORBIDDEN_IN_BASE gains both libraries; a test proves no `services/*/Dockerfile` installs the extra; the knowledge API subprocess probe now also fails on `langgraph` or `anthropic` in `sys.modules`; a per-file AST allowlist confines AI imports to `graph.py` (and a future `providers_anthropic.py`) with a positive-control test.
- `services/knowledge/assistant/` package: `AssistantSettings` (every knob of the phase, bounded, with the three validators), provider seam (`LLMProvider`, request and stream item types, closed `ProviderError` family, `FakeProvider`, `UnconfiguredProvider`, `build_provider`), tracer LangGraph graph (`retrieve`, `generate`, `finalize`, `fail`), and the FastAPI app with `POST /api/assistant/chat` returning `text/event-stream`.
- `tests/asgi_stream.py`: raw ASGI driver that exposes body chunks as the app sends them (httpx.ASGITransport buffers whole bodies) and `parse_sse`; reused by later plans.
- A-10-1 holds as written: `graph.astream(state, stream_mode="custom")` with `langgraph.config.get_stream_writer()` inside async nodes works on Python 3.12 with langgraph 1.2.24. The incremental-delivery test saw the first `token` frame while the provider was held open. No asyncio.Queue fallback was needed.

## Task Commits

1. **Task 1: legitimacy gate** - no commit (owner-resolved checkpoint, recorded here and in pyproject.toml)
2. **Task 2: extra, guards, test infrastructure** - `08bb02a` (chore)
3. **Task 3: tracer slice** - `25adcff` (feat)

**Plan metadata:** the docs commit following this summary.

## Files Created/Modified

- `pyproject.toml` - `assistant` extra with verdict comment block
- `tests/libs/test_dependency_extras.py` - forbidden-in-base entries, exact-pins test, no-Dockerfile test
- `tests/knowledge/search/test_retriever_adapter.py` - amended scans, allowlist test, scanner positive control
- `tests/asgi_stream.py` - raw ASGI streaming driver and SSE parser
- `tests/knowledge/assistant/conftest.py` - `StubSearchService`, `make_user`, `make_hit`, `build_test_app`
- `tests/knowledge/assistant/test_tracer.py` - ten tracer tests (seven behaviours plus scope-widening, retrieval failure and 401 variants)
- `services/knowledge/assistant/{__init__,config,providers,graph,app}.py` - the slice

## Decisions Made

- OD-10-1, OD-10-7 (SSE contract part) and OD-10-8 are written in the plan and are **pending owner acceptance** (planner resolutions; the owner confirmed the OD-10-8 pins at the gate).
- The key is dropped from the dotenv source (`settings_customise_sources`) in addition to being a `SecretStr` with no default, so the "environment only" rule is enforced in code and tested with a real `.env` file (the test is non-vacuous: without the customisation the key is read from `.env`).
- `encode_sse` returns `str`; the route yields frames as text.

## Deviations from Plan

None - plan executed exactly as written. Additions inside the plan's intent: a test that a body carrying `clinic_id` or `role` is a 422 and never reaches search; a retrieval-failure test (single `retrieval_unavailable` error, provider never called); the 401 test covers both no token and a non-JWT bearer.

## Issues Encountered

- Running `tests/libs` with `OTEL_SDK_DISABLED=true` makes `test_internal_client.py::test_post_returns_parsed_body_with_auth_idempotency_and_trace_headers` and `test_service_client.py::test_request_inside_an_active_span_carries_traceparent` fail (no traceparent when the SDK is disabled). Both pass (48 passed) without that variable. They are unrelated to this plan; the plan's own verification commands (which set the variable) pass.

## Verification Results

- `tests/libs/test_dependency_extras.py` + `tests/knowledge/assistant/test_tracer.py`: 34 passed
- `tests/knowledge/search/test_retriever_adapter.py -k "never_imports or allowed_ai_modules or no_other_knowledge or scanner"`: 4 passed
- `tests/knowledge/test_no_patient_client.py tests/libs/test_service_isolation.py -k "patient or cross_service or prefixed or symmetric or phi_columns"`: 12 passed
- Wider static sweep (`test_half_a_purity`, `test_phi_guard`, `test_metric_labels`, `test_compose_knowledge`, `test_scope`, `tests/libs`, not integration, not e2e): 318 passed, 2 failed only under `OTEL_SDK_DISABLED=true` (see Issues)
- Acceptance: tomllib extras assertion OK, `pip check` clean, imports smoke OK, `git diff --stat services/` empty after Task 2

## Known Stubs

`UnconfiguredProvider` (providers.py) is the intentional stand-in for the `anthropic` provider: it answers every chat with one `provider_not_configured` error so the app boots without a key. Plan 10-03 replaces that branch of `build_provider` with the real implementation. The tracer graph's single `answer` kind, fixed prompt and absent history are also intentional (10-02 and later replace the graph body).

## Threat Flags

None beyond the plan's register. New surface: `POST /api/assistant/chat` (T-10-01 auth and scope, T-10-02 no echo, T-10-04 body cap) is covered by the plan's threat model.

## Open items for the owner

- OD-10-1, OD-10-7 (SSE contract part), OD-10-8: pending owner acceptance.
- A-10-3: the default model id `claude-opus-5-5` is unverified against the live API (no key, LD-4); settable through `ASSISTANT_MODEL`.
- Deferred to Phase 12 (AIE2E-01): container build, a real Anthropic call, a stream through the running gateway with a real JWT.

## Next Phase Readiness

Ready for 10-02 onward: config knobs, provider seam, graph layering, SSE encoder, raw ASGI driver and shared test helpers are all in place.

## Self-Check: PASSED

- Created files verified on disk; commits `08bb02a` and `25adcff` present in `git log`; all plan verification commands re-run and green.
