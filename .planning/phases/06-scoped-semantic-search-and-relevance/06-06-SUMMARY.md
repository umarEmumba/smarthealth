---
phase: 06-scoped-semantic-search-and-relevance
plan: 06
subsystem: api
tags: [body-limit, request-validation, error-mapping, fastapi, middleware, semantic-search]
status: complete

requires:
  - phase: 06-scoped-semantic-search-and-relevance
    provides: "06-01 search route, settings, error mapping and test seam; 06-05 service instrumentation"
provides:
  - "libs/body_limit.py: BodyLimitMiddleware(app, *, max_bytes: Callable[[], int]) and TOO_LARGE_BODY, shared by embedder and knowledge"
  - "knowledge app: 8 KiB body cap (declared and streamed) in the service itself, plus a RequestValidationError handler returning loc, msg, type only"
  - "tests/knowledge/search/test_search_bounds.py: 15 RET-05 proofs (413, 422 without echo, 503 never empty, query_too_long, database failure)"
affects: [06-07, 06-08, 06-09, 06-10]

actuals:
  tokens: 4200
  tasks: 2
  commits: 2
plan_head_before: 369bda777fd01ed615ae71e8752882ea92d8fb03
plan_head_after: 97a5c4ed19c983c2623e5d27fc8886f2cd277c21
commits: 2

tech-stack:
  added: []
  patterns:
    - "one shared body-cap middleware with max_bytes read per request, registered with a lambda over the service settings"
    - "validation errors reduced to loc, msg and type so a patient query never comes back in an error"

key-files:
  created:
    - libs/body_limit.py
    - tests/knowledge/search/test_search_bounds.py
  modified:
    - services/embedder/app.py
    - services/knowledge/app.py

key-decisions:
  - "Body cap applies app-wide on the knowledge service (A19): no other knowledge route takes a body, and the gateway passes the 413 through unchanged"
  - "max_bytes is a zero-argument callable (A20), preserving the embedder's read-at-call-time behaviour"
  - "The contingent fix targets services/knowledge/api/search.py and services/knowledge/search/service.py needed no change: the 06-01/06-05 error mapping already satisfied every test"

patterns-established:
  - "Failure-path tests assert the fixed body, the Retry-After header, the canary absent from the response, and the embedder call count unchanged where the request should never reach it"

requirements-completed: [RET-05, RET-01]

duration: 20min
completed: 2026-12-12
---

# Phase 6 Plan 06: Search request bounds and failure mapping Summary

**The knowledge service now refuses an oversized search body itself (413, declared or streamed, also through the gateway that has no cap) using the embedder's middleware lifted into `libs/`, answers bad queries and parameters with a 422 that never echoes the input, and maps every embedder or database failure to a fixed 503 with Retry-After.**

## Accomplishments

- `libs/body_limit.py` holds the single body-cap implementation (declared Content-Length refused before reading, chunked bodies counted, FastAPI's 400 rewritten to 413). The embedder's local copy and `_BodyTooLarge` are gone; its four 413/422 API tests stay green.
- `services/knowledge/app.py` registers the middleware with `settings.search_max_body_bytes` and a `RequestValidationError` handler copied from the embedder's pattern.
- `test_search_bounds.py` proves: declared oversize 413 through the gateway (embedder not called, canary absent), streamed 413, valid small request 200, overlong query / blank / k=0 / k above max / extra field / malformed body clinic_id as 422 with only `loc`, `msg`, `type` and no canary, four embedder failure classes as 503 + Retry-After (never 200), truncated query as 422 `query_too_long`, and a database failure as 503 with no DSN host or password in the body.

## Task Commits

1. Task 1 (tracer): shared BodyLimitMiddleware, both apps, gateway 413 test - `dcb8253`
2. Task 2: no-echo 422 handler and failure-path proofs - `97a5c4e`

Tracer gate: the Task 1 verify command (bounds + embedder API tests) was re-run end to end after the lift and passed (28 passed) before Task 2 expanded.

## Verification

- `tests/knowledge/search/test_search_bounds.py tests/embedder/test_api.py tests/embedder/test_compose_limits.py`: 54 passed
- `tests/knowledge/search/test_search_bounds.py tests/knowledge/test_status.py`: 33 passed
- whole `tests/knowledge/search` directory: 89 passed

## Deviations from Plan

None - plan executed as written. The contingent edits to `api/search.py` and `search/service.py` were not needed.

## Deferred Issues

- Out of scope, pre-existing: when five test files are passed in one pytest invocation in the order `search_bounds, embedder/test_api, embedder/test_compose_limits, knowledge/test_status, knowledge/search/test_search_api`, the 06-01 `seeded_search`/`search_app` fixtures are reported "not found" for `test_search_api.py`. Every subset of those files, and the whole `tests/knowledge/search` directory, passes. This is a conftest-discovery quirk with cross-directory argument ordering, not caused by this plan.

## Known Stubs

None.

## Threat Flags

None. No new endpoints, auth paths or schema; the plan only tightens the request boundary (T-6-21 to T-6-24 mitigated and tested).

## Self-Check: PASSED

- libs/body_limit.py, tests/knowledge/search/test_search_bounds.py: present
- commits dcb8253, 97a5c4e: present
