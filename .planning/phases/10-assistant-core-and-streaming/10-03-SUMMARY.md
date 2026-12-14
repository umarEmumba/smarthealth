---
phase: 10-assistant-core-and-streaming
plan: 03
subsystem: assistant
tags: [anthropic, provider, bulkhead, retry, timeouts, secrets, resilience]

requires:
  - phase: 10-assistant-core-and-streaming
    provides: LLMProvider seam, ProviderError family, FakeProvider, AssistantSettings knobs (10-01)
provides:
  - AnthropicProvider (the only module importing anthropic) over an injectable async SDK client
  - SDK error mapping to fixed-message ProviderError raised from None
  - Bulkhead, Ticket, ResilientProvider, AssistantRuntime and build_runtime in resilience.py
  - build_provider returning the resilient wrapper for both provider names
affects: [10-04, 10-05, 10-06, phase-11, phase-12]

actuals:
  tokens: 14800
  tasks: 2
  commits: 2

plan_head_before: bddb3fcce7afb88015cf820945815eb649bf3df1
plan_head_after: 29f24d1a69fe1c7dab351c5754792c02df078f9b

tech-stack:
  added: []
  patterns:
    - "SDK client injected into the provider so every test runs with a fake client, no network and no key; the real client is built lazily, once, only when a key is present, with max_retries=0"
    - "platform-owned retry rule: retry only a retryable ProviderError before the first TextDelta, at most max_attempts, linear backoff; a deadline stops any retry"
    - "bulkhead = synchronous admission tickets (global and per user) plus an async slot over a semaphore with a queue-wait timeout; counters active, waiting, admitted read zero after any mix of outcomes"
    - "inner stream closed in a finally, shielded from cancellation, before the slot is released"

key-files:
  created:
    - services/knowledge/assistant/providers_anthropic.py
    - services/knowledge/assistant/resilience.py
    - tests/knowledge/assistant/test_provider_anthropic.py
    - tests/knowledge/assistant/test_provider_secrets.py
    - tests/knowledge/assistant/test_resilience.py
  modified:
    - services/knowledge/assistant/providers.py

key-decisions:
  - "OD-10-6 (pending owner acceptance): default model claude-opus-5-5 (A-10-3, ASSISTANT_MODEL overrides), effort low, request carries only model, max_tokens, system, messages and optional output_config; SDK retries off; at most 2 attempts, retry only before the first delta, backoff 0.5 s x attempt; bounds first token 15 s, idle 15 s, total 60 s; concurrency 4, queue 8, 2 streams per user, queue wait 5 s; a refusal stop reason surfaces as a stop reason (graph turns it into a fixed refusal in 10-06); the server-side refusal fallbacks beta is NOT enabled"
  - "Third-party-processing residual risk (pending owner acceptance, T-10-13): the user's free-text question and the retrieved clinic text are sent to Anthropic. The retrieval store holds no Patient data (D-16), but a BAA and zero-data-retention terms are required before any real patient use; accepted for this assignment (synthetic data); nothing from the prompt is logged or traced"
  - "an injected SDK client is never closed by the provider (its owner closes it); only a client the provider built is closed by aclose()"
  - "an SDK APIError that is not a connection, rate-limit or status error (for example an error event inside an open stream) maps to retryable ProviderUnavailable"

requirements-completed: [ASST-03]

duration: about 20 min
completed: 2026-12-14
status: complete

coverage:
  - id: D1
    description: "The Anthropic implementation streams text deltas, then usage, then a stop reason through the LLMProvider interface, with the SDK client injectable"
    requirement: ASST-03
    verification:
      - kind: unit
        ref: "tests/knowledge/assistant/test_provider_anthropic.py#test_text_then_usage_then_stop_reason"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_provider_anthropic.py#test_stop_reasons_map_to_the_platform_vocabulary"
        status: pass
    human_judgment: false
  - id: D2
    description: "The request carries only model, max_tokens, system, messages and optionally output_config (no sampling, thinking, prefill, tool choice)"
    requirement: ASST-03
    verification:
      - kind: unit
        ref: "tests/knowledge/assistant/test_provider_anthropic.py#test_the_request_carries_only_the_allowed_parameters"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_provider_anthropic.py#test_effort_none_omits_output_config"
        status: pass
    human_judgment: false
  - id: D3
    description: "The key is a SecretStr read only when the SDK client is built; absent from repr, str, logs and exceptions; no key-shaped string in the repo (positive-controlled scan)"
    requirement: ASST-03
    verification:
      - kind: unit
        ref: "tests/knowledge/assistant/test_provider_secrets.py#test_repr_and_str_of_the_provider_and_the_settings_never_hold_the_key"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_provider_secrets.py#test_a_failing_call_logs_neither_the_key_nor_the_prompt"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_provider_secrets.py#test_the_scanner_flags_key_shaped_strings_and_the_repo_has_none"
        status: pass
    human_judgment: false
  - id: D4
    description: "Every SDK failure maps to a fixed-message ProviderError with no cause; the SDK message (planted marker and key) never surfaces; non-SDK exceptions are not swallowed"
    requirement: ASST-03
    verification:
      - kind: unit
        ref: "tests/knowledge/assistant/test_provider_anthropic.py#test_mapped_errors_have_fixed_text_no_cause_and_never_the_sdk_message"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_provider_anthropic.py#test_sdk_errors_raised_while_iterating_map_the_same_way_after_two_deltas"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_provider_anthropic.py#test_an_exception_that_is_not_the_sdks_is_not_swallowed"
        status: pass
    human_judgment: false
  - id: D5
    description: "The SDK client is built once, lazily, with max_retries=0; no key means ProviderNotConfigured at the first iteration and no client built; the installed SDK has the documented shape (A-10-2b)"
    requirement: ASST-03
    verification:
      - kind: unit
        ref: "tests/knowledge/assistant/test_provider_anthropic.py#test_with_a_key_the_client_is_built_once_lazily_without_sdk_retries"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_provider_anthropic.py#test_no_key_fails_at_the_first_iteration_and_never_builds_the_sdk_client"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_provider_anthropic.py#test_the_installed_sdk_has_the_documented_shape"
        status: pass
    human_judgment: false
  - id: D6
    description: "Retry only before the first delta, at most max_attempts, never on a non-retryable error, never duplicating streamed text"
    requirement: ASST-03
    verification:
      - kind: unit
        ref: "tests/knowledge/assistant/test_resilience.py#test_a_failure_before_any_delta_is_retried_once_with_the_backoff"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_resilience.py#test_no_retry_after_output_so_the_text_is_never_duplicated"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_resilience.py#test_a_rejection_is_never_retried"
        status: pass
    human_judgment: false
  - id: D7
    description: "A provider that never answers fails at the first-token bound, a quiet stream at the idle bound, any stream at the total bound; the inner stream is closed each time"
    requirement: ASST-03
    verification:
      - kind: unit
        ref: "tests/knowledge/assistant/test_resilience.py#test_a_provider_that_never_answers_fails_at_the_first_token_bound"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_resilience.py#test_a_stream_that_goes_quiet_fails_at_the_idle_bound"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_resilience.py#test_a_trickling_stream_fails_at_the_total_bound"
        status: pass
    human_judgment: false
  - id: D8
    description: "At most the cap of provider calls run at once; admission refuses over concurrency plus queue and over the per-user cap; a queued caller past the queue wait gets ProviderOverloaded"
    requirement: ASST-03
    verification:
      - kind: unit
        ref: "tests/knowledge/assistant/test_resilience.py#test_never_more_than_the_cap_of_inner_streams_are_active"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_resilience.py#test_admission_is_bounded_globally_and_per_user"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_resilience.py#test_a_caller_that_waits_longer_than_the_queue_wait_is_refused_and_not_counted_active"
        status: pass
    human_judgment: false
  - id: D9
    description: "Cancellation closes the inner stream and frees the slot and ticket; counters read zero after a randomized mix of 30 outcomes"
    requirement: ASST-03
    verification:
      - kind: unit
        ref: "tests/knowledge/assistant/test_resilience.py#test_cancelling_the_consumer_mid_stream_closes_the_inner_stream_and_frees_the_slot"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_resilience.py#test_counters_return_to_zero_after_a_random_mix_of_outcomes"
        status: pass
    human_judgment: false
  - id: D10
    description: "build_provider and build_runtime return the wrapper for both provider names with the settings numbers; an anthropic provider with no key fails each call with ProviderNotConfigured, not retried; the wrapper logs only code, attempt, emitted"
    requirement: ASST-03
    verification:
      - kind: unit
        ref: "tests/knowledge/assistant/test_resilience.py#test_build_provider_and_build_runtime_return_the_wrapper_with_the_settings_numbers"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_resilience.py#test_an_anthropic_provider_without_a_key_fails_each_call_without_a_retry"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_resilience.py#test_the_wrapper_logs_only_code_attempt_and_emitted"
        status: pass
    human_judgment: false
  - id: D11
    description: "One real Anthropic call confirming the model id, the request shape against the live API and a measured time to first token"
    verification: []
    human_judgment: true
    rationale: "Deferred to Phase 12 (AIE2E-01) by LD-4; no key and no live call in this phase"
---

# Phase 10 Plan 03: Anthropic Provider and Bulkhead Summary

**Key-safe Anthropic provider over an injectable async SDK client, every SDK failure mapped to a fixed ProviderError, all behind a bulkhead with concurrency cap, bounded queue, per-user cap, three timeouts and a retry rule that cannot duplicate streamed text.**

## Performance

- **Duration:** about 20 min
- **Completed:** 2026-12-14
- **Tasks:** 2 of 2
- **Files modified:** 6 (5 created, 1 modified)

## Accomplishments

- `providers_anthropic.py` (the only module importing `anthropic`): `AnthropicProvider(settings, *, client=None)` streams `TextDelta` per non-empty piece, then `Usage`, then `StreamEnd` with the stop reason mapped to `end_turn`, `max_tokens`, `refusal` or `other`. The SDK client is built once, lazily, only when a key is present, with `max_retries=0` and `anthropic.Timeout(total, connect=5)`. Kwargs are exactly `model`, `max_tokens`, `system`, `messages` and, unless effort is `none`, `output_config={"effort": ...}`.
- `map_sdk_error`: `APITimeoutError` first (it subclasses the connection error), then connection, 429, 5xx (including 529) as `ProviderUnavailable`; other 4xx as `ProviderRejected`; each raised `from None` with the class's fixed message. The only log is `assistant.provider.error` with the code and the SDK class name.
- `resilience.py`: `Ticket` (idempotent release, context manager), `Bulkhead` (synchronous `admit`, async `slot` with queue-wait timeout, read-only `active`, `waiting`, `admitted`), `ResilientProvider` (first-token, idle and total bounds through `asyncio.wait_for`, retry only before the first delta, inner stream closed in a shielded `finally` before the slot is released, `aclose` delegating to the inner), `AssistantRuntime` and `build_runtime`.
- `providers.build_provider` now returns `build_runtime(settings).provider`; `UnconfiguredProvider` is removed. The 10-01 tracer test for the unconfigured path still passes through the wrapper (`provider_not_configured`, not retried).
- 81 new test cases (parametrized included) across three modules; a repo-wide scan over `services/`, `infra/`, `tests/`, `docs/`, `.env.example` and `pyproject.toml` finds no Anthropic-key-shaped string (pattern assembled at run time, with a positive control).
- A-10-2b verified offline against the installed anthropic 1.17.0: `messages.stream` names `model`, `max_tokens`, `messages`, `system` and `output_config` directly, so no `extra_body` deviation was needed; the eight exception classes and `anthropic.Timeout` exist; `httpx2` is importable, so SDK exceptions are built the SDK's own way in tests (A-10-2c holds).

## Task Commits

1. **Task 1: Anthropic provider, SDK error mapping, key hygiene** - `a58b7ab` (feat)
2. **Task 2: Bulkhead, tickets and resilient wrapper** - `29f24d1` (feat)

**Plan metadata:** the docs commit following this summary.

## Files Created/Modified

- `services/knowledge/assistant/providers_anthropic.py` - the Anthropic implementation, error mapping, stop-reason mapping
- `services/knowledge/assistant/resilience.py` - bulkhead, tickets, wrapper, runtime
- `services/knowledge/assistant/providers.py` - `build_provider` returns the wrapper; stub removed
- `tests/knowledge/assistant/test_provider_anthropic.py` - fake SDK client, request shape, event and error mapping, SDK shape (A-10-2b)
- `tests/knowledge/assistant/test_provider_secrets.py` - key hygiene, log recorder, repo-wide key-shaped-string scan
- `tests/knowledge/assistant/test_resilience.py` - retry, timeouts, concurrency, admission, queue wait, cancellation, randomized mix, wiring, log fields

## Decisions Made

- OD-10-6 and the third-party-processing residual risk (T-10-13) are written in the plan and are **pending owner acceptance**; see key-decisions above for the exact policy. The owner may prefer a cheaper model tier (`ASSISTANT_MODEL=claude-sonnet-5-5` or `claude-haiku-5-5`) for FAQ-style answers; no code change is needed.
- An injected SDK client is left open by `aclose()` (its owner closes it); a client the provider built is closed.
- Log checks swap the module logger for a recorder instead of relying on `structlog.testing.capture_logs`, because the repo's logging setup caches bound loggers on first use and a captured-log check could pass vacuously depending on test order.

## Deviations from Plan

None - plan executed exactly as written. A-10-2b held without the `extra_body` fallback.

## Issues Encountered

- None blocking. `ruff` is not installed in `.venv`, so no lint run was possible; the code follows the surrounding style.

## Verification Results

- `tests/knowledge/assistant/test_resilience.py test_provider_anthropic.py test_provider_secrets.py test_tracer.py` (OTEL_SDK_DISABLED=true): 91 passed
- `tests/knowledge/assistant` (with and without OTEL_SDK_DISABLED): 94 passed
- `tests/knowledge/search/test_retriever_adapter.py -k "allowed_ai_modules or never_imports or scanner"`: 3 passed (only `providers_anthropic.py` imports `anthropic`)
- Wider: `tests/libs/test_dependency_extras.py tests/gateway/test_streaming.py` plus the assistant and retriever-adapter tests: 178 passed (12 integration-marked deselected)
- Mutation check: dropping the `not emitted` retry condition fails 2 resilience tests, so the no-duplicate-text tests are not vacuous.
- Deferred to Phase 12 (AIE2E-01): one real Anthropic call with a throwaway key to confirm the model id and request shape and measure time to first token.

## Known Stubs

None. `UnconfiguredProvider` (the 10-01 stub) is removed.

## Threat Flags

None beyond the plan's register (T-10-12 to T-10-17 covered by tests listed above). No new network endpoints or trust boundaries were added: the Anthropic API boundary is already in the register.

## Open items for the owner

- OD-10-6 (provider policy) and the third-party-processing risk (T-10-13): pending owner acceptance. A BAA and zero-data-retention terms are required before real patient use.
- A-10-3: default model id `claude-opus-5-5` still unverified against the live API.
- Deferred to Phase 12 (AIE2E-01): live Anthropic call.

## Hand-off notes for later plans

- 10-05 should call `ResilientProvider.aclose()` from the app lifespan and wire `ANTHROPIC_API_KEY` from the environment in compose.
- 10-06 should use `build_runtime` and take admission with `bulkhead.admit(user_key)`, releasing the ticket in a `finally`. The graph's `generate` node iterates `provider.stream` without `aclosing`; cancellation during an await is handled (the wrapper's `finally` runs), but an early exit between yields would leave the slot until the generator is finalised, so wrapping the loop in `contextlib.aclosing` is advisable when that node is next edited.

## Self-Check: PASSED

- Created files verified on disk; commits `a58b7ab` and `29f24d1` present in `git log`; all plan verification commands re-run and green.
