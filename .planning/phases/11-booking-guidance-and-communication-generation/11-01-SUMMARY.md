---
phase: 11-booking-guidance-and-communication-generation
plan: 01
subsystem: assistant
tags: [read-only, live-reads, httpx, booking-02, static-guard, sse, settings]

requires:
  - phase: 10-assistant-core-and-streaming
    provides: chat route, graph, bulkhead, SSE stream, hygiene scans (10-01 to 10-06)
provides:
  - live_reads.py, the only assistant module that can reach Part A, GET-only over a three-path allow-list with the caller's own token
  - every Phase 11 setting with bounds and cross-field validators
  - shared `_stream` helper in app.py and a `reader` key in the chat state
  - static BOOK-02 guard (import, verb, path-token, URL scans with positive controls)
  - live-read stream bounds pinned under the gateway idle and maximum bounds
  - public graph helpers for the Wave 2 plans
affects: [11-02, 11-03, 11-04, 11-05, 11-06, phase-12]

phase_start_commit: e3ef9c5d7d50fa75272941521d91e30cd27a0d79
plan_head_before: e3ef9c5d7d50fa75272941521d91e30cd27a0d79
plan_head_after: 8b1af856034b330b0d7d7143fbcec03d57a49f0b

actuals:
  tokens: 12900
  tasks: 3
  commits: 3

tech-stack:
  added: []
  patterns:
    - "one GET-only door: exact-match path allow-list checked before any I/O, base URL from settings, redirects not followed, no retry"
    - "failures raised outside the except handler so no lower exception is the cause or the context"
    - "the bearer token is a SecretStr excluded from repr and travels only as the Authorization header"
    - "static scans take (source, filename) so positive controls run on snippets; PATH_TOKENS_BY_FILE is the one table later plans amend"

key-files:
  created:
    - services/knowledge/assistant/live_reads.py
    - tests/knowledge/assistant/test_live_reads.py
    - tests/knowledge/assistant/test_readonly_guard.py
  modified:
    - services/knowledge/assistant/config.py
    - services/knowledge/assistant/app.py
    - services/knowledge/assistant/graph.py
    - tests/knowledge/assistant/conftest.py
    - tests/gateway/test_streaming.py

key-decisions:
  - "OD-11-1 (owner, deferred): Phase 10 review findings not touched; admission still runs before the graph and the assistant.chat span is still created inside _event_stream"
  - "OD-11-2 (owner): live reads use the caller's own token against direct internal URLs, never the gateway, never /internal/*"
  - "OD-11-3 (owner): Part A's on-demand slot generation behind GET /api/slots is accepted; stated in the live_reads and guard docstrings, no opt-out parameter"
  - "OD-11-11 (proposed default): no new log keyword, span key or stat key; the failure log uses only resource and code"

patterns-established:
  - "Phase 11 modules import graph helpers (error_payload, stats_payload, retrieval_error, citation_of, context_chunk_of) instead of copying them"
  - "every assistant route ends in app._stream(request, user, graph, state), which owns admission and the SSE response"

requirements-completed: []

duration: 35min
completed: 2026-12-15
status: complete
---

# Phase 11 Plan 01: Read-only live-read door and static BOOK-02 guard Summary

**GET-only `LiveReader` bound to the caller's own bearer token over a three-path allow-list, wired into the chat route, with a standing static guard that fails if any assistant module can write to Part A.**

Phase-start commit (needed by 11-06): `e3ef9c5d7d50fa75272941521d91e30cd27a0d79`. This plan's `plan_head_before` is the same commit; `plan_head_after` is `8b1af856034b330b0d7d7143fbcec03d57a49f0b`.

## Performance

- **Duration:** about 35 min
- **Completed:** 2026-12-15
- **Tasks:** 3 of 3 (Task 1 tracer, Task 2 and 3 TDD-style)
- **Files:** 3 created, 5 modified (1174 lines added, 37 removed)

## Accomplishments

- A chat request now reaches a live `GET /api/slots` with the caller's own token through the real route and a recording Part A stand-in (`RecordingTransport`); the token is only in the Authorization header and never in the stream, URL, repr, exception or log.
- Four fixed failure codes (`live_timeout`, `live_denied`, `live_unavailable`, `live_malformed`); no retry, no followed redirect, no body or token in any message; exactly one `assistant.live_read.failed` log event with only `resource` and `code`.
- The static guard covers the 12 current modules and every future one; each scan has positive controls; `ALLOWED_PATHS` is pinned.
- The live-read time bounds are pinned under the gateway idle (first-byte gap 11 s with a live read, provider gap 30.5 s, gateway idle bound above both) and maximum bounds; the combined availability-plus-preparation worst total is 76 s of the 90 s stream cap.
- Phase 10 behaviour unchanged: 711 tests pass across tests/knowledge/assistant, tests/gateway and the named neighbours.

## Settings added (config.py)

| Name | Default | Bounds |
|------|---------|--------|
| scheduling_service_url | http://scheduling:8000 | no alias (platform field name, re-declared) |
| analytics_service_url | http://analytics:8000 | no alias (platform field name, re-declared) |
| live_read_timeout_seconds | 4.0 | 0.5..10 |
| live_read_total_seconds | 6.0 | 1..15 |
| live_read_max_bytes | 262144 | 4096..1048576 |
| booking_retrieval_k | 10 | 1..50 |
| booking_max_providers | 3 | 1..5 |
| booking_slots_per_provider | 5 | 1..10 |
| booking_window_max_days | 7 | 1..7 |
| booking_horizon_days | 14 | 1..28 |
| draft_max_facts | 4 | 1..8 |
| draft_max_output_tokens | 400 | 64..1000 |
| draft_topic_max_chars | 200 | 20..500 |
| report_window_max_days | 31 | 1..31 |
| report_default_window_days | 7 | 1..31 |
| report_max_output_tokens | 300 | 64..800 |

Every bounded knob has an `ASSISTANT_*` alias (e.g. `ASSISTANT_LIVE_READ_TOTAL_SECONDS`). Validators: live timeout not above live total; `booking_retrieval_k` not above `search_k_max`; `booking_window_max_days` not above `booking_horizon_days`; `report_default_window_days` not above `report_window_max_days`.

## Exact ALLOWED_PATHS

```python
{
    "/api/slots": "scheduling",
    "/api/analytics/summary": "analytics",
    "/api/analytics/timeseries": "analytics",
}
```

Resource labels for the failure log: `slots`, `analytics_summary`, `analytics_timeseries`.

## Forbidden-import list (test_readonly_guard.py)

httpx, requests, aiohttp, urllib3, urllib.request, http.client, socket, libs.http, libs.internal_client, libs.service_client, services.knowledge.catalog_client, celery, kombu, confluent_kafka, kafka, aiokafka, temporalio, libs.temporal, libs.temporal_policies, libs.events, libs.audit, libs.db, pymongo, motor, redis, smtplib, aiosmtplib, email, and any `services.<name>` other than `services.knowledge`. The single exception is `live_reads.py`, which may import `httpx` and `libs.http`. Relative imports are resolved.

## Per-file path-token table (`PATH_TOKENS_BY_FILE`)

| File | Allowed `/api/...` or `/internal/...` tokens |
|------|-----------------------------------------------|
| live_reads.py | /api/slots, /api/analytics/summary, /api/analytics/timeseries |
| app.py | /api/assistant |
| every other file | none |

URL literals (`http://`, `https://`) are allowed only in config.py, only as `http://scheduling:8000` and `http://analytics:8000`. Later plans may add a per-file display token only by amending this table in the same commit.

## Renamed graph helpers (graph.py, now public and in `__all__`)

| Was | Now |
|-----|-----|
| `_error` | `error_payload(code, retryable)` |
| `_stats` | `stats_payload(**counts)` |
| `_retrieval_error` | `retrieval_error(exc)` |
| `_citation` | `citation_of(n, document)` |
| `_context_chunk` | `context_chunk_of(n, document)` |

Signatures and behaviour are unchanged. `AssistantState` also declares `reader: Any`, otherwise LangGraph would drop the key from the input state.

## Task Commits

1. **Task 1 (tracer): one live read end to end** - `7fe5115` (feat)
2. **Task 2: LiveReader failure semantics, redaction, settings bounds** - `e170725` (feat)
3. **Task 3: static BOOK-02 guard, stream bounds, public graph helpers** - `8b1af85` (test)

The final docs commit (SUMMARY, STATE, ROADMAP) follows these.

## Decisions Made

- The tracer feedback gate ran in non-blocking form: the verify command was re-run after the tracer commit and passed (83 tests), so expansion continued.
- `reader_for` builds the reader before admission, as the plan specified. It performs no I/O (it only fetches the injected or default client), so WR-01's order is unchanged in effect.
- `raw_token` in a request body is rejected by `extra="forbid"` (422), and a test proves the reader holds the verified token only.
- BOOK-02 is not marked complete in REQUIREMENTS.md: this plan delivers the static and runtime halves, and the plan itself says the cross-route behavioural half follows in 11-05.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Lower exception leaked as `__context__` of the fixed error**
- **Found during:** Task 2 (redaction test over exception causes and contexts)
- **Issue:** `raise LiveDataUnavailable(...) from None` inside the `except` block suppresses display but still sets `__context__` to the transport exception, whose message may hold lower-level text.
- **Fix:** the handler only records a code; `LiveDataUnavailable` is raised after the `try` block, so the lower exception is neither cause nor context. The JSON parse failure is handled the same way.
- **Files modified:** services/knowledge/assistant/live_reads.py
- **Commit:** e170725

**2. [Rule 3 - Blocking] `reader` missing from `AssistantState`**
- **Found during:** Task 3 (wiring for the real graph)
- **Issue:** LangGraph drops input keys that the state TypedDict does not declare, so the real graph would never see `state["reader"]`. The tracer used a probe graph and did not exercise this.
- **Fix:** added `reader: Any` to `AssistantState`.
- **Files modified:** services/knowledge/assistant/graph.py
- **Commit:** 8b1af85

No Rule 4 items. The plan listed `scheduling_service_url` and `analytics_service_url` as new fields; `libs/config.py` already declares both with the same defaults, so config.py re-declares them explicitly (same names, same defaults) as the plan said, which is harmless and keeps the URL scan's expectation (the two defaults live in config.py) true.

## Carried-over, not in scope (owner instruction; visible on purpose)

The Phase 10 review findings stay open (10-REVIEW-DISPOSITION.md): CR-01 emergency phrasings missed; WR-01 admission before the guard; WR-02 `do i have` false positive; WR-03 undeclared `httpx2`; WR-04 chat output not filtered for links (the new draft and report routes get their own link filter, chat does not); WR-05 no `ANTHROPIC_LOG=debug` guard; WR-06 key reaches every `env_file` service; WR-07 limiter fails open for the assistant group; IN-01..IN-05. No plan of Phase 11 fixes them. The new routes reuse the same route machinery, so they inherit WR-01, IN-01 and IN-02 as they stand.

## Known Stubs

None. No placeholder data reaches any user-facing path; the reader is wired but nothing in Phase 10's graph calls it yet (11-02 onward add the callers), which is intentional and recorded in the plan.

## Threat Flags

None. The one new outbound surface (assistant to Part A reads) is the plan's own T-11-01 to T-11-05 and is mitigated as registered. One note for the record: the `httpx` library's own INFO logger prints the request URL (provider id and time window query values, never the token) to stdout when the standard `logging` level admits it. That is existing library behaviour, carries no token or PHI, and is left as is.

## Verification

- `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/assistant tests/gateway tests/knowledge/test_no_patient_client.py tests/knowledge/search/test_retriever_adapter.py tests/knowledge/test_metric_labels.py tests/libs/test_dependency_extras.py -q -m "not integration"`: 711 passed, 37 deselected.
- No failure appeared, so no comparison against `11-TEST-BASELINE.txt` was needed. The full-suite run belongs to 11-05.
- Semgrep: not run in this plan (no scanner configured in the repo's task commands); the static guard is the BOOK-02 control.

## Self-Check: PASSED

- FOUND: services/knowledge/assistant/live_reads.py, tests/knowledge/assistant/test_live_reads.py, tests/knowledge/assistant/test_readonly_guard.py
- FOUND commits: 7fe5115, e170725, 8b1af85
