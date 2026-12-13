---
phase: 07-index-freshness
plan: 02
subsystem: knowledge-service / ingestion workflows
tags: [temporal, catalog-sync, ingest-corpus, single-writer, hash-diff, freshness]

requires:
  - phase: 05-ingestion
    provides: "IngestCorpusWorkflow, stage_catalog hash diff, activation, run audit, fixed id ingest-corpus"
  - phase: 06-retrieval
    provides: "scoped_search (exact mode) used to prove absence at the search statement"
provides:
  - "CatalogSyncWorkflow (mode full): one catalog-only round as an ingest-corpus child with document_ids []"
  - "sync contracts: CATALOG_SYNC_WORKFLOW, SYNC_MODES, SYNC_OUTCOMES, SYNC_FAILED_TYPE, INVALID_SYNC_INPUT_TYPE, SyncInput, SyncResult, catalog_only_input"
  - "is_already_started (accepts both exception shapes), SYNC_WORKFLOWS"
  - "ingest CLI --catalog-only flag"
  - "tests/knowledge/sync package: sync_env, run_sync, seed_catalog, search_all"
affects: [07-05, 07-06, 07-07, 07-09]

actuals:
  tokens: 10500
  tasks: 3
  commits: 3

plan_head_before: db06f2f880972c6cf6b30635c87d19e51a48e247
plan_head_after: b5599b5948961d410e32725bdac9e17ba1eca16b

tech-stack:
  added: []
  patterns:
    - "A sync round is a child IngestCorpusWorkflow under the fixed id ingest-corpus, so the admin CLI and every round share one catalog writer"
    - "Child addressed by type-name string so the ingest module is not imported into the workflow sandbox"
    - "Absence proven through scoped_search (exact, admin scope, k = active chunk count), not at the chunk table"
    - "Expected re-embed count computed independently by running the production renderer and chunker before and after an edit"

key-files:
  created:
    - services/knowledge/workflows/sync.py
    - tests/knowledge/sync/__init__.py
    - tests/knowledge/sync/conftest.py
    - tests/knowledge/sync/test_catalog_sync.py
    - tests/knowledge/sync/test_deactivation_hidden.py
    - tests/knowledge/sync/test_single_writer.py
  modified:
    - services/knowledge/workflows/contracts.py
    - services/knowledge/ingest_cli.py
    - tests/knowledge/test_worker_config.py

key-decisions:
  - "A2 resolved for temporalio 1.34.0: a child start under an open id raises WorkflowAlreadyStartedError directly in the parent (not wrapped in ChildWorkflowError); is_already_started still accepts both shapes"
  - "full is the only accepted mode in this plan; any other mode fails with ApplicationError type InvalidSyncInput (07-05 adds drain)"
  - "Failed child fails the round with CatalogSyncFailed carrying {error_type: <child's type>} (IngestRunFailed for a failed catalog stage)"

requirements-completed: [FRESH-01]

coverage:
  - id: D1
    description: "One full sync round re-renders the catalog through the Phase 5 pipeline: a provider specialty edit becomes part of the active provider chunk and the embedder receives exactly the changed chunks (independently computed, fewer than the total); documents are not re-read and keep their xmin"
    requirement: "FRESH-01"
    verification:
      - kind: integration
        ref: "tests/knowledge/sync/test_catalog_sync.py::test_specialty_edit_is_re_embedded_by_one_full_round"
        status: pass
    human_judgment: false
  - id: D2
    description: "A no-change round makes zero embed calls and leaves chunks and generations xmin snapshots unchanged; clinic name and time zone and department name edits are searchable after one round with no old name left"
    requirement: "FRESH-01"
    verification:
      - kind: integration
        ref: "tests/knowledge/sync/test_catalog_sync.py"
        status: pass
    human_judgment: false
  - id: D3
    description: "Deactivated clinic, department and provider, and the children of a deactivated parent, are absent from the scoped search statement; a deactivated provider is removed from its department and clinic records"
    requirement: "FRESH-01"
    verification:
      - kind: integration
        ref: "tests/knowledge/sync/test_deactivation_hidden.py"
        status: pass
    human_judgment: false
  - id: D4
    description: "One catalog writer: a round while ingest-corpus is open returns busy and the other run's building generation survives; a failed child ends the round failed with CatalogSyncFailed; unknown mode rejected; the SDK exception shape is pinned"
    requirement: "FRESH-01"
    verification:
      - kind: integration
        ref: "tests/knowledge/sync/test_single_writer.py"
        status: pass
    human_judgment: false
  - id: D5
    description: "python -m services.knowledge.ingest_cli --catalog-only builds IngestCorpusInput(document_ids=[], include_catalog=True) with the settings stage timeout; combined with --document it exits 2"
    requirement: "FRESH-01"
    verification:
      - kind: integration
        ref: "tests/knowledge/test_worker_config.py"
        status: pass
    human_judgment: false

duration: 15min
completed: 2026-12-13
status: complete
---

# Phase 7 Plan 02: Scheduled catalog sync workflow Summary

**CatalogSyncWorkflow runs one catalog-only round as an `ingest-corpus` child through the Phase 5 hash-diff pipeline, embeds only changed records, hides deactivated entities from the scoped search, and reports `busy` instead of racing another writer.**

## Performance

- **Duration:** 15 min
- **Started:** 2026-12-13T16:49:00Z
- **Completed:** 2026-12-13T17:03:00Z
- **Tasks:** 3 (1 tracer, 2 auto/tdd)
- **Files modified:** 9

## Accomplishments

- `CatalogSyncWorkflow` (`mode="full"`) starts `IngestCorpusWorkflow` as a child under `CORPUS_WORKFLOW_ID` with `catalog_only_input(...)` (`document_ids=[]`, catalog included). Hash diff, staging, embedding, activation and deactivation are reused, not forked. The module imports only temporalio, the standard library, the contracts module and `libs.temporal_policies` (AST-checked: no sqlalchemy, config or repository import).
- Specialty edit: after one round the new specialty is in the active provider chunk and `embedder.texts_embedded` grew by exactly the independently computed changed-chunk count (provider, its department and clinic records), which is at least 1 and below the total. Document rows, generations and chunks kept their xmin.
- Clinic name and time zone plus department name edits are searchable after one round (clinic row holds the new clinic name, `Europe/Berlin` and the new department name; department row holds the new department name; old names are gone from the clinic, department and provider rows).
- No-change round: zero embed calls, `chunks` and `generations` snapshots equal, all three statuses `unchanged`.
- Deactivation (clinic, department, provider) is proven through `scoped_search` (exact, admin scope, k = active chunk count), not only at the chunk table.
- Single writer: a round while an `ingest-corpus` run is open returns `SyncResult(outcome="busy")` without raising and the other run's `building` generation survives; a failed child raises `ApplicationError(type="CatalogSyncFailed", details=[{"error_type": "IngestRunFailed"}])`; mode `weekly` fails with `InvalidSyncInput`.
- `--catalog-only` added to the ingest CLI in a mutually exclusive group with `--document`; combining them exits 2.

## Task Commits

1. **Task 1 (tracer): contracts, `CatalogSyncWorkflow`, `sync_env` fixture, specialty-edit test** - `1cbdba7` (feat)
2. **Task 2: no-change, clinic/department edit and deactivation tests** - `cba8ffa` (test)
3. **Task 3: busy/failed handling, `is_already_started`, `--catalog-only`, single-writer tests** - `b5599b5` (feat)

Tracer gate: Task 1's `<verify>` and the 26 Phase 5 corpus-workflow tests passed before expansion; `human_verify_mode` is end-of-phase with an automated-only verify, so no checkpoint.

## A2 result (SDK 1.34.0)

Starting a child whose id is already open raises `temporalio.exceptions.WorkflowAlreadyStartedError` directly inside the parent workflow, with no `ChildWorkflowError` wrapper (`_workflow_instance.py` line ~986-989 of the installed SDK, and pinned at runtime by `test_sdk_raises_already_started_directly_for_an_open_child_id`, which runs a probe workflow and expects `WorkflowAlreadyStartedError/NoneType`). `is_already_started` accepts both shapes so an SDK change does not turn a skip into a failed round.

## Files Created/Modified

- `services/knowledge/workflows/sync.py` - `CatalogSyncWorkflow`, `SYNC_WORKFLOWS`, `is_already_started`
- `services/knowledge/workflows/contracts.py` - sync names, `SyncInput`, `SyncResult`, `catalog_only_input`, `__all__`
- `services/knowledge/ingest_cli.py` - `--catalog-only`, docstring usage, `build_input`
- `tests/knowledge/sync/{__init__,conftest,test_catalog_sync,test_deactivation_hidden,test_single_writer}.py` - new package
- `tests/knowledge/test_worker_config.py` - three CLI cases

## Decisions Made

- `seed_catalog(env, document_ids=None)` takes an optional document list so the specialty-edit test can seed one document (`network-faq`) and prove a catalog-only round leaves documents untouched; the plan's contract (catalog-only default) is unchanged.
- The probe workflow for A2 runs on a separate `probe-tq` worker with `UnsandboxedWorkflowRunner`, because it is defined in a test module that imports non-sandbox-safe libraries.

## Deviations from Plan

None - plan executed as written. (`seed_catalog` gaining an optional parameter and the extra A2 probe test are additions inside the plan's stated intent: the plan asked the SUMMARY to record which shape the SDK raised, and a runtime pin is stronger than a source reading.)

## Issues Encountered

- First failing run of `test_failed_child_fails_the_round`: Temporal returns `ApplicationError.details` as a tuple, not a list; the assertion was changed to `list(cause.details)`. A test-side fix, not a behaviour change.
- Open observations (not changed, flagged): the worker (`services/knowledge/worker.py`) does not register `SYNC_WORKFLOWS` yet, and no Schedule starts a round; both belong to later plans of this phase (07-05, 07-06) and are outside this plan's file list.

## Verification

- `tests/knowledge/sync` and `tests/knowledge/test_worker_config.py`: 38 passed. `tests/knowledge/ingest/test_corpus_workflow.py`: 26 passed (Phase 5 single-run guards hold).
- Full `tests/knowledge`: 753 passed (739 before this plan plus 14 new).
- Acceptance greps: `CORPUS_WORKFLOW_ID` in `sync.py` 2, `SYNC_FAILED_TYPE` 2, `catalog-only` in `ingest_cli.py` 3, sandbox-import AST check exits 0.
- Semgrep (`p/python` + `p/security-audit`, 200 rules) on `sync.py`, `contracts.py` and `ingest_cli.py`: 0 findings. No PHI is read, stored or logged by the new code (ids, statuses and counts only).

## Known Stubs

None.

## Threat Flags

None beyond the plan's register: T-07-06 (single writer, test_round_is_busy_while_ingest_corpus_runs), T-07-07 (test_deactivation_hidden), T-07-08 (exact changed-count and no-change tests) and T-07-09 (each round keeps the Phase 5 run audit entry, OD-7-8) are covered.

## Next Phase Readiness

07-05 can add `drain` mode to `SyncInput`/`CatalogSyncWorkflow` using `SYNC_MODES`, `SyncResult.due/cleared` and the same busy/failed handling. The worker registration of `SYNC_WORKFLOWS` and the Schedule are still to do (07-05/07-06).

## Self-Check: PASSED

All created files exist on disk; commits `1cbdba7`, `cba8ffa`, `b5599b5` exist in `git log`.
