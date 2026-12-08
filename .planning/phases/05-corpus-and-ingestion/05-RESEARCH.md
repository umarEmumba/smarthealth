# Phase 5: Corpus and Ingestion - Research

**Researched:** 2026-12-08
**Domain:** Deterministic synthetic PDF corpus, PDF parsing/chunking, operational-record rendering, idempotent Temporal ingestion into pgvector (`knowledge_db`), PHI safety
**Confidence:** HIGH on everything measured or read this session (spikes, repo code, installed versions); MEDIUM on design recommendations that were reasoned but not exercised end to end (marked `[ASSUMED]`).

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions

**Phase and ordering**
- **D-01:** Keep Phase 5 whole, but plan it in two clean halves so the ROADMAP split stays a one-step fallback. Half A (pure code, no database): generator, parser, chunker, operational-record renderers, golden set v0 (ING-01, ING-02, ING-03, the pure part of ING-04). Half B (durable): chunk schema and migration, generation swap, Temporal workflows, PHI canary (ING-04 persistence, ING-05, ING-06). No Half A plan may import SQLAlchemy, Temporal or the embedder client, which is what makes the split cheap. If planning shows more than about 8 plans, split with `/gsd-phase` at that line. — **Reversibility:** reversible — a plan-level grouping only.
- **D-02:** Half A's chunker takes a token counter as an injected callable, so unit tests run with a fake counter and the real tokenizer is only needed for the budget test and ingestion.

**Corpus content and scope**
- **D-03:** Two fictional clinics, "clinic A" and "clinic B", plus a network-wide set. The corpus is about 10 to 14 PDFs: service catalogue (network), clinic policies (one per clinic), provider bios (per clinic), FAQs (network and one clinic-specific), appointment policy and billing/cancellation policy (network, with one clinic override). It stays small on purpose: the memory and throughput budgets in Phase 4 were measured on a few hundred chunks, and the golden set must be hand-written from it.
- **D-04:** Audience labels are `public`, `staff` and `admin`, matching the Phase 6 role visibility (RET-02). Required coverage for the RBAC tests: at least one document that is clinic A only, one clinic B only, one network-wide, and one staff-only (for example an internal escalation and refund-approval procedure), plus one admin-only document. Each document carries its audience and clinic scope in a sidecar manifest, not parsed out of the PDF text.
- **D-05:** Clinic scope on a chunk is a nullable `clinic_id` (null means network-wide). The synthetic clinics in the corpus are named after real catalog rows by a stable slug that the ingestion run resolves through the Organization catalog export, so a corpus document for clinic A binds to whatever UUID the seeded catalog gave clinic A. A document naming a clinic the catalog does not have fails its run loudly.
- **D-06:** The corpus contains no patient names, no patient identifiers and no appointment records. Provider names in bios are fictional and are not copied from the catalog rows (the bio is clinic content, not an export).

**Deterministic generator (ING-01)**
- **D-07:** Use `reportlab` with a fixed seed, `invariant=1` (so no timestamp or random document ID is written) and an embedded standard font only. Content comes from template functions fed by `random.Random(seed)`, never from the global RNG, the clock or dict ordering. Byte-identical output across two runs is the acceptance test (compare SHA-256 of each file), and the generated PDFs are committed under `data/corpus/` along with the manifest so ingestion never depends on running the generator. `reportlab` goes in a new optional extra (`corpus`), not the base dependencies. Needs the owner's legitimacy approval as a new dependency, as `fastembed` had in Phase 4. — **Reversibility:** reversible — dev-only dependency; PDFs are committed artifacts.
- **D-08:** The four hard cases are separate, named fixtures with their own tests, and also appear in the corpus proper: a two-column page (policies), a table spanning two pages with the header row repeated (service catalogue), a running header and footer on every page (all documents), and an image-only page (a deliberate fixture, kept out of the default corpus so a normal run succeeds; a flag includes it for the failing-run test).

**Parsing (ING-02)**
- **D-09:** `pdfplumber` is the primary extractor; `pypdf` is the fallback only if the spike shows pdfplumber fails a hard-case fixture. PyMuPDF is excluded (AGPL). The spike runs first, on the four hard-case fixtures, and its result decides pdfplumber versus pypdf before the parser is written.
- **D-10:** Page furniture removal: detect lines that repeat at the same vertical band on at least 60 percent of pages (minimum 3 pages) and drop them, with a page-number pattern as a second rule. Headings are detected from font size and weight relative to the document's body font, mapped to heading levels and kept as the section path. Tables use `extract_tables` and keep the repeated header row once, joined across the page break.
- **D-11:** Two-column pages are read column by column using the crop box split at the page midline, only on pages the layout check flags as two-column; single-column pages are untouched.
- **D-12:** Quality gate: a page with fewer than 20 extracted non-furniture characters and at least one embedded image is an OCR candidate and raises `OcrRequiredError`, which fails the document and the run loudly with the document id and page number (ids and counts only, no text). It is never ingested as empty. Hidden text (white or zero-size glyphs, text outside the crop box) is dropped at parse time, and the parser keeps `doc_id` and `page` on every block for the prompt-injection hygiene planned in Part B Week 5.
- **D-13:** The parser is a pure function from bytes to an ordered list of blocks (`heading`, `paragraph`, `table`, `list_item`) each with page and section path. It performs no I/O of its own.

**Chunking (ING-03)**
- **D-14:** One chunk per unit of meaning, by document type: a table row becomes one self-contained sentence that restates its column headings and its section; a policy is split at clause boundaries (numbered or lettered clause, or heading) and a whole clause is one chunk; an FAQ question and its answer are one chunk. Prose with no structure falls back to sentence-boundary splitting with `semchunk`, never mid-sentence.
- **D-15:** Token budget follows the Phase 4 outcome (embedder switched to `all-MiniLM-L6-v2`, 256-token window): target a ceiling near 200 tokens for the chunk text. Each chunk's stored text includes the section heading prefix, and the budget counts that prefix. The embedder client applies no query or passage prefix for MiniLM (the model's `query_instruction` is empty), but the budget code still reads the prefix length from the model spec so a later model change cannot silently overflow. A clause longer than the budget is split at sentence boundaries into numbered parts that each repeat the clause heading; the test asserts zero chunks are flagged `truncated` by the embedder.
- **D-16:** Chunk provenance columns, exactly the ones named by ING-03: `document_id`, `page`, `section`, `clinic_id` (clinic scope), `audience`, `model`, `dimension`, `chunker_version` and `content_hash`. `chunker_version` is a constant string bumped by hand when any rule changes; a bump re-embeds every chunk, which is intended.
- **D-17:** `content_hash` is SHA-256 over a canonical string of chunk text plus `chunker_version`, `model` and `audience` and `clinic_id`, so a policy that only changes its audience still replaces its chunks. The deterministic chunk key is `(source_id, ordinal-in-section-path)` where `source_id` is the document id or the entity id, not the hash, so a one-word edit replaces one chunk and does not shift every later chunk's key.

**Operational records (ING-04)**
- **D-18:** One text record per active clinic, department and provider, rendered from the catalog export routes through the existing `CatalogClient`. Each record is self-contained: it names the entity, its parent (department's clinic, provider's department and clinic), specialties and availability. Inactive entities are not rendered, and an entity that turns inactive has its record removed in the next generation.
- **D-19:** Availability templates are weekly templates only and are rendered as plain sentences ("Mondays 09:00 to 13:00, clinic local time"), never as slots, never with a date, never with a booked or free state. The renderer takes the clinic timezone from the Organization export and writes it into the sentence.
- **D-20:** **Gap to close:** the Provider export `GET /internal/catalog/providers` currently returns `{id, department_id, full_name, specialties, is_active}` and carries no availability templates, but ING-04 requires them. Add them as a separate export route on Provider, `GET /internal/catalog/availability-templates` (keyset cursor, `{id, provider_id, weekday, start_time, end_time, is_active}`), guarded exactly like the other exports (audience `provider`, allowed caller `knowledge`, 401 wrong audience, 403 other caller). Extending the existing providers route was rejected because it would break the pagination contract Phase 4 tested. The research step must confirm the real `AvailabilityTemplate` column names before the route is written. — **Reversibility:** costly — a new inter-service contract that Phase 7's schedule-change consumer will also rely on.
- **D-21:** The record text is built from an allow-list of fields per entity type; any field not on the list is dropped. A test builds records from a fixture that includes a decoy `patient_id`, `appointment_id` and `slot_id` and asserts none reaches the output. There is no code path from the knowledge package to a Patient client (the Phase 4 architecture test stays green).
- **D-22:** Operational records are public audience and network-wide for clinics' public details (name, departments, providers, specialties, availability); the clinic's own `clinic_id` is set on every operational record so a clinic-scoped query can still filter on it. Staff-only operational detail is out of scope because the exports carry none.

**Chunk store and generation swap (ING-05)**
- **D-23:** Migration `knowledge_0002` creates three tables in `knowledge_db`: `generations` (id, source_kind, source_id, status `building|active|retired`, created_at, activated_at), `documents` (id, source_kind, source_id, title, audience, clinic_id, content_hash, last_status), and `chunks` (the D-16 columns plus `id`, `generation_id`, `text`, `embedding vector(384)`, `ordinal`, `token_count`). The `vector` dimension is fixed at 384, matching both the current model and the original candidate, and the HNSW index is created in this migration with `vector_cosine_ops`, `m=16`, `ef_construction=64`. The migration does not create the extension (D-04 of Phase 4). — **Reversibility:** one-way for the 384 column dimension — changing it needs a new column, a full re-embed and an index rebuild; the model name and dimension are also stored per chunk so a later change is detectable. The migration's downgrade drops the three tables only.
- **D-24:** Generation swap: ingestion writes a new generation's changed chunks with status `building`, and a single transaction flips the generation to `active` and the previous one to `retired`. Readers see only `active` generations, so a killed run leaves the previous generation fully visible. Unchanged chunks (same key and same `content_hash`) are carried into the new generation by updating `generation_id`, not re-embedded and not re-written as new rows, so a run on unchanged input writes nothing: no new generation row, no chunk row touched, and the test asserts row counts and `xmin` unchanged.
- **D-25:** Retired generations are pruned by a bounded retention rule: keep the active generation and the most recent retired one per source, delete older ones in the same maintenance activity. Pruning is idempotent and logged by count.
- **D-26:** Writes use asyncpg through SQLAlchemy in batches of 64 chunks; the knowledge database role has its own connection pool of at most 5 for ingestion, inside the Phase 4 connection budget.

**Temporal ingestion (ING-05)**
- **D-27:** Workflows run on the task queue `knowledge-tq` in a new `knowledge-worker` Compose service (same image as the knowledge API, different command), following the existing `services/visit/worker.py` pattern and `libs/temporal.py`. Workflow ids are deterministic: `ingest-document-{document_id}` and `ingest-catalog-{entity}`, with `WorkflowIDReusePolicy.ALLOW_DUPLICATE` and a conflict policy that rejects a second concurrent run of the same id, so two overlapping runs cannot double-process.
- **D-28:** `IngestCorpusWorkflow` fans out one child `IngestDocumentWorkflow` per document and one `IngestCatalogWorkflow` per entity type; each child reports a per-document status (`unchanged`, `replaced`, `created`, `deleted`, `failed`) that the parent returns and also writes to `documents.last_status`, so the run is visible in the Temporal UI and in the database. One failing document does not abort the others; the parent's result lists failures and the run is marked failed if any document failed.
- **D-29:** Activities: `parse_document`, `chunk_document`, `embed_chunks` (calls the embedder in batches with a bounded retry using the existing `libs/temporal_policies.py`), `write_generation` and `activate_generation`. Embedding happens in an activity, never on a request path. `write_generation` is idempotent on `(generation_id, chunk key)`, so an activity retry after a worker kill cannot duplicate rows.
- **D-30:** Parsing is CPU-bound, so `parse_document` runs on a thread pool sized to the container CPU limit (2 workers) with `max_concurrent_activities` equal to it, and the worker sets the Temporal `activity_executor` explicitly. The corpus is small, so this is about not starving the event loop, not about speed.
- **D-31:** There is an admin CLI, `python -m services.knowledge.ingest_cli`, that starts the corpus workflow and prints per-document status (ids, statuses, counts). There is no HTTP upload endpoint in this phase (the research deferred it). The CLI reads the committed `data/corpus/` manifest.

**PHI safety (ING-06)**
- **D-32:** Source allow-list: the only inputs ingestion accepts are the committed corpus manifest and the three catalog export routes plus the availability export. The ingestion package has no Patient client, no Patient URL and no import from any patient module, enforced by extending the Phase 4 architecture test to cover the new modules.
- **D-33:** PHI canary test: plant a canary patient identifier (a recognisable fake name, a fake MRN and a fake phone number) into a decoy patient-shaped source (a catalog fixture field, a PDF line and an export row), run the pipeline end to end against a test database, and assert the canary string is absent from every `chunks.text`, every stored column, and every captured log line and Temporal payload. The test runs in the default test run, not as an integration-only marker, using a fake embedder and the real pipeline code.
- **D-34:** Ingestion logs carry only ids, hashes, counts, statuses and durations, using `libs/observability/logging`. Document text and chunk text are never passed to a logger, an exception message or a span attribute; parse errors report document id, page number and error class only. A log-capture fixture used by the canary test also checks that no line longer than a fixed bound contains more than hashes and ids.

**Golden-query set v0**
- **D-35:** Stored as `data/golden/golden_queries_v0.yaml`, hand-written from the finished corpus by the owner or a reviewer, never generated by the embedder. About 40 queries across five buckets: paraphrase (about 10), exact-term (about 8), cross-document (about 8), out-of-scope (about 6), filtered (about 8, each carrying the role and clinic the query is asked as). Each entry has `id`, `bucket`, `query`, `expected` (a list of `document_id` plus optional section, graded relevant), `role` and `clinic`, and `notes`. Out-of-scope entries have an empty `expected` list and are used later to calibrate the abstain threshold. Phase 5 writes the file and a schema validator test (every `expected` document exists in the manifest, every bucket meets its minimum count, no duplicate ids); Phase 6 scores it.
- **D-36:** Because Claude drafts the corpus, the first pass of golden queries is a draft that the plan marks as needing a human review checkpoint before Phase 6 relies on it. The golden set must not be tuned to the embedder's results.

### Claude's Discretion
- Exact PDF page layout, fonts and styling, wording of the synthetic documents and the fictional clinic names, as long as D-03 to D-08 hold.
- Module layout under `services/knowledge/` (suggested: `corpus/`, `parsing/`, `chunking/`, `ingest/`, `workflows/`), test file layout, and the choice of `semchunk` for the fallback splitter as long as the sentence-boundary rule holds.
- Batch sizes, retry intervals and timeouts for activities within the existing policy helpers.

### Deferred Ideas (OUT OF SCOPE)
- Hybrid search (tsvector plus vector, RRF) — RET-09, a v2 requirement.
- A scheduled hash reconciler and the Kafka-driven freshness path — Phase 7 (FRESH-*).
- Admin PDF upload endpoint with size, MIME and magic-byte checks — deferred by the research; revisit after Phase 6 if time allows.
- OCR for image-only pages — out of scope by design; the loud failure is the requirement.
- Effective-date handling for superseded policy versions beyond the generation swap — revisit if Phase 6 evaluation shows stale-policy confusion.
- Rule-based PHI scrubber behind the allow-list — the allow-list and canary test cover the requirement; a scrubber is an extra layer for later.
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|------------------|
| ING-01 | Deterministic seeded generator for synthetic clinic PDFs incl. four hard cases | Determinism verified across processes, `PYTHONHASHSEED`, `TZ`, cwd and wall time with `invariant=1` (Spike 2); leaks without it (CreationDate, `/ID`); Standard-14 fonts; image fixture must avoid Pillow text rendering |
| ING-02 | Parse with headings/tables kept, furniture stripped; OCR-needing page fails loudly | pdfplumber handles all four hard cases + hidden text (Spike 1); concrete settings, furniture-before-OCR-gate ordering, render-mode-3 content-stream guard, two-column detection incl. table false positive |
| ING-03 | Chunk by type within token budget, zero truncated, full provenance | Effective MiniLM budget is 254 text tokens (256 incl. `[CLS]`/`[SEP]`); tokenizer parity with the embedder; semchunk works with a plain callable; schema columns and key/hash design |
| ING-04 | One self-contained record per clinic/department/provider from export routes; no appointment/slot/patient fields | Real column names for `AvailabilityTemplate`, exports for Organization/Provider, exact spec for the new availability export route, timezone source, allow-list renderer |
| ING-05 | Idempotent, recoverable Temporal ingestion with generation swap and per-document status | Verified `WorkflowIDConflictPolicy.FAIL` + `ALLOW_DUPLICATE`, executor behaviour, staged-chunk data flow (no text in history), carry-over inside the flip transaction, xmin proof, kill/recovery test pattern |
| ING-06 | PHI canary + ids/hashes/counts-only logs | Four-sink canary harness (structlog capture, capsys, caplog, Temporal history JSON, DB dump), manifest hash pin, allow-list; open question on in-PDF canary interpretation |
</phase_requirements>

## Summary

Phase 5 is buildable exactly as decided, with **no hard blocker**. Every library the CONTEXT names works with the real model, the real tokenizer and the pinned Postgres image: pdfplumber 0.11.11 passed all four hard-case fixtures plus hidden text (so `pypdf` is not needed and should not be added), reportlab 5.1.3 produces byte-identical PDFs with `invariant=1`, semchunk 4.1.1 accepts a plain token-counter callable, and `pgvector` 0.5.1 binds `Vector(384)` through SQLAlchemy+asyncpg with no codec registration and no numpy, HNSW creation works in an Alembic migration under the non-superuser role, and the `xmin`-unchanged property holds when the diff is computed before writing.

There are, however, **eleven places where the CONTEXT text needs a refinement or an explicit decision** (section "CONTEXT Conflicts and Refinements"). The ones that change plan shape: (1) the new Provider route must use the real column name `day_of_week` (0=Monday..6=Sunday), not `weekday`, and a per-provider availability route already exists and is already widened to the knowledge token; (2) there is no "stable slug" in the Organization export (`{id, name, timezone, is_active}`) and no uniqueness on clinic name, and **no seeded clinic A/B exists in the catalog**, so a catalog-seed step is needed; (3) the knowledge image has no tokenizer, so a vendored `tokenizer.json` plus the `tokenizers` package must join the `knowledge` extra (and `tests/libs/test_dependency_extras.py` pins that extra exactly); (4) generation carry-over must happen **inside** the flip transaction, otherwise a killed run shrinks the still-active generation; (5) chunk text and vectors must not travel through Temporal history, so activities exchange ids and counts and hand data over through staged `building` rows; (6) D-33's "PDF line" canary cannot be satisfied for a manifested PDF without the deferred scrubber, so it must be interpreted as an un-manifested or hash-mismatched PDF that the allow-list refuses.

The host `.venv` has none of `pgvector`, `pdfplumber`, `semchunk`, `tokenizers`, `reportlab` or Pillow installed, and `tests/libs/test_service_isolation.py` imports `services.knowledge.repository.models` at collection time, so adding a `pgvector` import to the models file breaks collection until the `knowledge` extra is installed in `.venv`. Installing needs the owner's package-legitimacy approval (all four new direct packages scored SUS from the seam, for "too-new latest release" and "unknown downloads" only; package ages are 3 to 17 years).

**Primary recommendation:** Plan Half A as pure, injected-dependency code driven by the spike's concrete parser settings and a vendored MiniLM `tokenizer.json`; plan Half B around per-source generations whose chunks are staged (text first, embeddings filled by a resumable activity) and activated, with carry-over and the status flip in one transaction; keep all inter-activity data in the database and only ids/counts in Temporal payloads.

## CONTEXT Conflicts and Refinements

None of these is a factual blocker for the locked decisions; each is a correction of a detail or a gap the planner must decide on. "Needs owner decision" is flagged.

| # | CONTEXT item | Finding | Recommended handling |
|---|--------------|---------|----------------------|
| C1 | D-20 route fields `{id, provider_id, weekday, start_time, end_time, is_active}` | Real columns (see Standard Stack, in-repo values): `day_of_week` (SmallInteger, 0=Mon..6=Sun, CHECK 0..6), `start_time`/`end_time` (naive `Time`, clinic-local), plus `department_id`, `slot_duration_minutes`, `effective_from`, `effective_to`, `is_active`, `deactivated_at`. A per-provider route `GET /internal/providers/{provider_id}/availability` already exists and is already widened to the knowledge service token (`allowed_services=frozenset({"scheduling", "knowledge"})`). | Keep the new bulk route (keyset, no N+1, reusable by Phase 7). Export `{id, provider_id, day_of_week, start_time, end_time, effective_from, effective_to, is_active}`; do **not** export `slot_duration_minutes` or `department_id` (not needed, and "slot" vocabulary should not leave Provider). Name the field `day_of_week`, matching `AvailabilityRef`. Fallback if the contract is contested: call the existing per-provider route per provider (N+1, no Provider change). |
| C2 | D-05 "stable slug resolved through the Organization catalog export" | `ClinicExport` has `{id, name, timezone, is_active}`, no slug; `clinics.name` has no unique constraint (grep of the model and migration found no unique clause). The live catalog also holds many throwaway rows from earlier test runs, and **no seeded "clinic A / clinic B" exists** (only `scripts/loadtest_seed.py`, which creates a load-test clinic). | **Needs owner decision (low risk):** manifest maps `clinic_slug` to an exact catalog `name`; the resolver matches active clinics by exact name and fails loudly on 0 or >=2 matches. Add an idempotent seed script (admin through the gateway, like `loadtest_seed.py`) that creates the two corpus clinics, their departments, providers, specialties and weekly templates, so ING-04 and the e2e checks have deterministic data. |
| C3 | D-10 "minimum 3 pages" for furniture detection | A 2-page document keeps its header and footer under that rule (spike: table_span fixture, 2 pages, furniture survived as paragraphs). Provider bios or short FAQs may well be 1 or 2 pages. | Keep 60%/3 pages for lines anywhere, **add** a margin-band rule (top or bottom 8% of page height) that fires when a digit-normalised line repeats on every page of a doc with >=2 pages, and add a corpus test that no stripped-header string survives in any block of any corpus document. Single-page docs: page-number pattern only (or generate corpus docs with >=2 pages). |
| C4 | D-12 OCR gate counts "non-furniture characters" | With a real running header on the image-only page, raw char count was 100 (>=20) and the gate would **not** fire; it only fires after furniture removal (spike: `image_page3.pdf`). | Order is fixed: hidden-text filter, furniture removal, tables excluded from prose count, **then** the gate. Furniture statistics must include the image-only page. |
| C5 | D-07 "embedded standard font only" | Reportlab's Standard-14 fonts (Helvetica, Helvetica-Bold) are referenced by name and **not embedded** (zero `FontFile` entries in the output). That is what makes them deterministic; a TTF subset (Vera) was also stable across two runs in one process but was not tested across processes. | Use Standard-14 fonts. Reword as "standard (non-embedded) fonts". For the image-only fixture generate pixels from `random.Random(seed)` bytes, **not** `PIL.ImageDraw.text` (Pillow's default font and FreeType build vary by version). Use `pageCompression=0` so page streams do not depend on the platform zlib. |
| C6 | D-24 carry unchanged chunks by `UPDATE generation_id` | If the move happens while staging, a kill before the flip leaves the **active** generation missing its carried chunks (they now point at the `building` one), violating "killed run leaves previous generation fully visible". | Carry-over runs **inside the activation transaction**, together with both status updates. The staged `building` rows contain only new or changed chunks. |
| C7 | D-24 "a run on unchanged input writes nothing" vs D-28 "also writes `documents.last_status`" | An unconditional status write on every run touches `documents` rows (new `xmin`) even when nothing changed. | `UPDATE documents SET last_status=:s WHERE id=:id AND last_status IS DISTINCT FROM :s`. Then the **second** consecutive unchanged run writes nothing at all; the proof test must compare snapshots between run 2 and run 3 for all three tables, and between run 1 and 2 for `chunks` and `generations` only. |
| C8 | D-29/D-30 five activities, `parse_document` sync on thread pool | Parsed blocks, chunk text and vectors would have to travel between activities, i.e. through workflow history (2 MB per payload, 4 MB gRPC message, 50 MB / 51,200 events per history), and chunk text in history is visible in the Temporal UI/DB. | Activities exchange ids, hashes and counts only. Hand-over is via staged `building` rows (text first, `embedding` NULL, later filled by a resumable `embed_chunks`). `embedding` must therefore be nullable; activation asserts zero NULLs. Details and two options for the CPU-bound step under "Pattern 4". |
| C9 | D-33 canary "a PDF line" | There is no scrubber (deferred), so a canary line inside a manifest-listed PDF is chunked verbatim; nothing can make it absent. Free-text fields that are on the allow-list (clinic, department, provider names, specialties) are a residual channel too. | **Needs owner decision:** interpret the PDF vector as (a) a PDF that is **not in the manifest** or whose SHA-256 differs from the manifest pin is refused, and (b) a manifest entry with an extra key (decoy `patient_id`) is rejected by a strict (`extra="forbid"`) manifest schema. Catalog vector: decoy keys in export rows are dropped by the allow-list. Optional hardening: bound allow-listed name fields (length cap, reject digit runs of 6+ and `@`) and fail the record. |
| C10 | D-09 fallback `pypdf`; D-07 extras layout | The spike shows pdfplumber passes every hard case, so `pypdf` is **not** added (pypdf has no table support, no colour or size filter, and includes hidden text). The worker runs in the **knowledge** image, so `pdfplumber`, `semchunk` and `tokenizers` belong in the `knowledge` extra, not only `corpus`; `reportlab` alone goes in `corpus`. `tests/libs/test_dependency_extras.py:57` pins `knowledge == ["pgvector==0.5.1"]` exactly. | Update that test in the same commit as `pyproject.toml`. Base `dependencies` unchanged (the other images must not grow). |
| C11 | D-27 reuse of `libs/temporal.py` | `start_once` hard-codes `USE_EXISTING` + `REJECT_DUPLICATE`; `REJECT_DUPLICATE` would refuse every re-run of `ingest-corpus` after the first. Child workflows expose `id_reuse_policy` but **no** `id_conflict_policy` in 1.34.0. | Add an ingestion starter next to it with `id_conflict_policy=WorkflowIDConflictPolicy.FAIL` and `id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE` (verified). For children, a concurrent start of a live id fails the second parent with `WorkflowFailureError` (verified); the parent id `ingest-corpus` with `FAIL` stops overlapping corpus runs at the top. |

## Project Constraints (from CLAUDE.md)

- Stack is mandated: Python 3.12, FastAPI, PostgreSQL (asyncpg via SQLAlchemy 2.0 async), Temporal, Docker Compose. `requires-python = ">=3.12,<3.13"`.
- **Async only**: never a sync driver (`psycopg2`) inside `async def`; sync code only in plain `def` run on a thread pool. Alembic uses the `run_sync` bridge (already how knowledge's `env.py` works).
- httpx only for outbound HTTP, never `requests`.
- Pydantic models are serialised before crossing process boundaries; do not pass raw Pydantic model instances as task arguments (use dataclasses or dicts, as the visit workflows do).
- structlog JSON logs with trace correlation; **never log PHI**; the codebase convention is ids/counts only.
- Pin exact versions; new packages need the owner's legitimacy approval gate (precedent: plans 01.1-04, 02-06, 03-01, 04-05).
- Atlas global rules apply: never expose secrets, never log PHI, never make destructive DB changes without a rollback script (the `knowledge_0002` downgrade is that script), never skip the `atlas-code-reviewer-agent` gate, **document Semgrep status for BE changes**, end with the standard final-response format.
- GSD workflow enforcement: file edits only through a GSD command (this research is run by `/gsd-plan-phase`).
- `security_enforcement: true`, ASVS level 1, block on `high` (`.planning/config.json`).
- `workflow.nyquist_validation: true`, so a Validation Architecture section is included.

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| Synthetic PDF generation | Build tooling (`scripts/`, host) | Repo (committed artifacts) | Dev-only dependency; generated bytes are committed so ingestion never runs the generator |
| PDF parse and chunk (pure functions) | Knowledge worker process (CPU thread pool) | Host tests | Pure bytes-to-blocks-to-chunks; no I/O; tested with fake token counter |
| Token counting | Knowledge worker (vendored tokenizer) | Embedder (authoritative `truncated` flag) | The embedder's tokenizer is the source of truth; the worker counts with the identical file and the embedder flag is the runtime guard |
| Embedding | Embedder service (HTTP) | Knowledge worker (client) | Model lives in one memory-capped container; worker is a client only, never on a request path |
| Catalog reads | Organization and Provider internal export routes | Knowledge worker (`CatalogClient`) | Database-per-service; only guarded exports reach knowledge |
| Operational-record rendering | Knowledge worker (pure renderer, allow-list) | Provider/Organization (field supply) | Allow-list at the consumer is the PHI boundary |
| Chunk store, generations, swap | `knowledge_db` (PostgreSQL + pgvector) | Knowledge worker (writer) | The flip is a single DB transaction; readers (Phase 6) see only `active` |
| Durable orchestration | Temporal (`knowledge-tq`) | Knowledge worker, CLI starter | Per-document status, retries, visibility; payloads carry ids/counts only |
| Admin trigger | CLI inside the worker container | None | No HTTP upload endpoint this phase |
| PHI boundary | Allow-list renderer + manifest pin + architecture test | Log/payload discipline | No Patient client, no patient imports, no free text in logs |

## Standard Stack

### Core
| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| pdfplumber | 0.11.11 | Primary PDF text, font size, colour, tables | [VERIFIED: PyPI JSON API] latest 0.11.11, first upload 2015-08-24, MIT; passed all hard-case fixtures in Spike 1; `pip install --dry-run` against the project `.venv` resolves with no pin conflicts |
| semchunk | 4.1.1 | Sentence-boundary fallback splitter | [VERIFIED: PyPI JSON API] latest 4.1.1, MIT, only dependency `tqdm`; accepts a plain `token_counter` callable (tested with the real MiniLM tokenizer) |
| tokenizers | 0.23.3 | Exact MiniLM token counts in the knowledge image | [VERIFIED: PyPI JSON API] latest 0.23.3, Apache-2.0; counts equal the embedder's `token_count` for every text that fits the window (tested) |
| pgvector (python) | 0.5.1 | `Vector(384)` SQLAlchemy type | Already pinned in the `knowledge` extra and approved at the 04-05 gate; verified with SQLAlchemy 2.0.52 + asyncpg 0.31.0, no numpy, no `register_vector` |
| temporalio | 1.34.0 (pinned) | Workflows and worker | [VERIFIED: pyproject.toml pin, `.venv` introspection] |
| SQLAlchemy / asyncpg / Alembic | 2.0.52 / 0.31.0 / 1.19.2 (pinned) | Persistence and migrations | [VERIFIED: pyproject.toml and `.venv` pip list] |

### Supporting
| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| reportlab | 5.1.3 | Deterministic corpus generator | `corpus` extra only, never in a service image. [VERIFIED: PyPI JSON API] first upload 2009-02-04, BSD licence (classifier "BSD License"), requires Pillow and charset-normalizer |
| PyYAML | 6.0.3 host / 6.0.4 in image | Golden-set YAML | Already present transitively (host `.venv` and knowledge image); `yaml.safe_load` only |

### Alternatives Considered
| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| pdfplumber | pypdf 7.3.1 | Rejected by spike: no tables, no colour/size attributes, includes hidden text, content-stream order only. Not needed, so not added. |
| `tokenizers` in the image | Hand-written WordPiece, or an embedder `/tokenize` endpoint | Hand-written risks drift from the embedder; an HTTP tokenizer makes chunking network-dependent and breaks D-01 purity. `tokenizers` pulls `huggingface-hub` (+ `fsspec`, `hf-xet`, `httpx2`...), a real image-size cost: measure `docker image ls` before and after. |
| Vendored `tokenizer.json` | Build-time download like the embedder Dockerfile | Vendoring (711,649 bytes, sha256 `851ca67100d372ca3ae031a6abd168f53489eebfd7d89523f35c5c9b4d372c3c`) keeps host tests and the image identical and offline; build-time download needs network and a second copy for host tests. |
| Per-source `generations` rows | Single global generation | Per-source matches D-23's `(source_kind, source_id)` and lets one document fail without blocking others (D-28). |

**Installation (Wave 0, after the legitimacy gate; the host `.venv` currently has none of these):**
```bash
# pyproject.toml extras (exact pins, human-approved):
#   knowledge = ["pgvector==0.5.1", "pdfplumber==0.11.11", "semchunk==4.1.1", "tokenizers==0.23.3"]
#   corpus    = ["reportlab==5.1.3"]
.venv/bin/python -m pip install -e ".[knowledge,corpus,dev]"
```
Dry-run resolution against the current `.venv` (nothing installed) would add: filelock, fsspec, hf-xet, httpcore2, httpx2, huggingface_hub 2.6.0, pdfminer.six 20260107, pdfplumber 0.11.11, pgvector 0.5.1, pillow 13.0.0, pypdfium2 5.15.2, reportlab 5.1.3, semchunk 4.1.1, tokenizers 0.23.3, tqdm 4.70.1, truststore 0.10.5. [VERIFIED: `pip install --dry-run` in this session]

**Version verification:** versions and first-upload dates read from `https://pypi.org/pypi/<pkg>/json` this session: reportlab 5.1.3 (2009-02-04), pdfplumber 0.11.11 (2015-08-24), semchunk 4.1.1 (2023-11-05), tokenizers 0.23.3 (2019-11-01), pgvector 0.5.1 (2021-06-12), pypdf 7.3.1 (2014-05-17).

## Package Legitimacy Audit

Seam run: `gsd-tools query package-legitimacy check --ecosystem pypi reportlab pdfplumber semchunk tokenizers pypdf`.

| Package | Registry | Age (first upload) | Downloads | Source Repo | Verdict | Disposition |
|---------|----------|--------------------|-----------|-------------|---------|-------------|
| reportlab | PyPI | 17 yrs (2009) | unknown (seam has no data) | reportlab.com (no VCS URL) | SUS ("too-new" latest release 2026-12-01, "unknown-downloads") | Flagged: planner adds `checkpoint:human-verify` before install; `corpus` extra only |
| pdfplumber | PyPI | 11 yrs (2015) | unknown | github.com/jsvine/pdfplumber | SUS ("too-new" latest 2026-11-21, "unknown-downloads") | Flagged: planner adds checkpoint |
| semchunk | PyPI | 3 yrs (2023) | unknown | github.com/isaacus-dev/semchunk | SUS ("unknown-downloads") | Flagged: planner adds checkpoint |
| tokenizers | PyPI | 7 yrs (2019) | unknown | github.com/huggingface/tokenizers | SUS ("unknown-downloads") | Flagged: planner adds checkpoint |
| pgvector | PyPI | 5 yrs (2021) | not re-run | github.com/pgvector/pgvector-python | n/a (not re-checked) | Already human-approved at the 04-05 gate (pyproject comment) |
| pypdf | PyPI | 12 yrs (2014) | unknown | github.com/py-pdf/pypdf | SUS (latest release 2026-12-08, same day) | **Not recommended; not added** (spike shows no need) |

**Packages removed due to SLOP:** none.
**Packages flagged SUS:** reportlab, pdfplumber, semchunk, tokenizers. All four SUS reasons are "latest release is recent" or "download data unavailable"; none has a postinstall concern (PyPI has no install scripts; none of the four signals showed one). Package names came from the CONTEXT and the milestone STACK research, and were confirmed on the PyPI JSON API, with licences read from installed metadata (reportlab BSD, pdfplumber MIT, semchunk MIT, tokenizers Apache-2.0). Because the seam did not return OK, none is tagged as registry-verified; the planner must gate installs behind one `checkpoint:human-verify` task (owner approval, as in Phase 4 for fastembed).

## Architecture Patterns

### System Architecture Diagram

```
                       (host / CI, dev only)
 scripts/generate_corpus.py --seed N  --reportlab(invariant=1)-->  data/corpus/*.pdf + manifest.json   (committed)
                                                                    │ sha256 pinned per file in manifest
                                                                    ▼
 CLI (python -m services.knowledge.ingest_cli) ──start (FAIL+ALLOW_DUPLICATE)──►  Temporal  (knowledge-tq)
                                                                                      │
                                          IngestCorpusWorkflow  id=ingest-corpus      │  returns {doc: status} + failures
                       ┌──────────────────────────┬────────────────────────────────┴───────────────┐
                       ▼                          ▼                                                ▼
        IngestDocumentWorkflow ×N      IngestCatalogWorkflow clinics      IngestCatalogWorkflow departments / providers
        id=ingest-document-{doc_id}    id=ingest-catalog-{entity}          (+ availability templates joined into provider record)
                       │                          │
   (all activities pass ids / counts / hashes only; text and vectors live in knowledge_db)
                       │
   plan/diff ──► stage_chunks ──► embed_chunks ──► activate_generation
        │              │               │                   │
        │   bytes→blocks→chunks    POST /embed         ONE transaction:
        │   (thread pool, pure)    (batches ≤32,       carry unchanged rows (UPDATE generation_id)
        │   diff vs active (key,   truncated must      + building→active + old active→retired
        │   hash); insert only     be all false)       + prune old retired
        │   new/changed rows           │
        ▼              ▼               ▼
   knowledge_db: generations / documents / chunks(vector(384), HNSW cosine)     ◄── Phase 6 reads only status='active'
        ▲
        │ source rows for catalog records
   CatalogClient.iter_pages ◄── Organization /internal/catalog/{clinics,departments}
                            ◄── Provider /internal/catalog/{providers,availability-templates}   (NEW)
        every export row ──► per-entity ALLOW-LIST renderer ──► one self-contained text record
```

### Recommended Project Structure
```
scripts/generate_corpus.py            # reportlab generator + --include-image-only flag (host only, `corpus` extra)
data/corpus/                          # committed PDFs + manifest.json (JSON: read at runtime in the image)
data/corpus/fixtures/                 # image-only and other deliberate failing fixtures, NOT in manifest
data/golden/golden_queries_v0.yaml
services/knowledge/
├── assets/minilm-l6-v2/tokenizer.json   # vendored, sha256 pinned in code
├── corpus/        manifest.py          # strict manifest schema (extra="forbid"), hash pin, path containment
├── parsing/       pdf_parser.py        # bytes -> blocks (pure)
├── chunking/      chunker.py           # blocks -> chunks, injected token counter (pure)
├── records/       renderers.py         # catalog rows -> allow-listed text records (pure)
├── embedder_client.py                  # POST /embed, validates dim/model/truncated
├── repository/    models.py, generations.py   # tables, staged-write/activate SQL
├── workflows/     contracts.py, ingest.py     # sandbox-safe dataclasses and workflows
├── activities/    ingest.py
├── worker.py, ingest_cli.py
└── migrations/versions/knowledge_0002_chunks.py
services/provider/api/internal.py + repository/provider_repo.py   # new availability export (page_availability_templates)
```
Half A (`corpus/`, `parsing/`, `chunking/`, `records/`) must import no SQLAlchemy, Temporal or embedder client (D-01); a static test can assert that with the same `ast` helper used by `tests/knowledge/test_no_patient_client.py`.

### Suggested plan decomposition (about 8 plans, D-01)
Half A: (1) dependency legitimacy gate + vendored tokenizer + `corpus` generator and determinism test (ING-01); (2) parser with the spike's hard-case fixtures (ING-02); (3) chunker + budget test + provenance/hash functions (ING-03); (4) Provider availability export + `CATALOG_ROUTES` + operational renderers + allow-list tests (ING-04, touches the Provider service; can run in parallel with 1 to 3); (5) golden set v0 + validator + human-review checkpoint (needs 1). Half B: (6) migration `knowledge_0002`, models, generation SQL, xmin and swap tests (ING-05 persistence, updates 5 existing tests); (7) embedder client, activities, workflows, worker, CLI, Compose + budget/Prometheus tests, catalog seed (ING-05); (8) PHI canary, architecture-test extension, kill/recovery test, security gate (ING-06). That is exactly the 8-plan line; split there if it grows.

### Pattern 1: Parser settings validated by the spike (ING-02)

**What:** pdfplumber 0.11.11 with these concrete rules. Everything below was run on reportlab fixtures this session [VERIFIED: spike], thresholds marked `[ASSUMED]` are generalisations the planner should confirm on the real corpus.

- **Hidden text:** `page.within_bbox(page.bbox)` drops text positioned outside the page (verified: `OFFPAGE_LEFT`/`RIGHT` removed); then `page.filter(keep)` drops chars with `size < 2` and a white fill. `non_stroking_color` arrives as `(1.0, 1.0, 1.0)` for RGB white, `(1.0,)` for gray, `(0.0, 0.0, 0.0, 0.0)` for CMYK white, and `(0.99, 0.99, 0.99)` for near-white (all verified), so test per colour-space length: gray/RGB min >= 0.95, CMYK max <= 0.05 `[ASSUMED]` thresholds.
- **Invisible text (render mode 3, OCR-layer style) is NOT visible to pdfplumber**: char dicts expose `non_stroking_color`, `size`, `fontname`, `matrix`, etc. but no render mode; it came through as normal black text. Detect it in the content stream, with no new dependency: `b"".join(s.get_data() for s in page.page_obj.contents)` and `re.search(rb"(?<![\w.])3 Tr\b", ...)` (verified, also on a Flate-compressed stream). Treat a hit as a document failure (`HiddenTextError`, document id + page only), not a silent drop. Form XObjects are not scanned (limitation).
- **Furniture:** use `page.extract_text_lines(x_tolerance=1.5, y_tolerance=3)`, key each line by `(round(top/6), text with digits replaced by "#")`, treat as furniture when it repeats on >= 60% of pages (>= 3 pages), **plus** the margin-band rule of C3 for 2-page docs (verified working: the table fixture's header and `Page #` lines were removed), plus a page-number regex. The line-level key is needed because reportlab put the left footer and the page number on one baseline, so a pure `Page N` regex missed it.
- **Headings:** body font size = the most common `round(size, 1)` over non-furniture chars; heading sizes = distinct sizes >= 1.15 x body, ranked descending (verified: body 10 pt, H2 13 pt = level 2, H1 18 pt = level 1).
- **Tables:** `page.find_tables()` / `extract_tables()` with the default (lines) strategy works because the generator draws `GRID` lines; an un-ruled reportlab `Table` returns `[]` (STACK.md pitfall, so corpus tables must be ruled). Verified on the 71-row fixture: page 1 returned 38 rows including the header, page 2 returned 34 rows starting with the **repeated header** (`['Service', 'Department', 'Duration (min)', 'Fee (USD)']`). Join rule: a table on page N+1 with the same column count and a first row equal to the previous table's first row is a continuation: drop that first row. Result: 1 header + 70 data rows. Exclude lines inside any table bbox from the prose flow. Normalise cell whitespace (wrapped cells carry `\n`).
- **Two-column:** the default `extract_text()` **interleaves the columns line by line** (verified: `1. Clause 1 4. Clause 4`). Cropping at the midline fixes it (`page.crop((0, zone_top, mid, zone_bottom))` then the right half) and a full-width heading above the columns is read from a separate crop. **Detector:** over non-table, non-furniture words in the 8%..92% height band, count lines having a word wholly left of `mid-6` and a word wholly right of `mid+6` ("two-sided") and words straddling that band. Measured: true two-column page 0 straddlers across 39 two-sided lines; single-column FAQ pages had 14 to 17 straddling words (3.7% to 4.5% of words, 54% of two-sided lines); **a ruled-table page also had 0 straddlers and 38 two-sided lines**, so tables must be excluded or the detector misflags them. Rule: flag two-column iff two-sided lines >= 5 and straddlers/two-sided-lines <= 0.05 after excluding table bboxes `[ASSUMED]` thresholds; the 0 versus >=38% gap in the spike is wide.
- **Spaces:** `extract_text_lines(return_chars=True)` returns chars **without** space characters. Do not rebuild text by `"".join(c["text"])` (spike produced `Visitproviderpatient...`); use `pdfplumber.utils.extract_text(chars)`, the line's own `text`, or a cropped `extract_text()`.
- **Cost:** 50 to 120 ms per 1 to 4 page document, peak RSS of a parse process about 72 MiB (macOS) [VERIFIED: spike]. CPU-bound pure Python (pdfminer), so a thread pool keeps the event loop free but gives no parallel speed-up under the GIL; irrelevant at this corpus size.

**Example (core filter and OCR gate, from the spike prototype):**
```python
# Source: spike prototype, pdfplumber 0.11.11 (scratch only; thresholds [ASSUMED])
def _is_white(col):
    if col is None: return False
    col = (col,) if isinstance(col, (int, float)) else tuple(col)
    if len(col) == 1: return col[0] >= 0.95            # gray
    if len(col) == 3: return min(col) >= 0.95          # rgb
    if len(col) == 4: return max(col) <= 0.05          # cmyk (white = no ink)
    return False

def visible(page):
    def keep(o):
        return o.get("object_type") != "char" or (o["size"] >= 2 and not _is_white(o.get("non_stroking_color")))
    return page.within_bbox(page.bbox).filter(keep)

if re.search(rb"(?<![\w.])3 Tr\b", b"".join(s.get_data() for s in raw_page.page_obj.contents)):
    raise HiddenTextError(doc_id, page_number)          # ids only
# ... furniture removal FIRST, then:
if non_furniture_chars < 20 and page.images:
    raise OcrRequiredError(doc_id, page_number)         # ids only; never ingest as empty
```

### Pattern 2: Chunker with an injected token counter (ING-03)

**What:** pure function `chunk(blocks, *, count_tokens, spec, chunker_version) -> list[Chunk]`. The real counter in the worker is the vendored tokenizer; unit tests inject `len(text.split())`-style fakes (D-02).

**Real budget facts (measured in the running embedder container and on the host with the same file):**
- The tokenizer truncates at `max_length: 256` **including** `[CLS]` and `[SEP]`: a 254-word text (256 ids) is not truncated, 255 words is flagged truncated. So the hard ceiling for chunk text is **254 tokens**; D-15's target of about 200 leaves a 54-token (21%) margin.
- `tokenizers.Tokenizer.from_file(...)` with `no_truncation()` and `no_padding()`, `len(encode(text).ids)`, equals `FastembedBackend.token_count` for texts that fit (32, 28, 33, 256 matched exactly; for overflowing text the embedder over-counts by summing special tokens per piece, irrelevant for compliant chunks). A single word over 100 characters becomes `[UNK]` (3 ids for `"A" * 400`), so token counts can under-count pathological strings; the embedder's `truncated` flag stays the authoritative guard.
- The model is uncased (`do_lower_case: true`).
- `ModelSpec` has `dim`, `max_tokens`, `query_instruction` only (`libs/embedding.py:31-37`); there is **no passage prefix field**. For both supported models documents are embedded without a prefix (`query_instruction` is only applied in query mode by the embedder app). To make D-15's "read the prefix length from the model spec" true, add `passage_prefix: str = ""` to `ModelSpec` (additive default, no existing call breaks) `[ASSUMED]` and budget as `min(200, spec.max_tokens - 2 - count(passage_prefix) - count(section_heading_prefix))`.
- semchunk 4.1.1: pass an explicit callable that **includes** specials (so each measured piece equals what the embedder will see); `semchunk.chunk(text, chunk_size=budget, token_counter=count)` keeps sentence boundaries when sentences fit, falls back to clause then word splits only for a single sentence longer than the budget, and is deterministic (verified). Do not use `chunkerify(tokenizers.Tokenizer)` (it counts without special tokens).

**Keying and hashing (D-17), recommended details:**
- Key = `(document_id, ordinal)` where `ordinal` is `"{section_path_slug}/{index}"`. For **table rows** use a stable natural key (slug of the first column value, with an index suffix only on duplicates) instead of the row index, otherwise inserting one row mid-table shifts every later key and re-embeds them `[ASSUMED]`.
- `content_hash = sha256(canonical(text, chunker_version, model, audience, clinic_id))` with an explicit separator and `None` encoded as a fixed token so `clinic_id=None` cannot collide with a literal string.
- A document-level hash (`documents.content_hash`) over `(pdf sha256, manifest audience, clinic, chunker_version, model)` lets an unchanged document skip parsing and diffing entirely.

### Pattern 3: Chunk store, generations, and proving "writes nothing" (ING-05)

**Verified against `pgvector/pgvector:0.8.7-pg15-trixie` with a non-superuser role owning the database (throwaway container, since stopped):**
- Alembic migration with `pgvector.sqlalchemy.Vector(384)` column, `op.create_index("ix_chunks_embedding_hnsw", "chunks", ["embedding"], postgresql_using="hnsw", postgresql_with={"m": 16, "ef_construction": 64}, postgresql_ops={"embedding": "vector_cosine_ops"})`. Offline `--sql` emits `CREATE INDEX ix_chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);` and `embedding VECTOR(384)`, so the existing offline-mode test keeps working; online upgrade and downgrade both ran clean under the role.
- Inserts and reads through `create_async_engine("postgresql+asyncpg://...")` need **no** `register_vector` and no connect listener; the column binds as text and reads back `list[float]` of length 384. No numpy.
- `EXPLAIN` with `enable_seqscan=off` shows `Index Scan using ix_chunks_embedding_hnsw` for `ORDER BY embedding <=> ...` (Phase 6 will own the real settings).
- A row with `embedding IS NULL` can sit in an HNSW-indexed table and become searchable after an `UPDATE` that sets a vector (verified), which is what the staged design needs.
- Partial unique indexes enforce at most one `active` and at most one `building` generation per `(source_kind, source_id)`; a second concurrent `building` insert raises `IntegrityError` (verified), a database-level belt for Temporal's id conflict policy.
- `ON CONFLICT (generation_id, document_id, ordinal) DO UPDATE ... WHERE chunks.content_hash <> EXCLUDED.content_hash` is the idempotent write; when the predicate is false the existing row's `xmin` is unchanged (verified). It is only a retry safety net: compute the diff **first** with a `SELECT (document_id, ordinal, content_hash)` over the active generation and write only the delta.
- Carry-over by `UPDATE chunks SET generation_id=:new WHERE generation_id=:old AND ...` does change `xmin` (verified) and, because it is not a HOT update when indexed columns are involved, adds a new HNSW entry per moved row `[ASSUMED]` (negligible at a few hundred chunks; mention it in the SUMMARY so Phase 8 does not misread write counts).
- Prove "unchanged writes nothing" with `SELECT id, xmin::text, generation_id FROM chunks ORDER BY id` plus the same for `generations` and `documents`, compared before and after (equal in the spike). Do not rely on `pg_stat_user_tables` counters: they are flushed asynchronously and read `(0, 0)` immediately after writes in the spike.
- Prove "killed mid-run keeps the previous generation visible" with the query `SELECT count(*) FROM chunks c JOIN generations g ON g.id=c.generation_id WHERE g.status='active'`: unchanged (130) after a raised exception inside the staging transaction **and** after a committed `building` generation that never flipped. Flip itself, one transaction: `UPDATE ... SET status='retired' WHERE source_kind=.. AND source_id=.. AND status='active'` then `UPDATE ... SET status='active', activated_at=now() WHERE id=:g` produced the expected `active 10 / retired 130` split.

**Recommended schema (extends D-23; names for the discrete columns follow D-16/D-23):**
- `generations(id uuid pk default gen_random_uuid(), source_kind text CHECK in ('document','catalog'), source_id text, status text CHECK in ('building','active','retired'), created_at timestamptz default now(), activated_at timestamptz null)` + two partial unique indexes above. For catalog data use **one generation per entity type** (`source_kind='catalog'`, `source_id='providers'`), with the entity id in `chunks.document_id`, so a deactivated entity disappears simply by not being in the next generation.
- `documents(id, source_kind, source_id, title, audience, clinic_id, content_hash, last_status)`; one row per corpus document and per catalog entity type; unique on `(source_kind, source_id)`.
- `chunks(id uuid pk, generation_id uuid fk ON DELETE CASCADE, document_id text, ordinal text, page int null, section text, clinic_id uuid null, audience text CHECK in ('public','staff','admin'), model text, dimension smallint, chunker_version text, content_hash char(64), text text, token_count int, embedding vector(384) NULL)`, unique `(generation_id, document_id, ordinal)`, btree on `generation_id`, HNSW on `embedding`. Keep one `document_id` column for both D-16's name and D-17's `source_id` (they are the same value).
- Note for Phase 6 (do not build now): HNSW indexes retired and `building` rows too, so the search predicate must join `generations.status='active'` in the same statement.

### Pattern 4: Temporal worker, workflow ids and data flow (ING-05)

**Verified in `temporalio` 1.34.0 against the in-process time-skipping test server (spike):**
- `WorkflowIDConflictPolicy` members: `UNSPECIFIED, FAIL, USE_EXISTING, TERMINATE_EXISTING`. `WorkflowIDReusePolicy` members: `ALLOW_DUPLICATE, ALLOW_DUPLICATE_FAILED_ONLY, REJECT_DUPLICATE, TERMINATE_IF_RUNNING`.
- `client.start_workflow(..., id_conflict_policy=FAIL, id_reuse_policy=ALLOW_DUPLICATE)`: re-running the same id after completion succeeds; a second start while the first runs raises `WorkflowAlreadyStartedError`.
- `workflow.start_child_workflow` / `execute_child_workflow` accept `id`, `id_reuse_policy`, `parent_close_policy`, `retry_policy` and **no** conflict policy; a second parent colliding on a live child id fails with `WorkflowFailureError`.
- A sync (`def`) activity with no `activity_executor` raises `ValueError: Activity parse_sync is not async so an activity_executor must be present`. An executor with fewer `max_workers` than `max_concurrent_activities` only emits a `UserWarning`, so a test should assert the two numbers are equal. `max_concurrent_activities` caps **all** activities of that worker, async ones included.
- `handle.fetch_history()` exists and `WorkflowHistory.to_json()` serialises it (used by the canary test).
- Time-skipping `WorkflowEnvironment.start_time_skipping()` starts offline in this environment (the repo's `temporal_env` fixture already relies on it).
- The Compose server is `temporalio/auto-setup:1.29.7` against SDK 1.34.0 (STATE.md carried concern, no official matrix).

**Data flow (resolves C8).** Payload limits: 2 MB per payload, 4 MB per gRPC message, 50 MB / 51,200 events per history (warning at 10 MB / 10,240 events) [CITED: docs.temporal.io/troubleshooting/blob-size-limit-error, docs.temporal.io/workflow-execution/limits]. Chunk text for one document is only tens of KB, so the limits are not the reason; the reasons are the PHI posture (history is visible in the Temporal UI and stored in Temporal's database) and vectors (384 floats per chunk in JSON is a few KB each). Recommended activities per document, each taking a small dataclass and returning a small dataclass:

1. `prepare_document(doc_ref)` (async): verify the manifest entry's SHA-256, compare the document-level hash and versions with `documents`; if identical return `unchanged` immediately (no generation row, no write).
2. `stage_chunks(doc_ref)` (async): read bytes, run the **pure** parse+chunk on the CPU pool, diff `(document_id, ordinal, content_hash)` against the active generation. If the diff is empty (no new, changed or removed keys) return `unchanged`. Otherwise (re)create the single `building` generation (delete any leftover `building` row from a killed run first, so the step is idempotent) and insert only new/changed rows in batches of 64 with `embedding` NULL. Return `{generation_id, to_embed, carry, removed}`.
3. `embed_chunks(generation_id)` (async): loop `SELECT ... WHERE generation_id=:g AND embedding IS NULL ORDER BY ordinal LIMIT 16..32`, call the embedder, require `truncated` all false and `model`/`dim` as expected, `UPDATE` the vectors; resumable and idempotent, so a retry after a kill continues where it stopped.
4. `activate_generation(generation_id)` (async, **one transaction**): assert zero NULL embeddings and the expected row count, carry the unchanged rows, flip statuses, prune old retired generations (D-25), update `documents` conditionally (C7).
5. A `delete_document` path for manifest entries that vanished or entities that turned inactive (D-18/D-28 status `deleted`); D-29's list has no such activity.

**CPU-bound step, two options that both honour D-30 and keep text out of history:** (A, recommended) keep activities async and run the pure function with `await loop.run_in_executor(PARSE_POOL, fn, data)` where `PARSE_POOL = ThreadPoolExecutor(max_workers=2)`, and pass the same pool as `Worker(activity_executor=PARSE_POOL)`; (B) keep `parse_document` literally a sync activity and bridge its DB writes back to the worker's loop with `asyncio.run_coroutine_threadsafe(coro, loop).result()` (standard asyncio, not exercised here, `[ASSUMED]`). Do **not** call `asyncio.run` inside the thread: `libs/db/postgres.py` keys engines by event loop, so each `asyncio.run` would build its own pool and leak connections. If `parse_document` stays sync and returns blocks to the workflow, text lands in history (rejected).

**Worker skeleton:** mirror `services/visit/worker.py`: configure logging and tracing, `start_worker_metrics_server()`, SIGTERM handling, eager `connect_client` with the 2 s retry up to 60 s, heartbeat file touched every 10 s, `graceful_shutdown_timeout` 20 s, no Schedules this phase. Add `KNOWLEDGE_TASK_QUEUE = "knowledge-tq"` and an `INGEST_ACTIVITY` preset to `libs/temporal_policies.py` (a sandbox-safe module), with ingestion business errors (`OcrRequired`, `HiddenText`, `UnknownClinic`, `ManifestMismatch`, `TruncatedChunk`, `CatalogContract`) as `non_retryable_error_types`; raise them as `ApplicationError(<ids only>, type=..., non_retryable=True)`. Wrap parser calls so a pdfminer exception becomes an error carrying only the class name (pdfminer messages can embed raw tokens, and the failure text is stored in history).

### Pattern 5: Provider availability export (exact spec for D-20)

Add to `services/provider/api/internal.py` and `provider_repo.py`, copying `export_providers` (guard quoted under "Verified in-repo values"):

```python
# Source: mirrors services/provider/api/internal.py:198-229 (export_providers)
class AvailabilityTemplateExport(BaseModel):
    id: uuid.UUID
    provider_id: uuid.UUID
    day_of_week: int            # 0=Monday..6=Sunday (CHECK-enforced), clinic-local
    start_time: time
    end_time: time
    effective_from: date
    effective_to: date | None
    is_active: bool

class AvailabilityTemplatePage(BaseModel):
    items: list[AvailabilityTemplateExport]
    next_after: uuid.UUID | None

@router.get("/catalog/availability-templates", response_model=AvailabilityTemplatePage)
async def export_availability_templates(
    limit: int = Query(default=100, ge=1, le=500),
    after: uuid.UUID | None = Query(default=None),
    include_inactive: bool = Query(default=True),
    _caller: InternalCaller = Depends(
        require_internal_caller(audience="provider", allowed_services=frozenset({"knowledge"}))
    ),
    db: AsyncSession = Depends(get_db),
) -> AvailabilityTemplatePage: ...
```
`page_availability_templates(db, *, after, limit, include_inactive)` = `select(AvailabilityTemplate)`, optional `where is_active`, `where id > after`, `order_by(AvailabilityTemplate.id).limit(limit + 1)`, cursor = last id only when a further row exists (same as `page_providers`, `provider_repo.py:175-198`). Log `internal.catalog_export` with `entity="availability_templates"`, count, has_more, outcome. Build the model from named attributes, never from the ORM row. Then: add `"availability_templates": ("provider", "/internal/catalog/availability-templates")` to `CATALOG_ROUTES`; update the exact-dict assertion at `tests/knowledge/test_catalog_client.py:173-177`; add `tests/provider/test_availability_export.py` cloning the caller matrix of `tests/provider/test_catalog_export.py` (no token 401, wrong audience 401, other services and every user role 403, knowledge 200). Rendering sorts by `(day_of_week, start_time)` and groups windows per weekday; the provider's clinic is reached `provider.department_id -> department.clinic_id -> clinic.timezone` through the two Organization exports (templates themselves carry no clinic).

**Rendering rules the planner must settle (D-18, D-19):** render a record only when the entity and all its parents are active (a provider under an inactive department or clinic: recommend not rendered `[ASSUMED]`); filter templates by `is_active` and by effective window against an **injected `as_of` date** (never the clock inside the renderer, so output is deterministic and testable), and never print dates; cap list lengths deterministically ("and N more") so an operational record cannot exceed the 254-token ceiling; the clinic record names its department names within that cap.

### Pattern 6: Embedder client (new; the knowledge service only has a health probe today)

`services/knowledge/embedder_probe.py` is the only existing embedder code (GET `/health`, never raises). Add `embedder_client.py`: `POST {KNOWLEDGE_EMBEDDER_URL}/embed` with `{"mode": "document", "texts": [...]}`; **no auth** (the embedder has none; it is reachable only on the Compose network); its own `httpx.AsyncClient(timeout=httpx.Timeout(30))` because the shared default client has a 2.0 s timeout (`internal_http_timeout_seconds`), too short for 32 chunks (about 1.3 s at the measured 25.5 chunks/s plus queueing behind the embedder's single inference lock); exactly one attempt per call (Temporal owns retries, as in `libs/internal_client.py`); validate `len(vectors) == len(texts)`, `dim == 384`, `model` equals the configured expected model, and `all(not t for t in truncated)`; map 422/413 and a `truncated` hit to non-retryable errors and 503/transport errors to retryable; never log or raise text. Batch at most 32 texts and 8000 characters each, body under 1 MiB (embedder limits quoted below).

### Pattern 7: PHI canary harness (ING-06)

Reuse the sinks proven in `tests/embedder/test_api.py:214-228`: `structlog.testing.capture_logs()`, `capsys`, `caplog`, and add (a) `await handle.fetch_history()` then `history.to_json()` for every ingestion workflow, (b) a DB dump `SELECT row_to_json(t) FROM chunks t` plus `documents` and `generations`, (c) the `/metrics` text. Assert the canary strings (name, MRN, phone) appear in none of them, with a **positive control** (the canary visibly present in the decoy input and in a deliberately leaky fake logger) so a broken harness cannot pass vacuously, the same discipline as `test_scanner_positive_control`. Run it with a fake embedder and the real pipeline in the default run. Database isolation for tests: `knowledge_svc` owns `knowledge_db`, so tests can `CREATE SCHEMA test_<uuid>` and connect with `server_settings={"search_path": "test_<uuid>,public"}` (the `vector` type lives in `public`) instead of writing into the live tables `[ASSUMED]`; clean up by dropping the schema.

### Pattern 8: Crash/kill test

Follow the Notification precedent: a test-only environment switch plus `os._exit(<code>)` in a **subprocess** (`services/notification/tasks.py:93-94` and `:240-243`, with a Compose test asserting the switch is never set, `tests/notification/test_compose_wiring.py:32`). For ING-05 add `KNOWLEDGE_TEST_CRASH_AT` in `{after_stage, after_embed_batch_1, before_activate}`; the subprocess runs the activity functions directly against a test schema, dies, then the parent asserts the active-generation visibility query is unchanged, re-runs the activities and asserts the result is correct with no duplicated rows. A real-stack variant (SIGKILL of `knowledge-worker` mid-run) follows `tests/e2e/test_phase3_booking_events.py:298`.

### Anti-Patterns to Avoid
- **Moving carry-over rows before the flip** (C6).
- **Passing text, blocks or vectors through workflow history** (C8).
- **Reusing `libs.temporal.start_once` for ingestion** (C11).
- **Counting OCR candidates before stripping furniture** (C4).
- **Trusting `ln["chars"]` for text** (drops spaces).
- **Keying table rows by index** (shifts keys on a mid-table insert).
- **Calling `asyncio.run` inside a sync activity thread** (leaks one engine pool per loop).
- **Using `pg_stat_user_tables` to prove "no writes"** (asynchronous counters).
- **Adding `numpy`, `pypdf` or `PyMuPDF`** (not needed; `numpy` and `pgvector` are listed in `FORBIDDEN_IN_BASE`, `tests/libs/test_dependency_extras.py:33`).

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| PDF text, fonts, colours, tables | A PDF parser or table detector | pdfplumber `filter`, `within_bbox`, `find_tables`, `extract_text_lines` | Verified on every hard case; pdfminer handles fonts and encodings |
| Token counting | A WordPiece implementation | `tokenizers.Tokenizer.from_file` on the vendored file | Exact parity with the embedder (tested); hand-rolled counts drift |
| Prose splitting | Regex sentence splitter | `semchunk.chunk(..., token_counter=callable)` | Hierarchical split, deterministic, budget-aware |
| Vector column / index | Raw SQL types and manual text binding | `pgvector.sqlalchemy.Vector(384)` + Alembic `create_index(postgresql_using="hnsw", ...)` | Verified end to end, no codec registration |
| Idempotent upsert | Select-then-insert loops | `INSERT ... ON CONFLICT (generation_id, document_id, ordinal) DO UPDATE ... WHERE hash differs` | Atomic under retries |
| At-most-one live run per id | An application lock table | Temporal `WorkflowIDConflictPolicy.FAIL` (+ partial unique `building` index as a database belt) | Both verified |
| Retry and backoff | A custom retry loop | Temporal retry policies via `libs/temporal_policies.py` presets (and one HTTP attempt per call, like `internal_request`) | Hidden retry loops blur timeouts |
| Deterministic PDFs | Post-processing PDF bytes to strip dates | reportlab `invariant=1` | Verified identical across processes, `PYTHONHASHSEED`, `TZ`, cwd and time |
| Keyset paging | Offset paging | Existing `CatalogClient.iter_pages` | Already guards loops and stuck cursors |
| Structured logging | `print` or stdlib logging with free text | `libs.observability.logging.get_logger` with ids/counts only | PHI-safe convention enforced by tests |

**Key insight:** the risky parts of this phase are not algorithms but invariants (determinism, keys, the swap, the PHI boundary). Every one of them has a library primitive or a database constraint that enforces it; hand-written enforcement is where the previous phases' defects came from.

## Common Pitfalls

### Pitfall 1: Furniture survives on short documents
**What goes wrong:** header/footer lines stay in the text of 1 to 2 page documents and get embedded.
**Why:** D-10's 3-page minimum. **Avoid:** margin-band rule for n>=2 and a corpus test asserting no furniture string in any block. **Warning sign:** the same header string in many chunks.

### Pitfall 2: The OCR gate never fires on a real image-only page
**What goes wrong:** header and footer text on the image-only page give >=20 characters (spike: 100).
**Avoid:** strip furniture, then count. Include the image-only page in furniture statistics.

### Pitfall 3: Tables flagged as two-column
**What goes wrong:** a ruled table has no straddling words, so a naive "gutter is empty" detector splits it at the page midline.
**Avoid:** exclude table bboxes from the detector (spike numbers above).

### Pitfall 4: Invisible text that pdfplumber cannot see
Render-mode-3 text comes through as normal black text. Scan the content stream for `3 Tr` and fail the document. White, tiny and off-page text are handled by the char filter and `within_bbox`, **but default `extract_text()` keeps all of them** if the filter is skipped (spike).

### Pitfall 5: Missing spaces
`extract_text_lines(return_chars=True)` omits space chars. Use `utils.extract_text(chars)` or crop-based `extract_text()`.

### Pitfall 6: Non-deterministic PDFs
**Leaks without `invariant=1`:** `/CreationDate`, `/ModDate`, and the two document `/ID` hashes (spike diff showed exactly those lines). With `invariant=1`: dates are `D:20000101000000+00'00'`, producer `ReportLab PDF Library - (opensource)`, identical hashes across processes. **Residual risk:** zlib build differences for compressed streams (use `pageCompression=0`), Pillow version for any rasterised content (use seeded raw pixels), and the reportlab version itself (exact pin; a committed-bytes-equal-regenerated-bytes test may differ on another platform, so make the cross-run check "two runs equal" and treat "equals committed" as a same-environment check or compare the **parsed output**).

### Pitfall 7: Tokenizer not available where chunking runs
The knowledge image has no `tokenizers`. Add it to the `knowledge` extra, vendor the file, assert the sha256 in a test and tie it to `MODEL_REVISION d13954661f83248295ba75c1ed411eef3b7b936e` (Compose build arg). Without it the chunker either guesses (violating D-15) or calls the network.

### Pitfall 8: Killed run shrinks the active generation
See C6. **Warning sign:** `count(active chunks)` drops between a kill and the next run.

### Pitfall 9: "Unchanged run writes nothing" is false because of status writes
See C7. Prove with `xmin` snapshots on all three tables, runs 2 vs 3.

### Pitfall 10: Concurrent runs double-process
`FAIL` conflict policy rejects a concurrent top-level start; children cannot set a policy; add the partial unique `building` index so even a rogue second worker cannot hold two `building` generations for one source.

### Pitfall 11: Existing tests that must change in the same commits
A new Compose service and new tables break these (all verified by reading them this session):
- `tests/libs/test_postgres_registry.py:374-377` plus the Compose comment at `infra/docker-compose.yml:35,41`: the budget is **251 of 297** now. A `knowledge-worker` with `DB_POOL_SIZE "3"` + `DB_MAX_OVERFLOW "2"` and a `command` adds 1 process x 5 = **256 of 297** (the test treats any service with `command` as one process). Update the comment's term list (add a `knowledge-worker, 1 process x (3 + 2) = 5` line) and the total in the same commit.
- `tests/infra/test_prometheus_config.py:25-52`: add `smarthealth-knowledge-worker` to `EXPECTED_JOBS` and `TEMPORAL_WORKER_JOBS` (`knowledge-worker:9100` and `:9464`), and the matching job in `infra/prometheus.yml`.
- `tests/knowledge/test_compose_knowledge.py:81-89`: `mounted == {"identity", "knowledge"}` must become `{"identity", "knowledge", "knowledge-worker"}` (the worker mounts the client secret to mint catalog tokens). The "no worker count or multiprocess dir", "no patient setting" and "own database/embedder/secret path" checks should be parametrised over both services.
- `tests/libs/test_dependency_extras.py:57` (`knowledge` extra exact list) and `:79-82` (the install line must stay `RUN pip install --no-cache-dir ".[knowledge]"`, so grow the extra, not the line).
- `tests/knowledge/test_migrations.py:57-58, 70-71`: `knowledge_0001` and `["alembic_version"]` become `knowledge_0002` and the three tables plus `alembic_version`.
- `tests/libs/test_service_isolation.py:75`: `"knowledge": set()` becomes `{"generations", "documents", "chunks"}`; this file imports the models at collection, so `pgvector` must be installed in the host `.venv` first.
- `tests/knowledge/test_catalog_client.py:173-177`: exact route-dict assertion gains `availability_templates`.
- `tests/libs/test_multiprocess_metrics.py:99-103`: the knowledge Dockerfile must keep exactly one `CMD` line; the worker uses a Compose `command:` override.

### Pitfall 12: Corpus and manifest are not in the image
The knowledge Dockerfile copies only `libs/` and `services/knowledge`. `.dockerignore` excludes `tests`, `docs`, `.planning`, `.claude` but **not** `data/`. Add `COPY data/corpus ./data/corpus` (recommended: one image, no mount, reproducible) or a read-only bind mount; the CLI and worker both read `/app/data/corpus`. Resolve every manifest path against the corpus root and reject `..`/absolute paths.

### Pitfall 13: Third-party log noise
The root logger is `basicConfig(stream=sys.stdout, level=INFO)` (`libs/observability/logging.py`). Raise `pdfminer`, `pdfplumber`, `PIL` and `httpx` loggers to `WARNING`/`ERROR` in the worker bootstrap so no library line can echo content, and keep the canary's `caplog` sink as the proof.

### Pitfall 14: Embedder budget under load
The embedder runs one inference at a time under a lock with a 768 MiB cap; concurrent embed activities queue. Keep batch at 16 to 32 and `max_concurrent_activities` small; embed time for the whole corpus at the measured 25.54 chunks/s is on the order of 20 seconds (04-11 workload threshold: 600 chunks in 180 s = 3.33 chunks/s).

## Code Examples

### Model and migration (verified pattern)
```python
# Source: verified in a throwaway pgvector/pgvector:0.8.7-pg15-trixie container, SQLAlchemy 2.0.52, asyncpg 0.31.0, pgvector 0.5.1
import pgvector.sqlalchemy
op.create_table("chunks", ...,
    sa.Column("embedding", pgvector.sqlalchemy.Vector(384), nullable=True))   # NULL only while staging
op.create_index("ix_chunks_embedding_hnsw", "chunks", ["embedding"],
                postgresql_using="hnsw",
                postgresql_with={"m": 16, "ef_construction": 64},
                postgresql_ops={"embedding": "vector_cosine_ops"})
# downgrade: op.drop_table("chunks"); op.drop_table("documents"); op.drop_table("generations")  (D-23: three tables only)
```

### Delta write plus idempotent retry net
```python
# Source: spike, SQLAlchemy 2.0.52 Core + asyncpg
stmt = insert(chunks).values(batch_of_64)
stmt = stmt.on_conflict_do_update(
    index_elements=["generation_id", "document_id", "ordinal"],
    set_={"text": stmt.excluded.text, "content_hash": stmt.excluded.content_hash},
    where=chunks.c.content_hash != stmt.excluded.content_hash,
)
await session.execute(stmt)
```

### Activation transaction (one commit)
```python
# Source: spike flip statements; carry-over added per C6 [ASSUMED shape]
async with engine.begin() as c:
    assert (await c.scalar(text("SELECT count(*) FROM chunks WHERE generation_id=:g AND embedding IS NULL"), {"g": gen})) == 0
    await c.execute(text("UPDATE chunks SET generation_id=:g WHERE generation_id=:old AND (document_id, ordinal) IN :unchanged"), ...)  # carry
    await c.execute(text("UPDATE generations SET status='retired' WHERE source_kind=:k AND source_id=:s AND status='active'"), ...)
    await c.execute(text("UPDATE generations SET status='active', activated_at=now() WHERE id=:g"), {"g": gen})
```

### Workflow start (replaces `start_once` for ingestion)
```python
# Source: verified against temporalio 1.34.0 test server
await client.start_workflow(
    IngestCorpusWorkflow.run, arg, id="ingest-corpus", task_queue="knowledge-tq",
    id_conflict_policy=WorkflowIDConflictPolicy.FAIL,
    id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE,
)   # raises WorkflowAlreadyStartedError if one is running
```

### Worker construction
```python
PARSE_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="parse")
async with Worker(client, task_queue="knowledge-tq",
                  workflows=[IngestCorpusWorkflow, IngestDocumentWorkflow, IngestCatalogWorkflow],
                  activities=activities.all(), activity_executor=PARSE_POOL,
                  max_concurrent_activities=2, graceful_shutdown_timeout=timedelta(seconds=20)):
    ...
```

### Compose service (mirrors `visit-worker`, `infra/docker-compose.yml:655-682`)
```yaml
  knowledge-worker:
    build: { context: .., dockerfile: services/knowledge/Dockerfile }
    command: ["python", "-m", "services.knowledge.worker"]
    environment:
      <<: *app-env
      DB_POOL_SIZE: "3"
      DB_MAX_OVERFLOW: "2"
      KNOWLEDGE_DATABASE_URL: postgresql+asyncpg://knowledge_svc:${KNOWLEDGE_DB_PASSWORD:-changeme-knowledge-local-dev-only}@postgres:5432/knowledge_db
      KNOWLEDGE_EMBEDDER_URL: http://embedder:8000
      KNOWLEDGE_CLIENT_SECRET_PATH: /run/secrets/knowledge.secret
      TEMPORAL_ADDRESS: temporal:7233
    depends_on: { knowledge: { condition: service_healthy }, temporal: { condition: service_healthy } }  # never waits for the embedder
    secrets: [{ source: knowledge_client_secret, target: knowledge.secret }]
    mem_limit: 384m
    memswap_limit: 384m
    restart: unless-stopped
    healthcheck: { test: [CMD, python, -c, "import os,sys,time; sys.exit(0 if time.time() - os.path.getmtime('/tmp/knowledge-worker.alive') < 30 else 1)"], interval: 10s, timeout: 5s, retries: 6, start_period: 40s }
```
Memory: the parse+tokenizer+semchunk path peaked at about 72 MiB RSS in the spike; the existing knowledge API idles at 190.8 MiB of 384 MiB. A 384m limit mirrors the API. The Phase 4 D-08 total is 5,025,753,464 bytes = 61.16% of the 8,217,665,536-byte VM (`04-DOCKER-STATS-AFTER.json`); the topology rule was "at or under about 85 percent at idle". Take a before and after `scripts/docker_stats_snapshot.py` reading in the compose plan and record it.

## Verified in-repo values (read this session; quoted verbatim)

- `libs/embedding.py:28` — `EXPECTED_DIM = 384`
- `libs/embedding.py:31-37` — `class ModelSpec:` with fields `dim: int`, `max_tokens: int`, `query_instruction: str`
- `libs/embedding.py:46-48` — `"sentence-transformers/all-MiniLM-L6-v2": ModelSpec(\n        dim=384, max_tokens=256, query_instruction=""\n    ),`
- `libs/embedding.py:124` — `truncated = [len(self._tokenizer.encode(text).overflowing) > 0 for text in texts]`; `:127-129` — `token_count` returns `len(encoding.ids) + sum(len(piece.ids) for piece in encoding.overflowing)`
- `services/embedder/app.py:33` — `Mode = Literal["document", "query"]`; `:37-40` `EmbedRequest` (`mode: Mode`, `texts: list[Text] = Field(min_length=1, max_length=settings.max_texts)`); `:43-49` `EmbedResponse` (`model`, `revision`, `dim`, `mode`, `vectors`, `truncated`); `:210` `@app.post("/embed", response_model=EmbedResponse)`; unauthenticated (no dependency on any token).
- `services/embedder/config.py:26-30` — `threads default=2`, `batch_size default=8`, `max_texts default=32`, `max_text_chars default=8000`, `max_body_bytes default=1_048_576`
- `services/knowledge/catalog_client.py:47-51` — `CATALOG_ROUTES` = `"clinics": ("organization", "/internal/catalog/clinics")`, `"departments": ("organization", "/internal/catalog/departments")`, `"providers": ("provider", "/internal/catalog/providers")`; `:53-54` `DEFAULT_PAGE_SIZE = 100`, `DEFAULT_MAX_PAGES = 10_000`; `:83` `async def iter_pages(self, entity: str, *, include_inactive: bool = True)`
- `services/provider/repository/models.py:159-186` — `AvailabilityTemplate`, `__tablename__ = "availability_templates"`; columns `id`, `provider_id` (FK providers.id), `department_id`, `day_of_week: SmallInteger`, `start_time: Time`, `end_time: Time`, `slot_duration_minutes: Integer (default 30)`, `effective_from: Date`, `effective_to: Date | None`, `created_at`, `is_active`, `deactivated_at`; `CheckConstraint("day_of_week BETWEEN 0 AND 6", name="ck_availability_templates_day_of_week")`; docstring `:149-153`: "`day_of_week` follows the 0=Monday..6=Sunday convention".
- `services/provider/api/internal.py:112-117` — `ProviderExport(id, department_id, full_name, specialties: list[str], is_active)`; `:203-205` guard `require_internal_caller(audience="provider", allowed_services=frozenset({"knowledge"}))`; `:166` per-provider route guard `require_internal_caller(Role.ADMIN, audience="provider", allowed_services=frozenset({"scheduling", "knowledge"}))`; `:100-109` `AvailabilityRef` (`id, department_id, day_of_week, start_time, end_time, slot_duration_minutes, effective_from, effective_to, is_active`).
- `services/organization/api/internal.py:88-92` — `ClinicExport(id, name, timezone, is_active)`; `:100-104` `DepartmentExport(id, clinic_id, name, is_active)`; `services/organization/repository/models.py:56` `timezone: Mapped[str] = mapped_column(String(64), nullable=False)` (IANA name).
- `libs/temporal.py:122-131` — `start_workflow(... id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING, id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE, rpc_timeout=START_RPC_TIMEOUT)`
- `libs/temporal_policies.py:30-32` — `SCHEDULING_TASK_QUEUE = "scheduling-tq"`, `VISIT_TASK_QUEUE = "visit-tq"`, `NOTIFICATION_TASK_QUEUE = "notification-tq"`; `:35` `NON_RETRYABLE = ["SlotUnavailable", "BillingRejected", "ReferenceInvalid", "ConfirmLostHold"]`; `:71-81` `MAINTENANCE_ACTIVITY` (`start_to_close_timeout` 60 s, `schedule_to_close_timeout` 5 min, `maximum_attempts=5`).
- `libs/config.py:85-86` — `worker_metrics_port: int = 9100`, `temporal_sdk_metrics_bind: str = "0.0.0.0:9464"`; `:76-77` `db_pool_size: int = 5`, `db_max_overflow: int = 10`.
- `libs/http.py` default client — `httpx.Timeout(shared_settings.internal_http_timeout_seconds)`; `libs/config.py` `internal_http_timeout_seconds: float = 2.0`.
- `infra/docker-compose.yml:41` — `# Worst-case connection total: 251 of 297 (max_connections 300 minus 3 reserved)`; `:35` `#   knowledge API, 2 gunicorn workers x (3 + 2)                  =  10`; `:814` `mem_limit: 384m` (knowledge); `:852` `mem_limit: 768m` (embedder); `:364` `image: temporalio/auto-setup:1.29.7`.
- `pyproject.toml` — `temporalio==1.34.0`, `pgvector==0.5.1` under extra `knowledge`, `fastembed==0.9.1` under `embedder`, `asyncio_mode = "auto"`, markers `integration` and `e2e`.
- `tests/libs/test_dependency_extras.py:57` — `assert PYPROJECT["project"]["optional-dependencies"]["knowledge"] == ["pgvector==0.5.1"]`; `:82` `assert lines[0] == 'RUN pip install --no-cache-dir ".[knowledge]"'`.
- `tests/knowledge/test_migrations.py:70-71` — `assert versions == ["knowledge_0001"]` / `assert tables == ["alembic_version"]`; `tests/libs/test_service_isolation.py:75` — `"knowledge": set(),`.
- Compose connection-budget derivation from `pytest -s` output: `knowledge 10 (2 workers x pool 5)`, `TOTAL 251 of 297 (max_connections 300 - 3 reserved)`.
- Embedder runtime facts (running container): tokenizer `trunc: {'max_length': 256, 'stride': 0, 'strategy': 'longest_first', 'direction': 'right'}`; `tokenizer_config.json` `model_max_length: 256`, `do_lower_case: True`; `config.json` `max_position_embeddings: 512`, `hidden_size: 384`; `/opt/model/tokenizer.json` sha256 `851ca67100d372ca3ae031a6abd168f53489eebfd7d89523f35c5c9b4d372c3c`.

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| Motor / sync drivers | `AsyncMongoClient`, asyncpg | v1.0 stack | n/a here; ingestion uses asyncpg only |
| `register_vector()` per connection | pgvector 0.5.1 SQLAlchemy `Vector` binds as text | pgvector-python 0.5 line | No codec step, no numpy |
| Single un-versioned chunk table | Generation swap with `building/active/retired` | this phase | Atomic visibility, rollback by status |
| Temporal `start` with default policies | explicit `id_conflict_policy` (FAIL / USE_EXISTING) | temporalio >= 1.x (present in 1.34.0) | One live run per id enforced by the server |

**Deprecated/outdated:** `pypdf` text extraction for layout-sensitive PDFs (content-stream order, no attributes); PyMuPDF (AGPL, excluded by D-09).

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A1 | Whiteness thresholds (gray/RGB >= 0.95, CMYK max <= 0.05) and `size < 2` catch the hidden-text cases that matter | Pattern 1 | A faint-but-visible grey (0.95) dropped, or hidden text at 0.93 kept; tune on the real corpus |
| A2 | Two-column detector thresholds (two-sided lines >= 5, straddlers/two-sided <= 0.05, gutter band mid±6 pt, 8%..92% body band) | Pattern 1 | Mis-flag or miss columns on layouts other than the spike's 20 pt gutter; the corpus generator controls layout, add a per-doc test |
| A3 | A margin band of 8% page height for the n>=2 furniture rule | Pattern 1, C3 | Furniture at a deeper margin survives; make the band a named constant with a test |
| A4 | Table rows should be keyed by a stable natural key, not row index | Pattern 2 | If keyed by index, a mid-table insert re-embeds every later row (correct but wasteful) |
| A5 | `ModelSpec.passage_prefix` is the right way to honour D-15's "prefix length from the spec" | Pattern 2 | Alternative: a function in the chunker; low impact |
| A6 | Carry-over `UPDATE generation_id` adds one HNSW entry per moved row (non-HOT) | Pattern 3 | Only affects write-amplification expectations at this scale |
| A7 | Option B (`asyncio.run_coroutine_threadsafe` bridge) works for a sync activity writing via the loop-aware engine | Pattern 4 | Not exercised; prefer Option A |
| A8 | Tests can isolate DB writes with a per-test schema and `search_path=<schema>,public` under `knowledge_svc` | Pattern 7 | If the role cannot create schemas, fall back to namespaced `document_id` prefixes and cleanup |
| A9 | `knowledge-worker` `mem_limit: 384m` is sufficient | Compose example | Higher RSS with Temporal's Rust core + SQLAlchemy than the 72 MiB parse-only spike; measure idle and peak, adjust |
| A10 | A provider under an inactive department or clinic should not be rendered | Pattern 5 | Stale or surprising search results; confirm with the owner (Open Question 5) |
| A11 | Allow-listed name fields (clinic, department, provider, specialty) need length and character bounds as an extra PHI guard | C9 | A patient identifier typed into a name field would be embedded; optional hardening |
| A12 | An ingestion run-level audit event is wanted (Phase 4 reviewer note: re-verify audit posture for writes) | Open Question 4 | Missing audit for admin-triggered corpus writes |

## Open Questions (RESOLVED)

All eight are resolved as of 2026-12-08 (`--auto` planning). Each question below ends with its resolution and the CONTEXT amendment or plan that carries it. Question 1 is an owner-level call taken by auto mode; it is recorded as an auto decision, not as owner confirmation, and the owner may override it before execution.

1. **What does D-33 mean by a canary "PDF line" (C9)?**
   - Known: no scrubber exists (deferred); a canary inside a manifest-listed PDF would be chunked verbatim.
   - Unclear: whether the owner expects an in-corpus detector.
   - Recommendation: test (a) an un-manifested PDF and a hash-mismatched PDF are refused, (b) a manifest entry with a decoy key is rejected by a strict schema, (c) decoy keys in export rows are dropped. Add the optional name-field bounds as a cheap extra. Needs owner confirmation.
   - **RESOLVED (auto decision, CONTEXT A9; owner may override):** the recommendation is adopted, plus a runtime detector over chunk text during staging (6+ digit run, `@`, phone pattern) that fails the document with ids only, so a patient-shaped string inside a pinned PDF is also stopped.
2. **Who creates "clinic A" and "clinic B" in the catalog (C2)?**
   - Recommendation: an idempotent `scripts/seed_knowledge_catalog.py` through the gateway with an admin login (pattern of `scripts/loadtest_seed.py`): two clinics with IANA timezones, departments, providers with specialties, weekly templates; the manifest maps slug to exact clinic name; the resolver fails on 0 or >=2 active matches.
   - **RESOLVED (CONTEXT A2):** adopted as recommended.
3. **Golden queries about operational records.** Catalog UUIDs differ per environment, so `expected` entries for catalog records cannot hold UUIDs. Recommendation: v0 `expected` references corpus `document_id`s only, plus a few catalog entries by `(source_kind, entity_name)` resolved at scoring time; document this in the YAML schema.
   - **RESOLVED (CONTEXT D-35, plan 05-05):** adopted; catalog-record references are by `(source_kind, entity_name)`.
4. **Audit event per ingestion run?** Recommendation: one `write_audit(... action="knowledge.ingest", entity_type="ingestion_run", dedupe_key=f"{workflow_id}")` per corpus run with ids/counts only (`libs/audit/writer.py` supports `dedupe_key` for retries); the worker already receives `MONGO_URL` from `*app-env`.
   - **RESOLVED (CONTEXT A12 note, plan 05-07):** adopted; one run-level audit entry per corpus run.
5. **Parent-inactive rule and effective-dated templates.** Recommendation: render only when entity and parents are active; apply template effective windows against an injected `as_of`; never print dates.
   - **RESOLVED (plan 05-04 render rule):** adopted as recommended.
6. **Corpus in image vs bind mount.** Recommendation: `COPY data/corpus ./data/corpus` in the knowledge Dockerfile (single image, reproducible, no mount to forget).
   - **RESOLVED (plan 05-08 Dockerfile COPY):** adopted.
7. **Vendor the tokenizer or download at build.** Recommendation: vendor (711,649 bytes, Apache-2.0 model asset) with the sha256 pinned.
   - **RESOLVED (CONTEXT A10):** adopted.
8. **Optional embedder hardening.** Adding `token_counts: list[int]` to the `/embed` response would let the worker compare its own counts at runtime; it changes the embedder contract and image, so it is optional. The `truncated` flag assertion is the required guard.
   - **RESOLVED (declined):** not adopted; the embedder contract and image stay unchanged and the `truncated` flag check is the guard.

## Environment Availability

| Dependency | Required By | Available | Version | Fallback |
|------------|------------|-----------|---------|----------|
| Docker + running stack | Compose, live-DB tests, e2e | Yes | 30 containers up (knowledge, embedder, provider, organization, identity, temporal, postgres healthy) | none needed |
| `pgvector/pgvector:0.8.7-pg15-trixie` image | live Postgres, throwaway spikes | Yes (local) | 0.8.7 / PG 15 | none |
| Embedder container (MiniLM) | embed activity, real-model budget test | Yes, healthy | sentence-transformers/all-MiniLM-L6-v2 rev d13954661f83 | fake embedder for default tests |
| Temporal server + test server binary | workflow tests | Yes | server 1.29.7; time-skipping env starts offline | none |
| Python 3.12 `.venv`, SQLAlchemy 2.0.52, asyncpg 0.31.0, Alembic 1.19.2, temporalio 1.34.0, pytest 9.1.1, pytest-asyncio 1.4.0, PyYAML 6.0.3 | tests | Yes | as listed | none |
| `pgvector`, `pdfplumber`, `semchunk`, `tokenizers`, `reportlab`, Pillow in host `.venv` | Half A/B tests | **No** (none installed) | spike used a separate scratch venv | install the extras after the legitimacy gate (Wave 0) |
| Network to PyPI | install, version checks | Yes | `pip install --dry-run` and PyPI JSON worked | n/a |

**Missing with no fallback:** none blocking research; installing the extras into `.venv` needs owner approval (SUS verdicts).
**Note:** the spike installed packages only into a scratch venv under the session scratchpad (`.../scratchpad/spikevenv`), **not** into the project `.venv` or `pyproject.toml`. The throwaway Postgres containers were removed (`--rm`) and stopped.

## Validation Architecture

### Test Framework
| Property | Value |
|----------|-------|
| Framework | pytest 9.1.1 + pytest-asyncio 1.4.0 (`asyncio_mode = "auto"`) |
| Config file | `pyproject.toml` (`[tool.pytest.ini_options]`, markers `integration`, `e2e`) |
| Quick run command | `.venv/bin/python -m pytest tests/knowledge -q -x -m "not e2e"` |
| Full suite command | `.venv/bin/python -m pytest -q -m "not e2e"`; compare to the baseline with `python scripts/compare_test_outcomes.py .planning/phases/04-knowledge-foundation/04-TEST-FINAL.txt <new>` |
| Baseline read this session | `tests/knowledge + test_dependency_extras + test_prometheus_config + test_postgres_registry`: 93 passed in 74.75 s |

Half A tests need no database or network and should each finish in seconds; Half B live-DB tests are marked `integration` (they still run in the default non-e2e run, as in Phase 4); the canary test must **not** be e2e-only (D-33).

### Phase Requirements -> Test Map
| Req ID | Behavior | Test Type | Automated Command | File Exists? |
|--------|----------|-----------|-------------------|-------------|
| ING-01 | Generator twice -> identical SHA-256 per PDF (in two **processes**, different `PYTHONHASHSEED`) | unit/subprocess | `pytest tests/knowledge/corpus/test_generator_determinism.py -x` | Wave 0 |
| ING-01 | Corpus has the four hard cases; manifest strict schema; coverage (clinic A only, B only, network, staff-only, admin-only); no patient-shaped content | unit | `pytest tests/knowledge/corpus/test_manifest.py -x` | Wave 0 |
| ING-02 | Two-column read in column order; table joined with header once (1 header + N rows); furniture dropped (incl. 2-page doc); headings/levels kept; hidden white/tiny/off-page dropped; render-mode-3 fails; image-only raises `OcrRequiredError` with doc id and page and no text | unit (named fixtures) | `pytest tests/knowledge/parsing -x` | Wave 0 |
| ING-03 | Every chunk <= budget with the **real tokenizer**; zero `truncated` from the real embedder (integration) and from a fake that enforces the 254 ceiling; chunk shapes (row sentence, whole clause, FAQ pair, numbered split parts repeating the heading); keys stable under a one-word edit; hash covers audience/clinic | unit + integration | `pytest tests/knowledge/chunking -x` ; `pytest tests/knowledge/chunking/test_real_embedder_budget.py -m integration` | Wave 0 |
| ING-03 | Tokenizer asset sha256 matches the pinned constant and the embedder revision | unit | `pytest tests/knowledge/chunking/test_tokenizer_asset.py -x` | Wave 0 |
| ING-04 | Allow-list renders one record per active entity; decoy `patient_id`/`appointment_id`/`slot_id` absent; inactive/parent-inactive not rendered; clinic timezone and weekly sentence correct; no dates/slots | unit | `pytest tests/knowledge/records -x` | Wave 0 |
| ING-04 | New Provider route: shape, keyset paging, caller matrix (401/403/200) | integration | `pytest tests/provider/test_availability_export.py -x` | Wave 0 |
| ING-04 | `CATALOG_ROUTES` entry and walk | unit | `pytest tests/knowledge/test_catalog_client.py -x` | exists; update |
| ING-05 | Migration `knowledge_0002` upgrade twice, 3 tables + `alembic_version`, HNSW index present with `vector_cosine_ops`, `m=16`, `ef_construction=64`, offline `--sql` works, downgrade drops only the three tables | integration | `pytest tests/knowledge/test_migrations.py -x` | exists; update |
| ING-05 | Unchanged run: `xmin`/row counts identical for `chunks` and `generations` (run1->run2) and for `documents` too (run2->run3) | integration | `pytest tests/knowledge/ingest/test_idempotent_rerun.py -x` | Wave 0 |
| ING-05 | One edited document replaces only changed chunks; others untouched | integration | `pytest tests/knowledge/ingest/test_partial_change.py -x` | Wave 0 |
| ING-05 | Killed mid-run (subprocess `os._exit` at three points) keeps the active generation visible and the rerun converges with no duplicates; carry-over inside flip | integration/subprocess | `pytest tests/knowledge/ingest/test_kill_recovery.py -x` | Wave 0 |
| ING-05 | Second concurrent `building` generation rejected; second concurrent `ingest-corpus` start raises `WorkflowAlreadyStartedError`; re-run after completion allowed | integration (time-skipping env) | `pytest tests/knowledge/ingest/test_workflow_ids.py -x` | Wave 0 |
| ING-05 | Parent returns per-document statuses (`unchanged/replaced/created/deleted/failed`), one failure does not abort the others, run marked failed; image-only fixture fails loudly with doc id + page | integration (time-skipping env) | `pytest tests/knowledge/ingest/test_workflows.py -x` | Wave 0 |
| ING-05 | Worker `activity_executor` present and `max_concurrent_activities == max_workers`; compose pins (limits, no port, depends_on never embedder, pool 3+2, secret mounted) | unit/static | `pytest tests/knowledge/test_worker_config.py tests/knowledge/test_compose_knowledge.py -x` | exists; update |
| ING-05 | Connection budget 256 of 297 and comment updated; Prometheus job for the worker | static | `pytest tests/libs/test_postgres_registry.py::test_compose_connection_budget tests/infra/test_prometheus_config.py -x` | exists; update |
| ING-06 | Canary absent from `chunks`, every stored column, structlog capture, stdout/stderr, caplog, `/metrics`, and Temporal history JSON; positive controls present; no log line carries free text | integration (default run) | `pytest tests/knowledge/test_phi_canary.py -x` | Wave 0 |
| ING-06 | Architecture test covers new modules; no Patient URL/client/import; Half A imports no SQLAlchemy/Temporal/embedder client | static | `pytest tests/knowledge/test_no_patient_client.py tests/knowledge/test_half_a_purity.py -x` | exists; extend |
| ING-06 | Test-only crash switch never set in Compose | static | `pytest tests/knowledge/test_compose_knowledge.py -x` | exists; extend |
| Golden set | Schema: unique ids, bucket minimums, every `expected` document in the manifest, out-of-scope have empty `expected`, filtered carry role+clinic; marked as needing human review (D-36) | unit | `pytest tests/knowledge/test_golden_set.py -x` | Wave 0 |
| Dependencies | `knowledge` extra exact pins, `corpus` extra reportlab only, base unchanged, Dockerfile install line unchanged | static | `pytest tests/libs/test_dependency_extras.py -x` | exists; update |

### Success criteria -> evidence
| SC | Evidence | Command |
|----|----------|---------|
| SC1 generator + parse + OCR fail | determinism test + hard-case parser tests + failing-run workflow test | `pytest tests/knowledge/corpus tests/knowledge/parsing tests/knowledge/ingest/test_workflows.py -x` |
| SC2 chunk unit of meaning, zero truncation, provenance | chunker tests, real-embedder budget test, store round-trip asserting all nine provenance columns non-null (`page` and `section` nullable only for catalog records) | `pytest tests/knowledge/chunking tests/knowledge/ingest/test_provenance.py -x` |
| SC3 one record per active entity, no appointment/slot/patient | records tests + store scan asserting no `appointment`/`slot`/`patient` key in any chunk text or column and exactly one chunk per active entity | `pytest tests/knowledge/records tests/knowledge/ingest/test_catalog_ingest.py -x` |
| SC4 re-run writes nothing; one doc change replaces its chunks; kill keeps previous generation; Temporal visibility | idempotent, partial-change, kill-recovery, workflow tests; plus a real-stack check that `IngestCorpusWorkflow` appears in Temporal with child statuses | `pytest tests/knowledge/ingest -x` ; `SMARTHEALTH_E2E_REQUIRE_STACK=1 pytest tests/e2e/test_knowledge_ingest.py -m e2e` |
| SC5 canary | canary test + log-shape test | `pytest tests/knowledge/test_phi_canary.py -x` |

### Sampling Rate
- **Per task commit:** the quick command for the touched package (`tests/knowledge/<subpackage>`), under 30 s for Half A.
- **Per wave merge:** `pytest tests/knowledge tests/provider/test_availability_export.py tests/libs/test_dependency_extras.py tests/libs/test_postgres_registry.py tests/libs/test_service_isolation.py tests/infra -q -m "not e2e"`.
- **Phase gate:** full non-e2e suite and the e2e selection green, compared against `04-TEST-FINAL.txt` with `scripts/compare_test_outcomes.py` ("no new failures"), then Semgrep and `atlas-code-reviewer-agent`.

### Wave 0 Gaps
- [ ] Legitimacy checkpoint, then `pip install -e ".[knowledge,corpus,dev]"` into `.venv` (nothing of the new stack is installed).
- [ ] `tests/knowledge/{corpus,parsing,chunking,records,ingest}/` packages with `__init__.py`; shared fixtures: fake token counter, fake embedder, per-test schema fixture, log/Temporal-history capture fixture.
- [ ] Named hard-case fixtures built by the generator (two-column, table-span, furniture, image-only incl. header/footer, hidden-text incl. render mode 3).
- [ ] Vendored `services/knowledge/assets/minilm-l6-v2/tokenizer.json` with the sha256 test.
- [ ] Update the eight existing tests listed in Pitfall 11 in the same commits as their production changes.
- [ ] Catalog seed script and its e2e use.

## Security Domain

### Applicable ASVS Categories (level 1)

| ASVS Category | Applies | Standard Control |
|---------------|---------|-----------------|
| V1 Architecture | yes | Source allow-list (manifest + four exports), no Patient client, architecture tests, Half A purity test |
| V2 Authentication | yes (service-to-service) | Existing service tokens, audience `organization`/`provider`; new route guarded identically (401 wrong audience, 403 other caller) |
| V3 Session Management | no | No user sessions in the worker/CLI |
| V4 Access Control | yes | `audience` and `clinic_id` stored per chunk with CHECK constraints (enforcement is Phase 6); export routes allow only `knowledge` |
| V5 Input Validation | yes | Strict manifest schema (`extra="forbid"`), SHA-256 pin per PDF, path containment under the corpus root, max file size and max page count caps, `yaml.safe_load` only, bounded name fields (A11) |
| V6 Cryptography | partial | SHA-256 via `hashlib` for hashes; no secrets handled; client secret read from the mounted file as today |
| V7 Error handling and logging | yes | ids/counts/hashes only; no text in exceptions, spans or Temporal failure messages; third-party loggers quieted |
| V8 Data protection | yes | No PHI ingested by construction; canary proves it |
| V10 Malicious code / supply chain | yes | Exact pins, legitimacy checkpoint for four SUS packages, no `postinstall` concept on PyPI, vendored tokenizer with a pinned hash |
| V12 Files | yes | Corpus files are repo-committed and hash-pinned; PDF parsing hardened by caps because pdfminer on crafted input can be CPU-expensive |

### Known Threat Patterns for this stack

| Pattern | STRIDE | Standard Mitigation |
|---------|--------|---------------------|
| Patient data entering the store through a new source | Information Disclosure | Source allow-list; per-entity field allow-list; no Patient client/URL/import (architecture test); canary test |
| Text leaking through logs, exceptions or Temporal history | Information Disclosure | Ids/counts only; wrap parser errors to class name; data handed over via DB rows, not payloads; history-JSON canary check |
| Hidden-text prompt injection in a PDF (Week 5 concern) | Tampering | Drop white/tiny/off-page text; fail on render-mode-3; keep `doc_id` and `page` on blocks; manifest hash pin means only reviewed bytes enter |
| Tampered or swapped corpus PDF | Tampering | Per-file SHA-256 in the manifest, verified before parsing; un-manifested files ignored/refused |
| Path traversal via manifest path | Tampering | Resolve under the corpus root, reject absolute paths and `..` |
| Oversized or malicious PDF exhausting CPU/memory | Denial of Service | Size and page-count caps from the manifest, `mem_limit: 384m`, bounded executor, activity timeouts |
| Double processing / split-brain generations | Tampering | Temporal `FAIL` conflict policy + partial unique `building` index + single-transaction flip |
| Cross-clinic scope bug stored at ingest | Elevation of Privilege | `clinic_id` resolved from the catalog, mismatch fails the run; unit test of resolution (0/2 matches fail) |
| SQL injection | Tampering | SQLAlchemy bound parameters; `hide_parameters=True` already set in `libs/db/postgres.py` so errors never echo chunk text or vectors |
| Supply-chain (SUS packages) | Tampering | Owner approval checkpoint; exact pins; dry-run resolution recorded |
| Unaudited admin write | Repudiation | Run-level audit event (Open Question 4) |

## Sources

### Primary (HIGH confidence)
- Repository files read this session (cited by path and line above): `libs/embedding.py`, `services/embedder/{app,config}.py`, `services/embedder/Dockerfile`, `services/knowledge/{catalog_client,embedder_probe,config,db,app,Dockerfile}`, `services/knowledge/repository/models.py`, `services/knowledge/migrations/{env.py,versions/knowledge_0001_baseline.py}`, `services/provider/{api/internal.py,repository/models.py,repository/provider_repo.py}`, `services/organization/{api/internal.py,repository/models.py}`, `libs/{temporal,temporal_policies,config,http,internal_client}.py`, `libs/db/postgres.py`, `libs/observability/logging.py`, `libs/audit/writer.py`, `services/visit/worker.py`, `services/visit/workflows/visit_completed.py`, `infra/docker-compose.yml`, `infra/postgres-init/create-service-databases.sh`, `pyproject.toml`, `.dockerignore`, and the tests named in Pitfall 11.
- Spikes run this session (scratch dir `.../scratchpad/spike`, scratch venv `.../scratchpad/spikevenv`; fixtures, probes and prototype parser kept there, not in the repo): pdfplumber 0.11.11 and pypdf 7.3.1 on reportlab 5.1.3 hard-case PDFs; determinism runs across processes/`PYTHONHASHSEED`/`TZ`/cwd/time; tokenizer parity against the running embedder container; semchunk 4.1.1; pgvector 0.8.7 + SQLAlchemy 2.0.52 + asyncpg 0.31.0 + Alembic 1.19.2 in a throwaway container; temporalio 1.34.0 against the time-skipping test server.
- PyPI JSON API (`https://pypi.org/pypi/<pkg>/json`) queried this session for versions and first-upload dates; `pip install --dry-run` against the project `.venv`.
- `gsd-tools query package-legitimacy check` (seam output quoted above).
- Planning artifacts: `.planning/phases/04-knowledge-foundation/04-11-SUMMARY.md`, `04-DOCKER-STATS-AFTER.json`, `04-CONTEXT.md`, `.planning/research/STACK.md`, `ARCHITECTURE.md`, `PITFALLS.md`.

### Secondary (MEDIUM confidence)
- [CITED: https://docs.temporal.io/workflow-execution/limits] 51,200 events / 50 MB history, warnings at 10,240 events / 10 MB.
- [CITED: https://docs.temporal.io/troubleshooting/blob-size-limit-error] 2 MB per payload, 4 MB gRPC message and event-history transaction limit (surfaced through web search; the limits page did not itself state the per-payload figure).

### Tertiary (LOW confidence)
- None relied upon. Design recommendations without a run are tagged `[ASSUMED]` and listed in the Assumptions Log.

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH, versions and licences read from PyPI metadata, resolution dry-run clean, behaviour exercised in spikes. Legitimacy verdicts are SUS pending owner approval.
- Architecture: MEDIUM-HIGH, the generation/staging design was exercised for its database properties and the Temporal policies were verified, but the full activity pipeline was not built.
- Pitfalls: HIGH for the ones reproduced in spikes (furniture on short docs, OCR gate ordering, table false positive, render mode 3, missing spaces, determinism leaks, carry-over/kill, xmin), MEDIUM for the test-impact list (read, not executed after a change).

**Research date:** 2026-12-08
**Valid until:** 2026-12-22 for the version pins (fast-moving libraries, recent releases); the repo-code findings stay valid until Phase 5 plans change those files.
