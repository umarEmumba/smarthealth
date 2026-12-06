# Pitfalls Research

**Domain:** Adding PDF ingestion, chunking, local embeddings, pgvector, and semantic retrieval (Part B, Week 4) to the existing SmartHealth stack (Postgres 15, Kafka outbox events, Temporal, Celery, PHI confined to Patient, 8-core / 7.65 GiB Docker VM already running ~28 containers with no memory limits set)
**Researched:** 2026-12-06
**Confidence:** MEDIUM-HIGH (pgvector behaviour and image tags verified against the official README and Docker Hub today; embedding-model prefix/length rules from model cards plus partial search confirmation; resource numbers are estimates that must be re-measured with `docker stats`; PyMuPDF licensing read from secondary sources)

Phase labels used below (the roadmapper should map them to real phase numbers):
**P-Infra** (image swap, DB bootstrap, resource budget), **P-Ingest** (PDF parse, cleaning, chunking), **P-Embed** (model runtime, embedding job, vector store write path), **P-Retrieve** (query path, filtering, API), **P-Eval** (golden set, metrics, tests), **P-Docs** (decision record, README, demo).

---

## Critical Pitfalls

### Pitfall 1: Query/document embedding mismatch (prefixes, normalization, truncation) silently wrecks relevance

**What goes wrong:**
Documents are embedded one way and queries another. Examples: BGE models want the instruction `Represent this sentence for searching relevant passages: ` on the query only (documents get no prefix); E5 models need `query: ` and `passage: `; Nomic models need `search_query: ` and `search_document: `; all-MiniLM-L6-v2 takes no prefix. Using the wrong or no prefix does not error. It just returns mediocre neighbours, so the pipeline "works" and nobody notices. Related: one side L2-normalized and the other not, and chunks longer than the model's max length being silently truncated (all-MiniLM-L6-v2 truncates at 256 word pieces by default; its config file says 512, a known source of confusion), so the tail of a long policy clause never influences its vector.

**Why it happens:**
Tutorials show `model.encode(text)` for both sides. The embedding call is wrapped in one helper with no notion of "role". Truncation raises no warning.

**How to avoid:**
- One embedding module exposes two functions, `embed_documents(texts)` and `embed_query(text)`, with the model's prefix rules in a single per-model config entry (prefix_query, prefix_document, max_tokens, dim, normalize). Nothing else in the code base calls `encode` directly.
- Always `normalize_embeddings=True` for both sides, record `normalized=true` in the row metadata, and assert `abs(norm - 1) < 1e-3` in a test.
- Chunk by the model's own tokenizer (token count), not characters, with a hard budget below `max_seq_length` minus prefix tokens. Log (counts only) any chunk that hits the limit; fail the ingest in tests if any chunk is truncated.
- Pick a model whose max length comfortably covers the chunk size (bge-small-en-v1.5 is 512; MiniLM is 256).

**Warning signs:**
Top-1 is often a plausible but wrong chunk; recall@k on the golden set is far below what the model's published benchmark suggests; similarity scores cluster tightly (0.55-0.65) for every query; query-by-exact-chunk-text works but paraphrases fail.

**Phase to address:** P-Embed (module and test), P-Ingest (token-based chunk budget), P-Eval (A/B with and without prefix proves the prefix matters, which is also good graded reasoning).

---

### Pitfall 2: Vector rows carry no provenance, so model/chunker drift cannot be detected and forces a blind full re-embed

**What goes wrong:**
The table has `embedding vector(384)` and nothing else about how it was produced. Months later someone swaps the model (or a library upgrade changes tokenization, or the HF repo revision moves) and old and new vectors are mixed in one index. Distances between vectors from different models are meaningless, and a dimension change fails the insert (or, worse, the same dimension from a different model passes silently). The ingest cannot tell which rows are stale.

**Why it happens:**
The first model "just works" and versioning feels like over-engineering for a 3-week assignment.

**How to avoid:**
- Store per row: `embedding_model` (name), `embedding_model_revision` (HF commit hash, pinned), `embedding_dim`, `normalized`, `chunker_version`, `content_sha256`, `source_version`, `embedded_at`.
- Unique key / idempotency key = `(source_id, content_sha256, chunker_version, embedding_model, embedding_model_revision)`.
- Pin the model by revision hash and bake it into the image (or a named volume) so a rebuild cannot fetch a different weight file. Set `HF_HUB_OFFLINE=1` at runtime.
- Document the migration path: new model = new table (or new column + new index) populated in the background, retrieval flips a config flag, old table dropped after verification (blue/green re-embed). Dimension is fixed in the column type, so a model with a different dimension needs a new column or table anyway.
- Retrieval queries must filter by the active `embedding_model` so a half-migrated table never mixes spaces.

**Warning signs:**
`SELECT DISTINCT embedding_model` returns more than one value; insert errors like `expected 384 dimensions, not 768`; relevance dropped after a dependency bump with no code change.

**Phase to address:** P-Embed (schema), P-Docs (re-embed runbook as a documented tradeoff).

---

### Pitfall 3: Distance operator vs index opclass mismatch (and index-defeating SQL) means the ANN index is never used

**What goes wrong:**
The index is created with `vector_cosine_ops` but the query uses `<->` (L2) or `<#>` (negative inner product); Postgres silently falls back to a sequential scan. Same result when the query is written `ORDER BY 1 - (embedding <=> q)` (an expression instead of the bare operator), omits `LIMIT`, or sorts descending. On a few hundred synthetic chunks nobody sees a slowdown, so the bug survives to the demo, where a mentor asks "show me the plan" and the index is not in it. Also: `<#>` returns the NEGATIVE inner product, and cosine distance is `1 - similarity`, so score thresholds copied between operators are wrong by sign or offset.

**Why it happens:**
Three operator/opclass pairs look interchangeable; the planner never errors; small tables always seq-scan anyway because that is cheaper.

**How to avoid:**
- Standardize on cosine (`<=>` with `vector_cosine_ops`). With normalized vectors, inner product gives the same ordering, but keep one convention, written in one constant and one repository function.
- Query shape is exactly `SELECT ... FROM chunks WHERE ... ORDER BY embedding <=> $1 LIMIT k`; compute similarity as `1 - distance` in the SELECT list only.
- Add a test that runs `EXPLAIN` with `SET LOCAL enable_seqscan = off` and asserts the plan names the HNSW index. The test only proves the opclass and operator match, which is the point.
- Be honest in docs: at the project's corpus size (tens to low thousands of chunks) the planner correctly prefers an exact scan. The index is justified by a stated scale and by a measured benchmark on a larger synthetic set, not by the demo corpus.

**Warning signs:**
`EXPLAIN` shows `Seq Scan` plus `Sort`; query latency scales linearly with table size; index size grows but `idx_scan` in `pg_stat_user_indexes` stays 0.

**Phase to address:** P-Embed (index DDL), P-Retrieve (query shape), P-Eval (EXPLAIN test).

---

### Pitfall 4: Filtered ANN search loses recall (clinic, doc type, or ACL filters applied after the index scan)

**What goes wrong:**
pgvector applies `WHERE` filters after the approximate scan. The HNSW scan collects up to `hnsw.ef_search` candidates (default 40), then the filter discards non-matches. The official README's own example: with default `ef_search` and a condition matching 10% of rows, you get about 4 rows on average. A multi-clinic query ("cardiology hours at Clinic B") can return 0-3 results while perfectly relevant chunks exist. Also, `LIMIT` greater than `ef_search` returns at most `ef_search` rows. Worst case for a healthcare system: an access-control filter (clinic scope, audience such as staff-only vs patient-facing) that is applied after top-k, producing both missing results and a temptation to "fix" it by dropping the filter.

**Why it happens:**
Filtering in SQL looks like it is part of the search. It is not, for ANN indexes.

**How to avoid:**
- Use pgvector 0.8.x iterative scans: `SET LOCAL hnsw.iterative_scan = relaxed_order` (or `strict_order` if exact ordering matters) and consider raising `hnsw.max_scan_tuples` (default 20,000). Use `SET LOCAL` inside the retrieval transaction, never session `SET`, so a pooled connection does not leak the setting to another request.
- For a handful of filter values (doc_type, audience) use partial indexes; for many tenant-like values (clinic_id) consider partitioning by clinic or, at this scale, an exact scan with the filter (cheap and 100% recall).
- Raise `ef_search` to at least the requested `k` times an over-fetch factor (e.g. 3-4x) and re-rank/trim in Python.
- Enforce authorization in the SQL WHERE (pre-filter semantics via iterative scan), never as a Python post-filter on already-truncated results.
- Eval-test it: golden queries scoped to a small clinic must still return k results.

**Warning signs:**
Result count < k for restrictive filters; recall differs between filtered and unfiltered runs of the same query; results flip when `ef_search` changes.

**Phase to address:** P-Retrieve (iterative scan, SET LOCAL helper), P-Eval (filtered-recall case in golden set).

---

### Pitfall 5: Swapping the Postgres image breaks or corrupts the existing volume (wrong tag, wrong base, wrong privileges)

**What goes wrong:**
Stock `postgres:15-trixie` has no pgvector. Common wrong fixes: switching to `pgvector/pgvector:pg15` (a Debian bookworm base) while the volume was initialised under trixie, which changes glibc and can silently invalidate text indexes (collation version mismatch warnings; corrupted-looking btree ordering on `lower(email)`-style indexes); running `apt-get install postgresql-15-pgvector` in an ad-hoc Dockerfile that drifts from the base; creating the extension from the service role (fails, needs superuser); or forgetting that the `db-init` job uses its own `postgres:15-trixie` image (client only, fine) while the server image changed.

**Why it happens:**
Image tags look equivalent. The v1.0 project already had the init-script-only-runs-on-empty-volume trap and solved it with an idempotent `db-init` job.

**How to avoid:**
- Use `pgvector/pgvector:0.8.7-pg15-trixie` (verified to exist on Docker Hub today; same Debian trixie base as the current image, same major version 15, so the data directory is reused unchanged). Pin the full tag, not `pg15-trixie`.
- Create the extension in `db-init` as superuser against the new retrieval database, the same way `btree_gist` is handled for `scheduling_db`: `CREATE EXTENSION IF NOT EXISTS vector`. The service role never gets extension privileges.
- Add the new database to the `SERVICES` array of `infra/postgres-init/create-service-databases.sh` (role + DB + REVOKE PUBLIC), with its password env var in compose, so isolation matches the other services.
- Keep a rollback note: reverting to `postgres:15-trixie` leaves a vector-typed database unreadable by that image; the vector database is disposable (re-derive by re-ingesting), the others are untouched.
- Do NOT recreate the volume (`down -v`): the other databases hold v1.0 state.

**Warning signs:**
`could not open extension control file ".../vector.control"`; `permission denied to create extension "vector"`; Postgres log warnings `database "x" has a collation version mismatch`; db-init job exits non-zero.

**Phase to address:** P-Infra (first, blocking everything else).

---

### Pitfall 6: Local embedding model starves the already-saturated laptop (RAM, CPU threads, per-worker duplication)

**What goes wrong:**
- The model is loaded inside the FastAPI process under gunicorn with 2 workers, so it is loaded 2x (torch + weights roughly 0.5-1 GB resident each, an estimate to verify) in a VM with 7.65 GiB total and no container limits; the OOM killer picks a random victim (Kafka, Temporal, Postgres).
- PyTorch defaults to using all 8 cores for intra-op threads and tokenizers parallelism, so a bulk embedding run pins the CPU and the booking path, Debezium and Temporal miss heartbeats and timeouts, making v1.0's existing NFR problems look worse and causing flaky, unrelated test failures.
- Loading the model on every Celery task, or forking after the model is loaded (prefork + torch + tokenizers can deadlock or duplicate memory).
- Full sentence-transformers + default torch wheel makes a multi-GB image and a slow build (CUDA wheels pulled by default on Linux).
- Model downloaded from the Hugging Face hub on first container start: slow, needs network, non-reproducible, contradicts the "nothing leaves the machine" story if telemetry is not disabled.

**Why it happens:**
The v1.0 stack was tuned only for tiny Python services; an ML runtime is a different weight class.

**How to avoid:**
- Run the model in ONE dedicated container/process (`embedding-worker` or the retrieval service with a single worker), never in the 2-worker API services and never in the gateway. Load at startup (lifespan), warm with one dummy encode, expose readiness only after warm-up.
- Give it explicit limits: `mem_limit` (~1.5-2 GB), `cpus: 2`, and set `torch.set_num_threads(2)`, `OMP_NUM_THREADS=2`, `TOKENIZERS_PARALLELISM=false`. Batch size 16-32, not 256.
- Prefer a small model (384-dim class: bge-small-en-v1.5, MiniLM) and consider an ONNX runtime path (fastembed/onnxruntime, CPU-only) to cut image size and RAM; at minimum install torch from the CPU wheel index.
- Bake the pinned model into the image or mount a named volume; `HF_HUB_OFFLINE=1`, `HF_HUB_DISABLE_TELEMETRY=1` at runtime.
- Run bulk ingestion as a one-shot job/profile (`docker compose --profile ingest run`) and, if possible, with other optional containers (Grafana, Jaeger, load test) stopped; document it. Take a `docker stats` snapshot before/after and include it in docs: this is graded evidence of resource awareness.
- If ingestion runs through Temporal or Celery: Temporal activities that call the blocking model must be sync activities on a thread pool (a blocking call in an async activity stalls the worker loop and its heartbeats) with a heartbeat and generous start-to-close timeout; Celery should keep the existing threads pool and a single process holding the model.

**Warning signs:**
`docker stats` shows the VM near 7.6 GiB; containers restarting with exit code 137; Temporal `TimeoutError` or Kafka consumer rebalances during embedding runs; first request after start takes 10-30 s; image size over 3 GB.

**Phase to address:** P-Infra (resource budget, limits, image build), P-Embed (single-load runtime, thread settings).

---

### Pitfall 7: PHI (or PHI-adjacent data) ends up in embedded text, vector metadata, logs, traces or eval output

**What goes wrong:**
- Chunking "appointments" naively embeds `patient_id`, patient names, or free-text reasons. A patient identifier (even a UUID) next to clinical context is linkable; embeddings are invertible enough that a vector must be treated with the same sensitivity as its source text.
- Retrieval or ingestion code reads from `patient_db` (breaking "PHI confined to Patient") or calls Patient's API to enrich appointment chunks.
- Logs: chunk text or query text written at DEBUG level, ingest error messages echoing the offending paragraph, exception tracebacks that include SQL parameters (the vector or the text), OpenTelemetry span attributes with the query, Postgres `log_statement`/`log_min_duration_statement` capturing parameters, pytest assertion output printing chunk text.
- Future assistant queries ("I'm John Smith, I have diabetes, which clinic...") are PHI in the query path; storing them in the audit log, Jaeger or Redis cache keys copies PHI into stores that were designed to be PHI-free.
- Synthetic PDFs that "contain no real PHI" but are written with realistic names/phones/addresses train the team to be sloppy, and some real-looking number can slip into a log-safety exemption.

**Why it happens:**
"It's all synthetic" lowers vigilance; retrieval debugging tempts people to print text; the PHI rule was enforced for existing services by convention and tests, and a new service has neither yet.

**How to avoid:**
- Embedding input is built from an explicit ALLOWLIST of fields per source type (clinic name, department, service name/description/duration/price, provider name/specialty/bio, availability summary), never from "the whole row/document minus a denylist".
- Do not embed individual appointments or patient-linked records at all. Keep appointments out of the vector store; answer appointment-specific questions through authenticated structured API lookups at answer time (Week 5). If the requirement text insists on "appointments" as chunk source, embed only aggregate, patient-free descriptions (e.g. "Dr. X has 12 open slots Tuesday at Clinic B"), and flag the interpretation as a decision.
- The new service reads only from Kafka events (which are PHI-free by design, ids and timestamps) and from non-PHI owner APIs (Organization, Provider). Add an architecture test alongside the existing `tests/libs/test_service_isolation.py` that fails if the retrieval service imports or calls Patient.
- Log counts, ids, hashes, durations only: `query_hash`, `query_len`, `k`, `chunk_ids`, `scores`. A structlog processor drops keys named `text`, `content`, `query`, `chunk`. Extend the existing log-safety tests to the new service and add a canary test: ingest a document containing a fake `SSN 000-00-0000` / fake name, run ingest and query, capture all logs and span attributes, assert the canary string never appears.
- Retrieval audit trail records who queried and which chunk ids returned, not the query text.
- Disable SQLAlchemy/asyncpg parameter echo (`echo=False`, no `hide_parameters=False`) and confirm span attributes do not carry bound parameters.
- Vector database has its own role, no grants to other service roles, REVOKE PUBLIC (same as the other databases).

**Warning signs:**
grep of `docker compose logs` for any sample chunk text or the word "patient" returns hits; a chunk row has `patient_id`; the retrieval service has a `PATIENT_*` setting.

**Phase to address:** P-Ingest (field allowlist, source selection), P-Embed (no PHI in metadata), P-Retrieve (logging/tracing rules, RBAC), P-Eval (canary test).

---

### Pitfall 8: Retrieval has no authorization model (anyone can retrieve any clinic's or any audience's chunks)

**What goes wrong:**
The retrieval endpoint is gated by "valid JWT" only. A patient-role user can retrieve staff-only policy chunks (billing exception rules, internal escalation procedures), or users of clinic A retrieve clinic B's documents. Metadata that would enable the check (`audience`, `clinic_id`) was never stored at ingest, so it cannot be retrofitted without re-ingesting.

**Why it happens:**
Retrieval is treated as search, not data access. v1.0 RBAC (patient, provider, front-desk, admin) was applied per endpoint, and a vector endpoint feels different.

**How to avoid:**
- At ingest, every chunk gets `audience` (public / staff / admin), `clinic_id` (nullable for global docs), `doc_type`, `doc_id`, `source_version`, `page`, `section`. Document-level ACL is declared in a manifest next to the synthetic PDFs, not inferred.
- Retrieval derives the filter from the verified JWT claims server-side (see Pitfall 4 for how to apply it without recall loss); the client never passes the ACL filter.
- Tests: patient token cannot retrieve staff chunks; clinic scope respected; one test per role.

**Warning signs:**
Retrieval request/response schema has no auth-derived filter; chunk table has no `audience` column.

**Phase to address:** P-Embed (schema), P-Retrieve (enforcement), P-Eval (role-based tests).

---

### Pitfall 9: Idempotency gaps in re-ingestion produce duplicates, orphans and half-visible documents

**What goes wrong:**
Re-running ingestion doubles every chunk (new random UUIDs each run), so top-k fills with identical copies and the golden-set score looks fine while diversity dies. When a document is edited and now has fewer chunks, the old tail chunks remain forever (orphans). Ingest crashes midway and leaves a document half-indexed and queryable. Retried Temporal activities or Celery tasks (at-least-once, as everywhere in this project) insert twice. The same PDF re-uploaded under a new filename is treated as new.

**Why it happens:**
v1.0 solved idempotency for scheduling and events, but ingestion is a new write path and the first draft is usually "INSERT per chunk".

**How to avoid:**
- Deterministic chunk id = UUIDv5/hash of `(doc_id, source_version, chunk_index, chunker_version)` and `doc_id` derived from content or a manifest key, not from the filename or a random UUID.
- Whole-document replace inside ONE transaction: insert new version rows, mark previous version superseded (or delete rows for that `doc_id` not in the new set), commit. Retrieval filters on `is_current` (or reads a view). Readers never see a mix.
- `INSERT ... ON CONFLICT (idempotency_key) DO NOTHING/UPDATE`, mirroring the processed-event claim pattern already used in analytics.
- Skip work when `content_sha256` + `chunker_version` + model revision are unchanged (cheap no-op re-run, and a good demo: "second run embeds 0 chunks").
- Use the existing idioms: deterministic workflow ID with reject-duplicate if run under Temporal; an ingest-run table recording status for observability.
- Test: run ingest twice, row count identical; shrink a document, row count shrinks; kill the process mid-ingest, document is either fully old or fully new.

**Warning signs:**
`SELECT doc_id, chunk_index, count(*) ... HAVING count(*) > 1`; top-k results with identical text; row count grows on every run.

**Phase to address:** P-Ingest (keys, manifest), P-Embed (transactional write path), P-Eval (idempotency tests).

---

### Pitfall 10: Embedding volatile operational data (availability, appointment status) guarantees stale, wrong answers

**What goes wrong:**
Availability slots and appointment status change many times per hour (that is the entire core value of v1.0). Embedding "Dr. Khan is free Tuesday 10:00" yields a vector that is stale within minutes, and semantic search will confidently return it. Worse, embeddings cannot express "still true now", so there is no way for retrieval to detect staleness. Also: Organization (clinics, departments) has no Kafka outbox events (events exist only for the ten D-07 appointment/visit/patient/provider types), so there is no push signal when a clinic's hours change.

**Why it happens:**
The requirement lists "availability, appointments" next to "clinics, providers", suggesting all four are embedded the same way.

**How to avoid:**
- Classify sources by volatility and decide per class: stable descriptive data (clinic, department, service catalogue, provider profile and bio, policies, FAQs) is embedded; volatile data (availability, appointment state) is NOT embedded as facts. At most embed stable descriptors ("provider usually works Mon/Wed/Fri at Clinic B"), and give real-time slot questions to the structured Scheduling API at answer time. Write this split into the decision record: it is a defensible, mentor-friendly architectural statement.
- Staleness defence for what is embedded: store `source_version` / `source_updated_at` and `content_sha256`; refresh via (a) provider events already on `smarthealth.provider.events` for provider changes, and (b) a periodic reconciler (the project's established pattern: idempotent, Temporal Schedule, batch-capped) that re-reads Organization/Provider APIs, hashes the rendered text, and re-embeds only on hash change. Do not add new outbox events to other services just for this unless there is time; state the tradeoff.
- Retrieval responses return `source_updated_at` so consumers can display or reject stale hits; add a max-age policy for volatile classes if any exist.
- Handle deletions/deactivations (provider.deactivated, clinic closed): tombstone or delete chunks, otherwise retrieval recommends deactivated providers.

**Warning signs:**
Retrieval returns a provider who was deactivated; embedded text includes a date/time string that already passed; the reconciler has no code path for deletions.

**Phase to address:** P-Ingest (source classification, rendering), P-Embed (hash/refresh job), P-Docs (decision record).

---

### Pitfall 11: Evaluation that proves nothing (no golden set, circular golden set, trivial tests, no "no-answer" handling)

**What goes wrong:**
- "Relevance check" is eyeballing three queries in a notebook. Or the golden queries are written by copying phrases from the chunk text, so even a bad model retrieves them (lexical overlap, not semantic retrieval).
- Golden set is generated by the same embedding model (circular).
- Tests assert `len(results) > 0` or `results[0].score > 0.5` (always true; absolute similarity thresholds differ across models and across prefix settings).
- Corpus is ~50 chunks and k=10, so random retrieval already hits ~20%; hit@10 of 0.9 means little.
- Unit tests use a hash/random stub embedding, so they validate plumbing but get reported as "evaluation".
- No out-of-scope queries: vector search always returns top-k even for "how do I bake bread", so the later assistant will answer from irrelevant context.
- Exact-equality assertions on float embeddings flake across batch sizes/CPUs.
- Tests that need the real model silently skipped in CI, so the suite is green with zero retrieval coverage.

**Why it happens:**
Writing a golden set is tedious; passing tests feel like proof.

**How to avoid:**
- Hand-write 30-60 golden queries (checked into the repo as YAML/JSON) mapped to the expected `doc_id`/chunk id(s), in four buckets: paraphrase (no shared keywords), exact-term (e.g. service names, codes), cross-document, and out-of-scope/negative. Include table-row questions ("how long is an ECG at ..."), clause questions ("cancellation window"), and filter-scoped ones.
- Report hit@1, hit@3, hit@5, recall@k, MRR, and also a random-baseline and a BM25/keyword baseline (`ts_rank` in Postgres) on the same set; semantic search should beat the keyword baseline on the paraphrase bucket, and that comparison is graded-quality evidence (when keyword wins, say so and mention hybrid search as the next step).
- Out-of-scope queries define an abstain threshold: calibrate a distance cutoff on the golden set (not guessed) and test that negatives fall below it. Persist the cutoff beside the model name, since it is model-specific.
- Eval runner is a script (`make eval` / CLI) that prints a metrics table and fails below a stated floor; check the baseline numbers into docs.
- Test layers: (1) fast unit tests with a deterministic fake embedder for plumbing (labelled as such), (2) a marked `retrieval_eval` test with the real pinned model, run explicitly and in the milestone verification, (3) tolerance-based float comparisons (`allclose`), never equality.
- Make sure the skip condition for real-model tests is explicit (`pytest.mark.slow`, reported count of skipped), not an import-guard that hides absence.

**Warning signs:**
Golden queries share most words with their target chunk; hit@k is 1.0 on first run; changing the model to a random embedder barely changes the score (run that sanity check, it should crater); no negative cases in the set.

**Phase to address:** P-Eval (but write the golden-set skeleton in P-Ingest while the documents are being authored, so questions and documents are designed together).

---

## Moderate Pitfalls

### Pitfall 12: PDF extraction failures (multi-column order, tables, headers/footers, scans, encoding)

**What goes wrong:**
- Multi-column pages are extracted in content-stream order, interleaving columns mid-sentence.
- Tables are flattened to run-on text ("ECG 30 150 MRI 45 900") so the model can no longer associate a price with a service.
- Multi-page tables repeat their header row on each page and get duplicated; page headers/footers/page numbers ("MediNova Clinics - Confidential - Page 3 of 12") are emitted into every page and then into every chunk, polluting embeddings and creating near-duplicate chunks that crowd top-k.
- Scanned/image-only pages yield empty or tiny text; the pipeline stores an empty chunk or nothing and reports success.
- Ligatures (`ﬁ`), soft/line-break hyphenation ("sched-\nuling"), `(cid:123)` glyph garbage, odd bullets and whitespace.
- Using `pypdf` for everything (no table support), or `PyMuPDF`/`pymupdf4llm` without noting that it is AGPL (dual-licensed with a commercial option from Artifex). Pick consciously and record it.
- Synthetic PDFs generated by a clean tool (reportlab, a Word export) are the easiest possible input and hide all of the above, so the demo looks perfect while the pipeline is untested on realistic layouts.

**How to avoid:**
- Author the synthetic corpus to include deliberate hard cases: at least one two-column page, one table that spans pages with a repeated header row, one document with running header/footer, one image-only page (a scanned fixture). Keep these as regression fixtures.
- Use `pdfplumber` (MIT; exposes lines/rects/char coordinates for table detection and cropping; its layout mode helps with column order) as the default extractor; extract tables separately with `page.extract_tables()` and render each row as `header: value` text. Treat PyMuPDF as optional with the AGPL caveat noted in the decision record.
- Page furniture removal: detect lines repeated on more than ~50% of pages near the top/bottom margins (by y-position band and normalized text) and drop them; strip page-number patterns.
- Normalize: Unicode NFKC, de-hyphenate across line breaks, collapse whitespace, strip `(cid:` runs.
- Per-page quality gate: characters per page, ratio of alphabetic chars, count of `(cid:`; a page below threshold is flagged `needs_ocr` and the document ingest FAILS LOUDLY (or the page is recorded as skipped in the ingest report). OCR itself is out of scope for Week 4 and should be stated as such; silent empty ingest is the real bug.
- Persist the ingest report per document: pages, chars, tables found, pages skipped, chunks created.

**Warning signs:**
Chunks start mid-sentence; "Page 3 of 12" appears in many chunks; a service's price is in a different chunk from its name; a PDF with N pages produces suspiciously few chunks.

**Phase to address:** P-Ingest.

---

### Pitfall 13: Bad chunking (fixed-size splits through clauses and tables, wrong size, lost metadata)

**What goes wrong:**
Fixed 1000-character splitters cut policy clauses ("Cancellations within 24 hours incur... " / "...a fee of 20%, except for emergencies") so neither half answers the question; table rows split from headers; FAQ questions separated from answers; chunks too big (the topical signal is diluted and the model truncates) or too small (fragments with no context, e.g. "Yes, within 24 hours"). Overlap set so high that near-duplicates fill top-k. No context in the chunk text (which clinic? which policy?) and no stored page/section, so results cannot be cited or filtered. Operational-record chunks use `str(row)` / JSON dumps of rows, embedding column names and UUIDs instead of meaning.

**How to avoid:**
- Structure-aware chunking per document type, recorded in `chunker_version`:
  - Service catalogue (tables): one chunk per row, rendered as a sentence with its header context ("Cardiology service ECG: duration 30 minutes, price 150, department ...").
  - Policies: split on headings and numbered clauses, keep a clause whole, merge small neighbours up to a token budget; never split inside a clause unless it exceeds the budget, then split on sentence boundaries.
  - FAQs: one Q+A pair per chunk.
  - Provider bios and clinic descriptions: one chunk per entity, with name/specialty/clinic in the embedded text.
- Target 150-350 tokens for prose (bounded by the model max length, Pitfall 1), 10-15% overlap for prose only, none for row/FAQ chunks.
- Prepend a contextual header to the embedded text (document title > section) while storing the raw text separately; keep metadata in columns: `doc_id`, `doc_type`, `title`, `section`, `page_start`, `page_end`, `clinic_id`, `audience`, `source_version`, `chunk_index`.
- Render operational entities from templates into natural language (human-readable sentences), not serialized rows.
- Chunk-stats report (count, min/median/max tokens, truncation count) printed at ingest; a test asserts no chunk over budget, none under a floor (e.g. 20 tokens) unless flagged, and no policy clause is split (golden clause-integrity cases).

**Warning signs:**
Median chunk under 40 or over 450 tokens; answers need two chunks that are never retrieved together; identical neighbouring chunks; metadata columns mostly NULL.

**Phase to address:** P-Ingest.

---

### Pitfall 14: HNSW vs IVFFlat chosen by habit; build memory, shared memory and parameters not understood

**What goes wrong:**
- IVFFlat created on an empty or tiny table: lists are computed from data at build time, so a bad training set gives poor recall (pgvector README: drop and recreate once there is data). `lists`/`probes` left at defaults (`probes=1`) give low recall.
- HNSW parameters (`m`, `ef_construction`, `ef_search`) left at defaults without ever measuring recall against exact search.
- HNSW build on a large table with a huge `maintenance_work_mem` in a memory-starved VM; once the graph no longer fits in `maintenance_work_mem` the build slows drastically (Postgres logs a notice); in Docker the default `/dev/shm` of 64 MB breaks parallel HNSW builds (README: `--shm-size` should be at least `maintenance_work_mem`).
- Vector dimension above the index limit (2,000 for `vector`; 4,000 for `halfvec`): a large model (e.g. 3072-dim) cannot be indexed at all.
- Zero vectors and NULL embeddings are not indexed for cosine; a failed embedding stored as NULL or zeros makes a chunk unreachable without error.
- `VACUUM` on HNSW after heavy deletes/updates (re-ingestion churn) is slow; README suggests `REINDEX INDEX CONCURRENTLY` first.

**How to avoid:**
- Default to HNSW with `vector_cosine_ops`, built AFTER bulk load (or on an empty table, fine for HNSW), and justify it (better speed/recall, no training step, tolerates incremental inserts; costs more memory and build time). Document that IVFFlat is the fallback when memory-bound at much larger scale.
- Keep dim at 384-768 (comfortably under the limits); mention `halfvec` as the lever for halving index size.
- Set `maintenance_work_mem` modestly for the session doing the build (e.g. 128-256 MB), `max_parallel_maintenance_workers=0` or `shm_size: 256m` on the postgres service. Do not edit global Postgres memory settings blindly: that server also hosts all other databases and Temporal.
- Measure recall of ANN vs exact (`SET enable_indexscan=off` ground truth) on the golden queries at a few `ef_search` values; record the numbers and the chosen value.
- NOT NULL + CHECK that vector norm > 0 (or reject failed embeddings in the application).
- At the real corpus size (hundreds to thousands of chunks) state plainly that exact scan is fine, and generate a larger synthetic corpus (e.g. 50-100k random-but-clustered vectors) only in a benchmark script to demonstrate the index, not in the production table.

**Warning signs:**
Build logs "hnsw graph no longer fits into maintenance_work_mem"; `could not resize shared memory segment`; recall vs exact below ~0.95 at the chosen settings; chunks with NULL vectors.

**Phase to address:** P-Embed (DDL, build procedure), P-Infra (`shm_size`), P-Eval (ANN-vs-exact recall measurement).

---

### Pitfall 15: Postgres operational side effects of the vector workload (WAL, Debezium slots, connection budget)

**What goes wrong:**
- `wal_level=logical` plus Debezium replication slots means WAL is retained cluster-wide while Connect is down, capped by `max_slot_wal_keep_size=2GB`. Bulk loading vectors (each 384-dim row is ~1.5 KB, plus HNSW index maintenance WAL) generates a lot of WAL; a long ingest while Kafka Connect is stopped can push a slot over the cap and invalidate it, breaking the outbox relay for unrelated services.
- The new service adds pools that break the project's connection-budget test (`tests/libs/test_postgres_registry.py::test_compose_connection_budget`; currently 241 of 297 worst case); the test will fail until the compose comment and numbers are updated, and a careless raise of `DB_POOL_SIZE` pushes real usage toward `TooManyConnectionsError`.
- Session-level `SET hnsw.ef_search` or `SET ivfflat.probes` inside pooled connections leaks to other requests (see Pitfall 4).
- asyncpg does not know the `vector` type unless a codec is registered per connection; under SQLAlchemy async this must happen in a pool `connect` event, or inserts fail/serialize as text. Alembic autogenerate does not know the type either.
- Retrieval DB's autovacuum/analyze after bulk load: stats are missing so the planner chooses badly.

**How to avoid:**
- Bulk-load with batched inserts (or `COPY`), commit per document, build the HNSW index after the load, and do not run big ingests while Connect is down. Check `pg_replication_slots` retained WAL before and after in the verification step.
- Size the new service pool small (2+2, one process, like the consumers) and update the worst-case budget comment and test with the new total.
- Use `pgvector` Python package (`pgvector.sqlalchemy.Vector`, `pgvector.asyncpg.register_vector` in the engine's connect hook), or cast `$1::vector` explicitly with a text literal; hand-write the DDL in the Alembic migration (`op.execute("CREATE INDEX ... USING hnsw ...")`).
- `ANALYZE chunks` after bulk load.

**Warning signs:**
`pg_replication_slots.wal_status` not `reserved`; `unknown type: vector` / `cannot convert` errors; the connection-budget test failing; Debezium task FAILED after a big ingest.

**Phase to address:** P-Infra (budget, compose), P-Embed (codec, migration, load procedure).

---

### Pitfall 16: Ingestion path ignores the project's reliability idioms (or over-applies them)

**What goes wrong:**
A synchronous "upload and embed in the request" endpoint times out on large PDFs and blocks the event loop with CPU-bound work; or the opposite, a full Temporal+Kafka+outbox apparatus is built for a once-a-day batch job on a laptop that cannot afford it. Partial failure leaves documents half processed with no status. No dead-letter handling for a poison PDF (corrupt or encrypted), so one bad file blocks the batch.

**How to avoid:**
- Ingestion is an offline batch: CLI / one-shot job / Temporal workflow triggered by the manifest, per-document unit of work, per-document status row (`pending/parsed/chunked/embedded/failed(reason)`), failure isolates to a document, report at the end. Choose ONE orchestrator and justify it (Celery task per doc fits "discrete background job"; Temporal fits if durable multi-step with retries is the story). Do not use both.
- Never run model inference on the FastAPI event loop: query embedding goes through `run_in_executor` or a sync `def` endpoint, with a bounded concurrency (semaphore) so a burst of searches cannot exhaust CPU.
- Validate PDFs defensively: max size/pages, reject encrypted or malformed files with a reason code, no upload endpoint at all in Week 4 (read from a mounted directory); if one is added later, admin-RBAC only.
- Treat extracted text as untrusted data. Documents can hold instruction-like text (or hidden white-on-white text) that Week 5's assistant would later feed to an LLM (indirect prompt injection). Week 4 should strip invisible text where detectable (font size 0, white colour, off-page) and record provenance (`doc_id`, `page`) per chunk so Week 5 can fence and cite them.

**Warning signs:**
Request timeouts on ingest; event-loop lag metrics rising during search; one failed file aborts a whole run; extracted text contains imperative "ignore previous instructions"-style strings with no flagging.

**Phase to address:** P-Ingest (batch design, validation), P-Retrieve (executor/semaphore), P-Docs (state the prompt-injection note for Week 5).

---

## Minor Pitfalls

### Pitfall 17: Reproducibility and demo fragility
**What goes wrong:** Model download at demo time fails offline; random synthetic data differs per run; golden-set numbers cannot be reproduced; non-deterministic chunk ordering.
**Prevention:** Seeded generation script for the synthetic PDFs, checked-in PDFs plus manifest, pinned model revision baked into the image, fixed batch size, sorted file iteration, an `make ingest-demo` target that completes on a cold machine; record expected metrics in docs.

### Pitfall 18: Observability gaps on the new path
**What goes wrong:** The retrieval path is invisible next to a stack that otherwise has strong observability, which is a graded criterion.
**Prevention:** Prometheus metrics (embedding latency histogram, ingest chunks/sec, query latency, result count, abstain rate), an OTel span per stage (parse, chunk, embed, upsert, search) with attributes limited to counts and ids (never text), and a Grafana panel; reuse `libs/observability`.

### Pitfall 19: Pydantic / API contract drift
**What goes wrong:** Returning embeddings or raw chunk text in API responses by default, huge payloads, no pagination/limit cap (project convention: `limit` 1..200 default 50).
**Prevention:** Response includes chunk id, title, section, page, score, snippet; never the vector; cap `k` (e.g. 1..20); follow the existing 422-outside-bounds convention.

### Pitfall 20: Two retrieval implementations drifting (SQL vs Python)
**What goes wrong:** Test helper computes cosine in NumPy with different normalization than the SQL operator, so tests pass and production differs.
**Prevention:** One repository function used by API, eval runner and tests; a NumPy cross-check test asserts SQL ordering equals brute-force ordering for a sample.

---

## Technical Debt Patterns

| Shortcut | Immediate Benefit | Long-term Cost | When Acceptable |
|----------|-------------------|----------------|-----------------|
| No provenance columns on vectors | Faster schema | Cannot detect drift or stale rows; blind re-embed | Never |
| Fixed-size character chunking everywhere | One function | Split clauses and tables; poor recall | Only as the labelled baseline in the eval comparison |
| Embed the entire row/JSON of operational records | No templating work | Embeds UUIDs/PHI-adjacent fields, bad semantics | Never |
| Skip golden set, eyeball results | Saves a day | Cannot defend relevance claim; invisible regressions | Never (graded deliverable) |
| Load the model inside the API process | Simple wiring | RAM x workers, event-loop blocking, CPU starvation | Never in this VM |
| Exact scan only, no ANN index | No tuning, 100% recall | Does not scale beyond ~100k rows | Acceptable at current corpus size if documented with the scale threshold and an index benchmark script |
| `latest`/floating model download at start | No image baking | Non-reproducible, offline failure, drift | Never; pin revision |
| Re-ingest by truncate-and-reload | Trivial idempotency | Retrieval outage window, no incremental refresh | Only for the first demo, if wrapped in one transaction |
| Hash/random-vector fake embedder in tests | Fast, no model | Passing tests prove nothing about relevance | Plumbing tests only, labelled as such |

## Integration Gotchas

| Integration | Common Mistake | Correct Approach |
|-------------|----------------|------------------|
| Postgres image | `pgvector/pgvector:pg15` (bookworm) over a trixie volume; unpinned tag | `pgvector/pgvector:0.8.7-pg15-trixie`, same major and Debian base |
| `db-init` bootstrap | Create extension from the service role; add DB by hand | Add to `SERVICES` array; `CREATE EXTENSION vector` as superuser in the init script |
| Connection budget test | New pools exceed the documented budget unnoticed | Update compose comment/totals; keep the pool tiny |
| asyncpg + SQLAlchemy | Vector bound as string / `unknown type` | `register_vector` in connect hook or explicit `::vector` cast |
| Alembic | Autogenerate misses the type and the HNSW index | Hand-written `op.execute` DDL with explicit opclass and params |
| Kafka events | Expecting event payloads to contain descriptive text | Events are ids/timestamps only (PHI-free by design); fetch descriptive fields from Organization/Provider APIs with service tokens, never Patient |
| Debezium / WAL | Large vector bulk load while Connect is down | Check retained WAL; load while Connect is up; slot cap 2 GB |
| Temporal | Blocking inference in an async activity; no heartbeat | Sync activity on thread pool, heartbeat, long timeout, deterministic workflow ID |
| Celery | Model loaded per task or before prefork | Keep threads pool (existing convention), one process, load once at worker init |
| Gateway / RBAC | New route exposed without scopes | Route through gateway; per-role tests; ACL derived from JWT |
| Observability | Query text in spans/logs | Counts, ids, hashes only |
| Docker Compose | No `mem_limit`/`cpus` on the ML container; no `shm_size` | Explicit limits and `shm_size` on the right services |

## Performance Traps

| Trap | Symptoms | Prevention | When It Breaks |
|------|----------|------------|----------------|
| Model loaded per worker/request | RAM spikes, 10-30 s first-token latency | Single warmed process | Immediately in this 7.65 GiB VM |
| Unbounded torch threads | Whole stack slows during embed | `torch.set_num_threads(2)`, `cpus: 2` | Any bulk run |
| Per-chunk insert and per-chunk embed call | Ingest takes minutes for hundreds of chunks | Batch encode (16-32) and batch insert | Over a few hundred chunks |
| ANN index on tiny table | Index unused, false confidence | EXPLAIN test; honest docs; benchmark script | Unnoticeable until scale |
| Filtered HNSW without iterative scan | Fewer than k results | `hnsw.iterative_scan` + `SET LOCAL` | Any selective filter |
| `ef_search` (40) below requested k | Result count capped at 40 | Set `ef_search >= k * overfetch` | k > 40 |
| HNSW build over memory budget | Build takes very long, shm errors | Moderate `maintenance_work_mem`, `shm_size`, build after load | Roughly 100k+ rows at 384-dim on this VM |
| Re-embedding everything on each ingest | Minutes of CPU per run | Content-hash skip | Every re-run |
| Concurrent search burst on CPU embedder | Latency collapse, event-loop lag | Semaphore + executor; short query embedding cache keyed by hash | Dozens of concurrent searches |

## Security Mistakes

| Mistake | Risk | Prevention |
|---------|------|------------|
| PHI/patient identifiers in chunk text or metadata | HIPAA-minded design violated; embeddings invertible | Field allowlist; exclude appointments/patient records from the store |
| Query/chunk text in logs, traces, audit entries, Redis keys | PHI replicated to PHI-free stores | Hash/len/ids only; canary test |
| No ACL metadata or server-side ACL filter | Cross-role / cross-clinic data exposure | `audience` + `clinic_id` at ingest, JWT-derived filter |
| Vector DB reachable by other service roles | Breaks database-per-service isolation | Own role, REVOKE PUBLIC |
| Untrusted PDF text treated as trusted | Indirect prompt injection in Week 5; PDF parser exploits | Hidden-text stripping, provenance, size/page limits, admin-only ingestion, no public upload |
| Model weights from unpinned/unknown repo | Supply-chain risk (pickle-based weights executing code) | Pin org/repo and revision, prefer `safetensors`, bake into image, offline at runtime |
| Embedding endpoint with no rate limit | CPU DoS of the laptop stack | Gateway rate limit (existing Redis limiter) plus per-process concurrency cap |

## UX Pitfalls

| Pitfall | User Impact | Better Approach |
|---------|-------------|-----------------|
| Always returns top-k, even for irrelevant questions | Confident nonsense | Calibrated abstain threshold, empty result with reason |
| Results with no source/page | Cannot trust or verify | Return title, section, page, `source_updated_at` |
| Duplicate near-identical hits | Wasted result slots | Dedupe by `doc_id`/similarity, MMR re-rank optional |
| Raw scores shown as percentages | Misleading precision | Show rank and relative score; keep raw score for debugging |
| Stale provider/clinic info surfaced | Wrong appointments recommended | Refresh job, `source_updated_at`, deactivation tombstones |

## "Looks Done But Isn't" Checklist

- [ ] **Prefix handling:** Often missing the query prefix or applying it to documents too, verify with a unit test and an A/B eval run.
- [ ] **Truncation:** Often missing chunk-vs-max-token check, verify zero truncated chunks in the ingest report.
- [ ] **Index use:** Often an index that is never used, verify `EXPLAIN` shows the HNSW index with seqscan disabled, and operator matches opclass.
- [ ] **Filtered recall:** Often missing iterative scan, verify a clinic-scoped query returns k results.
- [ ] **Idempotent ingest:** Often duplicates on re-run, verify row count unchanged on second run and shrinks when a document shrinks.
- [ ] **Atomic document replace:** Often half-visible docs, verify kill-mid-ingest test.
- [ ] **Scanned page handling:** Often silent empty ingest, verify the scanned fixture produces a flagged failure or skipped-page report, not success.
- [ ] **Header/footer removal:** Often missing, verify no "Page X of Y" in any stored chunk.
- [ ] **Tables:** Often flattened, verify a price question retrieves the row chunk containing both service name and price.
- [ ] **PHI canary:** Often untested on the new service, verify canary never appears in logs, spans, metadata, DB rows.
- [ ] **RBAC on retrieval:** Often endpoint-level only, verify patient token cannot get staff chunks.
- [ ] **Golden set:** Often paraphrase-free, verify buckets include paraphrase, negative and filtered queries, plus baseline comparisons.
- [ ] **Real-model eval ran:** Often silently skipped, verify the skipped-test count and that the eval script was executed and results recorded.
- [ ] **Provenance columns:** Often absent, verify model name+revision, dim, chunker version, hash on every row.
- [ ] **Resource limits:** Often unset on the ML container, verify `docker stats` snapshot with the full stack up, and no OOM kills.
- [ ] **Connection budget test:** Often broken by a new service, verify test passes with updated totals.
- [ ] **Offline start:** Often relies on hub download, verify container starts with the network disabled.
- [ ] **Stale/deleted entities:** Often no deletion path, verify a deactivated provider disappears from retrieval after the refresh job.

## Recovery Strategies

| Pitfall | Recovery Cost | Recovery Steps |
|---------|---------------|----------------|
| Wrong prefix / normalization | LOW | Fix the embed module, re-run ingest with a new `chunker_version` or model-config version; re-embed is the only data change |
| Model swap / drift | MEDIUM | Blue/green: new table/column + index, background re-embed, flip active model flag, drop old |
| Opclass/operator mismatch | LOW | `DROP INDEX`, recreate with the right opclass (concurrently); fix query shape |
| Post-filter recall loss | LOW | Enable iterative scan, raise `ef_search`, add partial index or partition |
| Wrong image / volume trouble | HIGH if the volume is damaged | Back up with `pg_dump` per database before the swap; vector DB is re-derivable; restore others from dump; REINDEX if collation warnings appear |
| OOM/CPU starvation | LOW | Add limits, move model to a dedicated container, stop optional containers during ingest |
| PHI found in logs/rows | HIGH | Purge rows and logs, add allowlist and canary test, rotate if it hit shared stores; document the incident |
| Duplicates / orphans | LOW-MEDIUM | De-duplicate by idempotency key, add unique constraint, rebuild from manifest (ingest is replayable by design) |
| Stale embeddings | LOW | Run the reconciler with forced hash comparison; tombstone deactivated entities |
| Invalidated replication slot (WAL cap) | MEDIUM | Re-snapshot the affected connector, per the existing Debezium runbook; avoid by sequencing ingest |
| Meaningless eval | MEDIUM | Rewrite the golden set with paraphrases and negatives, add baselines, rerun and re-record numbers |

## Pitfall-to-Phase Mapping

| Pitfall | Prevention Phase | Verification |
|---------|------------------|--------------|
| 1 Prefix / normalization / truncation | P-Embed, P-Ingest | Unit tests for the two embed functions; norm assertion; zero truncated chunks; A/B eval |
| 2 No provenance / model drift | P-Embed | Schema has provenance columns; distinct-model query; re-embed runbook in docs |
| 3 Operator/opclass mismatch | P-Embed, P-Retrieve | EXPLAIN test with seqscan off |
| 4 Filtered ANN recall loss | P-Retrieve, P-Eval | Filtered golden queries return k results; SET LOCAL helper used |
| 5 Image swap / extension privileges | P-Infra | `0.8.7-pg15-trixie` tag; extension created by db-init; other DBs intact after `up` |
| 6 Resource exhaustion | P-Infra, P-Embed | `docker stats` evidence with full stack; limits in compose; no 137 exits |
| 7 PHI leakage | P-Ingest, P-Embed, P-Retrieve, P-Eval | Allowlist test, isolation test, canary test, log grep |
| 8 No retrieval authorization | P-Embed, P-Retrieve | Per-role tests |
| 9 Idempotent re-ingestion | P-Ingest, P-Embed | Run-twice, shrink-doc, kill-mid-ingest tests |
| 10 Stale / volatile data | P-Ingest, P-Embed, P-Docs | Source classification table in docs; reconciler test incl. deletion |
| 11 Evaluation traps | P-Eval (start in P-Ingest) | Golden set with buckets and baselines; random-embedder sanity check craters; skip count reported |
| 12 PDF extraction failures | P-Ingest | Hard-case fixtures; quality gate; no page furniture in chunks; table row retrieval test |
| 13 Chunking | P-Ingest | Chunk stats; clause-integrity and row-chunk golden cases |
| 14 HNSW/IVFFlat choices | P-Embed, P-Infra, P-Eval | Build notes, ANN-vs-exact recall table, `shm_size` set |
| 15 WAL / connection / codec | P-Infra, P-Embed | Slot status check; budget test passes; vector insert round-trip test |
| 16 Ingestion reliability idioms | P-Ingest, P-Retrieve | Per-doc status table; poison-PDF test; executor/semaphore test |
| 17-20 Minor | P-Docs, P-Retrieve, P-Eval | Cold-machine demo; metrics/spans exist; response schema test; SQL-vs-NumPy cross-check |

## Phase-Specific Warnings (for roadmap flags)

| Phase Topic | Likely Pitfall | Mitigation | Needs deeper phase research? |
|-------------|----------------|------------|------------------------------|
| P-Infra: pgvector image + DB bootstrap | 5, 6, 15 | Pin tag, db-init edit, limits, budget update | No, small and well-understood; do first |
| P-Ingest: PDF + chunking | 7, 9, 12, 13, 16 | Hard-case corpus, per-type chunkers, allowlist | Yes: extractor choice (pdfplumber vs pymupdf4llm, license) and table rendering; spike on the hard-case fixtures |
| P-Embed: model + store | 1, 2, 3, 14, 15 | Provenance schema, two-function embed API, build-after-load | Yes, lightly: pick the exact model and runtime (sentence-transformers vs ONNX) by measuring RAM/latency in this VM |
| P-Retrieve: query path | 3, 4, 8, 16 | Iterative scan, RBAC filter, executor | No, patterns are documented in the pgvector README |
| P-Eval | 11 | Golden set, baselines, abstain threshold | Light: decide metrics and floors up front |
| P-Docs | 10, 17 | Decision record, volatility split, runbooks | No |

## Sources

- pgvector official README (github.com/pgvector/pgvector), fetched 2026-12-06: version 0.8.7, HNSW vs IVFFlat tradeoffs, `ef_search` default 40, `probes` default 1, iterative scan modes and `max_scan_tuples` 20,000, filtering behaviour (10% filter yields ~4 rows at defaults), dimension index limits (vector 2,000, halfvec 4,000), NULL/zero-vector not indexed for cosine, `--shm-size` guidance, HNSW VACUUM/REINDEX advice, Docker tags. Confidence HIGH.
- Docker Hub API (hub.docker.com/v2/repositories/pgvector/pgvector/tags), queried 2026-12-06: `0.8.7-pg15-trixie` and `0.8.7-pg15-bookworm` tags exist. Confidence HIGH.
- Repository facts read directly: `infra/docker-compose.yml` (postgres:15-trixie, `wal_level=logical`, `max_slot_wal_keep_size=2GB`, `max_connections=300`, connection-budget comment 241 of 297, no mem/cpu limits), `infra/postgres-init/create-service-databases.sh` (per-service role+DB, superuser-created extension for btree_gist), `.planning/PROJECT.md` (PHI confined to Patient, events ids-only, Temporal/Celery/Kafka decisions), `docker info` (8 CPUs, 7.653 GiB). Confidence HIGH.
- Hugging Face model cards and discussions for BAAI/bge-small-en-v1.5 (query instruction, max length 512) and sentence-transformers/all-MiniLM-L6-v2 (256 word-piece truncation, config/model-card discrepancy), via search. Confidence MEDIUM-HIGH. E5 (`query: `/`passage: `) and Nomic (`search_query: `/`search_document: `) prefix rules from model-card knowledge, not re-verified in this session. Confidence MEDIUM.
- PDF extraction comparisons (pdfplumber vs pypdf vs PyMuPDF; layout modes for columns, header/footer, repeated table headers) via search; single-author benchmark posts. Confidence MEDIUM-LOW for specifics, HIGH for the general failure modes.
- PyMuPDF licensing (AGPL with commercial option from Artifex) via secondary sources and Debian/mupdf docs. Confidence MEDIUM; verify before depending on it and record the decision.
- Resource estimates for torch/model RAM (0.5-1 GB resident per process) are engineering estimates, not measured here; P-Infra should replace them with a `docker stats` measurement. Confidence LOW-MEDIUM until measured.

---
*Pitfalls research for: PDF ingestion, local embeddings, pgvector, and semantic retrieval on the SmartHealth stack*
*Researched: 2026-12-06*
