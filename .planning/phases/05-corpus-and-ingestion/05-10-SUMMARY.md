---
phase: 05-corpus-and-ingestion
plan: 10
subsystem: provider
tags: [internal-export, availability-templates, keyset-paging, catalog-client, service-token-guard]

requires:
  - phase: 05-corpus-and-ingestion
    provides: render_catalog and the availability_templates allow-list (05-04)
  - phase: 04-knowledge-foundation
    provides: providers export pattern, require_internal_caller guard, CatalogClient
provides:
  - "Provider GET /internal/catalog/availability-templates: keyset pages of eight named fields, knowledge service token only"
  - "provider_repo.page_availability_templates keyset read"
  - "CATALOG_ROUTES['availability_templates'] = (provider, /internal/catalog/availability-templates)"
  - "Slice proof: rows read from the live route render into exactly one provider record with clinic-local weekly sentences"
affects: [05-07 catalog staging, 05-08 provider image rebuild and live walk, 07 schedule-change path]

actuals:
  tokens: 9000
  tasks: 2
  commits: 2

plan_head_before: 38c5e57147264f03cd9184f8f395507a609341fc
plan_head_after: 21bc3e77cefaaedddcb9515f977ce96307367dfa

tech-stack:
  added: []
  patterns:
    - "copy of the export_providers shape (limit 1..500, after, include_inactive, guard, field-by-field model, ids-only log) for a second entity"
    - "bounded integer-minus-one cursor walk to locate rows created by a test in a shared live database"

key-files:
  created:
    - tests/provider/test_availability_export.py
  modified:
    - services/provider/api/internal.py
    - services/provider/repository/provider_repo.py
    - services/knowledge/catalog_client.py
    - tests/knowledge/test_catalog_client.py

key-decisions:
  - "Contract fields (costly to rename, Phase 7 reads the same route): id, provider_id, day_of_week (0=Monday), start_time, end_time (naive clinic-local), effective_from, effective_to (nullable), is_active; page body {items, next_after}"
  - "slot_duration_minutes and department_id are deliberately not exported: the weekly sentence needs neither"
  - "The route is declared next to export_providers; no change to the shared guard"

requirements-completed: []
requirements-advanced: [ING-04]

duration: 12min
completed: 2026-12-10
status: complete
---

# Phase 5 Plan 10: Availability-Template Export Summary

**A guarded Provider export of weekly availability templates, wired into the knowledge catalog client, with a slice test proving the rows render into one self-contained provider record with clinic-local weekly sentences.**

## Accomplishments

- `GET /internal/catalog/availability-templates` on Provider: `limit` 1..500 (default 100), `after` UUID, `include_inactive` (default true); guard `require_internal_caller(audience="provider", allowed_services={"knowledge"})` with no user role; model `AvailabilityTemplateExport` built from eight named attributes, `AvailabilityTemplatePage {items, next_after}`; log line carries entity, count, has_more, outcome only. Not routed by the gateway, `include_in_schema=False` (inherited from the router).
- `page_availability_templates(db, *, after, limit, include_inactive)`: id keyset, `limit + 1` fetch, cursor is the last id only when a further row exists.
- `CatalogClient` walks the new entity through `iter_pages` and `fetch_all` under `availability_templates` (owner `provider`, so it takes a provider-audience token).
- Slice test: a clinic in Asia/Karachi, a department, a provider with one specialty and two Monday plus one Thursday template; all four exports read with knowledge tokens; `render_catalog` yields exactly one provider record with one part, no failures, containing "Mondays 09:00 to 13:00 and 14:00 to 17:00", "Thursdays", "Asia/Karachi", and no "slot", "booked" or ISO date.

## Task Commits

1. Task 1 (tracer): `fc514b1` feat(05-10): guarded availability-template export and catalog client route. Tracer gate: automated verify re-run (23 passed) before expanding.
2. Task 2: `21bc3e7` test(05-10): caller matrix, keyset paging, inactive filter, gateway and OpenAPI exclusion.

## Verification

- `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/provider/test_availability_export.py tests/provider/test_catalog_export.py tests/knowledge/test_catalog_client.py tests/knowledge/test_no_patient_client.py -q`: 63 passed.
- Model fields print exactly the eight names; `grep` acceptance checks hold (route string, `CATALOG_ROUTES` entry).
- Caller matrix: no token 401, wrong audience 401, scheduling and visit service tokens 403, admin, front desk, provider and patient user tokens 403, knowledge with audience provider 200.

## Deviations from Plan

**1. [Rule 3 - Blocking] CLI count test needed the new entity**
- **Found during:** Task 1 verify
- **Issue:** `_walk_counts` iterates `CATALOG_ROUTES`, so adding the entry added `availability_templates` to the command line's counts; `test_main_prints_integer_counts_and_nothing_else` asserted the old dict.
- **Fix:** expected counts and inactive counts gain `availability_templates` (2 and 1).
- **Files modified:** tests/knowledge/test_catalog_client.py
- **Commit:** fc514b1

**2. Task 2 test-first order.** The Task 1 route already implemented the guard, ordering, cursor and filter, so the Task 2 behavior tests passed on first run; no route fix was needed. The route-owner dict change (A12) landed in the same commit as the `CATALOG_ROUTES` entry as required.

No other deviations.

## Reversibility note

Costly: this is a new inter-service contract that Phase 7's schedule-change path will also read; renaming a field later touches Provider, the knowledge allow-list and renderers, and their tests together.

## Known Stubs

None.

## Threat Surface

T-05-12 (other callers reaching the export): mitigated and tested by the caller matrix, gateway 404 and OpenAPI exclusion. T-05-13 (extra columns leaking): mitigated by the eight-attribute model, `response_model`, the exact key-set test and the docstring/model-field test. No new surface beyond the planned route. The route returns provider and template ids and clock times only (no patient data, no PHI); it cannot be reached by user tokens.

## Semgrep

Passed: `semgrep --config auto services/provider/api/internal.py services/provider/repository/provider_repo.py services/knowledge/catalog_client.py` ran 290 rules on 3 files, 0 findings, no action needed.

## Risks and Notes

- The live provider container is rebuilt in 05-08; until then the route exists only in the in-process test mesh and `CatalogClient` against a not-yet-rebuilt provider would get 404 for this entity.
- ids are random UUIDs: a template inserted mid-walk with an id below the cursor appears on the next walk (same caveat as the providers export).
- Rollback: revert the two commits; no schema or data change.

## Self-Check: PASSED

`tests/provider/test_availability_export.py` exists; commits `fc514b1` and `21bc3e7` exist on the branch; the 63-test run is green.
