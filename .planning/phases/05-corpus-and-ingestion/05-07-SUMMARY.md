---
phase: 05-corpus-and-ingestion
plan: 07
subsystem: knowledge
tags: [temporal, workflows, activities, ingestion, embedder-client, idempotency, ing-05, ing-04, ing-03, ing-02, patient-shape-detector]

requires:
  - phase: 05-corpus-and-ingestion
    provides: parser (05-02), chunker (05-03), record renderers and detector (05-04), chunk store and generation repository (05-06), catalog export routes (05-10)
provides:
  - "services/knowledge/workflows/contracts.py: ids, ACT_* names, ERROR_TYPES (single table), error_type_of, INGEST_NON_RETRYABLE, activity presets, sandbox-safe payload dataclasses"
  - "services/knowledge/workflows/ingest.py: IngestCorpusWorkflow, IngestDocumentWorkflow, IngestCatalogWorkflow, WORKFLOWS"
  - "services/knowledge/activities/ingest.py: IngestActivities (plan_run, prepare_document, stage_document, stage_catalog, embed_chunks, activate_generation, record_status, retire_source, audit_run), CatalogClientSource, build_parse_pool, to_application_error"
  - "services/knowledge/embedder_client.py: validating EmbedderClient (model, dimension, count, truncated flags), build_embedder_client"
  - "libs/temporal.py start_ingest (FAIL conflict, ALLOW_DUPLICATE reuse); KNOWLEDGE_TASK_QUEUE in libs/temporal_policies.py"
  - "KnowledgeSettings: embedding_model, embedder_timeout_seconds, embed_batch_size, corpus_root, parse_workers, catalog_stage_timeout_seconds, catalog_scope"
  - "tests/knowledge/ingest: fake embedder, mutable fake catalog, corpus copy, activity and worker fixtures, 45 tests"
affects: [05-08 worker, CLI and Compose service, 05-09 kill test and PHI canary, 06 retrieval]

actuals:
  tokens: 38000
  tasks: 3
  commits: 3

plan_head_before: 139f0b8c8ef537bd87b9cdd7715dd414694d2026
plan_head_after: c7c1ff34441716350ee52fcbfa22f10124486a09

tech-stack:
  added: []
  patterns:
    - "Activities exchange ids, hashes and counts only; text and vectors move through staged building rows"
    - "One ERROR_TYPES table: ApplicationError types, non-retryable list and DocumentResult.error_type come from it"
    - "Catalog fetched and rendered once per run in the parent; children only embed and activate"
    - "Workflow reads EMBED_BATCHES_PER_CALL from the contracts module at call time (passed-through module), so a test can lower it"

key-files:
  created:
    - services/knowledge/embedder_client.py
    - services/knowledge/workflows/__init__.py
    - services/knowledge/workflows/contracts.py
    - services/knowledge/workflows/ingest.py
    - services/knowledge/activities/__init__.py
    - services/knowledge/activities/ingest.py
    - tests/knowledge/ingest/__init__.py
    - tests/knowledge/ingest/conftest.py
    - tests/knowledge/ingest/test_activities.py
    - tests/knowledge/ingest/test_document_ingest.py
    - tests/knowledge/ingest/test_corpus_workflow.py
  modified:
    - libs/temporal.py
    - libs/temporal_policies.py
    - services/knowledge/config.py
    - tests/knowledge/test_no_patient_client.py

key-decisions:
  - "ING-02 and ING-03 marked complete (image-only page fails the run loudly; every stored chunk carries provenance, validated vectors never truncated, per A19). ING-04, ING-05 and ING-06 stay pending: they close on the live export routes and real-stack run (05-08) and the kill test and PHI canary (05-09)"
  - "stage_document's content-hash bookkeeping and catalog documents rows: catalog documents rows store content_hash NULL; a document whose pin changed but whose chunks did not gets its stored hash updated by record_status, so it is not re-staged every run"
  - "RunPlan gains catalog_clinic_ids and catalog_clinic_error, CatalogStageInput gains clinic_error (additive, defaulted): an unresolved corpus clinic under catalog scope corpus-clinics fails ACT_STAGE_CATALOG with UnknownClinic or AmbiguousClinic as the plan requires, without a new activity"
  - "Heartbeat details are ('fetch', export_index, rows), ('render', records), ('chunk', records_done), ('write', rows_written): a phase name and integers"

requirements-completed: [ING-02, ING-03]
requirements-advanced: [ING-05, ING-04, ING-06]

duration: 99min
completed: 2026-12-11
status: complete
---

# Phase 5 Plan 07: Ingestion Workflows, Activities and Embedder Client Summary

**Durable, idempotent ingestion on Temporal `knowledge-tq`: a corpus parent fans out one child per document and per catalog entity type over activities that parse, chunk, detect patient-shaped text, stage, embed through a validating client and activate in one transaction; the full corpus creates, then re-runs write nothing.**

## Accomplishments

- **Document path (Tasks 1 and 2):** `prepare_document` (verified bytes, document hash, unchanged check) -> `stage_document` (parse and chunk together on the 2-thread pool through `run_in_executor`, `find_patient_shaped` over every chunk before anything is written, per-key diff, stage only new or changed chunks) -> bounded `embed_chunks` loop (at most `EMBED_BATCHES_PER_CALL` batches per activity attempt, resumable, heartbeat per batch) -> `activate_generation` (one repository transaction; the repository recomputes carried and removed keys, A26c). A document-level failure returns `DocumentResult(status="failed", error_type, page)` and records `failed`; the run continues (D-28).
- **Embedder client:** one attempt per call, 30 s timeout, no auth header; refuses more than 32 texts or a text over 8000 characters before any request; rejects a wrong model, dimension or vector count, any non-number, and any true `truncated` flag (`TruncatedChunkError`); 422/413 are `EmbedderContractError`, 5xx/408/429/transport errors are `EmbedderUnavailable` (retryable). No exception string carries an input text (tested with a planted word).
- **Corpus parent (Task 3):** `plan_run` (manifest, unmanifested-file refusal, clinic slug resolution only when a slug is in use, vanished sources on full runs) -> one `stage_catalog` -> one `IngestDocumentWorkflow` per planned document and one `IngestCatalogWorkflow` per entity type (ids `ingest-document-{id}`, `ingest-catalog-{entity}`) -> retire vanished -> one `audit_run` -> `ApplicationError("ingest run failed", ..., type="IngestRunFailed")` when any document or whole entity type failed. Catalog record failures never fail the run (A23).
- **`stage_catalog` (A21, A23):** each export is fetched once (page-by-page heartbeat), every record rendered once on the pool, then chunked and detector-checked in slices of `RECORD_SLICE` records (heartbeat per slice); an unsafe record or one whose any part trips the detector fails as a whole entity and contributes no part; unit diff (`by_unit=True`) restages an entity whole; one building generation per entity type with a heartbeat per `WRITE_BATCH`; results carry exact failure counts plus a sample of at most 20 ids.
- **Starter and config:** `libs.temporal.start_ingest` (`FAIL` + `ALLOW_DUPLICATE`), `KNOWLEDGE_TASK_QUEUE`, seven new `KnowledgeSettings` fields (`catalog_scope` defaults to `"all"`, `catalog_stage_timeout_seconds` to 1800).

## Measurements (fake embedder, per-test schema, time-skipping Temporal server)

- **Full-run chunk count:** 262 chunks: 244 document chunks (network-service-catalogue 72, network-appointment-policy 24, network-billing-cancellation-policy 17, network-faq 13, clinic-a-policies 28, clinic-a-provider-bios 6, clinic-a-faq 9, clinic-b-policies 16, clinic-b-provider-bios 6, clinic-b-billing-cancellation-override 12, clinic-b-front-desk-procedures 14, staff-escalation-refund-procedure 14, admin-records-access-review 13) plus 18 catalog chunks (clinics 2, departments 6, providers 10).
- **Part counts of multi-part records:** none in the seeded roster (every record is one part). The oversized test entity (maximum-length names, three maximum-length specialties, 21 weekly windows) is stored as 3 parts (`record`, `record-2`, `record-3`); removing one Monday window leaves the entity restaged whole with the embedder called for exactly its new part count.
- **Full-run time against the fake embedder:** 3.5 s wall for run 1 (13 documents plus 3 catalog sources, 262 chunks embedded) including worker start-up inside the test; the whole `tests/knowledge/ingest` suite (45 tests) takes about 100 s.
- **`stage_catalog` against the FakeCatalog:** 53 to 137 ms for 18 records (render 1 to 2 ms); the default start-to-close stays the documented conservative ceiling of **1800 s** (heartbeat timeout 120 s). It is not derived from these toy numbers; 05-08 sets the live value from the measured first full run.
- **Second-run snapshot result:** run 2 reports every source `unchanged`; the (id, xmin, generation_id) snapshots of `chunks` and `generations` are identical to run 1 and the embedder saw no further texts; run 3 leaves all three tables identical to run 2 (`documents.last_status` moves from `created` to `unchanged` once, between runs 1 and 2, by design). Editing one clause of network-appointment-policy replaced only that document and embedded exactly the changed chunk count.

## ApplicationError types and record vocabulary

- **Non-retryable types (derived from `ERROR_TYPES`, 19):** AmbiguousClinic, CatalogPaging, ChunkOverBudget, EmbedderContract, GenerationState, HiddenText, IncompleteGeneration, ManifestHashMismatch, ManifestInvalid, OcrRequired, PatientShapedText, PdfStructure, RecordContract, TruncatedChunk, UnknownClinic, UnknownDocument, UnmanifestedFile, UnsafeField, UnsafeManifestPath. `EmbedderUnavailable` is deliberately absent (Temporal retries it); `IngestRunFailed` is the parent's own failure type.
- **Record-level failure vocabulary (A23, never raised):** `UnsafeField`, `PatientShapedText`. Size is never a record outcome.

## Task Commits

1. Task 1 (tracer): `fbfebbc` feat(05-07): activity chain for one document with validating embedder client and A16 refusal. Tracer gate: the automated verify (2 passed) was re-run and the contracts acceptance one-liners exit 0 before expanding.
2. Task 2: `c8e86e8` feat(05-07): IngestDocumentWorkflow on knowledge-tq with bounded embed loop and client contract tests.
3. Task 3: `c7c1ff3` feat(05-07): corpus parent and catalog children with once-per-run staging, record isolation and run audit.

## Deviations from Plan

### Recorded by the plan (not defects)

1. **D-29 substitution (A8, owner-confirmed A24):** `parse_document`, `chunk_document` and `write_generation` are folded into `stage_document` (and `stage_catalog` for records), with `prepare_document` added, so blocks and chunk text never become activity results in Temporal history. `embed_chunks` and `activate_generation` keep their D-29 names, and the staged write stays idempotent on (generation_id, chunk key) because `stage_generation` replaces a leftover building generation.
2. **A19 (owner-confirmed 2026-12-08):** every stored document chunk has a non-null page (>= 1) and every catalog-record chunk stores `page` NULL because a record has no PDF page; no page is fabricated. The full-run test asserts both directions.
3. **A23 (supersedes A15):** oversized records are stored whole as numbered parts (`record`, `record-2`, ...); record failures happen only for safety reasons, are reported per entity id, drop every part of the entity and never fail the run; a document or a whole entity type failing still ends the run `IngestRunFailed` (D-28). `entities_active - entities_stored == failed_count` per type is asserted.
4. **A21:** catalog staging moved from the three catalog children into one parent activity per run (exports fetched once, one render, per-page, per-render, per-slice and per-write heartbeats); result payloads carry exact failure counts plus a sample of at most 20 ids; start-to-close comes from the run input (default 1800 s), never from workflow code.
5. **A26 (owner-confirmed):** one `ERROR_TYPES` table with `INGEST_NON_RETRYABLE` and the presets derived beside it in contracts.py (libs never imports services); `StageResult` carries a removed count only and `activate_generation` recomputes removed keys inside its transaction; `FailedRecordRef` is the workflow-side failed-record name.
6. **A25:** the plan's size overrun (about 112k tokens, 14 files) was accepted by the owner with no split; the tasks ran in tracer-first order.

### Auto-fixed Issues

**1. [Rule 3 - Blocking] The Phase 4 architecture test rejects the mandated class name `PatientShapedTextError`**
- **Found during:** Task 1 (`tests/knowledge/test_no_patient_client.py::test_knowledge_has_no_patient_client` flagged `class PatientShapedTextError`)
- **Issue:** the scanner flags any class whose name contains "patient"; the plan names this class and the ApplicationError type `PatientShapedText`, whose table key is the class `__name__`.
- **Fix:** an explicit allow-list `DETECTOR_ERROR_CLASSES = {"PatientShapedTextError"}` in the test, with a comment that the class names a kind of text, not a Patient client. The scanner still flags every other patient-named class, import and route string.
- **Files modified:** tests/knowledge/test_no_patient_client.py
- **Commit:** fbfebbc

**2. [Rule 2 - Missing critical functionality] Additive fields so catalog-scope failures reach the plan's required type**
- **Issue:** under `catalog_scope = "corpus-clinics"` an unresolved or ambiguous manifest clinic must fail catalog staging with `UnknownClinic` or `AmbiguousClinic`, but the plan's `RunPlan` and `CatalogStageInput` had no channel for it (plan_run's resolved ids and the failure reason).
- **Fix:** `RunPlan.catalog_clinic_ids` and `RunPlan.catalog_clinic_error`, and `CatalogStageInput.clinic_error` (all defaulted); `stage_catalog` raises the matching non-retryable error before any work. Covered by `test_corpus_clinics_scope_with_an_unresolved_clinic_fails_catalog_staging`.
- **Commit:** c7c1ff3

**3. [Rule 1 - Bug] `entities_active` excluded detector-failed entities**
- **Found during:** Task 3 (`test_bad_catalog_records_fail_alone`: active minus stored was 2, not 3)
- **Issue:** I first counted active as the entities that kept a part plus render failures, so an entity dropped by the patient-shape detector was neither active nor stored.
- **Fix:** active is every entity the render saw (printed or failed); stored is the entities that kept at least one part. The A23 identity `active - stored == failed_count` now holds for both failure causes.
- **Commit:** c7c1ff3

**4. [Rule 2 - Missing critical functionality] Stored content hash follows the pin when chunks did not change**
- **Issue:** when a pin changes but the chunks do not (for example a metadata-only PDF change), the stored `documents.content_hash` would stay old and the document would be re-staged on every run.
- **Fix:** `record_status` updates `documents.content_hash` (conditional, only when distinct) when given a hash, which the workflow supplies in that case.
- **Commit:** fbfebbc

### Test-design notes (plan wording adapted)

- `test_bad_catalog_records_fail_alone`: the department and clinic records also print a provider's specialties, so a detector stand-in that flags the marker anywhere would fail those records too. The stand-in flags the marker only in provider parts (text beginning `provider\n`), and the test first asserts the third provider is multi-part with the marker in its last part only.
- `test_oversized_entity_is_stored_whole_as_parts`: after run 2 only `chunks` and `generations` are compared to run 1 (the `documents` table legitimately moves `created` to `unchanged`); the run-3 shrink is not forced, so the test asserts the new part count is between 1 and the old and that removed equals the difference.
- The corpus parent test file also holds extra cases beyond the plan list (scope variants, unresolved scope clinic, stray PDF, filtered run, dropped document, a generation larger than one embed call, provider turning unsafe, catalog staging failure, ingest ids and audit).

### Pre-existing, out of scope

`tests/libs/test_internal_client.py::test_post_returns_parsed_body_with_auth_idempotency_and_trace_headers` fails when run with `OTEL_SDK_DISABLED=true` (no `traceparent` header without an active SDK). It passes without that variable and does not touch this plan; the plan's verification does not include it.

## Verification

- `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge tests/libs/test_service_isolation.py tests/libs/test_dependency_extras.py -q -m "not e2e"`: **410 passed** in 156 s.
- Task verifies: `tests/knowledge/ingest/test_activities.py` 2 passed; `test_document_ingest.py` 19 passed; `test_corpus_workflow.py` 24 passed (45 in the directory).
- Acceptance one-liners: contracts mapping and `FailedRecordRef` checks exit 0; the presets check prints `knowledge-tq True True False False 120.0`; the sandbox AST check exits 0; `tests/knowledge/ingest/test_embedder_client.py` does not exist; all thirteen required test names exist in `test_corpus_workflow.py`.

## Semgrep

**Passed.** `semgrep --config p/python --metrics=off services/knowledge/workflows services/knowledge/activities services/knowledge/embedder_client.py services/knowledge/config.py libs/temporal.py libs/temporal_policies.py`: 151 rules on 9 files, 0 findings. A second pass with `--config p/security-audit --metrics=off` on the same paths (minus config.py): 79 rules on 8 files, 0 findings. The plan's literal command used `--config auto`, which is rejected together with `--metrics=off`; no action was needed on findings because there were none. (Semgrep scans git-tracked files only, so the final run was made after staging the new files.)

## PHI canary status

The dedicated PHI canary (ING-06) is plan 05-09 and was not run here. Within this plan: a pinned PDF carrying a medical record number and a phone number is refused at staging with an error of type `PatientShapedText` whose message holds the document id, page and pattern kind only; the workflow result, the failure message and the full workflow history JSON were each checked and contain neither "83920417", "555 014" nor "MRN"; no generation or chunk row exists for it. Log events and metric labels use ids, counts and fixed sets only (`knowledge_ingest_records_failed_total` labels come from the entity types and `RECORD_ERROR_TYPES`).

## Rollback

All changes are additive (new modules and tests) plus one settings extension, `KNOWLEDGE_TASK_QUEUE`, `start_ingest` and a test allow-list. `git revert c7c1ff3 c8e86e8 fbfebbc` removes them; no migration, image or Compose change was made, so nothing running is affected. The worker, CLI and Compose service are 05-08.

## Known Stubs

None.

## Threat Surface

No new network endpoint, auth path or schema. The embedder call is the only new outbound path (Compose network, unauthenticated by the Phase 4 decision); it is bounded (32 texts, 30 s, one attempt) and its responses are validated. T-05-23 (history carries ids and counts only; the history scan above), T-05-24 (FAIL start policy tested), T-05-25 (client rejection tested), T-05-26 (batch, timeout, concurrency 2, embed heartbeat), T-05-27 (ids-only logs), T-05-28 (one deduplicated audit entry, tested), T-05-41 (detector refusal tested at document and record level), T-05-42, T-05-44 and T-05-46 are mitigated as planned. T-05-SC: no package installed.

## Self-Check: PASSED

- Files exist: all 11 created files and 4 modified files listed in the frontmatter.
- Commits found: fbfebbc, c8e86e8, c7c1ff3 (`git rev-list --count` from the persisted plan ledger: 3).
- Verification: 410 passed (tests/knowledge plus the two libs tests).
