---
phase: 04-knowledge-foundation
plan: 04
subsystem: api
tags: [provider, catalog-export, keyset-paging, service-tokens, availability, knw-04]
status: complete
requires:
  - phase: 04-knowledge-foundation
    provides: 04-02 pgvector Postgres (wave ordering only); 04-03 export pattern and test helpers (pattern reused, no code dependency)
provides:
  - Provider GET /internal/catalog/providers (keyset pages, field allow-list, knowledge-only guard)
  - Provider availability-template route admitting exactly scheduling and knowledge service tokens (plus ADMIN users)
affects: [04-06, 04-08, 04-09, 04-11]
actuals:
  tokens: 5400
  tasks: 2
  commits: 2
plan_head_before: 97d587bce7b4a6b6f973c7e52c280d54a63dee3c
plan_head_after: 6b6eead2c86091d78b82c5f87a09e7057d6de3f9
tech-stack:
  added: []
  patterns: [keyset paging with LIMIT n+1 and an id cursor, selectinload of specialties per page, guard with allowed_services and no user roles]
key-files:
  created:
    - tests/provider/test_catalog_export.py
  modified:
    - services/provider/api/internal.py
    - services/provider/repository/provider_repo.py
key-decisions:
  - "D-16 amendment (owner, 2026-12-07): a wrong audience is 401, not 403; the shared guard is unchanged"
  - "D-14 amendment (owner, 2026-12-07): existing columns only, flag named is_active, description and type omitted"
requirements-partial: [KNW-04]  # Organization (04-03) and Provider (this plan) exports done; the no-Patient-client test and live-stack proof (04-08) remain
duration: "about 4 min of execution (2026-12-08T05:35:52Z to 05:39:48Z)"
completed: 2026-12-08
---

# Phase 4 Plan 04: Provider catalog export Summary

A knowledge service token reads providers as keyset pages `{items, next_after}` with each provider's specialty names, every other caller is refused, and the availability-template route now admits the knowledge service alongside scheduling.

## Commits

| Task | Commit | Content |
|------|--------|---------|
| 1 (tracer) | cc60469 | `provider_repo.page_providers`, `ProviderExport` / `ProviderCatalogPage`, `export_providers`, module docstring, test file with tracer, 9-caller matrix, account-link, inactive, boundary, keyset, gateway, OpenAPI and docstring tests |
| 2 | 6b6eead | availability guard `frozenset({"scheduling", "knowledge"})`, widening test (red before the guard change, green after), docstring line |

## What was built

- **Repository:** `page_providers(db, *, after, limit, include_inactive)` selects providers with `selectinload(Provider.specialties)`, ordered by `Provider.id`, fetches `limit + 1` rows, returns the first `limit` and a cursor (last returned id) only when a further row exists.
- **Route:** `GET /internal/catalog/providers` on the existing internal router (`include_in_schema=False`, not routed by the gateway). Guard `require_internal_caller(audience="provider", allowed_services=frozenset({"knowledge"}))` with no user role, so admin, front desk, provider and patient tokens are 403. Items `{id, department_id, full_name, specialties, is_active}` are built field by field; `specialties` is the list of names in name order; the account link is never read. Params `limit` (1..500, default 100), `after` (UUID), `include_inactive` (default true). The log line carries entity, count, has_more and outcome only.
- **Availability widening:** `lookup_provider_availability` accepts ADMIN users and exactly the scheduling and knowledge service tokens; a visit service token stays 403.

## Decisions

- **D-16 amendment, owner-approved 2026-12-07:** a wrong audience is 401, not 403. The shared guard decodes with the expected audience first and maps the failure to 401 (`libs/auth/internal.py`); it is unchanged. Tests assert 401 for no token and for a knowledge token minted for audience organization, 403 for scheduling, visit and every user token, 200 for the knowledge token. Roadmap success criterion 4 still holds. Recorded in the Provider internal module docstring (and asserted by a test).
- **D-14 amendment, owner-approved 2026-12-07:** export the existing columns only, with the flag named `is_active`. D-14's description and type fields are omitted because the provider schema has no such columns; specialties are exported as names only (specialty ids stay internal to Provider). The module docstring states this and a test asserts it.
- Keyset over random UUIDs is stable (no duplicates, no shifting), but a row inserted mid-walk with an id below the cursor is seen on the next walk, not this one (research Pitfall 11). Stated in the module docstring.
- Tests locate rows in the live table with an integer-minus-one cursor rather than walking it.

## Deviations from Plan

None - plan executed exactly as written. One ordering detail: the availability test was drafted with the Task 1 file but held back from the Task 1 commit so that commit stayed green; it was restored in Task 2, observed failing before the guard change and passing after. Extras inside the plan's scope: a test that an account-linked provider's user id never appears in the response body, and OpenAPI-exclusion and envelope-keys assertions.

## Verification

- `tests/provider/test_catalog_export.py tests/provider/test_internal_providers.py`: 37 passed.
- `tests/provider` (whole directory): 126 passed (no deselected caveat was hit).
- Acceptance greps: guard line `allowed_services=frozenset({"knowledge"})` present; no `user_id` inside `ProviderExport` or `export_providers`; "description and type" docstring line present; availability guard line `frozenset({"scheduling", "knowledge"})` present.
- Caller matrix: 9 callers (no token, knowledge for organization, scheduling, visit, admin, front desk, provider, patient, knowledge for provider).
- Through the gateway the route answers 404; the route is excluded from OpenAPI.
- Tests ran in the in-process mesh harness against the live Postgres databases; the deployed containers and the minted-token path are exercised in 04-08. `ruff` is not installed in the venv, so no lint run.

## Semgrep status

Command: `semgrep --config auto services/provider/api/internal.py services/provider/repository/provider_repo.py tests/provider/test_catalog_export.py`. Status: **Passed**. 290 rules, 3 files, 0 findings. No action needed.

## Threat model

T-04-18 to T-04-21 mitigated as planned: knowledge-only guard with a 9-caller matrix; no account-link field, exact key-set assertion and a body check; availability allow-list exactly {scheduling, knowledge} with visit asserted 403; `limit` capped at 500 with 422 outside and one `selectinload` query per page. No new surface beyond the plan's register.

## Known Stubs

None.

## Requirements

KNW-04 is NOT marked complete. This plan finishes the Provider half (04-03 finished the Organization half); the requirement also needs the test that no Patient client or route exists for knowledge and the live-stack proof with minted tokens (04-08).

## Issues Encountered

None. The run did not use `gsd_run` from the shell PATH; state updates used `.claude/gsd-core/bin/gsd_run` directly.

## Self-Check: PASSED

Created and modified files exist (tests/provider/test_catalog_export.py, services/provider/api/internal.py, services/provider/repository/provider_repo.py); commits cc60469 and 6b6eead exist on the branch.
