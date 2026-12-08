---
phase: 04-knowledge-foundation
plan: 06
subsystem: api
tags: [knowledge, fastapi, gateway, jwks, readiness, settings-split, knw-02, knw-05]
status: complete
requires:
  - phase: 04-knowledge-foundation
    provides: 04-02 pgvector Postgres with knowledge_db and the vector extension; 04-03/04-04 knowledge test helper pattern (no code dependency)
provides:
  - services/knowledge API skeleton (app, config, db session, embedder probe, status and readiness routes)
  - GET /api/knowledge/status behind the gateway, JWKS-verified, any authenticated role
  - GET /ready (unauthenticated, not gateway-routed) with fixed reason tokens
  - PlatformSettings base in libs/config.py so KnowledgeSettings inherits no Patient URL (D-16)
  - knowledge registered in the gateway route table, SERVICE_CLIENTS and HARNESS_SERVICES
affects: [04-05, 04-07, 04-08, 04-09, 04-10, 04-11]
actuals:
  tokens: 11000
  tasks: 2
  commits: 2
plan_head_before: f8a82fcd7d25d0d0a1cbfad740d276a7c4b609cd
plan_head_after: a7fa32cd8c6af9a514d5b0e7fbd070febd9e8b26
tech-stack:
  added: []
  patterns: [PlatformSettings base with SharedSettings adding peer URLs, bounded never-raising dependency probe, fixed-reason-token readiness body]
key-files:
  created:
    - services/knowledge/__init__.py
    - services/knowledge/app.py
    - services/knowledge/config.py
    - services/knowledge/db.py
    - services/knowledge/embedder_probe.py
    - services/knowledge/api/__init__.py
    - services/knowledge/api/status.py
    - tests/knowledge/__init__.py
    - tests/knowledge/test_status.py
  modified:
    - libs/config.py
    - libs/auth/jwks_client.py
    - services/gateway/routing.py
    - tests/conftest.py
    - tests/gateway/test_routing.py
key-decisions:
  - "D-16 settings split: PlatformSettings holds the shared infra plus identity_service_url and jwks_url; SharedSettings(PlatformSettings) keeps the 26 pre-change fields plus knowledge_service_url (27); KnowledgeSettings(PlatformSettings) declares only organization_service_url and provider_service_url"
  - "/health stays database-only; the embedder is reported on the authenticated status route and /ready checks database plus the vector extension"
requirements-partial: [KNW-02, KNW-05]  # skeleton, gateway route and health done here; Alembic baseline and DB isolation tests (04-07) and the post-swap full-suite proof remain
duration: "about 15 min"
completed: 2026-12-08
---

# Phase 4 Plan 06: Knowledge service API skeleton Summary

The `knowledge` service now answers `GET /api/knowledge/status` through the gateway with locally JWKS-verified tokens (401 without a token or with a service token, 200 for admin and patient), reports health (database only) and readiness (database plus the `vector` extension), and inherits no Patient URL because its settings subclass a new `PlatformSettings` base.

## Commits

| Task | Commit | Content |
|------|--------|---------|
| 1 (tracer) | 233128d | `PlatformSettings` split in `libs/config.py`, `JwksClient.from_settings` annotation widened, `KnowledgeSettings`, `get_db`, `probe_embedder`, status route, `create_app`, gateway `ROUTE_TABLE` row, harness and `SERVICE_CLIENTS` registration, status tests |
| 2 | a7fa32c | `GET /ready` (200, 503 `vector_missing`, 503 `database_unreachable`), probe mapping tests, route-table adjacency cases |

## What was built

- **Settings split (D-16):** `PlatformSettings(BaseSettings)` carries the model config, environment, Mongo, Redis, OTLP, `identity_service_url`, Temporal, pool, worker metrics, Kafka, JWKS and internal-HTTP knobs, Redis timeouts and `jwks_url`. `SharedSettings(PlatformSettings)` adds organization, provider, patient, scheduling, visit, billing and analytics URLs plus `knowledge_service_url`; its field set is asserted equal to the 26 pre-change names plus the new one (27), so no existing service changed. `KnowledgeSettings(PlatformSettings)` declares `organization_service_url` and `provider_service_url`, `database_url` (alias `KNOWLEDGE_DATABASE_URL`), `embedder_url`, `embedder_probe_timeout_seconds` (gt 0, le 5) and `client_secret_path`; no field or alias contains "patient".
- **Status route:** `KnowledgeStatus{service, database, vector_extension, embedder}`; database failure (`SQLAlchemyError`, `OSError`, timeout) maps to `database: unreachable` with a null extension; the log line carries states only.
- **Embedder probe:** `probe_embedder` GETs `<base>/health` with a per-call timeout: 200 ok, 503 not_ready, any other status or any `httpx.HTTPError` unreachable; never raises.
- **Readiness:** `GET /ready` on `ops_router`, no auth, `include_in_schema=False`, not routed by the gateway; failure bodies carry a fixed reason token only (no DSN, exception text or version), logs carry the exception class only.
- **App:** copy of the analytics factory with `build_health_router("knowledge", ...)` (database-only), JWKS resolver, tracing, metrics. Importing it pulls in neither pgvector nor fastembed (asserted).

## Deviations from Plan

**1. [Rule 3 - Blocking] Exact-table row in `tests/gateway/test_routing.py` moved into Task 1**
- **Found during:** Task 1 (adding the gateway row breaks the exact route-table assertion)
- **Fix:** added the one `/api/knowledge` row to the table dict in the Task 1 commit so that commit stays green; the adjacency path cases stayed in Task 2 as planned.
- **Commit:** 233128d

No other deviations. Task 2 followed the red-then-green order (4 readiness tests failed with 404 before the route existed).

## Verification

- Task 1 verify command: 49 passed (status, shared-settings, service-isolation, config, db-client-hardening, postgres-registry) and the import/settings assertion script printed `import and settings ok`.
- Task 2 verify command: `tests/knowledge/test_status.py tests/gateway/test_routing.py` 81 passed (5 readiness tests, 8 probe tests).
- Broader: `tests/infra tests/libs tests/gateway tests/knowledge tests/analytics/test_api.py` 444 passed. Under `OTEL_SDK_DISABLED=true` (the plan's command prefix) four pre-existing trace-header and log-correlation tests in `tests/libs` fail because they need the SDK enabled; the three files holding them (`test_internal_client.py`, `test_observability.py`, `test_service_client.py`) pass 55 of 55 without the variable. Not caused by this plan.
- Tests ran in the in-process mesh harness against the live Postgres, Redis and Mongo containers; the knowledge container and gateway route in Compose are 04-09/04-10. `ruff` is not installed in the venv, so no lint run.

## Semgrep status

Command: `semgrep --config auto services/knowledge services/gateway libs/config.py libs/auth/jwks_client.py`. Status: **Passed for changed files**. `services/knowledge`, `libs/config.py`, `libs/auth/jwks_client.py`: 9 files, 0 findings. `services/gateway`: one pre-existing `missing-user` finding on `services/gateway/Dockerfile`, a file this plan did not touch; not fixed (out of scope).

## Requirements

None marked complete. KNW-02 also needs the Alembic baseline and the "no other service can connect to knowledge_db" proof (04-07); KNW-05 needs the full suite green after the image swap and new containers (later plans). Both are recorded as partial.

## Threat model

T-04-27 (spoofing) mitigated: 401 without a token and with a service token, tested. T-04-28 (disclosure) mitigated: fixed enum fields, fixed reason tokens, a leak test with a DSN-bearing exception. T-04-31 (DoS) mitigated: `/health` is database-only, probe bounded and non-raising. T-04-46 accepted: `/ready` is unauthenticated and not gateway-routed (asserted 404 through the gateway). No new surface beyond the register.

## Known Stubs

None.

## Self-Check: PASSED

All created files exist; commits 233128d and a7fa32c found.
