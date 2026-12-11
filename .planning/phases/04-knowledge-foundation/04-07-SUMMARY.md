---
phase: 04-knowledge-foundation
plan: 07
subsystem: knowledge
tags: [knowledge, alembic, pgvector, isolation, architecture-test, docker, knw-02, knw-04, knw-05]
status: complete
requires:
  - phase: 04-knowledge-foundation
    provides: 04-02 knowledge_db, knowledge_svc role and the vector extension; 04-05 knowledge extra (pgvector 0.5.1, owner-approved) and the embedder; 04-06 knowledge package and PlatformSettings split
provides:
  - services/knowledge/repository (KnowledgeBase, no tables) and services/knowledge/migrations (alembic.ini, env.py, script.py.mako, revision knowledge_0001)
  - knowledge_0001 baseline applied to the live knowledge_db by knowledge_svc, idempotent, alembic_version the only table
  - tests/libs/test_service_isolation.py covers knowledge in both directions (own role in, every other role out) and the embedder in the cross-service import scan
  - tests/knowledge/test_no_patient_client.py: AST scanner and KnowledgeSettings field check, each with a positive control
  - services/knowledge/Dockerfile and image smarthealth-knowledge:phase4 (non-root uid 10001, .[knowledge], shared CMD contract)
affects: [04-08, 04-09, 04-10, 04-11]
actuals:
  tokens: 14000
  tasks: 3
  commits: 3
plan_head_before: 55563348291021ba8a7a82f95823389f427b6325
plan_head_after: fba3a07332d9c6f2faac129b9728e70fe2e898f0
tech-stack:
  added: []
  patterns: [version-marker-only Alembic baseline that verifies a superuser-provisioned extension, scanner-plus-positive-control architecture tests, settings model_fields check that includes inherited fields]
key-files:
  created:
    - services/knowledge/repository/__init__.py
    - services/knowledge/repository/models.py
    - services/knowledge/migrations/alembic.ini
    - services/knowledge/migrations/env.py
    - services/knowledge/migrations/script.py.mako
    - services/knowledge/migrations/versions/knowledge_0001_baseline.py
    - services/knowledge/Dockerfile
    - tests/knowledge/test_migrations.py
    - tests/knowledge/test_no_patient_client.py
  modified:
    - tests/libs/test_service_isolation.py
key-decisions:
  - "knowledge_0001 creates no table and never creates or alters an extension (D-04, D-11); online it selects from pg_extension and raises a RuntimeError naming the db-init job when vector is absent; offline mode returns before touching a bind"
  - "The no-Patient scanner uses its own absolute-import collector instead of the isolation suite's _imported_modules, because that helper resolves paths against the repository root and the synthetic-package test lives under tmp_path"
  - "The all-settings walk in test_database_url_is_service_prefixed is rooted at PlatformSettings, so KnowledgeSettings (no longer a SharedSettings subclass) and GatewaySettings stay inside the service-prefixed database URL check"
requirements-partial: [KNW-02, KNW-04, KNW-05]  # see Requirements: none marked complete
duration: "about 20 min"
completed: 2026-12-08
---

# Phase 4 Plan 07: Knowledge database ownership, isolation tests and image Summary

The knowledge service now owns `knowledge_db` through its own Alembic tree under `knowledge_svc` (a one-revision marker that only verifies the `vector` extension), isolation is proven in both directions, a test fails if the package gains a Patient client or a Patient URL setting, and the knowledge image builds under the shared gunicorn/multiprocess CMD contract as a non-root user.

## Commits

| Task | Commit | Content |
|------|--------|---------|
| 1 (tracer) | 8e53b89 | `KnowledgeBase`, Alembic tree copied from analytics with the base and settings swapped, revision `knowledge_0001`, four migration tests |
| 2 | 2950e34 | `OWNED_TABLES["knowledge"] = set()`, `KnowledgeBase`/`KnowledgeSettings`/`embedder` registered, walk re-rooted at `PlatformSettings`, no-Patient scanner and settings check with positive controls |
| 3 | fba3a07 | Knowledge Dockerfile, image `smarthealth-knowledge:phase4` built once |

## What was built

- **Baseline (D-04, D-11):** `knowledge_0001` has `down_revision None`, creates no table and no extension; `upgrade` returns in offline mode, otherwise `SELECT 1 FROM pg_extension WHERE extname = 'vector'` and `RuntimeError("extension 'vector' is missing: run the db-init job (superuser) first")` when absent. `downgrade` is a no-op. `grep -rni "create extension" services/knowledge` prints nothing.
- **Isolation (KNW-02, T-04-30):** `test_database_roles_are_isolated[knowledge]` passes: `knowledge_svc` connects to `knowledge_db` and is refused with "permission denied" on the eight other databases, and each of the eight other roles is refused on `knowledge_db` (the existing parametrization loops over `OWNED_TABLES`, which now includes knowledge).
- **No Patient client (KNW-04, D-16, T-04-29):** `scan_patient_references` reports the identifier `patient_service_url`, `/internal/patients` and `/api/patients` strings, class names containing "Patient" and imports of the patient service, skipping docstrings. It returns `[]` for `services/knowledge`, finds both `patient_service_url` and `/internal/patients` in `services/scheduling` (positive control), and fires on every rule over a synthetic package (a further test). `patient_settings_fields(KnowledgeSettings) == []` with no allow-list, and `KnowledgeSettings` is a `PlatformSettings` subclass and not a `SharedSettings` one; `patient_service_url` is found in `AnalyticsSettings` (positive control for inherited fields).
- **Image (T-04-32):** copy of the analytics Dockerfile with `.[knowledge]`, `useradd --uid 10001 knowledge` and `USER knowledge`; the CMD keeps the analytics structure (alembic with the knowledge ini, then the `PROMETHEUS_MULTIPROC_DIR` export, `mkdir`, `exec gunicorn -c python:libs.observability.gunicorn_conf -k uvicorn.workers.UvicornWorker -w ${WEB_CONCURRENCY:-2} -b 0.0.0.0:8000 services.knowledge.app:app`).

## Verification evidence

- `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/test_migrations.py -q`: 4 passed (live knowledge_db; offline run used an unreachable URL and still exited 0).
- `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/libs/test_service_isolation.py tests/knowledge/test_no_patient_client.py -q`: 23 passed.
- Plan quick run `tests/knowledge tests/gateway/test_routing.py tests/libs/test_service_isolation.py`: 108 passed.
- Plan verification run `tests/infra tests/libs/test_postgres_registry.py::test_compose_connection_budget tests/libs/test_multiprocess_metrics.py`: 154 passed, 1 skipped (no Compose change in this plan).
- Task 3 Python CMD/extra/user assertion script printed `dockerfile ok`; `docker build -q -f services/knowledge/Dockerfile -t smarthealth-knowledge:phase4 .` succeeded once, alone (image id `6aeec93c357267f5a3d1bfecc20f29a0dc781148347f515f23b188d387b0f48b`, 235,090,899 bytes).
- `docker run --rm --entrypoint id smarthealth-knowledge:phase4 -u` printed `10001`; the image imports `pgvector` 0.5.1 and `services.knowledge.app`.
- In-container, as the non-root user, `alembic -c services/knowledge/migrations/alembic.ini upgrade head` against the live knowledge_db (host.docker.internal:5433) exited 0. No container was left running; the live Postgres was neither stopped nor recreated and no other database was touched.
- `ruff` is not installed in the venv, so no lint run.

## Semgrep status

Command: `semgrep --config auto services/knowledge tests/knowledge`. Status: **Passed**. 296 rules, 14 files, 0 findings, no action needed. (The pre-existing `missing-user` finding on `services/gateway/Dockerfile` recorded in 04-06 is outside this plan; the new knowledge Dockerfile sets a non-root user and raised no finding.)

## Deviations from Plan

None that change scope. Two small implementation notes:

- The no-Patient scanner collects absolute imports itself instead of importing `_imported_modules` (the plan allowed either), because `_imported_modules` calls `relative_to(REPO_ROOT)` and failed for the synthetic package under `tmp_path`. Relative imports cannot name another service from inside the package, so nothing is lost.
- The Task 2 behavior-first cycle was committed as one task commit (tests and registrations together), as the plan describes a single commit for the task.

## Requirements

None marked complete.

- **KNW-02:** database ownership, own role, own migrations, JWKS verification, health and the two-way database isolation are now evidenced (04-02, 04-06, this plan). The requirement text also says the service "runs behind the gateway"; the knowledge container and its Compose wiring are 04-08/04-09, and the route has so far been proved in the in-process mesh only. Left open.
- **KNW-04:** the no-Patient-client test now exists and passes (Organization and Provider export routes: 04-03, 04-04), but the live-stack proof with minted tokens and the Compose/token-audience checks are 04-08. Left open.
- **KNW-05:** the image swap is evidenced in 04-02; the requirement is closed after the new containers and the final full-suite run in later plans. Left open.

## Threat model

T-04-29 mitigated (scanner and settings check, both with positive controls; embedder added to the cross-service import scan). T-04-30 mitigated (role isolation in both directions, knowledge included). T-04-32 mitigated (`USER knowledge`, uid 10001 confirmed). T-04-SC mitigated: only the pgvector pin approved at the 04-05 gate was installed; nothing else was installed in this plan.

## Authentication Gates

None.

## Known Stubs

None. `KnowledgeBase` is intentionally empty until Phase 5 (D-11), recorded in the models docstring and in `OWNED_TABLES["knowledge"]`.

## Threat Flags

None. No new network endpoint, auth path or trust-boundary schema change beyond the plan's register.

## Self-Check: PASSED

All created files exist (repository, migrations, Dockerfile, two test files); commits 8e53b89, 2950e34 and fba3a07 found.
