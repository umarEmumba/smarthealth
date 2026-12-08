---
phase: 04-knowledge-foundation
plan: 03
subsystem: auth
tags: [identity, organization, service-tokens, catalog-export, keyset-paging, secrets, knw-04]
status: complete
requires:
  - phase: 04-knowledge-foundation
    provides: 04-02 pgvector Postgres (no code dependency; wave ordering only)
provides:
  - Identity knowledge client (audiences organization and provider only)
  - Organization GET /internal/catalog/clinics and /internal/catalog/departments (keyset pages, field allow-list, knowledge-only guard)
  - generate_service_secrets.py --only-missing mode and the knowledge client
  - tests/knowledge_client_helpers.py (knowledge_secret_path, knowledge_token, signed_service_token)
affects: [04-04, 04-06, 04-08, 04-09, 04-11]
actuals:
  tokens: 9600
  tasks: 3
  commits: 3
plan_head_before: a4cddae3fa69a99117a9d2fceca2f04c3f445cea
plan_head_after: 061fae37298d1312dbdf492150b37d0132ae7575
tech-stack:
  added: []
  patterns: [keyset paging with LIMIT n+1 and an id cursor, guard with allowed_services and no user roles, O_EXCL create-if-missing secrets, integer-minus-one cursor to locate rows in a live table]
key-files:
  created:
    - tests/knowledge_client_helpers.py
    - tests/identity/test_knowledge_client.py
    - tests/organization/test_catalog_export.py
    - tests/tools/test_generate_service_secrets.py
  modified:
    - services/identity/api/internal.py
    - services/organization/api/internal.py
    - services/organization/repository/org_repo.py
    - scripts/generate_service_secrets.py
key-decisions:
  - "D-16 amendment (owner, 2026-12-07): a wrong audience is 401, not 403; the shared guard is unchanged"
  - "D-14 amendment (owner, 2026-12-07): existing columns only, flag named is_active, description and type omitted"
requirements-partial: [KNW-04]  # Organization half only; Provider export (04-04) and the no-Patient-client test remain
duration: "7 min of execution (2026-12-08T05:27:53Z to 05:34:42Z); the Organization suite alone takes about 3 min"
completed: 2026-12-08
---

# Phase 4 Plan 03: Knowledge client and Organization catalog export Summary

A knowledge service token minted by Identity reads clinics and departments from Organization as keyset pages `{items, next_after}` with an explicit field allow-list, every other caller is refused, and the secrets generator can add the knowledge client without rotating the existing three.

## Commits

| Task | Commit | Content |
|------|--------|---------|
| 1 (tracer) | 7669be7 | Identity `SERVICE_TOKEN_AUDIENCES["knowledge"]`, `org_repo.page_clinics`, `export_clinics`, test helpers, mint matrix, clinic export tracer test |
| 2 | f478282 | `org_repo.page_departments`, `export_departments`, 10-caller matrix over both routes, boundary, ordering, inactive and gateway tests |
| 3 | 061fae3 | `--only-missing`, knowledge client in the generator, 9 script tests |

## What was built

- **Identity:** `"knowledge": frozenset({"organization", "provider"})`. Mint returns 200 for organization and provider, 403 for patient, scheduling, identity and knowledge, 401 for a wrong secret.
- **Organization:** two routes on the internal router (`include_in_schema=False`, not routed by the gateway). Guard is `require_internal_caller(audience="organization", allowed_services=frozenset({"knowledge"}))` with no user roles, so admin, front desk, provider and patient tokens are 403. Items are built field by field: clinic `{id, name, timezone, is_active}`, department `{id, clinic_id, name, is_active}`. Query params `limit` (1..500, default 100), `after` (UUID), `include_inactive` (default true). The log line carries entity, count, has_more and outcome only.
- **Secrets script:** `--only-missing` creates absent files with `O_EXCL` at 0600 and never opens an existing file for writing; mutually exclusive with `--force`; the default refusal now names `--only-missing`.

## Decisions

- **D-16 amendment, owner-approved 2026-12-07:** a wrong audience is 401, not 403. The shared guard decodes with the expected audience first and maps the failure to 401 (`libs/auth/internal.py`); it stays unchanged. Tests assert 401 for no token and for a knowledge token minted for audience provider, 403 for every other service and every user token, 200 for the knowledge token. Roadmap success criterion 4 still holds.
- **D-14 amendment, owner-approved 2026-12-07:** export the existing columns only, with the flag named `is_active`. D-14's description and type fields are omitted because the Organization clinic and department schemas have no such columns; the module docstring states this, and a test asserts it.
- Keyset over random UUIDs is stable (no duplicates, no shifting), but a row inserted mid-walk with an id below the cursor is seen on the next walk, not this one (research Pitfall 11). Stated in the module docstring.
- Tests locate rows in the live table with an integer-minus-one cursor (Postgres orders uuid by bytes, the same order as the integer value) rather than walking it.

## Deviations from Plan

None - plan executed exactly as written. Two small additions inside the plan's scope: `--only-missing` also treats a `FileExistsError` race between the existence check and the open as "kept existing"; and the test file gained an OpenAPI-exclusion test and an envelope-keys test beyond the behavior list.

## Verification

- `tests/identity/test_knowledge_client.py tests/organization tests/tools/test_generate_service_secrets.py`: pass (Organization suite 106 passed including the new export tests; knowledge client 8; secrets script 9).
- `tests/gateway/test_routing.py`: passes (no route-table change).
- `infra/secrets/service-clients` still holds only billing, scheduling and visit; 04-08 creates `knowledge.secret`.
- Caller matrix: 10 callers over both routes (no token, knowledge-for-provider, scheduling, visit and identity service tokens, admin, front desk, provider, patient, knowledge-for-organization).

## Semgrep status

Command: `semgrep --config auto services/identity services/organization scripts/generate_service_secrets.py` (semgrep 1.178.0). Status: **Passed for the changed code**. 4 findings, none in lines this plan changed or added; all pre-existing and left untouched (out of scope):

- `dockerfile.security.missing-user` in `services/identity/Dockerfile` and `services/organization/Dockerfile` (files not modified here).
- `jwt-python-exposed-data` in `services/identity/security/signing.py:57` (not modified here).
- `insecure-file-permissions` at `scripts/generate_service_secrets.py:67`: the pre-existing `os.chmod(output_dir, 0o700)`, which tightens the directory to owner-only; false positive.

Action: none required; recorded for the phase security review.

## Threat model

T-04-12 to T-04-17 mitigated as planned: knowledge-only guard with a 10-caller matrix; audience pinned and patient mint 403; allow-list models plus exact key-set assertions; limit 1..500 with 422 outside; no names in logs; `--only-missing` leaves existing secrets byte-identical (tested). No new surface beyond the plan's register.

## Known Stubs

None.

## Issues Encountered

None. The run did not use `gsd_run` from the shell PATH (not installed there); state updates used `.claude/gsd-core/bin/gsd_run` directly.

## Self-Check: PASSED

Created files exist (tests/knowledge_client_helpers.py, tests/identity/test_knowledge_client.py, tests/organization/test_catalog_export.py, tests/tools/test_generate_service_secrets.py); commits 7669be7, f478282, 061fae3 exist; `grep` acceptance criteria satisfied.
