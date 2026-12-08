# Phase 5: Corpus and Ingestion - Context

**Gathered:** 2026-12-08
**Status:** Ready for planning

<domain>
## Phase Boundary

Synthetic clinic documents and operational catalog data become provenance-tagged, embedded chunks in `knowledge_db`. They arrive through an idempotent, recoverable Temporal ingestion that no patient data can enter. A hand-written golden-query set exists alongside the corpus. (ING-01..06.)

Out of this phase: search, RBAC scoping and the HNSW filtered-scan settings (Phase 6), scoring the golden set (Phase 6, RET-04), freshness and the Kafka change signal (Phase 7), the full metrics set (Phase 8), docs (Phase 9). Phase 5 stores the audience and clinic-scope columns that Phase 6 filters on, but writes no search code.

**How these decisions were made:** `--auto`. Every decision below is the recommended default chosen by Claude against ROADMAP.md, REQUIREMENTS.md, the v2.0 research files and the existing code. The user can override any of them before `/gsd-plan-phase 5`.

</domain>

<decisions>
## Implementation Decisions

### Phase shape and ordering
- **D-01:** Keep Phase 5 whole, but plan it in two clean halves so the ROADMAP split stays a one-step fallback. Half A (pure code, no database): generator, parser, chunker, operational-record renderers, golden set v0 (ING-01, ING-02, ING-03, the pure part of ING-04). Half B (durable): chunk schema and migration, generation swap, Temporal workflows, PHI canary (ING-04 persistence, ING-05, ING-06). No Half A plan may import SQLAlchemy, Temporal or the embedder client, which is what makes the split cheap. If planning shows more than about 8 plans, split with `/gsd-phase` at that line. — **Reversibility:** reversible — a plan-level grouping only.
- **D-02:** Half A's chunker takes a token counter as an injected callable, so unit tests run with a fake counter and the real tokenizer is only needed for the budget test and ingestion.

### Corpus content and scope
- **D-03:** Two fictional clinics, "clinic A" and "clinic B", plus a network-wide set. The corpus is about 10 to 14 PDFs: service catalogue (network), clinic policies (one per clinic), provider bios (per clinic), FAQs (network and one clinic-specific), appointment policy and billing/cancellation policy (network, with one clinic override). It stays small on purpose: the memory and throughput budgets in Phase 4 were measured on a few hundred chunks, and the golden set must be hand-written from it.
- **D-04:** Audience labels are `public`, `staff` and `admin`, matching the Phase 6 role visibility (RET-02). Required coverage for the RBAC tests: at least one document that is clinic A only, one clinic B only, one network-wide, and one staff-only (for example an internal escalation and refund-approval procedure), plus one admin-only document. Each document carries its audience and clinic scope in a sidecar manifest, not parsed out of the PDF text.
- **D-05:** Clinic scope on a chunk is a nullable `clinic_id` (null means network-wide). The synthetic clinics in the corpus are named after real catalog rows by a stable slug that the ingestion run resolves through the Organization catalog export, so a corpus document for clinic A binds to whatever UUID the seeded catalog gave clinic A. A document naming a clinic the catalog does not have fails its run loudly.
- **D-06:** The corpus contains no patient names, no patient identifiers and no appointment records. Provider names in bios are fictional and are not copied from the catalog rows (the bio is clinic content, not an export).

### Deterministic generator (ING-01)
- **D-07:** Use `reportlab` with a fixed seed, `invariant=1` (so no timestamp or random document ID is written) and an embedded standard font only. Content comes from template functions fed by `random.Random(seed)`, never from the global RNG, the clock or dict ordering. Byte-identical output across two runs is the acceptance test (compare SHA-256 of each file), and the generated PDFs are committed under `data/corpus/` along with the manifest so ingestion never depends on running the generator. `reportlab` goes in a new optional extra (`corpus`), not the base dependencies. Needs the owner's legitimacy approval as a new dependency, as `fastembed` had in Phase 4. — **Reversibility:** reversible — dev-only dependency; PDFs are committed artifacts.
- **D-08:** The four hard cases are separate, named fixtures with their own tests, and also appear in the corpus proper: a two-column page (policies), a table spanning two pages with the header row repeated (service catalogue), a running header and footer on every page (all documents), and an image-only page (a deliberate fixture, kept out of the default corpus so a normal run succeeds; a flag includes it for the failing-run test).

### Parsing (ING-02)
- **D-09:** `pdfplumber` is the primary extractor; `pypdf` is the fallback only if the spike shows pdfplumber fails a hard-case fixture. PyMuPDF is excluded (AGPL). The spike runs first, on the four hard-case fixtures, and its result decides pdfplumber versus pypdf before the parser is written.
- **D-10:** Page furniture removal: detect lines that repeat at the same vertical band on at least 60 percent of pages (minimum 3 pages) and drop them, with a page-number pattern as a second rule. Headings are detected from font size and weight relative to the document's body font, mapped to heading levels and kept as the section path. Tables use `extract_tables` and keep the repeated header row once, joined across the page break.
- **D-11:** Two-column pages are read column by column using the crop box split at the page midline, only on pages the layout check flags as two-column; single-column pages are untouched.
- **D-12:** Quality gate: a page with fewer than 20 extracted non-furniture characters and at least one embedded image is an OCR candidate and raises `OcrRequiredError`, which fails the document and the run loudly with the document id and page number (ids and counts only, no text). It is never ingested as empty. Hidden text (white or zero-size glyphs, text outside the crop box) is dropped at parse time, and the parser keeps `doc_id` and `page` on every block for the prompt-injection hygiene planned in Part B Week 5.
- **D-13:** The parser is a pure function from bytes to an ordered list of blocks (`heading`, `paragraph`, `table`, `list_item`) each with page and section path. It performs no I/O of its own.

### Chunking (ING-03)
- **D-14:** One chunk per unit of meaning, by document type: a table row becomes one self-contained sentence that restates its column headings and its section; a policy is split at clause boundaries (numbered or lettered clause, or heading) and a whole clause is one chunk; an FAQ question and its answer are one chunk. Prose with no structure falls back to sentence-boundary splitting with `semchunk`, never mid-sentence.
- **D-15:** Token budget follows the Phase 4 outcome (embedder switched to `all-MiniLM-L6-v2`, 256-token window): target a ceiling near 200 tokens for the chunk text. Each chunk's stored text includes the section heading prefix, and the budget counts that prefix. The embedder client applies no query or passage prefix for MiniLM (the model's `query_instruction` is empty), but the budget code still reads the prefix length from the model spec so a later model change cannot silently overflow. A clause longer than the budget is split at sentence boundaries into numbered parts that each repeat the clause heading; the test asserts zero chunks are flagged `truncated` by the embedder.
- **D-16:** Chunk provenance columns, exactly the ones named by ING-03: `document_id`, `page`, `section`, `clinic_id` (clinic scope), `audience`, `model`, `dimension`, `chunker_version` and `content_hash`. `chunker_version` is a constant string bumped by hand when any rule changes; a bump re-embeds every chunk, which is intended.
- **D-17:** `content_hash` is SHA-256 over a canonical string of chunk text plus `chunker_version`, `model` and `audience` and `clinic_id`, so a policy that only changes its audience still replaces its chunks. The deterministic chunk key is `(source_id, ordinal-in-section-path)` where `source_id` is the document id or the entity id, not the hash, so a one-word edit replaces one chunk and does not shift every later chunk's key.

### Operational records (ING-04)
- **D-18:** One text record per active clinic, department and provider, rendered from the catalog export routes through the existing `CatalogClient`. Each record is self-contained: it names the entity, its parent (department's clinic, provider's department and clinic), specialties and availability. Inactive entities are not rendered, and an entity that turns inactive has its record removed in the next generation.
- **D-19:** Availability templates are weekly templates only and are rendered as plain sentences ("Mondays 09:00 to 13:00, clinic local time"), never as slots, never with a date, never with a booked or free state. The renderer takes the clinic timezone from the Organization export and writes it into the sentence.
- **D-20:** **Gap to close:** the Provider export `GET /internal/catalog/providers` currently returns `{id, department_id, full_name, specialties, is_active}` and carries no availability templates, but ING-04 requires them. Add them as a separate export route on Provider, `GET /internal/catalog/availability-templates` (keyset cursor, `{id, provider_id, weekday, start_time, end_time, is_active}`), guarded exactly like the other exports (audience `provider`, allowed caller `knowledge`, 401 wrong audience, 403 other caller). Extending the existing providers route was rejected because it would break the pagination contract Phase 4 tested. The research step must confirm the real `AvailabilityTemplate` column names before the route is written. — **Reversibility:** costly — a new inter-service contract that Phase 7's schedule-change consumer will also rely on.
- **D-21:** The record text is built from an allow-list of fields per entity type; any field not on the list is dropped. A test builds records from a fixture that includes a decoy `patient_id`, `appointment_id` and `slot_id` and asserts none reaches the output. There is no code path from the knowledge package to a Patient client (the Phase 4 architecture test stays green).
- **D-22:** Operational records are public audience and network-wide for clinics' public details (name, departments, providers, specialties, availability); the clinic's own `clinic_id` is set on every operational record so a clinic-scoped query can still filter on it. Staff-only operational detail is out of scope because the exports carry none.

### Chunk store and generation swap (ING-05)
- **D-23:** Migration `knowledge_0002` creates three tables in `knowledge_db`: `generations` (id, source_kind, source_id, status `building|active|retired`, created_at, activated_at), `documents` (id, source_kind, source_id, title, audience, clinic_id, content_hash, last_status), and `chunks` (the D-16 columns plus `id`, `generation_id`, `text`, `embedding vector(384)`, `ordinal`, `token_count`). The `vector` dimension is fixed at 384, matching both the current model and the original candidate, and the HNSW index is created in this migration with `vector_cosine_ops`, `m=16`, `ef_construction=64`. The migration does not create the extension (D-04 of Phase 4). — **Reversibility:** one-way for the 384 column dimension — changing it needs a new column, a full re-embed and an index rebuild; the model name and dimension are also stored per chunk so a later change is detectable. The migration's downgrade drops the three tables only.
- **D-24:** Generation swap: ingestion writes a new generation's changed chunks with status `building`, and a single transaction flips the generation to `active` and the previous one to `retired`. Readers see only `active` generations, so a killed run leaves the previous generation fully visible. Unchanged chunks (same key and same `content_hash`) are carried into the new generation by updating `generation_id`, not re-embedded and not re-written as new rows, so a run on unchanged input writes nothing: no new generation row, no chunk row touched, and the test asserts row counts and `xmin` unchanged.
- **D-25:** Retired generations are pruned by a bounded retention rule: keep the active generation and the most recent retired one per source, delete older ones in the same maintenance activity. Pruning is idempotent and logged by count.
- **D-26:** Writes use asyncpg through SQLAlchemy in batches of 64 chunks; the knowledge database role has its own connection pool of at most 5 for ingestion, inside the Phase 4 connection budget.

### Temporal ingestion (ING-05)
- **D-27:** Workflows run on the task queue `knowledge-tq` in a new `knowledge-worker` Compose service (same image as the knowledge API, different command), following the existing `services/visit/worker.py` pattern and `libs/temporal.py`. Workflow ids are deterministic: `ingest-document-{document_id}` and `ingest-catalog-{entity}`, with `WorkflowIDReusePolicy.ALLOW_DUPLICATE` and a conflict policy that rejects a second concurrent run of the same id, so two overlapping runs cannot double-process.
- **D-28:** `IngestCorpusWorkflow` fans out one child `IngestDocumentWorkflow` per document and one `IngestCatalogWorkflow` per entity type; each child reports a per-document status (`unchanged`, `replaced`, `created`, `deleted`, `failed`) that the parent returns and also writes to `documents.last_status`, so the run is visible in the Temporal UI and in the database. One failing document does not abort the others; the parent's result lists failures and the run is marked failed if any document failed.
- **D-29:** Activities: `parse_document`, `chunk_document`, `embed_chunks` (calls the embedder in batches with a bounded retry using the existing `libs/temporal_policies.py`), `write_generation` and `activate_generation`. Embedding happens in an activity, never on a request path. `write_generation` is idempotent on `(generation_id, chunk key)`, so an activity retry after a worker kill cannot duplicate rows.
- **D-30:** Parsing is CPU-bound, so `parse_document` runs on a thread pool sized to the container CPU limit (2 workers) with `max_concurrent_activities` equal to it, and the worker sets the Temporal `activity_executor` explicitly. The corpus is small, so this is about not starving the event loop, not about speed.
- **D-31:** There is an admin CLI, `python -m services.knowledge.ingest_cli`, that starts the corpus workflow and prints per-document status (ids, statuses, counts). There is no HTTP upload endpoint in this phase (the research deferred it). The CLI reads the committed `data/corpus/` manifest.

### PHI safety (ING-06)
- **D-32:** Source allow-list: the only inputs ingestion accepts are the committed corpus manifest and the three catalog export routes plus the availability export. The ingestion package has no Patient client, no Patient URL and no import from any patient module, enforced by extending the Phase 4 architecture test to cover the new modules.
- **D-33:** PHI canary test: plant a canary patient identifier (a recognisable fake name, a fake MRN and a fake phone number) into a decoy patient-shaped source (a catalog fixture field, a PDF line and an export row), run the pipeline end to end against a test database, and assert the canary string is absent from every `chunks.text`, every stored column, and every captured log line and Temporal payload. The test runs in the default test run, not as an integration-only marker, using a fake embedder and the real pipeline code.
- **D-34:** Ingestion logs carry only ids, hashes, counts, statuses and durations, using `libs/observability/logging`. Document text and chunk text are never passed to a logger, an exception message or a span attribute; parse errors report document id, page number and error class only. A log-capture fixture used by the canary test also checks that no line longer than a fixed bound contains more than hashes and ids.

### Golden-query set v0
- **D-35:** Stored as `data/golden/golden_queries_v0.yaml`, hand-written from the finished corpus by the owner or a reviewer, never generated by the embedder. About 40 queries across five buckets: paraphrase (about 10), exact-term (about 8), cross-document (about 8), out-of-scope (about 6), filtered (about 8, each carrying the role and clinic the query is asked as). Each entry has `id`, `bucket`, `query`, `expected` (a list of `document_id` plus optional section, graded relevant), `role` and `clinic`, and `notes`. Out-of-scope entries have an empty `expected` list and are used later to calibrate the abstain threshold. Phase 5 writes the file and a schema validator test (every `expected` document exists in the manifest, every bucket meets its minimum count, no duplicate ids); Phase 6 scores it.
- **D-36:** Because Claude drafts the corpus, the first pass of golden queries is a draft that the plan marks as needing a human review checkpoint before Phase 6 relies on it. The golden set must not be tuned to the embedder's results.

### Research amendments (2026-12-08, `--auto`; recommended option taken for each; these OVERRIDE the D-xx text they name)
Source: `05-RESEARCH.md` section "CONTEXT Conflicts and Refinements" (C1 to C11). Auto mode took the researcher's recommendation each time, including the two the researcher flagged as owner decisions (A2, A9). The owner may override any of them before execution.
- **A1 (D-20):** the new Provider route exports `{id, provider_id, day_of_week, start_time, end_time, effective_from, effective_to, is_active}` with the real field name `day_of_week` (0=Monday..6=Sunday). `slot_duration_minutes` and `department_id` are not exported ("slot" vocabulary stays inside Provider). Fallback if the contract is contested: the existing per-provider availability route, already widened to the knowledge token.
- **A2 (D-05, owner-level):** no slug exists and no clinic A/B is seeded. The manifest maps `clinic_slug` to an exact catalog clinic `name`; the resolver matches active clinics by exact name and fails loudly on 0 or 2+ matches. Add an idempotent seed script (admin through the gateway, modelled on `scripts/loadtest_seed.py`) that creates the two corpus clinics with their departments, providers, specialties and weekly templates.
- **A3 (D-10):** keep the 60 percent / 3 page repeat rule, and add a margin-band rule (top or bottom 8 percent of page height; a digit-normalised line repeating on every page of a document with 2 or more pages). A corpus test asserts no stripped header or footer string survives in any block of any document.
- **A4 (D-12):** order is fixed: hidden-text filter, then furniture removal (statistics include the image-only page), then tables excluded from the prose count, then the OCR gate. Render-mode-3 invisible text is detected by scanning the content stream and fails the document.
- **A5 (D-07):** reportlab 5.1.3 pinned, `invariant=1`, `pageCompression=0`, Standard-14 non-embedded fonts (not "embedded"), image-only fixture pixels from seeded raw bytes (no Pillow text rendering). Determinism test runs in two processes with different `PYTHONHASHSEED`.
- **A6 (D-24):** carry-over of unchanged chunks happens inside the activation transaction together with both status flips; staged `building` rows hold only new or changed chunks. A partial unique index allows at most one `building` generation per source.
- **A7 (D-24/D-28):** `documents.last_status` is written with `WHERE last_status IS DISTINCT FROM :s`. The "writes nothing" proof compares snapshots between run 2 and run 3 for all three tables, and between run 1 and run 2 for `chunks` and `generations`.
- **A8 (D-29/D-30):** chunk text and vectors never travel through Temporal history. Activities exchange ids, hashes and counts; data is handed over through staged `building` rows (text first, `embedding` nullable, filled by a resumable `embed_chunks`; activation asserts zero NULL embeddings). The knowledge service gets a dedicated embedder client with a 30 s timeout and batches of at most 32 texts of 8000 characters. `ModelSpec` gains `passage_prefix: str = ""`. The research's Pattern 4 chooses the CPU-bound execution option.
- **A9 (D-33, owner-level):** the "PDF line" canary is satisfied as: a PDF not in the manifest, or whose SHA-256 differs from the manifest pin, is refused; a manifest entry with an extra key (decoy `patient_id`) is rejected by a strict (`extra="forbid"`) schema; decoy keys in export rows are dropped by the allow-list. Allow-listed name fields are bounded (length cap; reject digit runs of 6 or more and `@`) and a violating record fails. No scrubber is built.
- **A10 (D-09, extras):** `pypdf` is not added. `pdfplumber`, `semchunk` and `tokenizers` join the `knowledge` extra (the worker runs in the knowledge image); `reportlab` alone goes in `corpus`. A vendored `services/knowledge/assets/minilm-l6-v2/tokenizer.json` (sha256 pinned in a test, matched to the embedder's model revision) gives the knowledge image exact token counts. Each new package needs a `checkpoint:human-verify` legitimacy gate before install (research marked all four SUS for recency and download-data reasons only), and `tests/libs/test_dependency_extras.py` changes in the same commit as `pyproject.toml`. `pgvector` must be installed in `.venv` before the models file imports it (`tests/libs/test_service_isolation.py` imports it at collection).
- **A11 (D-27):** add an ingestion starter beside `libs.temporal.start_once` using `WorkflowIDConflictPolicy.FAIL` with `WorkflowIDReusePolicy.ALLOW_DUPLICATE` (`start_once` uses `REJECT_DUPLICATE` and would refuse every re-run). The parent id `ingest-corpus` stops overlapping corpus runs; child workflows cannot set a conflict policy in the pinned temporalio 1.34.0.
- **A12 (tests that change with production code, same commits):** the exact-pin test in `tests/libs/test_dependency_extras.py`; the Compose connection-budget test and its comment (251 of 297 now, 256 with `knowledge-worker` pool 3+2); the Prometheus job and config test; the knowledge secret-mounting test; `test_migrations.py`; the `"knowledge": set()` entry in `test_service_isolation.py`; the `CATALOG_ROUTES` assertion in `test_catalog_client.py`. Full list is in the research, Pitfall 11.

### Plan-check amendments (2026-12-08, `--auto`, revision iteration 1)
- **A13 (D-01):** nine plans are accepted ("about 8"; the split fallback stays available). Half A must stay free of database work: the Provider availability export route, its `provider_repo.py` read and its tests move into a Half B plan; Half A keeps only the renderers and the clinic resolver.
- **A14 (D-18, catalog scope):** `KNOWLEDGE_CATALOG_SCOPE` defaults to `all` everywhere, including Compose, so D-18 and success criterion 3 hold by default. A reduced scope (`corpus-clinics`) is a deviation from D-18 and is allowed only through an explicit owner waiver recorded against D-18; run time is not a justification. The live-scope checkpoint in the worker plan is a waiver checkpoint that defaults to `all`, and the first full run is measured and its duration recorded.
- **A15 (ING-03/ING-04 budget):** rendered operational records are bounded by token count, not by a name count. Over-long lists are truncated at an item boundary with a count sentence ("and N more"), and a record that still cannot fit fails alone with status `failed` for that entity id; one bad row never fails the whole entity-type run. Tests use worst-case 120-character names and 21 weekly windows.
- **A16 (A9 hardening):** during staging, a detector over every chunk's text (digit run of 6 or more, `@`, phone-number pattern) fails the document with ids only, in addition to the manifest, hash and allow-list refusals. The canary test includes a pinned PDF carrying the canary and asserts it is refused.
- **A17 (A10):** each new package (reportlab, pdfplumber, semchunk, tokenizers) has its own `checkpoint:human-verify` gate or a per-package resume signal that installs only the approved packages.
- **A18 (golden set roles):** the golden set carries an explicit role-to-audience table in `services/knowledge/golden.py` (`patient` sees `public`; `provider` and `front_desk` see `public` and `staff`; `admin` sees all three) and the validator checks every `expected` document against it for every role in the file. This table is a Phase 5 stand-in that Phase 6 RET-02 must confirm or replace.

### Plan-check amendments, iteration 2 (2026-12-08)
- **A19 (ING-03 / D-16 / ROADMAP SC2, OWNER-CONFIRMED 2026-12-08):** document chunks always carry a page; catalog-record chunks (clinic, department, provider) store `page` as NULL because they have no PDF page, and are identified by `source_kind` and entity id. This is an explicit, owner-approved deviation from the wording "every chunk carries page" in ING-03 and SC2. No fabricated page value is stored. The store-round-trip test asserts non-null `page` for document chunks and NULL only for records.
- **A20 (D-01, plan count):** ten plans are accepted (05-10 holds the Provider availability export so Half A stays free of database work). This is the auto-mode author's own sizing threshold, not a user requirement; the `/gsd-phase` split along the Half A (05-01..05-05) / Half B (05-06..05-10) line stays available. ROADMAP.md and its Progress table must say 10.
- **A21 (full-scope catalog timing):** at `all` scope (about 30,000 records live) catalog staging must not depend on a guessed timeout: `stage_catalog` heartbeats per batch, renders once per run and shares the result across children (or fetches each export once), caps the failed-record list in `CorpusResult` to a count plus a bounded sample of ids, and sizes the activity start-to-close from the measured first full run recorded by the worker plan.
- **A22 (size):** keep 05-07 at 14 or fewer `files_modified` and move the OOM adjust-and-remeasure branch out of 05-08 Task 3 into its own task or step; list 05-01's generated outputs in a separate frontmatter field (or record an explicit exemption) so the count matches what is hand-authored.

### Owner decisions at the plan-check cap (2026-12-09, OWNER-CONFIRMED; these supersede A15 where they conflict)
- **A23 (supersedes A15's truncate-and-drop; D-18/D-19/SC3):** an operational record that exceeds the 200-token budget is split into numbered parts, each repeating the entity heading and parent context, so nothing is truncated or dropped and every active entity has stored text. This is the owner's chosen reading of "one self-contained record per entity" for oversized entities: the entity is one logical record stored as 1..N chunks sharing `source_id`, with ordinals `record`, `record-2`, ... (the A19 check constraint must accept `record` and `record-N` with `page` NULL). Weekly windows and specialty lists are never replaced by "and N more". A record fails only for a safety reason (A9 name-field bounds or the patient-shape detector), alone, with status `failed` for that entity id. The worker plan reports stored-versus-active counts per entity type on the live stack, and the live e2e asserts every seeded entity has at least one chunk and that the count of active entities with no stored chunk equals the count of failed safety records.
- **A24 (A2, A8, A9 confirmed by the owner):** A2 (exact-name clinic matching plus an idempotent seed script writing live rows through the gateway), A8 (D-29 activities folded into `prepare_document`, `stage_document`, `stage_catalog`; no text in Temporal history) and A9 (PHI canary by manifest/hash refusal, strict schema, allow-list and the patient-shaped-string detector; no scrubber) stand as written.
- **A25 (05-07 size):** the overrun of 05-07 (about 112k tokens, 14 files) is accepted; no split, ten plans stay (A20). 05-07 keeps its tracer-first task order so the executor can checkpoint between tasks.
- **A26 (checker warnings, mechanical):** (a) one exception-to-error-type table in `contracts.py` (the type string is the class name without the `Error` suffix), `INGEST_NON_RETRYABLE` is derived from it, and `DocumentResult.error_type` and the CLI use the same strings; (b) policy clause ordinals get the same occurrence suffix table rows use, so `(document_id, ordinal)` is unique by construction (decided now, before any content exists, to avoid a chunker-version bump); (c) `StageResult` returns only a removed count and `activate_generation` recomputes removed keys inside its own transaction, so no key list travels through workflow history; (d) 05-09 Task 3 lists the code paths a fix may touch (including `services/provider/api/internal.py`, `services/provider/repository/provider_repo.py`, `infra/docker-compose.yml`) in its files and in `files_modified`, or routes any fix to the owning plan; (e) rename one of the two `RecordFailure` dataclasses and specify the conversion; (f) drop `auto_select` from the 05-08 scope gate and state it is never auto-resolved.

### Claude's Discretion
- Exact PDF page layout, fonts and styling, wording of the synthetic documents and the fictional clinic names, as long as D-03 to D-08 hold.
- Module layout under `services/knowledge/` (suggested: `corpus/`, `parsing/`, `chunking/`, `ingest/`, `workflows/`), test file layout, and the choice of `semchunk` for the fallback splitter as long as the sentence-boundary rule holds.
- Batch sizes, retry intervals and timeouts for activities within the existing policy helpers.

</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Requirements and scope
- `.planning/ROADMAP.md` (Phase 5 section) — goal, five success criteria, research-spike notes and the split proposal.
- `.planning/REQUIREMENTS.md` — ING-01..06; also RET-02 and RET-04, which consume the audience, clinic scope and golden set.
- `.planning/phases/04-knowledge-foundation/04-CONTEXT.md` — the Phase 4 decisions this phase builds on (extension creation, embedder topology, catalog exports, no Patient client).
- `.planning/phases/04-knowledge-foundation/04-EMBEDDER-BENCH.json` and `04-11-SUMMARY.md` — measured embedder numbers and the switch to `all-MiniLM-L6-v2` that sets the chunk budget.
- `docs/smarthealth_part_b.md` and `docs/smarthealth_execution_guidelines.md` — Part B scope and evaluation criteria.

### Research for this milestone
- `.planning/research/SUMMARY.md` — synthesis, parser and chunk-size conflicts and how they were resolved.
- `.planning/research/STACK.md` — pinned library versions (pdfplumber 0.11.11, semchunk 4.1.1, pgvector 0.5.1) and the HNSW parameters.
- `.planning/research/ARCHITECTURE.md` — service shape, workflow design and build order.
- `.planning/research/PITFALLS.md` — chunk truncation, deterministic chunk keys, generation swap, PHI in logs, prompt-injection hygiene.
- `.planning/research/FEATURES.md` — table stakes for chunking, effective-date handling and the golden-query set.

### Existing code to mirror or extend
- `services/knowledge/catalog_client.py` — keyset-paged catalog reads, `CatalogClient.iter_pages`, `CATALOG_ROUTES` (extend with the availability route).
- `services/provider/api/internal.py` — the Provider catalog export guard and response shape (add the availability-templates route here).
- `services/provider/api/availability.py` and `services/provider/repository/models.py` — the real `AvailabilityTemplate` columns; weekly templates only, times resolve against the clinic timezone.
- `services/knowledge/repository/models.py` and `services/knowledge/migrations/versions/knowledge_0001_baseline.py` — the declarative base with no tables yet and the version marker; `knowledge_0002` follows it.
- `libs/embedding.py` — `ModelSpec`, `token_count`, the `truncated` flag and `model_checks`; the chunker budget reads from here.
- `services/embedder/` and `services/knowledge/embedder_probe.py` — the embedder HTTP API and client behaviour.
- `libs/temporal.py`, `libs/temporal_policies.py`, `services/visit/worker.py` and `services/scheduling/worker.py` — the Temporal client, retry policy and worker patterns.
- `libs/observability/logging.py` — structured logging with trace correlation.
- `tests/knowledge/test_no_patient_client.py` — the architecture test to extend to the new modules.
- `infra/docker-compose.yml` — where the `knowledge-worker` service is added; connection-budget and Prometheus-config tests must change in the same commit.

</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets
- `CatalogClient.iter_pages` for every catalog read, with its bounded retries and keyset-cursor checks.
- `libs/embedding.py` for the token count and truncation flag, so the chunker never guesses the budget.
- `libs/temporal.py` and `libs/temporal_policies.py` for client creation and activity retry policy.
- The Phase 4 knowledge service layout (`app.py`, `config.py`, `db.py`, `repository/`, `migrations/`) and its Dockerfile.

### Established Patterns
- Database per service with its own role; Alembic migrations per service; asyncpg only, no sync driver in async code.
- New libraries go in optional extras (`knowledge`, `embedder` exist; add `corpus` for `reportlab`).
- Internal export routes are guarded by service-token audience and allowed-caller checks (401 wrong audience, 403 other caller).
- Tests that pin Compose budgets change in the same commit as the Compose change.
- Logs and spans carry ids and counts only; nothing patient-shaped, nothing free text.

### Integration Points
- Provider (new availability-templates export), Identity (the knowledge client's allowed audiences already include provider), `knowledge_db` (migration `knowledge_0002`), Compose (`knowledge-worker` service), Temporal (`knowledge-tq`), the embedder (batch embedding from the worker).

</code_context>

<specifics>
## Specific Ideas

No specific requirements from the user beyond the roadmap and the two source documents. Priorities that follow from the project's history: make "run it twice, get the same thing" a tested property at every layer (PDF bytes, chunk keys, row counts), write measured and tested numbers down rather than claiming them, and keep the golden set honest by never letting the embedder or Claude's own outputs write the expected answers unreviewed.

</specifics>

<deferred>
## Deferred Ideas

- Hybrid search (tsvector plus vector, RRF) — RET-09, a v2 requirement.
- A scheduled hash reconciler and the Kafka-driven freshness path — Phase 7 (FRESH-*).
- Admin PDF upload endpoint with size, MIME and magic-byte checks — deferred by the research; revisit after Phase 6 if time allows.
- OCR for image-only pages — out of scope by design; the loud failure is the requirement.
- Effective-date handling for superseded policy versions beyond the generation swap — revisit if Phase 6 evaluation shows stale-policy confusion.
- Rule-based PHI scrubber behind the allow-list — the allow-list and canary test cover the requirement; a scrubber is an extra layer for later.

</deferred>

---

*Phase: 5-Corpus and Ingestion*
*Context gathered: 2026-12-08*
