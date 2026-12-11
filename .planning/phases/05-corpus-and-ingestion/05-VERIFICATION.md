---
phase: 05-corpus-and-ingestion
verified: 2026-12-11T20:00:00Z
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
covered_digest: "v2:sha256:38d5f021693f2e7f1163a323ee2c134280a9100d1dd2ecc8a0a74808d7e1a0e0"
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
---

# Phase 5: Corpus and Ingestion Verification Report

**Phase Goal:** Synthetic clinic documents and operational catalog data become provenance-tagged, embedded chunks in `knowledge_db`. They arrive through an idempotent, recoverable Temporal ingestion that no patient data can enter. A hand-written golden-query set exists alongside the corpus.
**Verified:** 2026-12-11
**Status:** passed
**Re-verification:** No, initial verification

SUMMARY.md claims were not taken as evidence. Every truth below was checked against the code, the committed corpus, the live `knowledge_db`, and test runs executed during this verification.

## Goal Achievement

### Observable Truths (ROADMAP success criteria)

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | Running the seeded generator twice yields identical PDFs (13 documents, hard cases present). Parsing keeps headings and tables, drops running header and footer. Image-only page fails the run loudly. | VERIFIED | Ran `scripts/generate_corpus.py --out` twice into separate scratch dirs: 22 files, SHA-256 lists identical, and identical to the committed `data/corpus` tree. `--check` reports "0 differing file(s)". Parsed the 7 fixtures directly: `fixture-image-only` raises `OcrRequiredError` (page 2), `fixture-render-mode-3` raises `HiddenTextError`, `fixture-table-span` yields one table block, two-column fixture reads clause order, furniture fixtures have no header or footer blocks. Hard cases are in the fixtures corpus; the 13-document corpus holds the five required document types (catalogue, policies, bios, FAQs, appointment and billing/cancellation policy). Corpus catalogue table spans pages (test passes). |
| 2 | Every stored chunk is one unit of meaning and none is truncated by the embedder token budget. Each chunk carries document id, page, section, clinic scope, audience, model, dimension, chunker version, content hash. | VERIFIED (override: A19, page NULL for catalog chunks) | Live `chunks` table has columns document_id, ordinal, page, section, clinic_id, audience, model, dimension, chunker_version, content_hash, token_count. All 32,066 rows have an embedding; one model (`all-MiniLM-L6-v2`), dimension 384, one chunker version. Sample stored text: one clause per chunk (`2.1 ...`, `3.2 ...`) with the section path prefix; an over-long clause is split into `~p1/~p2/~p3` parts, not truncated. Corpus max chunk tokens 188 (test output `max_tokens=188`), e2e asserts `token_count <= 200`. Embedder client rejects `truncated` flags (tests pass). Document chunks: 244/244 have page and section; catalog chunks have page NULL by A19. |
| 3 | Each active clinic, department and provider (specialties, availability templates) is stored as one self-contained text record from the export routes. No appointment, slot or patient-linked field is present. | VERIFIED (override: A23 reading) | Live active catalog generations: clinics, departments, providers, each one record per entity (`record`, `record-N` ordinals). Sample: "Provider: Dr. ..., General department, ... Specialties: ... Weekly hours: ..." . No `patient`, `appointment` or `slot` column in `generations`, `documents`, `chunks` (e2e asserts it, passed). Renderers use an allow-list. Matches of "patient/slot" in catalog text are entity names of test rows ("Internal Patient Clinic", "No-Slots Clinic"), not patient or slot fields; no 6+ digit run in any catalog chunk. Knowledge service has no Patient client (`test_no_patient_client` passes). Provider availability-templates export is a new guarded route (`tests/provider/test_availability_export.py` passes). Caveat: 1,388 active entities in the live DB are absent from the store (487 clinics, 405 departments, 496 providers) because their names trip the safety bounds; they are reported by id. See Warnings. |
| 4 | Re-running unchanged input writes nothing; changing one document replaces only its changed chunks. Killing the worker mid-run leaves the previous generation fully visible. Every run is a Temporal workflow with per-document status. | VERIFIED | `tests/knowledge/store/test_generations.py` (unchanged-run writes nothing, one changed chunk replaced only, killed run keeps previous generation, activation in one transaction) all pass. `tests/knowledge/ingest/test_kill_recovery.py` kills a real subprocess with `os._exit(137)` at `after_stage`, `after_embed_batch_1`, `before_activate`; I saw active chunks `24 -> 24 -> 24` for all three. Real-stack e2e `tests/e2e/test_knowledge_ingest.py`: 3 passed (seed idempotent; `ingest-corpus`, 13 `ingest-document-*` and 3 `ingest-catalog-*` COMPLETED in Temporal; repeat runs B and C leave chunk, generation and document rows byte-identical by id and xmin). |
| 5 | A PHI canary test proves a planted patient identifier never reaches the vector store or any log line. Ingestion logs carry only ids, hashes and counts. | VERIFIED | `tests/knowledge/ingest/test_phi_canary.py` plants a fake name, MRN and phone through six input channels and searches seven sinks (table dumps, structlog, stdout/stderr, caplog, decoded Temporal history, Prometheus text, CLI output). It has positive controls that prove each sink detector can fail. Log-shape test asserts every `knowledge.*` event holds only bool, int, float, None or a short token string. Test runs in the default (non-e2e) suite and passed. Live store: no active chunk trips `find_patient_shaped`; compose has no crash switch set in the worker environment. Limits of the detector are in Warnings (WR-05). |

**Score:** 5/5 truths verified. 0 present-but-behavior-unverified (the behavior-dependent truths, kill recovery and idempotency, are each exercised by a passing named test, run here).

Golden-query set (phase goal, "alongside the corpus"): `data/golden/golden_queries_v0.yaml` has 43 queries (paraphrase 12, exact_term 8, cross_document 8, filtered 8, out_of_scope 7), `status: reviewed`, reviewer and date recorded, pinned to the corpus manifest SHA-256, no score fields. `tests/knowledge/test_golden_set.py` passes.

### Required Artifacts

| Artifact | Expected | Status | Details |
|----------|----------|--------|---------|
| `scripts/generate_corpus.py`, `scripts/corpus_content.py` | seeded deterministic generator | VERIFIED | Two-process determinism confirmed by me; matches committed output |
| `data/corpus/` (13 PDFs + manifest) and `data/corpus/fixtures/` (7 PDFs + manifest) | hash-pinned corpus | VERIFIED | Manifest verified reads, stray-file refusal covered by tests |
| `services/knowledge/parsing/pdf_parser.py` | parser with furniture, OCR gate | VERIFIED | Behavior confirmed on fixtures above |
| `services/knowledge/chunking/chunker.py`, `tokens.py`, vendored tokenizer asset | chunking within budget | VERIFIED | corpus budget test: 244 chunks, max 188 tokens |
| `services/knowledge/records/renderers.py`, `clinic_resolver.py`, `phi_guard.py` | allow-listed record renderers, detector | VERIFIED | wired into `activities/ingest.py` |
| `services/knowledge/migrations/versions/knowledge_0002_chunks.py`, `repository/{models,generations}.py` | generation store | VERIFIED | live DB at the new schema with generations/documents/chunks |
| `services/knowledge/workflows/*`, `activities/ingest.py`, `worker.py`, `ingest_cli.py` | Temporal ingestion | VERIFIED | `knowledge-worker` healthy; e2e passed |
| `services/provider/api/internal.py`, `repository/provider_repo.py` | availability export | VERIFIED | tests pass |
| `data/golden/golden_queries_v0.yaml`, `services/knowledge/golden.py` | golden set v0 | VERIFIED | see above |
| `tests/e2e/test_knowledge_ingest.py`, `tests/knowledge/**` | test coverage | VERIFIED | 432 passed, 3 e2e passed |

### Key Link Verification

| From | To | Via | Status | Details |
|------|----|----|--------|---------|
| CLI | `IngestCorpusWorkflow` | `libs.temporal.start_ingest` | WIRED | e2e starts a run through the CLI in the container |
| Workflow | activities | `knowledge-tq` worker with the parse pool | WIRED | worker container healthy and polling; runs COMPLETED |
| Activities | embedder | validating `EmbedderClient` | WIRED | live chunks all embedded, 0 NULL |
| Activities | catalog | `CatalogClientSource` over export routes | WIRED | 31,822 active catalog chunks across three entity types |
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
| Generator deterministic, matches committed | `generate_corpus.py --out` x2, SHA-256 compare | identical, equals `data/corpus` | PASS |
| Generator `--check` | `generate_corpus.py --check` | 0 differing | PASS |
| Parser hard cases | direct `parse_pdf` on fixtures | OcrRequired, HiddenText raised; tables and furniture as expected | PASS |
| Knowledge unit and integration suite | `pytest tests/knowledge -m "not e2e"` | 432 passed in 190 s (includes 3 kill points and the PHI canary) | PASS |
| Real-stack ingest e2e | `SMARTHEALTH_E2E_REQUIRE_STACK=1 pytest tests/e2e/test_knowledge_ingest.py -m e2e` | 3 passed in 89 s | PASS |
| Related guards | provider availability export, service isolation, dependency extras, Prometheus config, connection budget | 74 passed (budget 256 of 297) | PASS |
| Baseline claim | `compare_test_outcomes.py` 04-TEST-FINAL vs 05-TEST-FINAL, and 04-TEST-BASELINE vs 05-TEST-FINAL | "no new failures", exit 0 both times | PASS |

### Probe Execution

Step 7c: SKIPPED. The phase declares no `probe-*.sh` scripts.

### Pre-existing failure claim (Phase 4 baseline)

Confirmed, not assumed:
- Sorted FAILED/ERROR id sets of `04-TEST-FINAL.txt` and `05-TEST-FINAL.txt` are identical (69 ids each). One id (`test_phase3_trace.py::test_one_booking_is_one_connected_trace...`) is FAILED in Phase 4 and ERROR in Phase 5, a failure-mode flap of the same test.
- `scripts/compare_test_outcomes.py` prints "no new failures" for Phase 4 final and for Phase 4 baseline against the Phase 5 file.
- Phase 5 changed no file under `libs/` apart from `embedding.py`, `temporal.py`, `temporal_policies.py`, and the only service outside `knowledge` it touched is Provider (`api/internal.py`, `provider_repo.py`). It touched nothing in scheduling, notification, visit or the observability libraries that the 15 non-e2e failures concern.
- I re-ran two of the failing non-e2e tests (`test_service_client.py::test_request_inside_an_active_span_carries_traceparent`, `scheduling/test_outbox.py::test_outbox_row_carries_the_active_spans_traceparent`) with the recorded `OTEL_SDK_DISABLED=true`. Both fail on a missing traceparent, a trace-context failure with no relation to ingestion. Phase 4's VERIFICATION records the e2e red set as the lost Debezium replication slots, accepted by the owner as "no worse than baseline".
- The non-e2e and e2e suites were not re-run in full here (about 75 minutes); the claim rests on the recorded outcome files, the comparison script, the diff of changed files, and the spot-checks above.

### Requirements Coverage

| Requirement | Source plan(s) | Description | Status | Evidence |
|-------------|----------------|-------------|--------|----------|
| ING-01 | 05-01 | Seeded deterministic generator, hard cases | SATISFIED | determinism and fixtures verified |
| ING-02 | 05-07 (also 05-02 implementation) | Parse with structure, strip furniture, OCR fails loud | SATISFIED | parser behavior and `OcrRequiredError` through ERROR_TYPES |
| ING-03 | 05-03, 05-06, 05-07, 05-08 | Chunk by type within budget, provenance | SATISFIED (A19 override) | live columns, 0 truncation, token cap |
| ING-04 | 05-03, 05-04, 05-07, 05-08, 05-10 | One record per entity, no appointment/slot/patient fields | SATISFIED (A23 override) | live store, allow-list, no-Patient test |
| ING-05 | 05-06, 05-07, 05-08, 05-09 | Idempotent, recoverable, generation swap, Temporal per-document status | SATISFIED | tests and e2e |
| ING-06 | 05-04, 05-07, 05-09 | PHI canary, logs ids/hashes/counts | SATISFIED | canary test passes with controls |

Orphaned requirements: none. REQUIREMENTS.md maps exactly ING-01 to ING-06 to Phase 5 and all six appear in PLAN frontmatter. (Plan 05-05 declares RET-04 as advanced, which is outside this phase's requirement list and consistent with its notes.) Note that some SUMMARY `requirements-completed` fields are empty (05-02, 05-03, 05-05, 05-06); this is a bookkeeping gap only, since PLAN frontmatter and REQUIREMENTS.md both account for every ID.

### Anti-Patterns Found

| File | Line | Pattern | Severity | Impact |
|------|------|---------|----------|--------|
| - | - | No TBD, FIXME, XXX, TODO, HACK or PLACEHOLDER in `services/knowledge`, `libs/{embedding,temporal,temporal_policies}.py`, generator, seed script or provider export | none | Debt-marker gate clear |

### Code review (05-REVIEW.md) and security gate

05-REVIEW.md: 0 critical, 6 warning, 7 info. 05-SECURITY-GATE.json: Semgrep Passed (42 files, 0 findings), atlas-code-reviewer verdict APPROVED with three minor follow-ups. None of the review warnings breaks a success criterion. I independently reproduced three of them:

- WR-02 (confirmed in code): `content_hash` omits `page`, so a carried chunk keeps a stale page after a repin that only moves text between pages.
- WR-03 (confirmed in code): `CorpusManifest.documents` has no `min_length`, so a valid empty manifest would retire every document.
- WR-04 (confirmed by running it): the render mode 3 regex `3 Tr` matches `b"BT 3 Tr (x)"` but not `3\nTr` or `3  Tr`.
- WR-05 (confirmed by running it): `find_patient_shaped` returns None for `123-45-6789`, `(555)123-4567`, `MRN 12-34-56` and a `DOB 03/04/1980` line. The canary test plants formats the detector already catches, so it cannot fail on these.
- WR-01: the crash switch is not set in the running `knowledge-worker` environment (0 matches); the weakness is the absence of a startup guard, not an active exposure. WR-06 (CLI reports `Activity` error type for a `plan_run` failure) was not re-run.

## Warnings (do not block the phase; recommend tracking into Phase 6 or a follow-up)

1. **SC3 reading (A23).** In the live store, 1,388 active catalog entities are absent from the store (name safety bounds), so "each active entity is stored" holds under the owner-accepted reading, not the literal one. Every such entity is reported by id and the e2e asserts the count equals the failure count. The failed rows are throwaway test data; a real clinic name with a 6+ digit run would also be refused. Worth a conscious note in Phase 9 documentation.
2. **PHI detector coverage (WR-05).** SC5 is proven for the planted formats and for the allow-list and hash-pin channels. The last-layer detector does not catch dashed national IDs, run-together phone numbers or date-of-birth text. The corpus is synthetic and hash-pinned, and the catalog is allow-listed, so the exposure today is low; it matters if real documents are ever ingested.
3. **Stale page on carried chunks (WR-02)** is a silent citation error risk for Phase 6, which cites `page`.
4. **Empty-manifest wipe (WR-03)** and **hidden-text regex (WR-04)** are hardening items.
5. **Catalog scope all (D-18)** is owner-confirmed and tracked for the Phase 6 audience filter review. All audiences' chunks (admin 13, staff 28 document chunks) sit in the same store; Phase 6 must enforce role and clinic scope in the search SQL.
6. **Live store contains throwaway test-clinic rows** from earlier phases' tests (31,822 catalog chunks). Not a Phase 5 defect, but Phase 6 relevance evaluation will run against it.
7. Validation file `05-VALIDATION.md` still reads `status: draft`, `nyquist_compliant: false`. Bookkeeping only.

### Human Verification Required

None. Behavior-dependent truths (generation swap on kill, idempotent re-run, PHI sink checks) were exercised by tests run during this verification.

### Gaps Summary

No gaps. The phase goal is achieved: the corpus and catalog are ingested as provenance-tagged embedded chunks in `knowledge_db` through an idempotent, recoverable Temporal ingestion, the PHI canary passes, and the golden set exists and is owner-reviewed. Two literal-wording deviations (page NULL on catalog chunks, safety-refused entities) are recorded as owner-accepted overrides taken from 05-CONTEXT.md A19 and A23; the A23 acceptance date is not stated in the source, so the owner may wish to re-confirm it.

---

_Verified: 2026-12-11_
_Verifier: Claude (gsd-verifier)_
