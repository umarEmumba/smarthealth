# Roadmap: SmartHealth — Intelligent Healthcare Operations Platform

## Milestones

- ✅ **v1.0 Part A Core Platform** — Phases 1, 1.1, 2, 2.1, 3 (shipped 2026-12-06, override closeout; Phases 3.1 and 3.2 inserted but not executed, carried forward)
- 🚧 **v2.0 Part B GenAI Layer** — Phases 4-9, Week 4 Data Preparation + Retrieval (in progress; Week 5 assistant and streaming follow in a later pass)

## Phases

<details>
<summary>✅ v1.0 Part A Core Platform (Phases 1-3) — SHIPPED 2026-12-06</summary>

- [x] Phase 1: Foundation + Core Services (7/7 plans) — completed 2026-09-09
- [x] Phase 1.1: Microservice Re-architecture (INSERTED) (10/10 plans) — completed 2026-10-12
- [x] Phase 2: Scheduling + Service Workflow (12/12 plans) — completed 2026-11-10
- [x] Phase 2.1: Week 1-2 mentor review remediation (INSERTED) (13/13 plans) — completed 2026-11-10
- [x] Phase 3: Event-Driven System + Observability (26/26 plans) — completed 2026-11-12
- [ ] Phase 3.1: Close gap NFR-01..08 (INSERTED) — not planned; carried forward (see MILESTONES.md Known Gaps)
- [ ] Phase 3.2: v1.0 gap closure, security and reliability residuals (INSERTED) — not planned; carried forward

Full details: `.planning/milestones/v1.0-ROADMAP.md`. Requirements: `.planning/milestones/v1.0-REQUIREMENTS.md`. Audit: `.planning/milestones/v1.0-MILESTONE-AUDIT.md`.

</details>

### 🚧 v2.0 Part B GenAI Layer

**Milestone Goal:** Searchable healthcare embeddings and a working, relevance-checked semantic retrieval pipeline over SmartHealth's operational data and synthetic clinic documents (Part B, Week 4: Data Preparation + Retrieval).

**Overview:** Week 4 adds a new `knowledge` service that owns a pgvector-enabled `knowledge_db` in the existing Postgres, a local, memory-capped embedder, and the pipeline that turns synthetic clinic PDFs and stable operational facts (clinics, departments, providers, specialties, availability templates) into provenance-tagged vectors, searched through an authenticated, role- and clinic-scoped API. The order follows the dependencies. The Postgres image swap is blocking and comes first, together with the service skeleton, the embedder benchmark and the guarded catalog export routes (Phase 4). The corpus and the idempotent ingestion come next, with the golden-query set written alongside the corpus (Phase 5). Scoped search and the relevance evaluation follow once there is an index to search (Phase 6). Freshness comes after search, so a change can be observed through search (Phase 7). The retrieval NFRs and the end-to-end test come once there is something real to measure (Phase 8). The PRD traceability and the decision record are written last (Phase 9). The retrieval layer must never weaken the Part A core value, and must never leak PHI or cross-clinic data.

**Phase Numbering:**

- Numbering continues from v1.0: the first v2.0 phase is Phase 4. The unexecuted v1.0 Phases 3.1 and 3.2 are carried-forward known gaps and are not part of v2.0.
- Decimal phases (e.g. 5.1) are urgent insertions (marked with INSERTED).

**Cross-cutting notes:**

- Metrics for KOBS-01 are added as each component lands in Phases 4-7 (embedder, ingestion, search, consumer). Phase 8 completes coverage, scrape jobs and the dashboard, and verifies them.
- Each phase records its decisions in its SUMMARY and in PROJECT.md Key Decisions, so Phase 9 compiles and justifies decisions that already exist.
- Decided at milestone start, not open: appointments are embedded as policy and vocabulary only; the embedder is a separate memory-capped container with a measured fallback; ingestion and sync run on Temporal, not Celery; no upload endpoint; hybrid search is deferred (RET-09).
- Sizing: this whole milestone is one assignment week. Phases 5 and 6 are the heaviest; each carries a split proposal below.

- [x] **Phase 4: Knowledge Foundation** - pgvector image swap and `knowledge_db`, authenticated `knowledge` service skeleton, benchmarked local embedder, guarded catalog export routes, existing suite still green (completed 2026-12-08)
- [x] **Phase 5: Corpus and Ingestion** - Seeded synthetic clinic PDFs with hard cases, structure-aware parsing and chunking, operational catalog records, idempotent Temporal ingestion with generation swap, PHI canary, golden-query set v0 (completed 2026-12-11)
- [x] **Phase 6: Scoped Semantic Search and Relevance** - Cited top-k search with role and clinic scope in the same SQL statement, filtered-HNSW correctness, golden-set evaluation against baselines, input bounds and 503, LangChain retriever adapter (completed 2026-12-13)
- [x] **Phase 7: Index Freshness** - Scheduled catalog sync with hash diff and deactivation handling, idempotent `provider.schedule_changed` consumer with a dead-letter topic
- [x] **Phase 8: Retrieval Observability and Measured NFRs** - Retrieval metrics and traces, provisioned Grafana dashboard, retrieval NFRs defined and measured on the real stack, real-stack end-to-end test (completed 2026-12-14)
- [x] **Phase 9: Part B Documentation and Decision Record** - Architecture docs, README and ERD, decision record, Architecture & Decision dashboard and re-embed runbook, Part B PRD with feature traceability (completed 2026-12-14)
- [ ] **Phase 10: Assistant Core and Streaming** - Week 5: LangGraph patient assistant over the scoped retriever, provider-abstracted LLM, cited and scoped answers, SSE streaming through the gateway
- [ ] **Phase 11: Booking Guidance and Communication Generation** - Week 5: read-only booking guidance and draft communication generation with guardrails
- [ ] **Phase 12: AI Monitoring, Docs and Final E2E** - Week 5: AI metrics and dashboards, Week 5 docs, and the single deferred real-stack e2e run

## Phase Details

### Phase 4: Knowledge Foundation

**Goal**: The platform runs a pgvector-enabled Postgres with every existing database intact and a new authenticated `knowledge` service on its own `knowledge_db`. A local, memory-capped embedder serves vectors, with its cost on this machine measured. The knowledge service can read catalog data only through guarded export routes. The whole existing test suite stays green.
**Depends on**: Phase 3 (the shipped v1.0 stack)
**Requirements**: KNW-01, KNW-02, KNW-03, KNW-04, KNW-05
**Success Criteria** (what must be TRUE):

  1. After the Postgres image is swapped to `pgvector/pgvector:0.8.7-pg15-trixie` on the existing volume, every v1.0 database still holds its data. `knowledge_db` exists with the `vector` extension, created by the bootstrap script as superuser and not by a service migration.
  2. Through the gateway, a knowledge endpoint answers 401 without a token and succeeds with a valid JWT verified from the JWKS. The service reports healthy and runs its own Alembic migrations under its own database role. Every other service's role is refused a connection to `knowledge_db`.
  3. The `embedder` container returns vectors of the configured dimension (384 for the provisional `BAAI/bge-small-en-v1.5`) for a batch, with no network access at runtime, under a memory limit and thread caps. Its peak memory, throughput and query latency, measured on this machine, are recorded together with the fallback to use if the memory budget does not fit.
  4. A knowledge service token reads clinics, departments and providers from the new Organization and Provider catalog export routes. A request with no token gets 401, a token from any other caller gets 403, and a test fails if the knowledge service gains a Patient-service client.
  5. The existing test suite passes after the image swap and the new containers. This includes the Compose connection-budget test, updated together with its comment, and the Prometheus configuration test.

**Notes**:

- Blocking first step: swap the image on the existing volume. Never use the bookworm tag, and never run `docker compose down -v`. Take a `docker stats` snapshot before the new containers are added (about 1.7 GiB of the 7.65 GiB Docker VM is free).
- Research spike: benchmark the embedder on the target machine. Compare the provisional `bge-small-en-v1.5` (fastembed, ONNX) against the fallback `all-MiniLM-L6-v2` on peak RSS, chunks/s, query p50, offline start and query/passage prefix handling. Choose a separate container or the in-process single-worker fallback from the measured budget.
- The connection budget is 241 of 297 now and about 275 after the change. Keep the knowledge pools small.
- Known v1.0 test caveats are pre-existing, not regressions: the macOS fork SIGTRAP class and the deselected `tests/provider/test_provider_tracer.py::test_admin_registers_provider_through_gateway` (it fails on specialty list ordering).
- Parallel option: the corpus generator, parser and chunker (ING-01..03) are pure code with no dependency on this phase and may start alongside it.

**Plans**: 11/11 plans complete

Plans:

- [x] 04-01-PLAN.md — Bring the stack up on current images; record docker stats, DB integrity and test baselines (non-e2e and e2e failure lists); backup and rollback tooling; amended D-08 rule coded (wave 1)
- [x] 04-02-PLAN.md — Compose and bootstrap changes proven on an empty pgvector cluster, owner go/no-go right before the first stop, live swap with rehearsal and exact before/after diff, post-swap regression against the baseline failure lists (wave 2)
- [x] 04-03-PLAN.md — Identity knowledge client, Organization clinic/department catalog exports, secrets --only-missing (wave 3)
- [x] 04-04-PLAN.md — Provider catalog export and availability-route widening for knowledge (wave 3)
- [x] 04-05-PLAN.md — Package legitimacy gate, then the embedder service with a baked pinned model, shared libs/embedding backend and offline selfcheck (wave 3)
- [x] 04-06-PLAN.md — Knowledge service skeleton: status via gateway, health and readiness, gateway row, harness registration (wave 3)
- [x] 04-07-PLAN.md — Knowledge Alembic baseline, database isolation, no-Patient architecture test, knowledge Dockerfile built under the approved pin (wave 4)
- [x] 04-08-PLAN.md — Pre-add snapshot and D-08 projection first, then knowledge on the live stack with CMD-contract and D-12 guards, image roll through the gateway, catalog client, budget 251/297 (wave 5)
- [x] 04-09-PLAN.md — Owner confirms the embedder topology from the projection; separate-container branch deploys the embedder (wave 6)
- [x] 04-10-PLAN.md — Conditional D-08 in-process fallback: embedder inside the knowledge image with one worker (no-op when separate container) (wave 7)
- [x] 04-11-PLAN.md — Embedder benchmark at real limits, model decision (including a documented-gap path), regression against the baseline failure lists, then the Semgrep and code-review gate (wave 8)

### Phase 5: Corpus and Ingestion

**Goal**: Synthetic clinic documents and operational catalog data become provenance-tagged, embedded chunks in `knowledge_db`. They arrive through an idempotent, recoverable Temporal ingestion that no patient data can enter. A hand-written golden-query set exists alongside the corpus.
**Depends on**: Phase 4
**Requirements**: ING-01, ING-02, ING-03, ING-04, ING-05, ING-06
**Success Criteria** (what must be TRUE):

  1. Running the seeded generator twice yields identical synthetic clinic PDFs: service catalogue, clinic policies, provider bios, FAQs, and appointment and billing/cancellation policy. They include the four hard cases: a two-column page, a table spanning pages with a repeated header, a running header and footer, and an image-only page. Parsing keeps headings and tables and drops the running header and footer. The image-only page fails the run loudly instead of storing empty text.
  2. Every stored chunk is one unit of meaning: a table row rewritten as a self-contained sentence, a whole policy clause, or one FAQ question and answer. No chunk is truncated by the embedder's token budget. Each chunk carries document id, page, section, clinic scope, audience, model, dimension, chunker version and content hash.
  3. Each active clinic, department and provider (with specialties and availability templates) is stored as exactly one self-contained text record built from the catalog export routes. No appointment record, slot row or patient-linked field is present in the store.
  4. Re-running ingestion on unchanged input writes nothing, and changing one document replaces only its changed chunks. Killing the worker mid-run leaves the previous generation fully visible. Every run appears as a Temporal workflow with a per-document status.
  5. A PHI canary test proves that a planted patient identifier never reaches the vector store or any log line. Ingestion logs carry only ids, hashes and counts.

**Notes**:

- Also written here: golden-query set v0, with paraphrase, exact-term, cross-document, out-of-scope and filtered buckets. It is written by hand from the corpus, never generated by the embedder, and is scored under RET-04 in Phase 6.
- The corpus includes documents for clinic A only, clinic B only, and staff only, so the Phase 6 RBAC tests have something that could leak.
- Research spike: test the extractor on the hard-case fixtures (pdfplumber chosen, pypdf as fallback, PyMuPDF excluded for its AGPL licence). Start chunks at 200-350 tokens minus the query/passage prefix. Strip invisible text and keep doc_id/page provenance for Week 5 prompt-injection hygiene. Size the Temporal activity executor for CPU-bound parsing.
- Size flag: this is the largest phase (6 requirements across corpus, parsing and chunking, and durable ingestion). If planning shows it will not fit its share of the week, split it with /gsd-phase into "Corpus, parsing and chunking" (ING-01, ING-02, ING-03 and the golden set; pure code, no database) and "Durable ingestion into the vector store" (ING-04, ING-05, ING-06).

**Plans**: 10/10 plans complete (A20 accepts ten: the plan-check revision moved the Provider export out of Half A into 05-10; the /gsd-phase split along Half A 05-01..05-05 / Half B 05-06..05-10 stays available)

Plans:
**Wave 1**
- [x] 05-01-PLAN.md — Per-package legitimacy gate for reportlab, pdfplumber, semchunk, tokenizers; install of approved packages only; seeded reportlab generator, 13-PDF corpus with hard cases, 7 named fixtures, strict hash-pinned manifest, two-process determinism, generated outputs in a commit-only step (wave 1)
- [x] 05-04-PLAN.md — Half A: allow-listed clinic, department and provider record renderers that split an oversized record into budget-sized numbered parts with nothing dropped (A23), name bounds in characters and tokens, per-record safety-failure isolation; patient-shape detector; clinic-slug resolver (wave 1)

**Wave 2** *(blocked on Wave 1 completion)*
- [x] 05-02-PLAN.md — pdfplumber parser: headings, joined tables, furniture removal (60 percent and margin-band rules), two-column order, hidden text, render mode 3, OCR gate in the A4 order (wave 2)
- [x] 05-05-PLAN.md — Golden-query set v0 (RET-04 input) with schema, role-to-audience table and corpus-consistency validator, owner review checkpoint (D-36) (wave 2)
- [x] 05-06-PLAN.md — One-way vector(384) decision, knowledge_0002 (three tables, HNSW, page check accepting record and record-N parts), generation repository with carry-over and removal recomputed from stored candidate keys in the flip transaction, multi-part records diffed as one unit, xmin proofs, live API at the new head (wave 2)
- [x] 05-10-PLAN.md — Half B: Provider availability-templates export (costly contract) and CATALOG_ROUTES entry, caller matrix, rows-to-record slice (wave 2)

**Wave 3** *(blocked on Wave 2 completion)*
- [x] 05-03-PLAN.md — Vendored MiniLM tokenizer, chunker by type within 200 tokens with provenance, record part fits predicate and one chunk per record part, stable keys unique by construction and scope-aware hashes, Half A purity test (wave 3)

**Wave 4** *(blocked on Wave 3 completion)*
- [x] 05-07-PLAN.md — Temporal ingestion: activity-chain tracer with the staging patient-shape detector, document workflow, corpus parent that stages the catalog once per run with per-batch heartbeats and capped record-failure lists, catalog children storing each entity whole as parts with safety-only record failures and stored-versus-active counts, one error-type table, validating embedder client, FAIL+ALLOW_DUPLICATE starter, catalog scope setting defaulting to all (wave 4)

**Wave 5** *(blocked on Wave 4 completion)*
- [x] 05-08-PLAN.md — knowledge-worker container, ingest CLI, corpus in the image, budget 256/297 and Prometheus pins, scope all with a D-18 waiver checkpoint that is never auto-resolved, catalog seed, measured first full run that sizes the catalog-staging timeout, a separate OOM adjust-and-remeasure step, real-stack e2e with Temporal visibility and stored-versus-active counts per entity type (wave 5)

**Wave 6** *(blocked on Wave 5 completion)*
- [x] 05-09-PLAN.md — PHI canary over six channels (including a manifest-pinned PDF) and seven sinks, subprocess kill at three points, architecture guards, regression, Semgrep and atlas-code-reviewer-agent gates with a listed fix scope (wave 6)

### Phase 6: Scoped Semantic Search and Relevance

**Goal**: An authenticated user can search the knowledge base through the gateway. They get cited, relevant chunks limited to what their role and clinic may see. The relevance bar is one a broken embedder cannot pass. The same scoped search is available as a LangChain retriever for the Week 5 assistant.
**Depends on**: Phase 5
**Requirements**: RET-01, RET-02, RET-03, RET-04, RET-05, RET-07
**Success Criteria** (what must be TRUE):

  1. `POST /api/knowledge/search` through the gateway returns the top-k chunks with scores and citations (document, plus page or section) and never the embedding vectors. A canary test shows the query text appears in no log line and no span.
  2. Negative tests across the four roles and two clinics show no result above the caller's role and none from another clinic. A request for another clinic returns 403. Role and clinic predicates run in the same SQL statement as the vector search. (Owner decision OD-2, amended 2026-12-12, is the one recorded exception to "none from another clinic": a patient token with no clinic claim sees public rows of every clinic. A non-admin token whose clinic claim is present but malformed is refused with 403 before embedding.)
  3. A filtered search returns k results whenever at least k matching chunks exist. An `EXPLAIN` test with sequential scans disabled shows the HNSW index path.
  4. The golden-query set from Phase 5 is scored with hit@1/3/5 and MRR against keyword and random baselines, from a CLI and as a non-skippable pytest. The real model clears the quality bar, a random embedder fails it, and out-of-scope queries fall below a calibrated abstain threshold.
  5. An oversized request body or query is rejected. Search answers 503, not an empty result, when the embedder is down. The same scoped search is callable as a `langchain-core` `BaseRetriever` and returns the same results as the API.

**Notes**:

- Light spike: filtered HNSW at this corpus size. Set `SET LOCAL hnsw.iterative_scan = relaxed_order` per transaction, never with a session `SET`. Tune `ef_search` and check whether a materialized re-sort is needed. Tune chunk size on the golden set.
- Use the eval numbers to decide whether hybrid search (RET-09, deferred) is worth a later pass. Record the decision.
- Size flag: 6 requirements on one code path. If needed, split into "Scoped search API" (RET-01, RET-02, RET-03, RET-05) and "Relevance evaluation and retriever adapter" (RET-04, RET-07).

**Plans**: 10/10 plans complete (the size-flag split boundary is preserved: 06-01, 06-04, 06-05, 06-06 are "Scoped search API" RET-01/02/03/05; 06-02, 06-03, 06-07, 06-08, 06-09 are "Relevance evaluation and retriever adapter" RET-04/07; 06-10 is the phase gate)

Plans:
**Wave 1**
- [x] 06-01-PLAN.md — Search tracer: settings, pure OD-2 scope resolver (malformed non-admin clinic claim denied), query embed, one scoped SQL statement with active-generation join and transaction-local HNSW settings, SearchService, POST /api/knowledge/search, shared seed matrix, citations (RET-01, RET-02) (wave 1)
- [x] 06-02-PLAN.md — langchain-core per-package legitimacy gate (blocking human), separate `retriever` extra with exact pin, static guards for images and tracing (RET-07) (wave 1)
- [x] 06-03-PLAN.md — Pure evaluation core: relevance judgement, hit@k/MRR per bucket, BM25 and seeded random baselines, eval-only RRF, single-sourced relevance_bar.json with calibration logic (RET-04) (wave 1)

**Wave 2** *(blocked on Wave 1 completion)*
- [x] 06-04-PLAN.md — RET-02 matrix: 4 roles x 2 clinics, 403, unbound, malformed-claim and admin rules, inactive generations, same-statement predicate capture; one ROLE_AUDIENCES definition (wave 2)
- [x] 06-05-PLAN.md — Filtered HNSW correctness: iterative scan on 3,000 vectors, EXPLAIN index path, materialized re-sort, exact fallback and KNOWLEDGE_SEARCH_MODE (OD-1), stage metrics and spans (RET-03) (wave 2)

**Wave 3** *(blocked on Wave 2 completion)*
- [x] 06-06-PLAN.md — Request bounds: shared body-limit middleware in libs, 413/422 without echo, 503 never empty; runs after 06-05 because both may edit search/service.py (RET-05) (wave 3)
- [x] 06-08-PLAN.md — Clean eval store copied read-only from the live store, golden set through production search, baselines and diagnostics, broken embedders fail the bar, evaluation CLI, data/golden in the image (RET-04) (wave 3)

**Wave 4** *(blocked on Wave 3 completion)*
- [x] 06-07-PLAN.md — ScopedKnowledgeRetriever (BaseRetriever) equal to the API, tracing refused, query-text canary over all sinks and LangChain callbacks (RET-07, RET-01) (wave 4)

**Wave 5** *(blocked on Wave 4 completion)*
- [x] 06-09-PLAN.md — Non-skippable real-model gate inside the knowledge container (OD-3), abstain calibration pinned to model and corpus, decision record incl. RET-09 defer (RET-04) (wave 5)

**Wave 6** *(blocked on Wave 5 completion)*
- [x] 06-10-PLAN.md — Regression against the Phase 5 baseline, Semgrep, atlas-code-reviewer-agent gate (wave 6)

### Phase 7: Index Freshness

**Goal**: When operational data changes, it is re-chunked, re-embedded and searchable within a documented delay, without one embed call per event. Clinic, department and provider edits are caught by a scheduled catalog sync. Availability changes are caught by an idempotent consumer of `provider.schedule_changed`.
**Depends on**: Phase 6
**Requirements**: FRESH-01, FRESH-02
**Success Criteria** (what must be TRUE):

  1. After an admin edits a provider's specialties or a clinic's details, the next scheduled catalog sync makes the new text searchable. It re-embeds only the records whose content hash changed, and a sync with nothing changed embeds nothing.
  2. After a clinic, department or provider is deactivated, it stops appearing in search results once the sync has run.
  3. An edit to an availability template becomes searchable within the documented delay through the `provider.schedule_changed` consumer. Replaying the same event changes nothing. A burst of events for one provider costs one re-embed of that provider's record, not one embed call per event.
  4. A malformed `provider.schedule_changed` message goes to the knowledge dead-letter topic, and the consumer carries on with the next message.

**Notes**:

- Kafka is a change signal only, because events carry ids. Content is re-read from the Phase 4 export routes and goes through the Phase 5 hash-diff pipeline.
- Appointment events are not consumed, because appointments are policy and vocabulary only. Clinic, department and provider-profile edits emit no events, so the scheduled sync covers them.
- No deep research is needed. Reuse the v1.0 shared consumer base: `claim_event` in the same transaction as the effect, the DLQ conventions and start-offset pinning. Register the new topic and consumer group in the event catalog.
- If time runs short, FRESH-02 is the easiest item to defer, because the sync alone also catches schedule changes, only later. Moving it out of v2.0 needs the owner's decision.

**Plans**: 10/10 plans executed (owner checkpoints: OD-7-1 retention policy in 07-03, live purge go/no-go in 07-08)

Plans:
**Wave 1**
- [x] 07-01-PLAN.md — knowledge-index consumer handler (claim plus per-provider dirty marker in one transaction), knowledge_0003 (processed_events, dirty_sources, chunks autovacuum), dirty-queue repository, consumer process, catalog group and DLQ topic registration (FRESH-02) (wave 1)
- [x] 07-02-PLAN.md — CatalogSyncWorkflow full round through the Phase 5 pipeline under the ingest-corpus id (one writer, busy is a skip), no-change and deactivation proofs at the search statement, CLI --catalog-only (FRESH-01) (wave 1)
- [x] 07-03-PLAN.md — Owner decision OD-7-1, zero retired generations for catalog sources, purge tool and recall script, live BEFORE records (FRESH-01) (wave 1)

**Wave 2** *(blocked on Wave 1 completion)*
- [x] 07-04-PLAN.md — Poison, invalid, transient and ignored paths through the real consumer base; "not consumed" doc claims removed and guarded (FRESH-02) (wave 2)
- [x] 07-05-PLAN.md — Drain mode: begin/finish with database-clock t0, debounce and max wait, burst of N events costs one round and one embed, failed and busy rounds keep markers, sync metrics (FRESH-02, FRESH-01) (wave 2)

**Wave 3** *(blocked on Wave 2 completion)*
- [x] 07-06-PLAN.md — Drain and full Schedules registered by the worker with pinned inputs and a single-sourced delay promise; knowledge-consumer in Compose (budget 260/297) and Prometheus (FRESH-01, FRESH-02) (wave 3)

**Wave 4** *(blocked on Wave 3 completion)*
- [x] 07-07-PLAN.md — Live rollout (backup, D-08 projection, DLQ topic, migration head, Schedules, consumer), produced-event tracer within 120 s, worker memory over three full rounds (FRESH-01, FRESH-02) (wave 4)

**Wave 5** *(blocked on Wave 4 completion)*
- [x] 07-08-PLAN.md — Owner go/no-go, then backup and purge of retired catalog generations with VACUUM and REINDEX CONCURRENTLY, AFTER diagnostics (FRESH-01) (wave 5)

**Wave 6** *(blocked on Wave 5 completion)*
- [x] 07-09-PLAN.md — Live freshness e2e through the gateway (event path within the promise, replay, burst, scheduled path, deactivation, DLQ on per-test topics), Phase 5 e2e Schedule pause, Phase 7 decision record (FRESH-01, FRESH-02) (wave 6)

**Wave 7** *(blocked on Wave 6 completion)*
- [x] 07-10-PLAN.md — Regression against the Phase 6 baseline, Semgrep, atlas-code-reviewer-agent gate (incl. the Phase 6 CR-01 fix) (wave 7)

### Phase 8: Retrieval Observability and Measured NFRs

**Goal**: A failure anywhere in the retrieval pipeline can be diagnosed from metrics, traces and a Grafana dashboard. The retrieval layer's quantified NFRs are measured on the real stack and stated plainly as met or not met. One end-to-end test proves the full path through the gateway.
**Depends on**: Phase 7
**Requirements**: KOBS-01, KOBS-02, RET-06, RET-08
**Success Criteria** (what must be TRUE):

  1. Prometheus shows the knowledge API, the knowledge worker and the embedder as up. It has metrics for search latency by stage, top-score distribution, empty-result rate, ingest stage time, dirty-queue backlog, index freshness and embedder latency. A search produces one connected trace across gateway, knowledge and embedder, and its spans carry counts and ids only.
  2. A Grafana dashboard provisioned from files shows those metrics. An embedder outage or a slow search stage can be traced to its stage from the dashboard and the trace.
  3. The retrieval NFRs are defined with justification in one source that the docs and tests read: search p95 and p99 latency, golden-set hit@k and MRR floors, ingest throughput, and freshness delay. Each is measured on the real Compose stack and recorded as met or not met, as plainly as the Part A NFRs.
  4. One end-to-end test on the real Compose stack ingests the synthetic corpus. Through the gateway, it returns a cited, correctly scoped answer for a staff user and for a public user, and the public user never sees a staff-only chunk.

**Notes**:

- The NFR numbers are single-sourced, as `loadtest/nfr.json` is for Part A, and justified from a stated demand assumption. A not-met result is recorded as not met.

**Plans**: TBD

Plans:
- [x] 08-01-PLAN.md
- [x] 08-02-PLAN.md
- [x] 08-03-PLAN.md
- [x] 08-04-PLAN.md
- [x] 08-05-PLAN.md
- [x] 08-06-PLAN.md
- [x] 08-07-PLAN.md
- [x] 08-08-PLAN.md
- [x] 08-09-PLAN.md

- [ ] TBD (run /gsd-plan-phase 8 to break down)

**UI hint**: yes

### Phase 9: Part B Documentation and Decision Record

**Goal**: A mentor can understand and challenge the Week 4 design from the repository alone. The architecture docs, README and ERD describe the knowledge service as built. The decision record justifies each choice against the defined stack. The Architecture & Decision dashboard and a re-embed and rollback runbook are current. A Part B PRD maps every requirement to code and tests.
**Depends on**: Phase 8
**Requirements**: KDOC-01, KDOC-02, KDOC-03
**Success Criteria** (what must be TRUE):

  1. `docs/architecture.md`, the README and the ERD describe the knowledge service, its data flow, event flow and RBAC model as built. A decision record justifies each choice against the defined stack, with assumptions and tradeoffs: pgvector as the Vector DB; the local embedding model; our own retrieval code with a LangChain adapter now and LangGraph plus the LLM provider in Week 5; Temporal over Celery; the separate embedder; de-identification and the appointment interpretation; availability as templates; SQL-level authorization; and the sync-plus-event freshness design.
  2. The Architecture & Decision dashboard shows the Part B decisions. Following the runbook re-embeds the corpus after a model change and rolls back to the previous generation.
  3. The Part B PRD section lists the AI use cases, the functional and non-functional requirements (with the Phase 8 measured results), the delivery milestones, and a traceability table that maps each of the 26 requirements to code and tests. A test checks that every mapped path exists, as the v1.0 traceability gate did.

**Notes**:

- The docs state only what the code does and what was measured, with unverified items listed next to the claims they qualify (v1.0 practice).

**Plans**: 7/7 plans complete

Plans:

- [x] 09-01-PLAN.md — Part B PRD (use cases, requirements, measured NFRs, milestones, 26-row trace) and the parsed-table traceability gate (KDOC-03)
- [x] 09-02-PLAN.md — architecture.md section 11 and the architecture.html Part B view, RBAC equal to ROLE_AUDIENCES, name guards (KDOC-01)
- [x] 09-03-PLAN.md — knowledge_db in the ERD (md and html) and Part B in the README with settings and count guards (KDOC-01)
- [x] 09-04-PLAN.md — decision record PB-1 to PB-9 with assumptions and tradeoffs, Phase 9 part, stale dashboard-check wording fixed (KDOC-01)
- [x] 09-05-PLAN.md — re-embed and rollback runbook per OD-9-1, model-change hash test, runbook guards (KDOC-02)
- [x] 09-06-PLAN.md — Architecture & Decision dashboard v5 · Part B: roadmap, nine decision cards, three flow figures, Q&A, rewritten tests (KDOC-02)
- [x] 09-07-PLAN.md — consistency guard, KDOC trace rows, REQUIREMENTS note fix, Phase 9 decisions, Semgrep, code review, gate record with D-15 not run (KDOC-01..03)

**UI hint**: yes

## Progress

**Execution Order:**
Phases execute in numeric order: 4 → 5 → 6 → 7 → 8 → 9

| Phase | Milestone | Plans Complete | Status | Completed |
|-------|-----------|----------------|--------|-----------|
| 4. Knowledge Foundation | v2.0 | 11/11 | Complete    | 2026-12-08 |
| 5. Corpus and Ingestion | v2.0 | 10/10 | Complete    | 2026-12-11 |
| 6. Scoped Semantic Search and Relevance | v2.0 | 10/10 | Complete    | 2026-12-13 |
| 7. Index Freshness | v2.0 | 10/10 | Complete (e2e gate deferred to Phase 12) | 2026-12-14 |
| 8. Retrieval Observability and Measured NFRs | v2.0 | 9/9 | Complete    | 2026-12-14 |
| 9. Part B Documentation and Decision Record | v2.0 | 7/7 | Complete    | 2026-12-14 |

### Phase 10: Assistant Core and Streaming

**Goal:** A signed-in patient or staff user can ask the assistant a question and watch the answer stream back through the gateway. Answers are grounded in the Phase 6 scoped retriever, cite their sources, and never go beyond the caller's role and clinic. The LLM sits behind a provider interface with a fake provider for tests. PHI and prompt-injection hygiene are enforced before and after the model call.
**Requirements**: ASST-01, ASST-02, ASST-03, ASST-04, ASST-05
**Depends on:** Phase 9
**Plans:** 6/6 plans executed

Plans:
- [x] 10-01-PLAN.md — Package legitimacy gate (langgraph, anthropic), assistant extra and import guards, tracer: one question streamed end to end through the assistant app, LangGraph and the fake provider (wave 1)
- [x] 10-02-PLAN.md — Gateway: /api/assistant route, streaming relay for POST /api/assistant/chat with terminal-event guarantee, assistant rate group, through-gateway test (wave 2)
- [x] 10-03-PLAN.md — Anthropic provider, SDK error mapping, key hygiene, bulkhead, admission tickets, timeouts and retry policy (wave 2)
- [x] 10-04-PLAN.md — Pure rules: fixed texts, emergency and medical guards, one-clarification policy, history bounds, citation gate, prompt builder (wave 2)
- [x] 10-05-PLAN.md — Dockerfile.assistant, Compose service and connection budget, Prometheus job, key plumbing, graceful shutdown, static guards (wave 2)
- [x] 10-06-PLAN.md — Final graph and route (grounding, refusal, clarification, bounded history, admission, wall-clock cap), multi-sink canary and cross-clinic injection tests (wave 3)

### Phase 11: Booking Guidance and Communication Generation

**Goal:** The assistant can guide a patient toward a booking (providers, specialties, available slots) using read-only data, and can draft reminders, confirmations and follow-ups. It never makes a non-GET call and never creates booking, hold or appointment state: booking stays in the Part A saga (Part A's idempotent on-demand slot generation behind `GET /api/slots` is accepted, owner decision 2026-12-15). Drafts are templated, PHI-minimised and guardrailed.
**Requirements**: BOOK-01, BOOK-02, COMM-01, COMM-02, COMM-03
**Depends on:** Phase 10
**Plans:** 4/6 plans executed

Plans:
- [x] 11-01-PLAN.md — GET-only live-read module with the caller's token, all Phase 11 settings, chat-route reader plumbing, static BOOK-02 guard, live-read time bounds (wave 1)
- [x] 11-02-PLAN.md — Booking guidance: intent, live slots for in-scope providers, cited preparation answers, fixed booking steps naming POST /api/appointments, degraded paths (wave 2)
- [x] 11-03-PLAN.md — Drafts route: five templated kinds, public-audience facts through the citation gate, closed schema, PHI and link filters, output PHI canary, never sent (wave 2)
- [x] 11-04-PLAN.md — Reports route: daily summary and clinic utilisation from analytics aggregates, code-rendered figures, numerically grounded narrative (wave 3)
- [ ] 11-05-PLAN.md — Gateway streaming for drafts and reports, cross-route BOOK-02 recording test, per-feature role gates, multi-sink and token canaries, seeded draft audience canary (wave 4)
- [ ] 11-06-PLAN.md — Phase gate: integration canaries, full regression against the stored baseline, Semgrep, gsd-code-review with a disposition ledger, one bounded fix round in owning modules (wave 5)

### Phase 12: AI Monitoring, Docs and Final E2E

**Goal:** AI behaviour is measurable: time to first token, tokens, latency, refusals, citation/grounding rate and provider errors appear on Prometheus and Grafana, with traces. The Part B PRD, decision record and dashboard cover Week 5. The long real-stack e2e suites (Phase 7 gate, Week 5 flows) run once here, at the end.
**Requirements**: AIOBS-01, AIOBS-02, AIOBS-03, AIDOC-01, AIE2E-01
**Depends on:** Phase 11
**Plans:** 0 plans

Plans:
- [ ] TBD (run /gsd-plan-phase 12 to break down)
