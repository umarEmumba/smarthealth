# Feature Research

**Domain:** Healthcare-operations ingestion + semantic retrieval (RAG data-preparation layer, Week 4 of Part B)
**Milestone:** v2.0 Part B GenAI Layer, Week 4 scope only (PDF parsing, chunking, embeddings, pgvector, semantic retrieval + relevance check). Week 5 (assistant, streaming, AI monitoring) is out of scope.
**Researched:** 2026-12-06
**Confidence:** MEDIUM overall. Retrieval and chunking patterns are well established (HIGH). Healthcare-specific PHI guidance comes mostly from blogs and preprints, not regulators (MEDIUM). Parser and embedding-model rankings are vendor or single-team benchmarks, so they only give a shortlist and the choice must be confirmed on the synthetic corpus (LOW to MEDIUM).

## What this layer is, in one paragraph

Two corpora go into one searchable vector index. (1) Unstructured documents: synthetic clinic PDFs (service catalogue with tables, policies with numbered headings, provider bios, FAQs, billing/cancellation policy). (2) Structured operational facts, read from SmartHealth's existing services and turned into short self-describing text: clinics, departments, providers with specialties, and availability templates. Everything gets a local open embedding model, is stored in pgvector with metadata, and is searched by a retrieval function that applies hard metadata filters, then ranks. Success for the mentor review means two things: a demo query returns the right chunk with a visible source, and a small golden-query set shows measured recall@k and MRR. The whole design must also show defensible PHI reasoning, because SmartHealth's Patient service holds real PHI fields (full_name, date_of_birth, phone, address) and appointments are keyed by patient_id.

## Existing-system facts that shape the feature list

These were read from the repo, not assumed.

- **Database per service.** Organization (Clinic: id, name, timezone, is_active; Department: clinic_id, name), Provider (Provider: full_name, department_id, specialties; AvailabilityTemplate: day_of_week, start/end, slot_duration_minutes, effective_from/to, is_active), Scheduling (ProviderSlot, Appointment) and Patient each own a database. A retrieval/knowledge service that reads all of them must either call the internal APIs (`services/*/api/internal.py`, `libs/internal_client.py`, `libs/service_client.py`) or consume Kafka events. It must not cross-read databases. pgvector "in the existing Postgres" therefore means a new database (or schema) owned by the new retrieval service, with its own migrations. This follows the project convention.
- **Event coverage is thin on the supply side.** Only ten event types exist (`libs/events/catalog.py`): six appointment events, `visit.completed`, `patient.registered`, `patient.deactivated`, and `provider.schedule_changed`. There are no clinic, department or provider-profile change events. Events carry ids and timestamps only (PHI-free, Avro). So "refresh when operational data changes" can be event-driven for availability only. Clinics, departments and provider profiles need a content-hash re-sync.
- **Clinic and Department have no `updated_at`.** Only `created_at`, `is_active` and `deactivated_at`. A cheap "changed since" query is not possible, so the re-sync has to read the current state and compare content hashes.
- **Proven patterns to reuse.** Temporal Schedule running an idempotent reconciler (overlap SKIP, batch cap), the Kafka consumer with a processed-event claim in the same transaction as the effect (`libs/events/consumer.py`, `idempotency.py`), the internal-client pattern with fail-closed behaviour, `pydantic-settings`, structlog + OTel. Ingestion should reuse these rather than introduce new mechanisms.
- **Do-not-embed boundary already exists.** PHI is confined to the Patient service by an earlier decision. The retrieval layer must not be the place that breaks this.

## Feature Landscape

### Table Stakes (the mentor and the Week 4 deliverable expect these)

| Feature | Why Expected | Complexity | Notes |
|---------|--------------|------------|-------|
| Born-digital PDF text extraction with page numbers | "Data Parsing (PDF)" is a named Week 4 scope item. Without it nothing is searchable. | LOW | Synthetic PDFs are text-based (no OCR). Keep page number and source filename on every extracted block. A layout-aware extractor that emits Markdown (PyMuPDF4LLM is the usual free baseline for clean born-digital PDFs) is enough. Docling is the heavier alternative with a richer structure model. Pick one after a short bake-off on the actual synthetic PDFs. |
| Heading and section structure preserved (heading path per block) | Policies and FAQs are answered by section. A chunk that has lost "Cancellation Policy > Late cancellations" is ambiguous. | MEDIUM | Carry a `section_path` such as `Billing Policy > Refunds > No-show fee` into chunk metadata and prepend it to the embedded text. Structure-preserving chunking improves precision and MRR in the studies found, with no significant effect on recall. |
| Table extraction that keeps row meaning (service catalogue) | The service catalogue is a table. Naive text flattening yields "Cardiology Consultation 30 min 120 Mon-Fri" with the column meaning lost. Wrong price or duration answers follow. | MEDIUM | Convert each table row to a self-contained sentence ("Service: ECG. Department: Cardiology. Duration: 20 minutes. Price: ...") and keep the header context. Do not chunk across rows. Generate the PDFs yourself so you know the ground truth. |
| Document-aware chunking (structure first, size second) | Fixed-size chunking is repeatedly found too inflexible across domains. Splitting mid-policy or mid-answer is the most common cause of bad retrieval. | MEDIUM | One chunk per FAQ Q/A pair. One chunk per policy subsection, split on paragraph boundaries only if it exceeds the model's token window (bge-small class models cap at 512 tokens). One chunk per provider bio. One chunk per catalogue row or small group of rows. Small overlap (10-15%) only for the long-prose fallback split. |
| Operational-record chunking: one fact-card per entity, rendered as natural-language text | Embedding models match prose, not JSON keys or raw rows. An entity-level "card" is the standard way to make structured data retrievable. | MEDIUM | Examples: clinic card (name, timezone, departments, active status), department card, provider card (name, department, clinic, specialties), availability card per provider per template ("Dr X sees patients at Clinic Y, Mondays and Wednesdays 09:00-13:00, 30-minute slots, effective from ..."). Keep the card text deterministic so hashing works. Cards must carry the entity ids as metadata (not only in text). |
| Local open embedding model behind a thin interface | Decided at milestone start: no data leaves the machine. | LOW | A small English model such as `bge-small-en-v1.5` (33M parameters, 384 dimensions, 512 tokens, MIT) is the reasonable CPU default. `nomic-embed-text-v1.5` (8192-token window) is the fallback if chunks run long. Store `model_name`, `model_version` and `dimension` on every row. Apply the model's query/document prefix convention correctly. Normalize vectors. |
| Batch embedding with idempotent upsert | Re-running ingestion must not duplicate chunks or cost time re-embedding unchanged text. | MEDIUM | Natural key = `(source_type, source_id, chunk_index)`. Store `content_hash` (hash of the exact embedded text plus model version). Skip embed when hash is unchanged. Upsert vector and metadata in one transaction. |
| pgvector storage with an ANN index and a cosine operator | "Vector database integration" is a named scope item. | LOW | `vector(384)` column, HNSW index with `vector_cosine_ops`. Create the index in an Alembic migration (extension create, table, index). At this corpus size (hundreds to low thousands of chunks) an exact scan is already fast and gives 100% recall. The HNSW index is there to show understanding, and should be benchmarked against exact search, not assumed to win. |
| Metadata filtering applied in the SQL query (clinic, provider, doc type, effective date, active) | Multi-clinic is a core requirement. An answer about Clinic A's cancellation policy must not come from Clinic B's. | MEDIUM | Filters are SQL predicates in the same query as the vector search, not post-filtering in Python. Columns: `clinic_id`, `department_id`, `provider_id`, `doc_type` (service_catalogue, policy, provider_bio, faq, clinic_card, provider_card, availability_card), `effective_from`, `effective_to`, `is_active`, `source_id`, `language`. B-tree or partial indexes on the common filters. See the pitfall about HNSW and selective filters below. |
| Effective-date and supersession handling for documents | Policies change. Retrieving last year's refund rule next to this year's is a correctness bug in a billing context. | MEDIUM | Each document version has `effective_from`/`effective_to`. Default retrieval filter is "effective on `as_of` date" (default today). Re-ingesting a new version marks the old version's chunks superseded rather than deleting them silently. |
| Source citation payload on every result | The Week 5 assistant needs provenance, and the mentor needs to see why a chunk matched. | LOW | Return `chunk_text`, `score`, `doc_type`, `source_filename`, `page`, `section_path`, `source_id`. Cheap to build now, painful to retrofit. |
| Retrieval API (single endpoint) with RBAC, plus a CLI or script for the demo | "Relevant retrieval pipeline working" must be demonstrable. | LOW | `POST /retrieval/search {query, filters, top_k}`. Authenticated through the existing RS256/JWKS verification. Clinic scoping derived from the caller's role and clinic claim, so a caller cannot ask for another clinic's data. Patient-role callers see only public doc types. |
| Golden-query evaluation set with recall@k and MRR | The milestone says "a way to check relevance". Without it, "relevant" is an opinion. | MEDIUM | 30-60 hand-written queries over the synthetic corpus, each labelled with the expected chunk or source (and expected clinic filter where relevant). Compute recall@1/3/5 and MRR. Add a few "no relevant answer" queries to check that nothing confidently wrong is returned. With this few queries, report per-category numbers and treat differences of a few points as noise. Run as a pytest or CLI target so a number can be quoted in the README. Build the set early so every later choice is measured. |
| Allow-list-based PHI boundary on the ingestion path | The platform holds real PHI in Patient and keys appointments by patient. Part B must not become a PHI leak. | MEDIUM | See the PHI section below. The ingest job reads only the Organization, Provider and document sources. It never calls the Patient service. A test asserts that no Patient field name or value appears in any stored chunk. |
| Re-index capability (full rebuild) and ingestion run record | Needed when the model or chunking changes, and to show recoverability. | LOW | Idempotent `rebuild` command, plus an `ingest_runs` table (started, finished, counts of new/changed/unchanged/failed). Mirrors the analytics `rebuild.py` pattern. |

### Differentiators (where this build can stand out for a mentor reviewing system thinking)

| Feature | Value Proposition | Complexity | Notes |
|---------|-------------------|------------|-------|
| Hybrid retrieval: pgvector + Postgres full-text (tsvector/GIN) fused with Reciprocal Rank Fusion | Pure vector search is weak on exact tokens that matter here: provider names, service codes, "CPT" or procedure names, clinic names, policy numbers. Keyword search covers those. RRF merges the two ranked lists without normalizing incompatible scores. | MEDIUM | All in one Postgres, no extra service. A generated `tsvector` column plus GIN index, HNSW for vectors, RRF with k=60 over about 50 candidates each, return top_k. Keep the default constant unless the golden set shows a measured gain. Showing vector-only vs hybrid on the golden set is the strongest single piece of "evaluation" evidence available. |
| Ablation report: vector-only vs keyword-only vs hybrid, and chunking variants | Turns "I chose X" into "I measured X". Aligns with the graded criterion of defensible reasoning. | LOW (once the eval harness exists) | One table in the docs. Include at least: structure-aware vs fixed-size chunking, with and without heading-path prefix, 2 embedding models if time allows. |
| Event-driven availability refresh using the existing `provider.schedule_changed` event | Reuses the v1.0 outbox + Kafka + idempotent-consumer backbone. A schedule edit re-indexes just that provider's availability cards, within seconds. | MEDIUM | Consumer in the new service with a processed-event claim in the same transaction as the upsert. The event holds only the provider id, so the handler re-fetches the current templates from the Provider internal API, rebuilds the card, compares the hash, and embeds only if changed. Treat the event as a trigger, never as the data. |
| Scheduled content-hash reconciler for clinics, departments, providers | Closes the gap where no change events exist. It also repairs missed events, which makes the index self-healing. | MEDIUM | Temporal Schedule running one idempotent workflow (overlap SKIP, batch cap), same pattern as the v1.0 reconcilers. Also soft-deletes cards whose source is deactivated (`is_active=false`) so the assistant never recommends a closed clinic or an inactive provider. |
| Contextual chunk prefix ("breadcrumb") embedded with every chunk | Cheap, well-known retrieval win: prefixing each chunk with document title, section path, clinic and doc type lets small chunks stand alone. | LOW | Store the breadcrumb separately from the body so the displayed text stays clean while the embedded text includes it. |
| Query-time metadata filter inference as an explicit, testable step | "Cancellation fee at Northside" should filter to Northside without the caller sending a filter. | MEDIUM | Keep it simple and deterministic in Week 4: match known clinic, department and provider names against the query with a dictionary built from the cards. Leave LLM-based extraction for Week 5. Measure whether it helps. |
| Retrieval-level audit and metrics | Observability maturity is a graded criterion and the project already has the stack. | LOW | Prometheus histograms for embed latency, search latency, candidates returned, empty-result rate. OTel spans around embed, SQL search and fusion. Audit log entry (to the existing Mongo audit) of caller, filters and result source ids, never the raw query text if it could contain PHI. |
| Pre-embedding PHI/PII scrubber as a defensive second layer | The allow-list stops PHI at the source, and a scrubber catches accidents (a synthetic bio that names a patient, a pasted phone number). | MEDIUM | Regex for phone, email, DOB, SSN-like and MRN-like patterns on document text, plus a check that no known patient name or id from a seeded denylist appears. Fail the chunk, do not silently redact, so the failure is visible. A rule-based check is enough for synthetic data. Presidio-class NER is an option only if time allows. |
| Retrieval "explain" mode | Return vector rank, keyword rank, fused score and the filters that were applied. Strong demo material. | LOW | Same query, extra fields. Helps debug the golden set and gives the mentor a visible reasoning trail. |
| Embedding-model versioning and dual-index migration plan | Shows awareness that swapping the model invalidates every vector. | LOW to MEDIUM | `model_version` column and a rebuild path are table stakes. A documented blue/green plan (build new vectors in a second column or table, flip, drop) is the differentiator. Documenting it is enough for Week 4. |

### Anti-Features (commonly requested, often problematic)

| Feature | Why Requested | Why Problematic | Alternative |
|---------|---------------|-----------------|-------------|
| Embedding patient records, patient names, DOB, phone, address, or free-text notes | "The assistant should know about the patient." | Embeddings are not safely anonymous. Inversion attacks can recover source text from vectors, and practitioner guidance treats embeddings of PHI as PHI. It also breaks the existing decision that PHI is confined to the Patient service, and a patient vector index would need per-patient access control that a similarity search does not give you for free. | Never ingest from the Patient service. Retrieval answers operational questions. Patient-specific context in Week 5 comes from authorized, live, per-request API calls, not from the index. |
| Embedding individual appointment rows (patient_id, provider, time, status) | Milestone text lists "appointments" under operational-data chunking. | Each row is patient-linked, so it is indirect PHI. It is also the most volatile data in the system, so vectors would be stale within minutes. Semantic search is the wrong tool for "is 3pm free". | Embed only appointment vocabulary and policy (what statuses mean, check-in window, no-show grace, cancellation rules, taken from documents). Treat de-identified aggregates from the analytics service (for example typical wait by department) as an optional later card type, not a Week 4 requirement. State this explicitly as a scoped decision in the docs. |
| Embedding concrete open/booked slots (`ProviderSlot` rows) | "Search for the next free slot semantically." | Slot state changes on every booking. The v1.0 correctness work (conflict prevention, holds, reconcilers) lives in Scheduling and a vector copy can only be stale or wrong. Under peak booking this creates thousands of re-embeds. | Embed the stable availability template ("works Mon/Wed 09:00-13:00"). Live slot lookup stays an API call, to be used as a tool by the Week 5 assistant. |
| Letting retrieval results flow into booking or any state change | "Make it actionable." | Retrieval is advisory and may be stale or wrong. Booking correctness is the project's core value. | Retrieval returns facts and citations only. Booking goes through the existing Temporal-backed API. |
| Pure vector search only | Simplest to build, and "semantic" is the headline. | Misses exact names and codes, and is the most common reason a demo query fails on the one provider name the mentor types. | Hybrid with RRF (differentiator above). |
| Post-filtering retrieval in Python after fetching top-k | Easy to code. | Wrong results can crowd out the right ones, so a selective clinic filter can return nothing. Worse, it is a tenant-isolation risk because other clinics' chunks have already left the database. | Filter inside the SQL. Use partial or composite indexes for common filters. Enable pgvector 0.8+ iterative scans (`hnsw.iterative_scan`) if HNSW is used with selective filters, and verify with EXPLAIN that the planner actually uses the index. At this corpus size an exact scan with filters is preferable. |
| LLM-based chunking, LLM-generated summaries, hypothetical-question indexing, rerankers and query rewriting in Week 4 | They look sophisticated and feature in blog posts. | They need a generation model, which is Week 5 territory and conflicts with the "local, no data leaves" constraint unless a local LLM is added. They add latency, cost and nondeterminism to an index that must be reproducible. | Deterministic structure-aware chunking. Note LLM reranking and query rewriting as a documented Week 5 or later option. A small local cross-encoder reranker is the only candidate worth a spike, and only if the golden set shows a precision gap. |
| OCR, scanned-PDF and image/chart parsing | "Real clinics have scanned forms." | The documents are synthetic and born-digital by decision. OCR adds heavy dependencies and a large error surface with no demo payoff. | Document the limit, and fail loudly with "no extractable text" for an image-only PDF instead of silently indexing nothing. |
| Real-time embedding on every database write, in the request path | "Always fresh." | Couples user-facing write latency and availability to the embedding model, against the project's reliability goals. | Asynchronous: outbox event or reconciler, then embed. Accept seconds to minutes of staleness and document it. |
| Separate dedicated vector database (Qdrant, Pinecone, Weaviate) | Dedicated vector stores are fashionable. | Decided: pgvector in Postgres. A second datastore adds ops surface with no benefit at this scale. Metadata filters and joins are far simpler in SQL. | Stay in Postgres. Record the scale at which a dedicated store would be reconsidered. |
| Embedding every field including ids, UUIDs and timestamps as text | "More context." | UUIDs and timestamps add noise to the vector and shift similarity toward irrelevant tokens. | Keep ids and dates as metadata columns, not embedded text. Put only human-meaningful text in the embedded string. |
| A multi-tenant "global" index with no clinic scoping on patient-facing queries | Simpler. | Cross-clinic leakage of policies, staff and availability. | `clinic_id` is mandatory on search, derived from the caller. A global scope is allowed only for explicitly global documents (`clinic_id IS NULL`, for example a network-wide FAQ). |

## What must never be embedded (PHI and sensitive-data rule set)

A concrete rule set is a stronger deliverable than a general statement. Confidence MEDIUM, because legal status of embeddings under HIPAA is argued mostly by practitioners and not settled in regulator guidance, so the project should take the conservative position and say so.

| Never embed | Examples in SmartHealth | Control |
|-------------|-------------------------|---------|
| Any Patient-service field | `full_name`, `date_of_birth`, `phone`, `address`, `user_id`, clinic membership of a patient | The ingest job has no client for the Patient service. Source allow-list in code. Test asserts absence. |
| Anything keyed by `patient_id` | Appointments, visits, billing pre-check results, notification logs, waitlist entries, `coverage_ref` | Allow-list excludes the Scheduling, Visit, Billing and Notification tables for per-record content. |
| Free-text clinical or personal content | Visit notes, reasons for visit, messages | Not present in Week 4 sources. Keep it out of any future source by default. |
| Credentials, tokens and internal identifiers with security meaning | JWTs, refresh tokens, API keys, emails and password hashes from Identity | Identity service excluded entirely. |
| Provider personal contact details beyond what the clinic publishes | Home phone, personal email | Synthetic bios contain only role, specialty, languages, education and clinic. |

Also: do not log raw search queries at INFO (a user can type a name or a symptom into a free-text box). Log query length, filter set and result ids. Do not put patient text into the golden query set. The embedding model itself must be local and run offline (pre-downloaded in the image) so the "no data leaves the machine" claim is true at runtime.

## Feature Dependencies

```
Synthetic PDF generation (ground truth + golden answers)
    └──requires──> nothing (start here; also feeds the golden set)

PDF parsing (text + headings + tables + pages)
    └──requires──> Synthetic PDFs
        └──enables──> Document chunking (structure-aware)
                          └──requires──> Embedding interface (model, dim, prefixes)
                                             └──requires──> pgvector schema + migration (new retrieval DB)

Operational source readers (Organization + Provider internal APIs)
    └──requires──> existing internal clients (libs/internal_client.py, service_client.py)
        └──enables──> Fact-card rendering (clinic, department, provider, availability)
                          └──requires──> Embedding interface + pgvector schema

Metadata filtering + effective-date logic
    └──requires──> chunk metadata schema (decided before first ingest)
        └──enhances──> Hybrid retrieval

Hybrid retrieval (tsvector + vector + RRF)
    └──requires──> pgvector schema + generated tsvector/GIN index
        └──requires──> Metadata filtering

Golden-query set + eval harness
    └──requires──> Synthetic PDFs (known answers) and fact-cards (known entities)
        └──enhances──> every tuning decision (chunking, hybrid, model choice)

Refresh: schedule_changed consumer
    └──requires──> Fact-card rendering + content-hash upsert + existing Kafka consumer/idempotency libs
Refresh: scheduled reconciler (clinics, departments, providers)
    └──requires──> Fact-card rendering + content-hash upsert + Temporal worker pattern

PHI allow-list + scrubber ──guards──> every ingestion path (build before the first embed)

Retrieval API ──requires──> Hybrid retrieval + auth/RBAC (existing libs/auth) ──enables──> Week 5 assistant

Per-record appointment/slot embedding ──conflicts──> PHI boundary and slot-state correctness
Post-filtering in Python ──conflicts──> clinic isolation requirement
```

### Dependency Notes

- **Metadata schema must be fixed before the first ingest.** Adding `effective_from`, `doc_type` or `clinic_id` later means re-embedding or backfilling every row, so decide the columns first.
- **Golden set depends on the synthetic corpus, not the other way round.** Write the PDFs and the golden queries together so each query has a known correct chunk. This is the main reason synthetic data is a good decision.
- **The new service owns its database.** pgvector is created via a migration in the retrieval service's own database. The v1.0 compose Postgres image must offer the `vector` extension (the stock `postgres:15` image does not include it, so a pgvector-enabled image or build is needed). This is an infrastructure dependency to flag for planning.
- **Refresh for supply-side data depends on missing events.** Event-driven refresh is only possible for availability (`provider.schedule_changed`). Adding new events for clinic, department and provider-profile change would mean new Avro schemas, outbox writes and subjects in three services. That is a cross-service change with costly reversal (the event contracts are one-way). The cheaper design, and the recommended one for Week 4, is the content-hash reconciler. Revisit new events only if the reconciler interval is judged too slow.
- **Retrieval API depends on JWT and clinic claims already in place.** No new auth work, but the claim shape must be checked for clinic scope per role (patient, provider, front-desk, admin).
- **Reconciler and consumer both require idempotent upsert on `content_hash`.** Build the upsert once and share it.

## MVP Definition

### Launch With (Week 4 deliverable)

- [ ] Synthetic clinic PDFs (5 document types, 2-3 clinics, at least one policy that changes between versions) and a matching golden-query set drafted alongside them. Everything else is measured against this.
- [ ] PDF parser with headings, page numbers and table-row-to-sentence conversion.
- [ ] Structure-aware chunker for documents, and fact-card builders for clinic, department, provider and availability.
- [ ] Local embedding model behind an interface, with batch embedding and a content-hash idempotent upsert.
- [ ] pgvector schema (own DB, Alembic migration), HNSW index, full metadata columns, citation fields.
- [ ] Source allow-list and PHI test (no Patient-service data ingested). Basic regex scrubber on document text.
- [ ] Retrieval function and endpoint with SQL-level metadata filtering and effective-date handling, authenticated.
- [ ] Eval harness reporting recall@k and MRR on the golden set, with a vector-only baseline recorded.
- [ ] Re-index command and an ingest-run record.

### Add After Validation (still Week 4 if time allows, in this order)

- [ ] Hybrid retrieval (tsvector + RRF) and the vector-only vs hybrid ablation. Add as soon as the baseline exists. It is the highest-value differentiator per unit of effort.
- [ ] `provider.schedule_changed` consumer for event-driven availability refresh.
- [ ] Scheduled reconciler for clinics, departments and providers, including soft-delete of deactivated sources.
- [ ] Prometheus metrics and OTel spans around embed and search, and an explain mode.

### Future Consideration (Week 5 or later)

- [ ] LLM-based query understanding, reranking, rewriting, and answer generation (Week 5).
- [ ] New clinic, department and provider-profile change events (cross-service contract change).
- [ ] Blue/green embedding-model migration tooling (document the plan now, build later).
- [ ] De-identified aggregate cards from the analytics service.
- [ ] OCR and scanned documents, multilingual models.

## Feature Prioritization Matrix

| Feature | User Value | Implementation Cost | Priority |
|---------|------------|---------------------|----------|
| Synthetic PDFs + golden-query set | HIGH | LOW | P1 |
| PDF parsing (headings, pages, table rows) | HIGH | MEDIUM | P1 |
| Structure-aware document chunking | HIGH | MEDIUM | P1 |
| Operational fact-card chunking | HIGH | MEDIUM | P1 |
| Local embedding + idempotent upsert | HIGH | MEDIUM | P1 |
| pgvector schema + HNSW + metadata columns | HIGH | LOW | P1 |
| SQL-level metadata filtering + effective date | HIGH | MEDIUM | P1 |
| PHI allow-list + no-PHI test | HIGH | LOW | P1 |
| Retrieval endpoint with auth and citations | HIGH | LOW | P1 |
| Eval harness (recall@k, MRR) | HIGH | MEDIUM | P1 |
| Hybrid retrieval (tsvector + RRF) | HIGH | MEDIUM | P2 |
| Ablation report | MEDIUM | LOW | P2 |
| schedule_changed event refresh | MEDIUM | MEDIUM | P2 |
| Scheduled content-hash reconciler | MEDIUM | MEDIUM | P2 |
| Metrics, tracing, explain mode | MEDIUM | LOW | P2 |
| Query-time filter inference (dictionary) | MEDIUM | MEDIUM | P3 |
| Pre-embed scrubber beyond regex (NER) | LOW | MEDIUM | P3 |
| Blue/green model migration tooling | LOW | MEDIUM | P3 |

**Priority key:** P1 must have for the Week 4 deliverable. P2 should have, add as soon as the baseline is measured. P3 nice to have.

## Competitor / Reference-Pattern Analysis

Not a product-comparison domain. Reference patterns observed in the literature:

| Concern | Common reference pattern | Our Approach |
|---------|--------------------------|--------------|
| PDF parsing | Layout-aware parser to Markdown, with Docling or LlamaParse for complex layouts and OCR | Born-digital synthetic PDFs, so a lightweight Markdown extractor with table-row rewriting. Choose on a short bake-off against our PDFs. |
| Chunking | Structure-based beats fixed-size across domains. Preserving structure helps precision and MRR | One unit of meaning per chunk (FAQ pair, policy subsection, catalogue row, entity card), with breadcrumb prefix |
| Structured data | Convert rows to natural-language "cards" or serialized text per entity | Deterministic fact-cards with ids in metadata, not in embedded text |
| Search | Hybrid BM25/full-text + vector with RRF (constant about 60), all in Postgres via GIN and HNSW | Same, measured against vector-only on the golden set |
| Filtering | Filter in the database. pgvector 0.8 iterative scans address "filtered HNSW returns too few rows". At small scale exact search can be preferable | SQL predicates, verify with EXPLAIN, exact scan as the baseline |
| Evaluation | Golden queries with labelled relevant chunks. recall@k, MRR, nDCG for graded relevance | recall@1/3/5 and MRR, plus negative queries. nDCG only if graded labels are added |
| PHI | De-identify or exclude before embedding. Treat vector stores as sensitive. Enforce authorization in the database layer | Exclusion by source allow-list (strongest control), scrubber as a second layer, clinic scoping in SQL |

## Sources

- Repo (HIGH, direct reads): `.planning/PROJECT.md`, `SmartHealth — Execution Guidelines.md` (Part B Week 4 scope), `services/*/repository/models.py`, `libs/events/catalog.py`, `services/provider/events.py`, `.planning/codebase/ARCHITECTURE.md` (note: this file is dated 2026-09-30 and describes the pre-microservice monolith, so it is superseded by PROJECT.md key decisions for service boundaries).
- pgvector 0.8.0 release (iterative index scans, `hnsw.iterative_scan`, `hnsw.max_scan_tuples`, planner-cost caveat, prefer exact search when feasible): https://www.postgresql.org/about/news/pgvector-0.8.0-released-2952/ and https://docs.pgedge.com/pgvector/v0-8-0/iterative-index-scans/ (MEDIUM-HIGH, official release notes surfaced by search; verify settings against the pgvector README when implementing).
- Hybrid search in Postgres (tsvector + GIN, HNSW, RRF constant 60, about 50 candidates per branch): https://docs.digitalocean.com/products/vector-databases/postgresql/how-to/use-hybrid-search/ , https://supabase.com/docs/guides/ai/hybrid-search , https://neon.com/guides/hybrid-search-postgres-bm25-vector-rrf (MEDIUM, vendor docs, consistent with each other).
- PDF parser landscape (PyMuPDF4LLM as a clean born-digital baseline, Docling as the structure-rich option; vendor-run benchmarks only, no single study compares all on a retrieval metric): https://arxiv.org/pdf/2604.12047 , https://www.llamaindex.ai/agents/best-document-parsers-for-rag-in-2026 , https://dev.to/nameetp/pdfmux-vs-llamaparse-vs-docling-vs-unstructured-which-pdf-extractor-for-rag-in-2026-3agj (LOW-MEDIUM, test on own corpus).
- Small open embedding models (bge-small-en-v1.5: 33.4M params, 384 dims, 512 tokens, MIT; nomic-embed-text-v1.5: 8192-token window; MTEB numbers may be inflated by benchmark tuning): https://supermemory.ai/blog/best-open-source-embedding-models-benchmarked-and-ranked/ , https://research.aimultiple.com/open-source-embedding-models (LOW-MEDIUM, third-party roundups).
- PHI and embeddings (inversion risk, practitioner position that embeddings of PHI stay PHI, de-identification before embedding, DB-layer authorization; legal status is argued in blogs, not regulator guidance): https://arxiv.org/html/2511.11347 , https://arxiv.org/pdf/2603.21654 , https://pub.towardsai.net/the-builders-notes-building-a-hipaa-compliant-rag-system-for-clinical-notes-b69d92448607 , https://dev.to/actiandev/how-to-build-a-hipaa-compliant-ai-ecosystem-without-the-cloud-2dih (MEDIUM; confirm legal position with the project's compliance reviewer, the project scope says certification is out of scope).
- Retrieval evaluation and chunking (recall@k, MRR, nDCG definitions; structure-preserving chunking helps precision and MRR but not significantly recall; fixed-size chunking too inflexible): https://arxiv.org/pdf/2604.09868 , https://arxiv.org/pdf/2603.24556 , https://arxiv.org/pdf/2504.20119 (MEDIUM; none cover structured records or very small golden sets, so those recommendations are engineering judgement, LOW-MEDIUM).

Provider note: research used the built-in WebSearch (standard mode). The cache/classify-confidence seam was not invoked for this run, so confidence tags above are assigned manually from source type and cross-checking.

---
*Feature research for: healthcare-operations ingestion + semantic retrieval (SmartHealth v2.0, Week 4)*
*Researched: 2026-12-06*
