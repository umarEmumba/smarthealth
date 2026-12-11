---
phase: 05-corpus-and-ingestion
fixed_at: 2026-12-11T16:35:20Z
review_path: .planning/phases/05-corpus-and-ingestion/05-REVIEW.md
iteration: 1
findings_in_scope: 6
fixed: 6
skipped: 0
status: all_fixed
---

# Phase 5: Code Review Fix Report

**Fixed at:** 2026-12-11
**Source review:** .planning/phases/05-corpus-and-ingestion/05-REVIEW.md
**Iteration:** 1

**Summary:**
- Findings in scope: 6 (no critical; info findings IN-01..IN-07 out of scope)
- Fixed: 6
- Skipped: 0

**Verification:** run in the main checkout (`/Users/emumba/smart Health`, branch `gsd/phase-03-event-driven-system-observability`), no worktree. Final run: `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge -q -m "not e2e"` gave 485 passed. Semgrep `--config p/python --metrics=off` on every changed source file gave 0 findings. Not run: `tests/e2e`, live containers, `infra/.env` (untouched), image rebuilds.

## Fixed Issues

### WR-01: test-only `os._exit` switch in the production module

**Files modified:** `services/knowledge/activities/ingest.py`, `tests/knowledge/ingest/crash_runner.py`, `tests/knowledge/ingest/test_kill_recovery.py`, `tests/knowledge/test_compose_knowledge.py`
**Commit:** 733a431
**Applied fix:** `IngestActivities` takes an optional `crash_hook: Callable[[str], None]` (default no-op `_no_crash`). `CRASH_ENV`, `_crash_point` and `import os` are removed from the production module; `worker.py` never passes a hook, so a stray `KNOWLEDGE_TEST_CRASH_AT` (including one from an `env_file`) has no effect. The env-reading hook `env_crash_hook` now lives in `tests/knowledge/ingest/crash_runner.py`, which injects it. `CRASH_POINTS` stays in the module as the vocabulary of hook names.
**Tests:** kill-recovery integration (3 crash points) and its unit test still pass (renamed `test_env_crash_hook_exits_137_only_when_the_name_matches`). The Compose pin test is kept. Two new tests in `test_compose_knowledge.py`: no module under `services/` mentions the variable, and the default hook is inert when the variable is set. Run: `test_compose_knowledge.py` + `test_kill_recovery.py` = 31 passed.

### WR-02: `content_hash` excludes `page`

**Files modified:** `services/knowledge/chunking/chunker.py`, `tests/knowledge/chunking/test_chunker.py`
**Commit:** 8d54b87
**Applied fix:** `content_hash(..., page: int | None = None)` adds `page` as a sixth hashed field (`None` hashes as empty, so record/catalog chunks are unaffected in shape). `make_chunk` passes the page. `CHUNKER_VERSION` bumped `2026-12-08.1` to `2026-12-11.1`; it is part of both the chunk hash and the document hash, so every ingested document re-stages once on the next run and carried chunks get their page repaired.
**Tests:** `test_content_hash_covers_every_scope_field` gained page assertions (nothing weakened); new `test_a_paragraph_that_moves_to_another_page_changes_its_hash_not_its_key`. `tests/knowledge/chunking` + `tests/knowledge/store` = 73 passed (corpus budget and golden tests unchanged and green; they pin the version via the constant, not a literal).
**Operational note:** the next live ingest after deploy re-embeds all documents (hashes changed). That is intended (D-17 version bump).

### WR-03: empty or truncated manifest retires every document

**Files modified:** `services/knowledge/corpus/manifest.py`, `services/knowledge/activities/ingest.py`, `services/knowledge/repository/generations.py`, `tests/knowledge/corpus/test_manifest.py`, `tests/knowledge/ingest/test_corpus_workflow.py`
**Commit:** 62cab10
**Applied fix:** `CorpusManifest.documents` has `min_length=1`. `plan_run` (full runs) raises `ManifestInvalid("plan would retire every active document")` when the vanished set equals all active document sources (new `active_source_ids` repository helper; `vanished_sources` reuses it). Retiring some documents still works.
**Tests:** `test_an_empty_manifest_is_rejected`; integration `test_a_manifest_that_would_retire_every_active_document_fails_plan_run` (manifest replaced by one brand-new document: run fails with `ManifestInvalid`, zero retired generations). Existing `test_filtered_run_and_dropped_document` (retire one) still passes. 84 passed across corpus + corpus workflow + store.
**Judgement call:** a deliberate wholesale replacement of the corpus with entirely new document ids is now refused too. That is a rare operation and the refusal is the safe default; if wanted later it needs an explicit flag.

### WR-04: render mode 3 detection too narrow

**Files modified:** `services/knowledge/parsing/pdf_parser.py`, `tests/knowledge/parsing/test_hard_cases.py`
**Commit:** 6f30c02
**Applied fix:** `_RENDER_MODE_3 = rb"(?<![\w.])3[ \t\r\n\f\x00]+Tr(?!\w)"`.
**Tests:** parametrized positives for `3 Tr`, `3\nTr`, `3  Tr`, `3\r\nTr`, `3\tTr`, `3\x0cTr(`; negatives for `0 Tr`, `13 Tr`, `0.3 Tr`, `3 Trx`, `3 Tf`. `tests/knowledge/parsing` = 69 passed (the render-mode-3 fixture still fails the document).
**Not done:** the reviewer's optional tokenised content-stream walk (pdfminer `PSBaseParser`); the regex covers the stated variants.

### WR-05: patient-shape detector bypasses

**Files modified:** `services/knowledge/phi_guard.py`, `tests/knowledge/test_phi_guard.py`, `tests/knowledge/ingest/test_phi_canary.py`, `tests/knowledge/corpus/test_manifest.py`
**Commit:** 3cc162a
**Applied fix:** new kinds appended after the original three (order of existing kinds preserved): `national_id` (`123-45-6789`), `id_label` (MRN/SSN/medical record number/patient id/member id/social security followed by a digit, any spacing or hyphenation), `dob` (DOB/date of birth/born/birth date followed by a numeric or month-name date). `phone` now accepts `(555)123-4567` and a seven-digit local `555-1234` (a trailing sentence period is allowed; decimals are not matched). The label rules are keyword-anchored, so bare digit groups (times, ISO dates, fees) do not trip it.
**Tests:** `test_phi_guard.py` has 16 new positives and 10 new false-positive guards (ISO dates, `09:00-13:00`, `100.25`, "newborn", "medical records office", "Room 101", and others); `PATIENT_SHAPED_KINDS` assertion updated deliberately. New parametrized `test_extra_planted_formats_are_flagged_at_staging` in the canary test renders each format in a real PDF and pushes it through `parse_pdf` and `chunk_blocks`. The corpus content scan in `test_manifest.py` now runs the full `find_patient_shaped` over every spec and every committed PDF (it used a copy of the three old regexes). False-positive check: corpus, fixtures, chunk-budget (`find_patient_shaped` on every corpus chunk), golden, record renderer and canary tests all pass (245 passed in that group).
**Residual:** bare names and unlabelled digit groups (for example `12-34-56` with no label) are still undetectable by pattern; the module docstring states the limit.

### WR-06: CLI reports `error_type: "Activity"`; plan_run failure has no audit entry

**Files modified:** `services/knowledge/ingest_cli.py`, `services/knowledge/workflows/ingest.py`, `tests/knowledge/test_worker_config.py`, `tests/knowledge/ingest/test_corpus_workflow.py`
**Commit:** aaa815f
**Applied fix:** `format_failure` unwraps the cause chain (`_root_cause`) to the first `ApplicationError`, else to the last link. `IngestCorpusWorkflow` catches `ActivityError` around `plan_run`, writes a failure audit entry through the new `_audit_run` helper (`counts={"plan_failed": 1}`; ids and counts only), then re-raises the same error. The end-of-run audit uses the same helper.
**Tests:** unit tests with a realistic `WorkflowFailureError > ActivityError > ApplicationError` chain (inner type printed), a non-application inner cause, and a bare `ActivityError`. Integration test `test_a_plan_run_failure_writes_one_failure_audit_entry_and_a_readable_error_type` (stray PDF through real Temporal: `format_failure` prints `UnmanifestedFile`, one Mongo audit entry with `outcome=failure`, `fields == ["plan_failed=1"]`; it cleans its own entry like the existing audit test).

---

_Fixed: 2026-12-11_
_Fixer: Claude (gsd-code-fixer)_
_Iteration: 1_
