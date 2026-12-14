---
phase: 10-assistant-core-and-streaming
plan: 02
subsystem: gateway
tags: [gateway, sse, streaming, rate-limit, httpx, asgi]

requires:
  - phase: 10-assistant-core-and-streaming
    provides: assistant app with POST /api/assistant/chat over SSE (10-01), tests/asgi_stream.py, assistant test helpers
provides:
  - /api/assistant route and assistant_service_url setting
  - forward_stream, a frame-by-frame SSE relay with idle and maximum bounds and a terminal-event guarantee
  - assistant per-IP rate group (30 per minute) and limit_for_group
  - bounds-consistency test pinning the assistant timeouts under the gateway bounds
affects: [10-03, 10-05, 10-06, phase-12]

actuals:
  tokens: 12400
  tasks: 3
  commits: 3

plan_head_before: f233bd5e23827e77197294d0048d2db751303fbd
plan_head_after: 8611266b532aa5770613b1619364447b371fa063

tech-stack:
  added: []
  patterns:
    - "streaming relay: StreamingResponse over an async generator that waits for each chunk with asyncio.timeout bounded by min(idle, time left), so bounds are unit-testable with a mock transport"
    - "terminal marker search on the previous 16 bytes joined to each chunk, anchored at a line start so token text cannot fake a terminal event"
    - "upstream closed in a finally under anyio.CancelScope(shield=True), because a client-disconnect cancellation is level-triggered"

key-files:
  created:
    - tests/gateway/test_streaming.py
    - tests/knowledge/assistant/test_through_gateway.py
  modified:
    - libs/config.py
    - services/gateway/routing.py
    - services/gateway/config.py
    - services/gateway/ratelimit.py
    - services/gateway/proxy.py
    - services/gateway/app.py
    - tests/gateway/test_routing.py
    - tests/gateway/test_ratelimit.py

key-decisions:
  - "OD-10-7 gateway part (pending owner acceptance): one streaming route (exact POST /api/assistant/chat), one fixed error frame as the only exception to unchanged relay, idle 45 s and maximum 120 s enforced in the relay"
  - "OD-10-7 rate group (pending owner acceptance): assistant per-client-IP group, 30 per minute, fail-open on Redis outage kept visible"
  - "A-10-6 (pending owner acceptance): assistant worst-case silent gap 35.5 s under the gateway idle 45 s, assistant stream cap 90 s under the gateway maximum 120 s; pinned by a test"

requirements-completed: [ASST-01]

duration: about 15 min
completed: 2026-12-14
status: complete

coverage:
  - id: D1
    description: "Gateway routes /api/assistant to the assistant service; only the exact pair POST /api/assistant/chat is a streaming route; no /internal prefix; segment-boundary matching holds"
    requirement: ASST-01
    verification:
      - kind: unit
        ref: "tests/gateway/test_routing.py#test_only_the_assistant_chat_post_is_a_streaming_route"
        status: pass
      - kind: unit
        ref: "tests/gateway/test_routing.py#test_route_table_maps_owners_and_has_no_internal_prefix"
        status: pass
    human_judgment: false
  - id: D2
    description: "SSE frames reach the client as the upstream sends them; relayed bytes equal the upstream bytes on a normal end"
    requirement: ASST-01
    verification:
      - kind: unit
        ref: "tests/gateway/test_streaming.py#test_first_frame_arrives_while_the_upstream_is_still_blocked"
        status: pass
    human_judgment: false
  - id: D3
    description: "A non-200 or non-event-stream upstream answer is relayed buffered with its status, body and headers, and the upstream is closed"
    requirement: ASST-01
    verification:
      - kind: unit
        ref: "tests/gateway/test_streaming.py#test_a_non_stream_upstream_answer_is_relayed_buffered"
        status: pass
    human_judgment: false
  - id: D4
    description: "Every relayed stream ends with exactly one terminal event: interrupted, idle and maximum failures each append one fixed frame; a stream that already ended with final or error gets nothing added; a split marker is detected; token text cannot fake a terminal event"
    requirement: ASST-01
    verification:
      - kind: unit
        ref: "tests/gateway/test_streaming.py#test_a_transport_error_after_one_frame_appends_one_interrupted_frame"
        status: pass
      - kind: unit
        ref: "tests/gateway/test_streaming.py#test_a_stalled_upstream_is_ended_with_an_idle_frame_and_closed"
        status: pass
      - kind: unit
        ref: "tests/gateway/test_streaming.py#test_a_trickling_upstream_is_ended_at_the_maximum_with_a_timeout_frame"
        status: pass
      - kind: unit
        ref: "tests/gateway/test_streaming.py#test_a_terminal_marker_split_across_two_chunks_is_detected"
        status: pass
    human_judgment: false
  - id: D5
    description: "A client disconnect closes the upstream stream within one second"
    requirement: ASST-01
    verification:
      - kind: unit
        ref: "tests/gateway/test_streaming.py#test_a_client_disconnect_closes_the_upstream_stream_promptly"
        status: pass
    human_judgment: false
  - id: D6
    description: "Assistant has its own per-IP rate group and budget (GATEWAY_RATE_LIMIT_ASSISTANT_PER_MINUTE, default 30)"
    requirement: ASST-01
    verification:
      - kind: unit
        ref: "tests/gateway/test_ratelimit.py#test_rate_limit_group"
        status: pass
      - kind: unit
        ref: "tests/gateway/test_ratelimit.py#test_limit_for_group"
        status: pass
    human_judgment: false
  - id: D7
    description: "No gateway start-up dependency on the assistant; connect failure and timeout give the fixed 503 and 504 on /api/assistant only"
    requirement: ASST-01
    verification:
      - kind: unit
        ref: "tests/gateway/test_streaming.py#test_the_gateway_has_no_start_up_dependency_on_the_assistant"
        status: pass
      - kind: unit
        ref: "tests/gateway/test_streaming.py#test_a_connect_error_gives_the_fixed_503"
        status: pass
    human_judgment: false
  - id: D8
    description: "Assistant worst-case silent gap (35.5 s) is under the gateway idle bound (45 s) and the assistant stream cap (90 s) under the gateway maximum (120 s)"
    requirement: ASST-01
    verification:
      - kind: unit
        ref: "tests/gateway/test_streaming.py#test_the_assistant_bounds_sit_under_the_gateway_bounds"
        status: pass
    human_judgment: false
  - id: D9
    description: "The 10-01 tracer path through the real gateway app and real assistant app: identical events, 401 JSON not a stream, token then one error"
    requirement: ASST-01
    verification:
      - kind: integration
        ref: "tests/knowledge/assistant/test_through_gateway.py#test_the_chat_stream_through_the_gateway_equals_the_direct_stream"
        status: pass
      - kind: integration
        ref: "tests/knowledge/assistant/test_through_gateway.py#test_a_request_without_a_token_is_a_401_json_not_a_stream"
        status: pass
      - kind: integration
        ref: "tests/knowledge/assistant/test_through_gateway.py#test_a_provider_failure_after_one_token_arrives_as_token_then_one_error"
        status: pass
    human_judgment: false
  - id: D10
    description: "Frames flush one at a time through the running gateway (curl -N) and a measured time to first byte"
    verification: []
    human_judgment: true
    rationale: "Deferred to Phase 12 (AIE2E-01) by LD-4; no container in this plan"
---

# Phase 10 Plan 02: Gateway Streaming Relay Summary

**The gateway now relays exactly `POST /api/assistant/chat` frame by frame with idle (45 s) and maximum (120 s) bounds, a one-frame terminal-event guarantee and upstream close on every exit, behind its own 30-per-minute per-IP assistant rate group; every other route is untouched.**

## Performance

- **Duration:** about 15 min
- **Completed:** 2026-12-14T16:41:00Z
- **Tasks:** 3 of 3
- **Files modified:** 10 (2 created, 8 modified)

## Accomplishments

- `/api/assistant` routes to `assistant_service_url` (default `http://assistant:8000`); `STREAMING_ROUTES` holds the single pair `("POST", "/api/assistant/chat")`, matched exactly (no trailing slash, other methods and paths stay buffered). No `/internal` prefix.
- `forward_stream` in `services/gateway/proxy.py`: builds the upstream request with the same URL builder and `_forward_headers` as `forward`, sends with `stream=True`, maps connect failure and timeout to the existing fixed 503 and 504 bodies, relays a 200 `text/event-stream` as a `StreamingResponse` (adds `cache-control: no-cache` and `x-accel-buffering: no` only when absent), and returns any other upstream answer as a normal buffered response using the same header filtering (extracted into `_copy_upstream_headers`, `forward` behaviour unchanged).
- `_relay` guarantees one terminal event. Each chunk wait is `asyncio.timeout(min(idle, time left))` so the bounds do not depend on httpx read timeouts. Failure codes: `upstream_interrupted` (transport error or clean end without `final`/`error`), `upstream_idle`, `stream_timeout`. A failure after a terminal event adds nothing. The upstream is closed in a `finally` under `anyio.CancelScope(shield=True)`.
- `rate_limit_group` returns `assistant` for `/api/assistant` and below; `limit_for_group` replaces the inline two-way choice in `gateway_entry`; setting `gateway_rate_limit_assistant_per_minute` (30).
- A-10-6 pinned: the test computes the assistant worst-case silent gap from the settings classes (2 + 3 + 2 x 15 + 0.5 = 35.5 s) and compares it with the gateway idle bound; likewise the 90 s stream cap against the 120 s maximum.

## Task Commits

1. **Task 1: route, settings and bounds** - `bd81b2a` (feat)
2. **Task 2: assistant rate group and limit selection** - `f807e75` (feat)
3. **Task 3: streaming relay and through-the-gateway test** - `8611266` (feat)

**Plan metadata:** the docs commit following this summary.

## Files Created/Modified

- `libs/config.py` - `assistant_service_url`
- `services/gateway/routing.py` - assistant route, `STREAMING_ROUTES`, `is_streaming_route`
- `services/gateway/config.py` - stream idle, stream maximum and assistant rate knobs
- `services/gateway/ratelimit.py` - assistant group, `limit_for_group`
- `services/gateway/proxy.py` - `forward_stream`, `_relay`, shared header helper, docstring updated
- `services/gateway/app.py` - branch to `forward_stream` for streaming routes, `limit_for_group`
- `tests/gateway/test_routing.py`, `tests/gateway/test_ratelimit.py` - extended pins and cases
- `tests/gateway/test_streaming.py` - 30 tests: incremental delivery, headers, non-stream replies, terminal guarantee, bounds, disconnect, unchanged routes, header and trace hygiene, pre-header failures, bounds consistency
- `tests/knowledge/assistant/test_through_gateway.py` - the tracer path through the real gateway app

## Decisions Made

- OD-10-7 (gateway part), OD-10-7 (rate group) and A-10-6 are written in the plan and are **pending owner acceptance** (planner resolutions).
- The terminal marker is anchored at a line start (`\nevent: final`, `\nevent: error`, with the stream start counted as a line start) rather than a bare `event: final` substring. This keeps the plan's behaviour (16-byte join, split marker detected) and stops a token whose text mentions `event: final` from suppressing the error frame; a test covers it.
- The fixed error frame uses the compact JSON the assistant itself emits: `event: error` / `data: {"code":"<code>","retryable":true}`.

## Deviations from Plan

None - plan executed exactly as written. Additions inside the plan's intent: the line-start anchoring above, no second terminal frame when a failure follows an already-seen terminal event, mapping `httpx.TimeoutException` raised by a real read timeout to `upstream_idle` (or `stream_timeout` once the deadline has passed), and a static test that the gateway's block in `infra/docker-compose.yml` never mentions the assistant (trivially true until the assistant container exists in 10-05, then it guards the no-`depends_on` rule).

## Issues Encountered

- With `OTEL_SDK_DISABLED=true` the SDK `TracerProvider` is a no-op, so a trace-header test would fail (the same quirk 10-01 recorded for two `tests/libs` tests). The new header test sets `OTEL_SDK_DISABLED=false` through `monkeypatch` before building its provider, so it passes with and without the variable.
- A relay generator that is never started (client gone before the first iteration) would not run its `finally`; Starlette always starts iterating right after the response head, so this is left as is. The upstream stream is then closed when garbage-collected.
- If the upstream dies in the middle of a frame, the appended error frame follows the partial bytes without a separating blank line (the plan forbids any other added byte).

## Verification Results

- `tests/gateway/test_streaming.py tests/gateway/test_routing.py tests/knowledge/assistant/test_through_gateway.py tests/knowledge/assistant/test_tracer.py` (OTEL_SDK_DISABLED=true): 111 passed
- `tests/gateway/test_ratelimit.py -k "group or limit_for or constants"`: 12 passed (the whole module, with real Redis, 20 passed)
- `tests/gateway/test_metrics_listener.py tests/libs/test_config.py`: 10 passed
- `tests/gateway tests/knowledge/assistant` without the env var: 136 passed
- `tests/libs tests/knowledge/test_no_patient_client.py` not integration, not e2e: 190 passed
- Deferred to Phase 12 (AIE2E-01): `curl -N` through the running gateway and a measured time to first byte.

## Known Stubs

None in this plan. (`UnconfiguredProvider` from 10-01 is still the stand-in until 10-03.)

## Threat Flags

None beyond the plan's register. New surface: the `/api/assistant` route and the streaming relay are covered by T-10-06 (bounds, close on every exit, per-IP group), T-10-07 (no bytes logged), T-10-08 (exact method and path pair), T-10-09 (forwarding and trace headers rewritten) and T-10-11 (no start-up dependency, per-request resolution).

## Open items for the owner

- OD-10-7 (gateway and rate group parts) and A-10-6: pending owner acceptance.
- Deferred to Phase 12 (AIE2E-01): live flush check through the running gateway.

## Next Phase Readiness

Ready for 10-03 onward: the gateway carries the assistant stream and refuses to leave a stream without a terminal event.

## Self-Check: PASSED

- Created files verified on disk; commits `bd81b2a`, `f807e75` and `8611266` present in `git log`; all plan verification commands re-run and green.
