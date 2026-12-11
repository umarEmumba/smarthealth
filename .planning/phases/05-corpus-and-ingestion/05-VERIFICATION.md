---
phase: 05-corpus-and-ingestion
verified: 2026-12-11T16:47:20Z
status: passed
score: 5/5 must-haves verified (3 verified outright, 2 verified with an owner-accepted amendment recorded as an override)
covered_files:
  - .planning/phases/05-corpus-and-ingestion/05-01-PLAN.md
  - .planning/phases/05-corpus-and-ingestion/05-01-SUMMARY.md
  - .planning/phases/05-corpus-and-ingestion/05-02-PLAN.md
  - .planning/phases/05-corpus-and-ingestion/05-02-SUMMARY.md
  - .planning/phases/05-corpus-and-ingestion/05-03-PLAN.md
  - .planning/phases/05-corpus-and-ingestion/05-03-SUMMARY.md
  - .planning/phases/05-corpus-and-ingestion/05-04-PLAN.md
  - .planning/phases/05-corpus-and-ingestion/05-04-SUMMARY.md
  - .planning/phases/05-corpus-and-ingestion/05-05-PLAN.md
  - .planning/phases/05-corpus-and-ingestion/05-05-SUMMARY.md
  - .planning/phases/05-corpus-and-ingestion/05-06-PLAN.md
  - .planning/phases/05-corpus-and-ingestion/05-06-SUMMARY.md
  - .planning/phases/05-corpus-and-ingestion/05-07-PLAN.md
  - .planning/phases/05-corpus-and-ingestion/05-07-SUMMARY.md
  - .planning/phases/05-corpus-and-ingestion/05-08-PLAN.md
  - .planning/phases/05-corpus-and-ingestion/05-08-SUMMARY.md
  - .planning/phases/05-corpus-and-ingestion/05-09-PLAN.md
  - .planning/phases/05-corpus-and-ingestion/05-09-SUMMARY.md
  - .planning/phases/05-corpus-and-ingestion/05-10-PLAN.md
  - .planning/phases/05-corpus-and-ingestion/05-10-SUMMARY.md
  - data/corpus/admin-records-access-review.pdf
  - data/corpus/clinic-a-faq.pdf
  - data/corpus/clinic-a-policies.pdf
  - data/corpus/clinic-a-provider-bios.pdf
  - data/corpus/clinic-b-billing-cancellation-override.pdf
  - data/corpus/clinic-b-front-desk-procedures.pdf
  - data/corpus/clinic-b-policies.pdf
  - data/corpus/clinic-b-provider-bios.pdf
  - data/corpus/fixtures/fixture-furniture-two-page.pdf
  - data/corpus/fixtures/fixture-furniture.pdf
  - data/corpus/fixtures/fixture-hidden-text.pdf
  - data/corpus/fixtures/fixture-image-only.pdf
  - data/corpus/fixtures/fixture-render-mode-3.pdf
  - data/corpus/fixtures/fixture-table-span.pdf
  - data/corpus/fixtures/fixture-two-column.pdf
  - data/corpus/fixtures/manifest.json
  - data/corpus/manifest.json
  - data/corpus/network-appointment-policy.pdf
  - data/corpus/network-billing-cancellation-policy.pdf
  - data/corpus/network-faq.pdf
  - data/corpus/network-service-catalogue.pdf
  - data/corpus/staff-escalation-refund-procedure.pdf
  - data/golden/golden_queries_v0.yaml
  - infra/docker-compose.yml
  - infra/prometheus.yml
  - libs/embedding.py
  - libs/temporal.py
  - libs/temporal_policies.py
  - pyproject.toml
  - scripts/corpus_content.py
  - scripts/generate_corpus.py
  - scripts/seed_corpus_clinics.py
  - services/knowledge/Dockerfile
  - services/knowledge/activities/__init__.py
  - services/knowledge/activities/ingest.py
  - services/knowledge/assets/minilm-l6-v2/tokenizer.json
  - services/knowledge/catalog_client.py
  - services/knowledge/chunking/__init__.py
  - services/knowledge/chunking/chunker.py
  - services/knowledge/chunking/tokens.py
  - services/knowledge/config.py
  - services/knowledge/corpus/__init__.py
  - services/knowledge/corpus/manifest.py
  - services/knowledge/embedder_client.py
  - services/knowledge/golden.py
  - services/knowledge/ingest_cli.py
  - services/knowledge/migrations/env.py
  - services/knowledge/migrations/versions/knowledge_0002_chunks.py
  - services/knowledge/parsing/__init__.py
  - services/knowledge/parsing/pdf_parser.py
  - services/knowledge/phi_guard.py
  - services/knowledge/records/__init__.py
  - services/knowledge/records/clinic_resolver.py
  - services/knowledge/records/renderers.py
  - services/knowledge/repository/generations.py
  - services/knowledge/repository/models.py
  - services/knowledge/worker.py
  - services/knowledge/workflows/__init__.py
  - services/knowledge/workflows/contracts.py
  - services/knowledge/workflows/ingest.py
  - services/provider/api/internal.py
  - services/provider/repository/provider_repo.py
covered_digest: "v2:sha256:f6084aa2a3ca6e8e2b0d615ad8bdf5cfa24047cc1dc9b6dba8b6c42a2d4d28df"
behavior_unverified: 0
overrides_applied: 2
overrides:
  - must_have: "Each chunk carries document id, page, section, clinic scope, audience, model, dimension, chunker version and content hash (SC2 / ING-03: page on every chunk)"
    reason: "A19: document chunks always carry a non-null page; operational catalog-record chunks have no PDF page, so page is stored NULL and no page is fabricated. The table check constraint ck_chunks_page_a19 enforces the split."
    accepted_by: "project owner (05-CONTEXT.md A19, marked OWNER-CONFIRMED)"
    accepted_at: "2026-12-08"
  - must_have: "Each active clinic, department and provider is stored as exactly one self-contained text record (SC3 / ING-04), read as: one logical record per entity, stored whole as 1..N numbered parts, failing only on a safety check"
    reason: "A23: an oversized record is split into numbered parts rather than truncated; a record fails alone, by id, only when a name field breaks the name bounds or trips the patient-shape detector. At scope all the live store has 1,388 such active entities (throwaway test rows with long hex or 6+ digit names) absent from the store and reported per id."
    accepted_by: "project owner (05-CONTEXT.md A23, 'the owner's chosen reading'; the document gives no date, set during Phase 5 planning on or after 2026-12-08)"
    accepted_at: "2026-12-08 (not separately dated in source; confirm if a precise date is needed)"
gaps: []
human_verification: []
re_verification:
  previous_status: passed
  previous_score: 5/5
  gaps_closed: []
  gaps_remaining: []
  regressions: []
  note: "Regenerated after six review-warning fixes (WR-01..WR-06, commits 733a431, 8d54b87, 62cab10, 6f30c02, 3cc162a, aaa815f) landed on top of the earlier report. The previous report had no gaps; every truth was re-checked against current code."
---

# Phase 5: Corpus and Ingestion Verification Report

**Phase Goal:** Synthetic clinic documents and operational catalog data become provenance-tagged, embedded chunks in `knowledge_db`. They arrive through an idempotent, recoverable Temporal ingestion that no patient data can enter. A hand-written golden-query set exists alongside the corpus.
**Verified:** 2026-12-11 (after the review fixes)
**Status:** passed
**Re-verification:** Yes, regenerated against current code after the six code-review fixes. The earlier report predated them and was stale.

SUMMARY.md claims were not taken as evidence. Every truth below was checked against the code, the committed corpus, the live `knowledge_db`, and test runs executed during this verification.

## Goal Achievement

### Observable Truths (ROADMAP success criteria)

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | Running the seeded generator twice yields identical PDFs (13 documents, hard cases present). Parsing keeps headings and tables, drops running header and footer. Image-only page fails the run loudly. | VERIFIED | Re-ran `scripts/generate_corpus.py --out` twice into separate scratch dirs: 22 files each, SHA-256 lists identical, and identical to the committed `data/corpus` tree. `--check` reports "0 differing file(s)", exit 0. The corpus content scan and corpus chunk tests, which now run the widened WR-05 detector over every spec and every committed PDF, pass (the new detector does not trip on corpus text). Parser hard-case suite (`tests/knowledge/parsing`, 69 tests with the WR-04 widened render-mode-3 regex) passes: `fixture-image-only` raises `OcrRequiredError`, `fixture-render-mode-3` raises `HiddenTextError`, table-span, two-column and furniture fixtures behave as before. |
| 2 | Every stored chunk is one unit of meaning and none is truncated by the embedder token budget. Each chunk carries document id, page, section, clinic scope, audience, model, dimension, chunker version, content hash. | VERIFIED (override: A19, page NULL for catalog chunks) | Code: `content_hash` now hashes six fields including `page` (WR-02), `CHUNKER_VERSION` is `2026-12-11.1`; `make_chunk` passes the page; record chunks hash `None` as empty. Tests: chunker tests including the new page-move test pass; corpus budget test prints `chunks=244 max_tokens=188 split_parts=3` (no truncation, under the 200 ceiling). Live store (still the pre-fix index, see Pending deploy step): 32,066 active chunks, 0 without an embedding, one model, one dimension (384), max `token_count` 188; 244/244 document chunks have page and section; all 31,822 catalog chunks have page NULL by A19. |
| 3 | Each active clinic, department and provider (specialties, availability templates) is stored as one self-contained text record from the export routes. No appointment, slot or patient-linked field is present. | VERIFIED (override: A23 reading) | Renderer allow-list and record tests pass (in the 485). No patient/appointment/slot column in the store (asserted by e2e and store tests). Knowledge service has no Patient client (`test_no_patient_client` passes). Live active catalog generations: 3 (clinic, department, provider), 31,822 chunks. I ran the widened WR-05 detector over all 64,178 lines of text of all 32,066 active live chunks: 0 hits (None for every line), so the stricter detector would not newly refuse anything already stored at line granularity. A23 caveat (1,388 live entities refused by name safety bounds, reported by id) unchanged; see Warnings. |
| 4 | Re-running unchanged input writes nothing; changing one document replaces only its changed chunks. Killing the worker mid-run leaves the previous generation fully visible. Every run is a Temporal workflow with per-document status. | VERIFIED | `tests/knowledge/ingest/test_kill_recovery.py` re-run here after WR-01 moved the crash switch into an injected hook: 3 crash points, each `active chunks before=24 after_kill=24 after_rerun=24` (`after_stage`, `after_embed_batch_1`, `before_activate`), plus the hook unit test. Generation-store tests (unchanged run writes nothing, one changed chunk replaced only, killed run keeps previous generation, one-transaction activation) pass. New WR-03 refusal and WR-06 failure-audit integration tests pass through real Temporal in the 485. Real-stack e2e `tests/e2e/test_knowledge_ingest.py` was previously 3 passed on the pre-fix stack (not re-run, see Pending deploy step). |
| 5 | A PHI canary test proves a planted patient identifier never reaches the vector store or any log line. Ingestion logs carry only ids, hashes and counts. | VERIFIED | `tests/knowledge/ingest/test_phi_canary.py` re-run: 15 tests pass, including six input channels, seven sinks, positive controls, the log-shape rule, and the 7 new `test_extra_planted_formats_are_flagged_at_staging` cases (`SSN 123-45-6789`, `(555)123-4567`, `555-1234`, `MRN 12-34-56`, `MRN 1234 5678`, `DOB 03/04/1980`, `Born March 4, 1980`), each rendered into a real PDF and pushed through `parse_pdf` and `chunk_blocks`. I also called `find_patient_shaped` directly: it returns `national_id`, `phone`, `id_label`, `dob`, `dob` for the five formats, and `None` for `Open 09:00-13:00 fee 100.25`. Residual limit (bare names, unlabelled digit groups) is stated in the module docstring. |

**Score:** 5/5 truths verified. 0 present-but-behavior-unverified (kill recovery and idempotency are each exercised by a passing named test run here).

Golden-query set (phase goal, "alongside the corpus"): `data/golden/golden_queries_v0.yaml`, 43 queries (paraphrase 12, exact_term 8, cross_document 8, filtered 8, out_of_scope 7), `status: reviewed`, pinned to the corpus manifest SHA-256, no score fields. `tests/knowledge/test_golden_set.py` re-run: 21 tests pass (consistency with corpus, manifest pin, review fields, bucket minimums, role coverage, rejection of bad sets).

### Review-fix confirmations (WR-01..WR-06 against current code)

| Fix | Check performed | Result |
|-----|-----------------|--------|
| WR-01 crash switch removed from production | `grep -rn "KNOWLEDGE_TEST_CRASH_AT\|CRASH_ENV\|_crash_point\|os._exit"` over `services libs infra scripts`: the only hit is `services/notification/tasks.py:243`, a Phase 3 notification-worker exit (commit 958e440, 2026-11-11), unrelated to knowledge. In `services/knowledge` the variable is gone; `IngestActivities` takes `crash_hook` defaulting to `_no_crash`; `worker.py` passes none; the env-reading hook lives only in `tests/knowledge/ingest/crash_runner.py`. Not in `infra/docker-compose.yml` or `infra/.env*`. | VERIFIED |
| WR-02 page in hash | Diff read; chunker, store and golden tests pass; `CHUNKER_VERSION` bumped | VERIFIED |
| WR-03 empty manifest / retire-all | `documents` has `min_length=1`; `plan_run` raises `ManifestInvalid` when the vanished set equals all active documents; retiring a subset still works (tests pass) | VERIFIED |
| WR-04 render mode 3 | Regex widened to any PDF whitespace; parametrized positives and negatives pass; fixture still fails the document | VERIFIED |
| WR-05 detector | Diff read; 16 positives and 10 false-positive guards pass; corpus, fixtures, chunk budget, golden, renderer and canary tests all green; live text clean | VERIFIED |
| WR-06 CLI error type and plan_run audit | `_root_cause` unwraps to the first `ApplicationError`; workflow audits a `plan_run` failure then re-raises; unit and integration tests pass | VERIFIED |

### Required Artifacts

| Artifact | Expected | Status | Details |
|----------|----------|--------|---------|
| `scripts/generate_corpus.py`, `scripts/corpus_content.py` | seeded deterministic generator | VERIFIED | Two-process determinism and `--check` re-confirmed after the fixes |
| `data/corpus/` (13 PDFs + manifest) and `data/corpus/fixtures/` (7 PDFs + manifest) | hash-pinned corpus | VERIFIED | Unchanged bytes; manifest and stray-file tests pass |
| `services/knowledge/parsing/pdf_parser.py` | parser with furniture, OCR gate, hidden-text scan | VERIFIED | 69 parsing tests pass |
| `services/knowledge/chunking/chunker.py`, `tokens.py`, tokenizer asset | chunking within budget, versioned hash | VERIFIED | 244 chunks, max 188 tokens, hash includes page |
| `services/knowledge/records/*`, `phi_guard.py` | allow-listed renderers, widened detector | VERIFIED | wired into `activities/ingest.py` and `renderers.py` |
| `services/knowledge/migrations/versions/knowledge_0002_chunks.py`, `repository/*` | generation store | VERIFIED | live DB at this schema; `active_source_ids` helper added and used |
| `services/knowledge/workflows/*`, `activities/ingest.py`, `worker.py`, `ingest_cli.py` | Temporal ingestion | VERIFIED | integration tests through real Temporal pass |
| `services/provider/api/internal.py`, `repository/provider_repo.py` | availability export | VERIFIED | unchanged by the fixes |
| `data/golden/golden_queries_v0.yaml`, `services/knowledge/golden.py` | golden set v0 | VERIFIED | 21 tests pass |
| `tests/knowledge/**` | test coverage | VERIFIED | 485 passed |

### Key Link Verification

| From | To | Via | Status | Details |
|------|----|----|--------|---------|
| CLI | `IngestCorpusWorkflow` | `libs.temporal.start_ingest` | WIRED | unchanged; `format_failure` now unwraps the cause chain |
| Workflow | activities | `knowledge-tq` worker | WIRED | live worker healthy; integration tests run the workflow in a real Temporal test environment |
| Activities | crash hook | `IngestActivities(crash_hook=...)` | WIRED (test only) | injected only by `crash_runner.py`; production default is inert |
| Activities | embedder | validating `EmbedderClient` | WIRED | live chunks all embedded |
| Activities | catalog | `CatalogClientSource` over export routes | WIRED | 31,822 active catalog chunks |
| Stage/embed/activate | generations | one-transaction activation | WIRED | kill test and generation tests |
| Knowledge service | Patient service | none | NOT PRESENT (required) | `test_no_patient_client` passes |

### Data-Flow Trace (Level 4)

| Artifact | Data | Source | Real data | Status |
|----------|------|--------|-----------|--------|
| Active document chunks | text, vectors | parsed hash-pinned PDFs, real embedder | Yes, 244 | FLOWING |
| Active catalog chunks | text, vectors | Organization and Provider export routes over HTTP | Yes, 31,822 | FLOWING |

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Generator deterministic, matches committed | `generate_corpus.py --out` x2, SHA-256 compare against each other and `data/corpus` | identical (22 files) | PASS |
| Generator `--check` | `generate_corpus.py --check` | 0 differing, exit 0 | PASS |
| Knowledge unit and integration suite | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge -q -m "not e2e"` | 485 passed in 197 s (matches the reported count) | PASS |
| Kill recovery, PHI canary, golden, phi_guard, compose pins | targeted run of the five files | 112 passed in 39 s; kill output 24 -> 24 -> 24 at all three points | PASS |
| Parsing and manifest suites | `pytest tests/knowledge/parsing tests/knowledge/corpus/test_manifest.py` | 107 passed | PASS |
| Detector direct call | `find_patient_shaped` on new formats and a time/fee string | flagged / not flagged as expected | PASS |
| Widened detector over live text | all 64,178 lines of the 32,066 active live chunks | 0 hits | PASS |
| Baseline claim | `scripts/compare_test_outcomes.py` 04-TEST-FINAL vs 05-TEST-FINAL | "no new failures", exit 0 | PASS |

### Probe Execution

Step 7c: SKIPPED. The phase declares no `probe-*.sh` scripts.

### Pre-existing failure claim (Phase 4 baseline)

Spot-checked, not re-run in full (about 75 minutes; instructed not to). `05-TEST-FINAL.txt` (written before the fixes) records 15 non-e2e failures and 33 e2e failures plus 21 e2e errors, all trace-propagation, Debezium/outbox and Phase 3 flows. The comparison script reports no new failures against the Phase 4 final outcome. The six review fixes touched only `services/knowledge/**` and `tests/knowledge/**` (verified with `git diff --name-only 733a431^ aaa815f`), so they cannot add failures outside the knowledge suite, and that suite is fully green (485 passed). The earlier verification's confirmation that Phase 5 changed no file under `libs/` beyond `embedding.py`, `temporal.py`, `temporal_policies.py`, and no service beyond `knowledge` and `provider` still holds.

### Requirements Coverage

| Requirement | Source plan(s) | Description | Status | Evidence |
|-------------|----------------|-------------|--------|----------|
| ING-01 | 05-01 | Seeded deterministic generator, hard cases | SATISFIED | determinism, `--check`, fixtures |
| ING-02 | 05-07 (also 05-02) | Parse with structure, strip furniture, OCR fails loud | SATISFIED | 69 parsing tests, `OcrRequiredError` through ERROR_TYPES |
| ING-03 | 05-03, 05-06, 05-07, 05-08 | Chunk by type within budget, provenance | SATISFIED (A19 override) | budget test, live columns, hash now covers page |
| ING-04 | 05-03, 05-04, 05-07, 05-08, 05-10 | One record per entity, no appointment/slot/patient fields | SATISFIED (A23 override) | allow-list renderers, no-Patient test, live store |
| ING-05 | 05-06, 05-07, 05-08, 05-09 | Idempotent, recoverable, generation swap, Temporal per-document status | SATISFIED | kill test (3 points), generation tests, WR-03 and WR-06 tests |
| ING-06 | 05-04, 05-07, 05-09 | PHI canary, logs ids/hashes/counts | SATISFIED | canary test with 7 new formats; log-shape rule |

Orphaned requirements: none. REQUIREMENTS.md maps exactly ING-01 to ING-06 to Phase 5 and all six appear in PLAN frontmatter. Some SUMMARY `requirements-completed` fields are empty (05-02, 05-03, 05-05, 05-06); bookkeeping only.

### Anti-Patterns Found

| File | Line | Pattern | Severity | Impact |
|------|------|---------|----------|--------|
| - | - | No TBD, FIXME, XXX, TODO, HACK or PLACEHOLDER in the changed non-test files under `services`, `libs`, `scripts` | none | Debt-marker gate clear |

### Code review (05-REVIEW.md) and security gate

05-REVIEW.md: 0 critical, 6 warning, 7 info. 05-REVIEW-FIX.md: all 6 warnings fixed (WR-01..WR-06), checked above against current code. 05-SECURITY-GATE.json (Semgrep Passed, atlas-code-reviewer APPROVED) predates the fixes; 05-REVIEW-FIX.md records Semgrep `p/python` with 0 findings on each changed source file. I did not re-run Semgrep. The seven info findings (IN-01..IN-07) were out of the fix scope and remain open as low-priority notes.

## Pending deploy step (not a gap)

The live `knowledge-worker` container (image `smarthealth-knowledge-worker`, built 2026-12-11 15:07 +0500, before the fixes at 21:24 to 21:32) still runs the pre-fix code. I confirmed inside the container that `CHUNKER_VERSION = "2026-12-08.1"` and that it holds no crash switch at all. The live index is therefore still the pre-fix one: all 32,066 active chunks carry chunker version `2026-12-08.1`, with the page not yet in the hash. After the image is rebuilt and redeployed, the next ingest re-stages and re-embeds every document and catalog record once (intended by D-17: the version bump changes both chunk and document hashes), after which repeat runs write nothing again. Consequences to plan for:

1. No success criterion requires the live index to carry `2026-12-11.1`. SC1 to SC5 are about behavior of the generator, chunker, store, ingestion and canary, all proven by tests on the current code; the live store satisfies the criteria at its current version.
2. `tests/e2e/test_knowledge_ingest.py::test_full_run_is_visible_in_temporal_and_the_store` asserts `chunker_version == CHUNKER_VERSION` imported from the repo code (line 277 of the test file). Against the live stack with the old worker it would fail until the worker is rebuilt and one ingest has run. I did not run it (the instructions say not to run e2e against the live stack unless necessary); this is derived from reading the test and querying the live version, not from a run. Re-run the three e2e tests after the redeploy.
3. The first post-deploy ingest will re-embed about 32,000 chunks; budget that time and the embedder's memory cap.

## Warnings (do not block the phase; recommend tracking into Phase 6 or a follow-up)

1. **SC3 reading (A23).** In the live store, 1,388 active catalog entities are absent (name safety bounds), so "each active entity is stored" holds under the owner-accepted reading, not the literal one. They are reported by id, and the e2e asserts the count equals the failure count. The failed rows are throwaway test data; a real clinic name with a 6+ digit run would also be refused. Worth a conscious note in Phase 9 documentation. With the widened WR-05 detector, a real name that happens to contain a labelled-id or date-like phrase would also be refused; the live rows do not trip it today.
2. **PHI detector limits.** WR-05 widened the detector (dashed national ids, labelled ids, DOB lines, parenthesised and seven-digit phones) but bare names and unlabelled digit groups remain undetectable by pattern; the docstring says so. The corpus is synthetic and hash-pinned and the catalog is allow-listed, so exposure today is low; it matters if real documents are ever ingested.
3. **Wholesale corpus replacement now refused (WR-03 judgement call).** Replacing every document id in one run fails with `ManifestInvalid`; a deliberate full swap would need an explicit flag that does not exist yet.
4. **Catalog scope all (D-18)** is owner-confirmed and tracked for the Phase 6 audience filter review. Chunks of every audience (admin 13, staff 28 document chunks) sit in one store; Phase 6 must enforce role and clinic scope in the search SQL.
5. **Live store contains throwaway test-clinic rows** from earlier phases' tests (31,822 catalog chunks). Not a Phase 5 defect, but Phase 6 relevance evaluation will run against it.
6. `05-VALIDATION.md` still reads `status: draft`, `nyquist_compliant: false`. Bookkeeping only.

### Human Verification Required

None. Behavior-dependent truths (generation swap on kill, idempotent re-run, PHI sink checks, plan_run failure audit, retire-all refusal) were exercised by tests run during this verification.

### Gaps Summary

No gaps. The phase goal is achieved on the current code: the corpus and catalog are ingested as provenance-tagged embedded chunks in `knowledge_db` through an idempotent, recoverable Temporal ingestion, the PHI canary passes (now with seven extra identifier formats), and the golden set exists and is owner-reviewed. The review fixes did not regress any success criterion. Two literal-wording deviations (page NULL on catalog chunks, safety-refused entities) stay recorded as owner-accepted overrides from 05-CONTEXT.md A19 and A23; the A23 acceptance date is not stated in the source, so the owner may wish to re-confirm it. The live worker and index have not yet been redeployed with the fixes; that is a deploy step, listed above.

---

_Verified: 2026-12-11_
_Verifier: Claude (gsd-verifier)_
