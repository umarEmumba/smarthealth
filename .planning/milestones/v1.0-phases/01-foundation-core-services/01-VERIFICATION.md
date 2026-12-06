---
phase: 01-foundation-core-services
verified: 2026-11-27T18:00:00Z
status: passed
score: 6/6 roadmap success criteria VERIFIED (SC1-SC6); 14/14 requirement IDs satisfied; 0 gaps, 0 blockers (re-verified 2026-11-27 after gap closure)
covered_files:
  - ".planning/phases/01-foundation-core-services/01-01-SUMMARY.md"
  - ".planning/phases/01-foundation-core-services/01-01-scaffold-compose-pytest-PLAN.md"
  - ".planning/phases/01-foundation-core-services/01-02-SUMMARY.md"
  - ".planning/phases/01-foundation-core-services/01-02-data-model-migrations-PLAN.md"
  - ".planning/phases/01-foundation-core-services/01-03-SUMMARY.md"
  - ".planning/phases/01-foundation-core-services/01-03-tracer-auth-rbac-audit-PLAN.md"
  - ".planning/phases/01-foundation-core-services/01-04-SUMMARY.md"
  - ".planning/phases/01-foundation-core-services/01-04-clinic-department-crud-PLAN.md"
  - ".planning/phases/01-foundation-core-services/01-05-SUMMARY.md"
  - ".planning/phases/01-foundation-core-services/01-05-patient-provider-availability-crud-PLAN.md"
  - ".planning/phases/01-foundation-core-services/01-06-SUMMARY.md"
  - ".planning/phases/01-foundation-core-services/01-06-dashboard-reconciliation-PLAN.md"
  - ".planning/phases/01-foundation-core-services/01-07-SUMMARY.md"
  - ".planning/phases/01-foundation-core-services/01-07-crud-update-softdelete-PLAN.md"
  - "docs/architecture-dashboard.html"
  - "infra/docker-compose.yml"
  - "libs/audit/writer.py"
  - "libs/auth/current_user.py"
  - "libs/auth/rbac.py"
  - "libs/auth/verification.py"
  - "libs/config.py"
  - "libs/db/postgres.py"
  - "libs/db/redis.py"
  - "scripts/bootstrap_admin.py"
  - "scripts/compose_healthcheck.sh"
  - "services/gateway/routing.py"
  - "services/identity/api/auth.py"
  - "services/organization/api/clinics.py"
  - "services/organization/api/departments.py"
  - "services/patient/api/patients.py"
  - "services/provider/api/availability.py"
  - "services/provider/api/providers.py"
  - "services/provider/repository/models.py"
  - "services/provider/repository/provider_repo.py"
covered_digest: "v2:sha256:71776f076efefb33df78049dc1dd31df587b8381598bda8458414e6c52fd5964"
behavior_unverified: 0
overrides_applied: 0
re_verification:
  previous_status: gaps_found
  previous_score: 6/6 criteria, 1 low-severity gap
  gaps_closed:
    - "SC3 / PPL-02 / PPL-04: provider specialties order was nondeterministic between create and read (closed by commit a851573; hardening 1b0508e, 0c329db verified not to regress SC1-SC6)"
  gaps_remaining: []
  regressions: []
gaps: []
deferred: []
human_verification: []
---

# Phase 1: Foundation + Core Services - Re-verification Report

**Phase Goal:** Operators can authenticate with role-scoped access, register and manage patients/providers/clinics/departments with consistent state, every mutating action is captured in an audit trail with no PHI in logs, the full stack runs locally with health checks, and the Architecture & Decision dashboard exists showing the system diagram and initial tech-choice rationale.
**Verified:** 2026-11-27 (against the current code, after Phase 1.1, 2, 2.1 and 3)
**Status:** passed (goal achieved; the one low-severity gap from the first 2026-11-27 pass is closed, see 'Gap closure (2026-11-27)')
**Re-verification:** Yes. The previous report (2026-09-09) is stale, see the note below.

## Previous verification

The previous 01-VERIFICATION.md (2026-09-09, status `passed`, 14/14) verified the Phase 1 **monolith**: a single `smarthealth/` package, the `services/identity` module serving every route, HS256 JWT with a shared secret, a flat `tests/test_*.py` suite, and one `api` Compose service. All of that was deliberately replaced by Phase 1.1 (microservice split, database per service, gateway, RS256 + JWKS; see `.planning/phases/01.1-microservice-re-architecture/01.1-VERIFICATION.md`), and Phases 2, 2.1 and 3 then built on top of it. The old paths it cites (`smarthealth/main.py`, `tests/test_auth.py`, `libs/auth/jwt.py`, the `Settings.model_post_init` default-secret guard) no longer exist, so its evidence cannot be reused. This report re-derives every criterion against the current tree.

## Supersessions (legitimate, not regressions)

| Phase 1 mechanism | Replaced by | Authority |
|---|---|---|
| Monolith `smarthealth/` + root `Dockerfile` + root `alembic.ini` | Six+ independent services under `services/` (gateway, identity, organization, provider, patient, scheduling, later billing, visit, analytics, notification), each with its own Dockerfile, Alembic baseline and database. `git ls-files | grep -c '^smarthealth/'` = 0 | Phase 1.1, `01.1-VERIFICATION.md` SC1 |
| HS256 shared secret + CR-03 "refuse default secret" guard | RS256 only Identity signs; others verify via JWKS. No shared secret setting exists (`tests/libs/test_config.py::test_no_shared_secret_or_algorithm_setting_exists`); Identity refuses to start without its key (`services/identity/security/keys.py`, `tests/identity/test_signing_key.py::test_identity_refuses_to_build_without_a_signing_key`) | Phase 1.1 SC3 |
| One Postgres DB with FK chain `provider_slots -> providers -> departments -> clinics` | Per-service DBs; cross-service FKs became validated UUID references via `libs/service_client.py`; `provider_slots` lives in Scheduling with denormalised `clinic_id`/`department_id` (`services/scheduling/repository/models.py:96-102`) | Phase 1.1 SC2; Phase 2 |
| Weekly availability "templates only, no concrete slots" (Phase 1 `test_no_concrete_slots_generated`) | Provider still owns the templates; Scheduling now generates concrete slots on demand (`services/scheduling/api/slots.py`). Phase 1's statement about the template side still holds | Phase 2 |
| Compose `api` service | `gateway` as the only published app port (`localhost:8000`) | Phase 1.1 SC5 |

## Evidence gathered

- Read the six Phase 1 services' current routers, shared auth/audit libs, gateway route table, Compose file and dashboard.
- Ran `.venv/bin/python -m pytest tests/identity tests/organization tests/provider tests/patient tests/gateway tests/infra tests/docs tests/libs -q -m "not e2e"` against the live Compose stack: **865 passed, 2 failed, 1 error** in 390 s. Re-running the failing tests in isolation: the 1 error and the feed failure pass on re-run (shared-state flakes, see below); the tracer failure is reproducible 7/7 (gap 1).
- Ran `tests/scheduling/test_booking_api.py::test_tracer_front_desk_booking_is_confirmed_by_the_saga` plus `tests/scheduling/test_slots_api.py`: **17 passed** (front-desk books an appointment end to end through Temporal).
- Live read-only probes of the running stack (gateway, Mongo, Compose health). No data was written by the verifier outside the normal unit-test fixtures.

## Goal Achievement

### Observable Truths (ROADMAP success criteria)

| # | Success criterion | Status | Evidence |
|---|---|---|---|
| SC1 | A user can register and log in as patient, provider, front-desk, or admin, receiving a token validated on every protected request | VERIFIED | Public `POST /api/auth/register` always creates a `Role.PATIENT` account (`services/identity/api/auth.py:124-172`; no `role` field accepted); the other three roles are created by an admin via `POST /api/auth/admin/users` guarded by `require_role(Role.ADMIN)` (`auth.py:220-227`); first admin via `scripts/bootstrap_admin.py`. `POST /api/auth/login` issues an RS256 access+refresh pair (`auth.py:330`). Every protected route in every service depends on `get_current_user` (`libs/auth/current_user.py`): bearer required (401), RS256 pinned + `kid` required + `type=access` + `exp` required (`libs/auth/verification.py:1-30`), then Redis jti denylist fail-closed (503 if Redis down), so a logged-out token dies everywhere. Tests: `tests/identity/test_auth.py` (register/login/claim shape/refresh/logout-revokes/alg-none and HS256 forgery rejected/duplicate 409), `test_account_lifecycle.py`, `test_staff_creation_route_requires_admin_and_honors_role`, `test_bootstrap_admin.py::test_bootstrap_admin_created_user_can_log_in` all pass. Live: gateway `GET /api/clinics`, `/api/patients`, `/api/providers`, `/api/admin/ping` with no token all return 401; `/.well-known/jwks.json` returns an RS256 JWKS. Note on wording: "register as provider/front-desk/admin" is by admin-created accounts (a deliberate CR-01 security fix from Phase 1 review, unchanged); self-registration is patient-only. |
| SC2 | RBAC enforced end to end: front-desk can manage appointments but gets 403 on an admin-only operation | VERIFIED | `require_role(...)` (`libs/auth/rbac.py:19-30`) is applied per route in every service: admin-only on clinics/departments/providers (`services/organization/api/clinics.py:78,104,118,131,173`; `services/provider/api/providers.py:153-279`), front-desk+admin on patients (`services/patient/api/patients.py:201-385`), `BOOKING_ROLES = (PATIENT, FRONT_DESK, ADMIN)` on appointments (`services/scheduling/api/appointments.py:116`), `STAFF_ROLES = (FRONT_DESK, ADMIN)` on slot generation (`slots.py:65`). Tests: `tests/identity/test_rbac.py::test_forbidden_action_403` (front-desk on `/api/admin/ping` -> 403), `test_allowed_action_200`, `test_missing_token_401`, `test_patient_token_forbidden`; `tests/organization/test_clinics.py::test_non_admin_forbidden`; `tests/provider/test_providers.py::test_non_admin_forbidden`; and the appointment half: `tests/scheduling/test_booking_api.py::test_tracer_front_desk_booking_is_confirmed_by_the_saga` (front-desk books, saga confirms, billing verified) passes. The "front-desk manages appointments" half only became real in Phase 2; it holds. |
| SC3 | Front-desk/admin registers and retrieves a patient; admin registers a provider with one or more specialties and configures availability windows; reads reflect latest committed state | VERIFIED (with gap 1 noted) | Patients: `POST/GET/PATCH /api/patients` front-desk+admin, clinic-scoped (`services/patient/api/patients.py`); `tests/patient/test_patients.py::test_create_patient`, `test_read_after_write_consistency`, `test_front_desk_cannot_access_another_clinics_patients`, `test_patient_role_forbidden` pass. Providers: `ProviderCreate` requires `department_id` and `specialties` min length 1 (`services/provider/api/providers.py:60`, schema `min_length=1`); `tests/provider/test_providers.py::test_create_provider_with_specialties`, `test_existing_specialty_name_reuses_the_row`, `test_concurrent_creations_with_the_same_new_specialty_make_one_row` pass. Availability: weekly templates validated and owner-scoped (`services/provider/api/availability.py`); `tests/provider/test_availability.py` (create, invalid window rejected, provider manages only own, front-desk forbidden, PATCH/deactivate) pass. Read-after-write: single owning-service Postgres, no cache in the read path. **Caveat (gap 1):** the specialty list order is not stable between create and read, and `tests/provider/test_provider_tracer.py::test_admin_registers_provider_through_gateway` fails on the dev DB because of it. The data is correct; only response ordering is nondeterministic. |
| SC4 | Admin creates a clinic and departments within it; providers/slots are visibly scoped to the correct clinic/department | VERIFIED | `services/organization/api/clinics.py` and `departments.py` (admin-only, audited, soft-delete, department under a missing clinic -> 404). Tests pass: `tests/organization/test_clinics.py`, `test_departments.py::test_create_department`, `test_department_under_missing_clinic_404`, `test_department_scoped_to_clinic`, `test_patch_department_wrong_clinic_scope_404`. Provider -> department is a validated reference (`tests/provider/test_providers.py::test_provider_scoped_to_department`, `test_provider_under_missing_department_422`); ProviderOut exposes `department_id` and the clinic is reachable through it. Slots: `ProviderSlot.clinic_id` and `department_id` are denormalised at generation (`services/scheduling/repository/models.py:96-102`); slot responses expose both (`services/scheduling/api/slots.py:195-196`), asserted in `tests/scheduling/test_slots_api.py:73-74`; clinic scope enforced on read (`slots.py:90-97`). Cross-service integrity is by API validation, per the Phase 1.1 design (`01.1-VERIFICATION.md` SC2). |
| SC5 | Every mutating profile/operational action produces an audit entry (who, what, when) inspectable in MongoDB, with no PHI in application logs | VERIFIED | Single shared writer `libs/audit/writer.py` (`write_audit`, field NAMES only, server-side UTC timestamp, `trace_id`). Every mutating router calls it (mutating routes vs audit call sites: auth 5/11, clinics 3/7, departments 3/7, providers 3/7, availability 3/12, patients 3/8). Live Mongo `smarthealth.audit_log` holds 500 documents (e.g. `availability.create` 119, `auth.login` 103, `user.create` 89, `clinic.create` 26, `patient.create` 21, `provider.create` 17, plus Phase 2 slot/appointment/billing actions). Sample live `patient.create`: `{actor_id, actor_role:'front_desk', action, entity_type, entity_id, clinic_id, timestamp:2026-11-27T09:36:02Z, trace_id, outcome:'success', changes:{fields:['full_name','date_of_birth','phone','address']}}` - names only, no values. No PHI to logs: grep of `log.*(` call sites across `services/` and `libs/` finds no PHI/credential kwarg (only `email_domain`); tests `tests/identity/test_audit.py` (audit entry, failed mutation audited, `test_no_phi_in_logs`, field-names-only, UTC ordering) and `tests/patient/test_patients.py::test_no_phi_in_patient_audit_or_logs`, `test_patient_update_and_deactivate_audited_and_phi_safe` pass. Known, documented limitation (not a Phase 1 criterion): Mongo audit is written after the Postgres commit and is not atomic with it (WR-04, accepted by the user; dashboard "Audit after commit" card). |
| SC6 | `docker compose up` brings up the full stack with passing health checks; the self-contained HTML dashboard has the architecture diagram and documented tech tradeoffs (NoSQL, Temporal, Kafka+RabbitMQ split, Postgres SoR, Redis role) | VERIFIED | Stack: `docker compose -f infra/docker-compose.yml ps` shows 28 services up, every one with a healthcheck `healthy` (Postgres, Mongo, Redis, RabbitMQ, Kafka, Schema Registry, Connect, Temporal, gateway, all app services/workers); `bash scripts/compose_healthcheck.sh --wait 20` -> `OK: every required service and every service with a healthcheck is healthy`. Observability scaffolding is up and answering but, as in Phase 1, has no Compose healthcheck: Prometheus `:9090/-/ready` 200, Grafana `:3001/api/health` 200, Jaeger `:16686` 200, Temporal UI `:8080` 200 (same as the original compose, where temporal-ui/jaeger/prometheus/grafana also had none). Gateway `:8000/health` -> `{"status":"ok","service":"gateway"}`. Dashboard `docs/architecture-dashboard.html` (1605 lines): zero external `src="http`/`href="http` references; sections overview, architecture, decisions, patterns, flows, qa, roadmap; the decisions section contains cards "Workflow orchestration" (Temporal), "Event backbone" (Kafka + Schema Registry), "Background task queue" (Celery + RabbitMQ, with "Why both, not just Kafka"), "System of record" (PostgreSQL, one DB per service), "Operational document store" (MongoDB, alternatives Postgres JSONB/Elasticsearch), "Cache & coordination" (Redis: live as jti denylist + gateway rate limiter, planned hot-read cache), each with alternatives, why, tradeoff. `tests/docs/test_dashboard.py` and `test_requirement_traceability.py` pass. Cold start from an empty volume was not re-run (destructive); see Phase 1.1 human item. |

**Score:** 6/6 criteria hold. 0 present-but-behavior-unverified.

### Required Artifacts (current locations)

| Artifact | Status | Details |
|---|---|---|
| `services/identity/api/auth.py`, `services/identity/security/{keys,signing}.py` | VERIFIED | register/login/refresh/logout, admin account creation, RS256 signing only here |
| `libs/auth/{current_user,rbac,verification,roles,denylist}.py` | VERIFIED | shared token verification and RBAC, wired into every service |
| `services/organization/api/{clinics,departments}.py` | VERIFIED | admin-only CRUD, audited |
| `services/provider/api/{providers,availability}.py` + repository | VERIFIED (gap 1) | specialties >= 1, owner-scoped availability; ordering gap |
| `services/patient/api/patients.py` | VERIFIED | front-desk/admin, clinic-scoped, sole PHI holder |
| `libs/audit/writer.py`, `libs/audit/mongo_indexes.py` | VERIFIED | live `audit_log` populated, names-only |
| `services/gateway/{routing,proxy,ratelimit}.py` | VERIFIED | single ingress; `/internal`, `/metrics`, `/openapi.json` absent (live probes: 404) |
| `infra/docker-compose.yml`, `scripts/compose_healthcheck.sh` | VERIFIED | healthy stack |
| `docs/architecture-dashboard.html` | VERIFIED | content and rationale present, see informational note |
| `scripts/bootstrap_admin.py` | VERIFIED | idempotent first-admin CLI, tested including the creation branch |

### Key Link Verification

| From | To | Via | Status |
|---|---|---|---|
| Gateway | Identity/Organization/Provider/Patient/Scheduling | `ROUTE_TABLE` (`services/gateway/routing.py:30-43`) | WIRED (live 401s come from the upstream services) |
| Every service | Identity JWKS | `JwksClient` -> `app.state.key_resolver` -> `get_current_user` | WIRED (`tests/libs/test_jwks_client.py`, `test_verification.py` pass) |
| Mutating routes | Mongo `audit_log` | `write_audit` | WIRED (live documents from multiple services) |
| Provider/Patient create | Organization/Identity reference checks | `libs/service_client.py` | WIRED (`tests/provider/test_department_validation.py`, `tests/patient/test_patient_references.py` pass) |
| Scheduling slots | clinic/department | denormalised from Provider+Organization at generation | WIRED |

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|---|---|---|---|
| Phase 1 scope suite | `.venv/bin/python -m pytest tests/identity tests/organization tests/provider tests/patient tests/gateway tests/infra tests/docs tests/libs -q -m "not e2e"` | 865 passed, 2 failed, 1 error | see below |
| Front-desk books an appointment | `pytest tests/scheduling/test_booking_api.py::test_tracer_front_desk_booking_is_confirmed_by_the_saga tests/scheduling/test_slots_api.py` | 17 passed | PASS |
| Compose health | `bash scripts/compose_healthcheck.sh --wait 20` | OK | PASS |
| Edge exposure | `curl` gateway `/.well-known/jwks.json`, `/api/clinics`, `/api/patients`, `/api/providers`, `/api/admin/ping`, `/internal/clinics/x`, `/metrics` | 200, 401, 401, 401, 401, 404, 404 | PASS |
| Provider tracer | `pytest tests/provider/test_provider_tracer.py::test_admin_registers_provider_through_gateway` x5 | failed 5/5 (7/7 with earlier runs) | FAIL (gap 1) |
| Schedule-change feed file alone | `pytest tests/provider/test_schedule_change_feed.py` x2 | 21 passed both times | PASS |

Failing and erroring tests in the combined run:
1. `tests/provider/test_provider_tracer.py::test_admin_registers_provider_through_gateway` - assertion `fetched.json() == provider` differs only in the order of `specialties` (create returns `[Cardiology, Internal Medicine]`, GET returns `[Internal Medicine, Cardiology]`). Reproducible. This is gap 1 (Phase 1 scope, requirement PPL-02/PPL-04).
2. `tests/provider/test_schedule_change_feed.py::test_feed_is_oldest_first_and_excludes_acknowledged_events` and the error in `::test_a_failed_commit_leaves_neither_the_change_nor_an_event[deactivate_template]` - passed on re-run of the file (21/21, twice) and the single test passed alone. They assert on the global `/internal/schedule-changes` feed of the shared live provider DB, which is polluted by leftover events when the suite runs concurrently with other activity. This is Phase 2.1 (schedule-change propagation) test isolation, outside Phase 1 scope; recorded for information, not counted as a Phase 1 gap.

### Requirements Coverage

All 14 Phase 1 IDs are checked complete in `.planning/REQUIREMENTS.md` (traceability rows lines 152-165). None orphaned (DASH-03/04 map to Phase 3).

| Requirement | Status | Evidence |
|---|---|---|
| IAM-01 register/auth by role | SATISFIED | SC1 |
| IAM-02 RBAC | SATISFIED | SC2 |
| IAM-03 tokens issued and validated per request | SATISFIED | SC1 (RS256/JWKS, denylist) |
| IAM-04 audit trail, no PHI in logs | SATISFIED | SC5 |
| PPL-01 patient register/manage | SATISFIED | SC3 |
| PPL-02 provider with >=1 specialty | SATISFIED (ordering gap 1) | SC3 |
| PPL-03 availability windows | SATISFIED | SC3 |
| PPL-04 consistent, up-to-date reads | SATISFIED (ordering gap 1) | SC3; meaning narrowed by Phase 1.1 to read-your-own-owner's-data plus synchronous reference checks |
| ORG-01 clinics | SATISFIED | SC4 |
| ORG-02 departments | SATISFIED | SC4 |
| ORG-03 provider/slot scoping | SATISFIED | SC4 (transitive for providers, denormalised for slots) |
| OBS-04 stack with health checks | SATISFIED | SC6 |
| DASH-01 architecture diagram | SATISFIED | SC6 |
| DASH-02 decisions with alternatives | SATISFIED | SC6 |

### Anti-Patterns Found

Scanned the Phase 1 routers and shared libs for `TBD|FIXME|XXX|TODO|HACK|PLACEHOLDER`, stub returns and PHI-in-log kwargs: no debt markers or stubs in the verified files; no PHI/credentials passed to log calls.

| File | Line | Pattern | Severity | Impact |
|---|---|---|---|---|
| `services/provider/repository/models.py` / `provider_repo.py` | ~136 / ~114-154 | relationship + `selectinload` with no ordering | Warning | gap 1 |
| `docs/architecture-dashboard.html` | 1560 (roadmap sub-title) | still says Phase 3 "is the active phase" and "the phase gate (plan 03-20 ...) has not run yet" although Phase 3 completed 2026-11-12 | Info | Out of Phase 1 scope (Phase 3 DASH-04 upkeep); does not affect DASH-01/02. Worth a one-line refresh before submission |

### Human Verification Required

None new for Phase 1. Carried forward from Phase 1.1 (already waived by the user there, still open, none is a Phase 1 blocker): cold start from a clean volume, Jaeger UI view of one connected trace, dashboard opened from disk visually, `.env.example` manual edits, and sign-off of the ORG-03/PPL-03/PPL-04 interpretation notes. The first is the only one that touches SC6 (empty-volume first boot ordering was not re-run because it is destructive).

### Gaps Summary

The phase goal is achieved in the current codebase: authentication with four roles, enforced RBAC, patient/provider/clinic/department management, a populated MongoDB audit trail with field-names-only entries and PHI-free logs, a healthy 28-service Compose stack, and a decision dashboard with the required tradeoffs. Every deviation from the original Phase 1 text is an accepted supersession by Phase 1.1 (monolith to microservices, HS256 to RS256/JWKS, FK chain to validated references) or Phase 2 (slots now exist and carry clinic/department).

(Superseded by 'Gap closure (2026-11-27)' below: CLOSED.) One low-severity gap was found in the first pass: provider specialty ordering is nondeterministic (no `order_by` on `Provider.specialties`), which makes the Phase 1.1 provider tracer test fail reproducibly on the existing dev database. Fix is one line (order the relationship by name, or compare as a set in the test). It does not invalidate any success criterion, so no criterion is marked FAILED, but a red in-scope test means the phase cannot be called cleanly `passed` until it is closed.

## Gap closure (2026-11-27)

Focused re-verification after commits a851573 (provider), 1b0508e (DB/Redis/patient hardening) and 0c329db (loopback infra ports), all on branch `gsd/phase-03-event-driven-system-observability`.

**Gap 1 (provider specialty ordering) is CLOSED.**

- Code: `services/provider/repository/models.py` now declares `Provider.specialties` with `order_by=Specialty.name` (`specialties.name` is UNIQUE, so a total order). `services/provider/repository/provider_repo.py::get_provider` adds `execution_options(populate_existing=True)` so the post-commit re-select reloads the collection in name order instead of returning the identity-map copy in request order (sessions use `expire_on_commit=False`); `_specialties_for` now get-or-creates in sorted order (also removes a concurrent-insert lock-order cycle, WR-05). New regression file `tests/provider/test_specialty_order.py`.
- Tests: `.venv/bin/python -m pytest tests/provider tests/identity tests/organization tests/patient -q -m "not e2e"` (one process, live Compose stack, no containers restarted): **371 passed, 0 failed, 0 errors** (321 s). The formerly failing `tests/provider/test_provider_tracer.py::test_admin_registers_provider_through_gateway` passes, and a separate single run of it together with `tests/provider/test_specialty_order.py` gave 5 passed. The two flaky schedule-change-feed tests noted earlier also passed in this run (they are Phase 2.1 shared-state tests, not Phase 1 scope).

**No regression of SC1-SC6 from the commits since 0fb9c6d** (`git diff 0fb9c6d HEAD --stat`, non-planning files: README.md, docs/architecture.md, infra/docker-compose.yml, libs/config.py, libs/db/postgres.py, libs/db/redis.py, services/patient/api/patients.py, services/provider/repository/{models,provider_repo}.py, plus new tests). `libs/auth`, `libs/audit`, `services/identity`, `services/organization`, `services/gateway`, `services/scheduling`, `docs/architecture-dashboard.html` and `scripts/` are unchanged since 0fb9c6d.

| Criterion | Impact of the new commits | Result |
|---|---|---|
| SC1 token auth | `libs/db/redis.py` now sets 2 s connect/read timeouts on the per-request Redis client used by the jti denylist; a timeout is a `RedisError`, already handled fail-closed (503). Auth code itself untouched. Identity auth tests all pass (371 run) | holds |
| SC2 RBAC | `libs/auth/rbac.py` and all `require_role` call sites untouched. `tests/identity/test_rbac.py` and `test_non_admin_forbidden` suites pass | holds |
| SC3 patient/provider/availability | Provider ordering fixed (above). Patient create/update now convert non-integrity `SQLAlchemyError` to a generic 500 with rollback (class name only logged); the account-already-linked 409 path is unchanged. `tests/patient` (incl. new `test_patient_db_errors.py`) pass | holds, gap closed |
| SC4 clinic/department scoping | No change to organization/scheduling code; `tests/organization` pass | holds |
| SC5 audit + no PHI in logs | `libs/audit/writer.py` unchanged. Strengthened: engine `hide_parameters=True` (`libs/db/postgres.py`) keeps bound PHI out of SQLAlchemy error text, patient DB errors log only the exception class. Audit/PHI-log tests pass | holds, strengthened |
| SC6 stack + dashboard | Compose diff only prefixes infra host ports with `127.0.0.1:` (Postgres, Mongo, Redis, RabbitMQ, Kafka, Schema Registry, Temporal, Temporal UI, Jaeger, Prometheus, Grafana); the gateway port stays `${GATEWAY_HOST_PORT:-8000}:8000` (published on all interfaces, the single ingress). In-network service traffic is unaffected. Live re-check: `bash scripts/compose_healthcheck.sh --wait 20` -> `OK: every required service and every service with a healthcheck is healthy`; gateway `/health` 200, `/api/clinics` without a token 401, `/.well-known/jwks.json` 200 (RS256, `kid=smarthealth-identity-1`). Dashboard file unchanged | holds |

Note (informational, not a Phase 1 gap): the running containers were not restarted, so they still run with the pre-0c329db host-port bindings; the loopback change takes effect on the next `docker compose up`. The out-of-scope dashboard roadmap sub-title staleness (Phase 3 "active phase") recorded earlier is unchanged.

**Fingerprint:** `covered_digest` regenerated with `node .claude/gsd-core/bin/gsd-tools.cjs query verification.fingerprint` over the phase PLAN/SUMMARY files plus the implementation files, now also covering `libs/config.py`, `libs/db/postgres.py` and `libs/db/redis.py`.

---

_Verified: 2026-11-27 (re-verified after gap closure)_
_Verifier: Claude (gsd-verifier)_
