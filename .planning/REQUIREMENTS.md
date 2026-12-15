# Requirements: SmartHealth — v2.0 Part B GenAI Layer (Week 4: Data Preparation + Retrieval)

**Defined:** 2026-12-06
**Core Value:** Booking, updating, and completing an appointment must be reliable and consistent under load — partial failures never corrupt scheduling state, and every operational data model stays accurate, durable, and queryable. (For this milestone: the retrieval layer must never weaken that, and must never leak PHI or cross-clinic data.)

**Sources checked:** `docs/smarthealth_part_b.md` (Part B problem statement: Content / Data Preparation Workflow, observability, expected outcomes, tech stack), `docs/smarthealth_execution_guidelines.md` (Week 4 scope and deliverables, submission and evaluation criteria). Research: `.planning/research/SUMMARY.md`.

Decisions made at milestone start: local open embedding model (`BAAI/bge-small-en-v1.5`, provisional until benchmarked on the target stack), pgvector in the existing Postgres in its own database as the Vector DB, synthetic clinic PDFs, a separate memory-capped embedder container, appointments treated as policy and vocabulary only, a thin `langchain-core` retriever adapter with retrieval itself on our own SQL/pgvector code.

## v2.0 Requirements

### Foundation

- [x] **KNW-01**: The shared Postgres runs the pgvector-enabled image pinned to `pgvector/pgvector:0.8.7-pg15-trixie` on the existing volume with every existing database intact, and a `knowledge_db` exists with the `vector` extension created at bootstrap (superuser, not in a service migration).
- [x] **KNW-02**: A `knowledge` service with its own database role and Alembic migrations runs behind the gateway, verifies JWTs from the JWKS like every other service, reports health, and no other service can connect to `knowledge_db`.
- [x] **KNW-03**: A separate `embedder` container serves embeddings from a locally baked model with no network access at runtime, under a memory limit and thread caps; peak memory, throughput and query latency are measured on the real stack and recorded, with a documented fallback if the budget does not fit.
- [x] **KNW-04**: The knowledge service reads clinic, department and provider data only through new internal catalog export routes on Organization and Provider guarded by service-token audience and allowed-caller checks (401 without a token, 403 for other callers), and it has no client for the Patient service (enforced by a test).
- [x] **KNW-05**: The existing test suite stays green after the image swap and the new containers, including the Compose connection-budget test (updated together with its comment) and the Prometheus configuration test. *(Accepted 2026-12-08 as "no worse than baseline": no test fails that did not already fail at the start of Phase 4. The v1.0 e2e suite is still red at 54 ids because the Phase 3 Debezium slots are lost; tracked as a Phase 3 carry-over, owner decision "accept-baseline".)*

### Ingestion

- [x] **ING-01**: A deterministic, seeded generator produces synthetic clinic PDFs (service catalogue, clinic policies, provider bios, FAQs, appointment and billing/cancellation policy), including hard cases: a two-column page, a table spanning pages with a repeated header, a running header and footer, and an image-only page.
- [x] **ING-02**: PDFs are parsed with heading structure and tables preserved and page furniture stripped; a page that would need OCR fails the run loudly instead of ingesting empty text.
- [x] **ING-03**: Documents are chunked by type (a table row rewritten as a self-contained sentence, a whole policy clause, one FAQ question-and-answer pair) within a token budget with zero truncated chunks, and every chunk carries provenance (document id, page, section, clinic scope, audience, model, dimension, chunker version, content hash).
- [x] **ING-04**: Operational data (clinics, departments, providers with specialties, availability templates) is rendered into one self-contained text record per entity from the export routes; no appointment records, slot rows or patient-linked fields are embedded.
- [x] **ING-05**: Ingestion is idempotent and recoverable: re-running unchanged input writes nothing, changed input replaces only the changed chunks, and a failed or killed run leaves the previous generation fully visible (generation swap in one transaction); runs are Temporal workflows with per-document status.
- [x] **ING-06**: A PHI canary test proves no patient identifier can reach the vector store or the logs, and ingestion logs carry ids, hashes and counts only.

### Freshness (Part B: "when operational data is updated, it should be chunked, embedded and become searchable")

- [x] **FRESH-01**: A scheduled catalog sync re-renders clinic, department and provider records, compares content hashes, re-embeds only what changed, and removes or hides entities that were deactivated.
- [x] **FRESH-02**: A `knowledge-consumer` handles `provider.schedule_changed` events idempotently (processed-event claim in the same transaction, dead-letter topic for poison messages), so a change to an availability template reaches the search index within a documented delay without one embed call per event.

### Retrieval

- [x] **RET-01**: `POST /api/knowledge/search` returns the top-k chunks with scores and citations (document, page or section) and never the embedding vectors, and the query text is not logged or traced.
- [x] **RET-02**: Role visibility (public, staff, admin) and clinic scope come from the token and are applied in the same SQL statement as the vector search; negative tests across the four roles and two clinics prove there is no cross-clinic or above-role leakage, and a request for another clinic returns 403.
- [x] **RET-03**: A filtered search returns k results whenever k matching chunks exist (iterative HNSW scan set per transaction), and an `EXPLAIN` test shows the index path with sequential scans disabled.
- [x] **RET-04**: A hand-written golden-query set (paraphrase, exact-term, cross-document, out-of-scope and filtered buckets) is scored with hit@1/3/5 and MRR against keyword and random baselines; it runs from a CLI and as a non-skippable pytest, a random embedder fails the quality bar, and an abstain threshold is calibrated.
- [x] **RET-05**: Search bounds the request body and query length and answers 503 when the embedder is unavailable, rather than returning empty results.
- [x] **RET-06**: Quantified retrieval NFRs are defined with justification and single-sourced (for example search p95 and p99 latency, golden-set hit@k and MRR thresholds, ingest throughput, freshness delay), and each is measured on the real stack and recorded as met or not met, stated plainly like the Part A NFRs.
- [x] **RET-07**: Search is also exposed as a `langchain-core` `BaseRetriever` adapter over the same scoped retrieval code, so the Week 5 LangGraph assistant can use it; retrieval itself stays on our own SQL and pgvector code.
- [x] **RET-08**: One end-to-end test on the real Compose stack ingests the synthetic corpus and returns a cited, correctly scoped answer through the gateway for a staff user and for a public user.

### Observability

- [x] **KOBS-01**: Prometheus scrapes the knowledge API and worker and the embedder; metrics cover search latency by stage, top-score distribution, empty-result rate, ingest stage time, dirty-queue backlog and index freshness, and embedder latency; spans carry counts and ids only, so a failure in the retrieval pipeline can be diagnosed.
- [x] **KOBS-02**: A provisioned Grafana dashboard shows those metrics.

### Documentation

- [x] **KDOC-01**: `docs/architecture.md`, the README and the ERD describe the knowledge service, its data flow, event flow and RBAC model, with a decision record that justifies each stack choice against the defined stack (pgvector as the Vector DB, local embedding model, our own retrieval code with a LangChain adapter now and LangGraph plus the LLM provider in Week 5), Temporal over Celery, the separate embedder, de-identification and the appointment interpretation, availability as templates, SQL-level authorization, and the sync-plus-event freshness design, with assumptions and tradeoffs.
- [x] **KDOC-02**: The Architecture & Decision dashboard records the Part B decisions, and a runbook explains how to re-embed on a model change and how to roll back.
- [x] **KDOC-03**: A Part B PRD section lists the AI use cases, functional and non-functional requirements, delivery milestones and feature traceability (each requirement mapped to code and tests), as the Part B document lists it among the expected outcomes.

### Week 5: Assistant and Streaming (Part B)

- [x] **ASST-01**: An authenticated user asks a question at `POST /api/assistant/chat` through the gateway and receives the answer as a Server-Sent Events stream (token events, then a final event with citations and usage); a 401 without a token, and a mid-stream provider failure ends the stream with an error event instead of hanging.
- [x] **ASST-02**: Answers are grounded in the Phase 6 scoped retriever: every factual claim carries a citation to a returned chunk, role and clinic scope come from the token (no cross-clinic or above-role content reaches the prompt), and an off-topic or unanswerable question gets a refusal that says so instead of an invented answer.
- [x] **ASST-03**: The LLM sits behind a provider interface with an Anthropic implementation and a deterministic fake for tests; the key comes from the environment only, calls have a timeout, retry and concurrency cap, and a slow or failing provider never blocks other services (own pool, bounded queue).
- [x] **ASST-04**: Vague or incomplete questions get one clarifying question; multi-turn context is bounded (turn and token caps) and scoped to the caller.
- [x] **ASST-05**: Prompt-injection and PHI hygiene: input length bounds, retrieved text is delimited as data and cannot change instructions, no medical diagnosis or advice (a fixed disclaimer and refusal path), user text and model output are not logged or traced, and a canary test proves injected chunk text cannot exfiltrate another clinic's content.
- [ ] **BOOK-01**: Booking guidance answers "show available appointments this week" and "what preparation do I need" from live read-only availability (slot calls made with the caller's own token at answer time) plus provider and catalog records retrieved through the caller-scoped index, with corpus citations (the assistant holds no service secret, so Part A's admin-only and service-token catalog routes are not called; owner decision 2026-12-15); the guidance names the existing booking endpoint and steps.
- [ ] **BOOK-02**: The assistant never creates booking, hold or appointment state: a test fails if any assistant or guidance code path makes a non-GET call to a scheduling, patient or visit route. Part A's idempotent on-demand slot generation behind `GET /api/slots` is accepted (owner decision 2026-12-15).
- [ ] **COMM-01**: Staff can generate reminder, follow-up guidance, FAQ-response and service-recommendation drafts from templates plus retrieved facts; drafts are returned for review and never sent automatically.
- [ ] **COMM-02**: Generated communications are PHI-minimised (no patient identifiers beyond an opaque reference), role-gated to staff and admin, and pass a PHI canary test on the output.
- [ ] **COMM-03**: Front desk or admin (the roles the analytics service serves; owner decision 2026-12-15) can generate a daily appointment summary and a clinic-level utilisation report from existing analytics aggregates (the analytics service has no department dimension; the report states that limitation; owner decision 2026-12-15), delivered as a stream, with no row-level patient data in the prompt.
- [ ] **AIOBS-01**: Prometheus metrics cover time to first token, total latency, tokens in and out, refusals, citation rate, provider errors and timeouts, questions asked and answered, communications generated, and booking conversions after an AI interaction.
- [ ] **AIOBS-02**: Spans carry counts and ids only and connect the gateway, retrieval, provider call and stream, so a failure in any of them can be located; no prompt or answer text is recorded.
- [ ] **AIOBS-03**: A provisioned Grafana dashboard shows the AI metrics, and alert-style thresholds for provider error rate and time to first token are defined.
- [ ] **AIDOC-01**: The Part B PRD, architecture docs, decision record and the Architecture and Decision dashboard cover Week 5 (assistant graph, provider choice, streaming design, guardrails, tradeoffs) with a traceability row for every Week 5 requirement.
- [ ] **AIE2E-01**: One real-stack end-to-end run at the end of the milestone covers the assistant stream, booking guidance, a draft, and the carried-over Phase 7 freshness gate; failures are recorded against the baseline.

## Future Requirements

Deferred, tracked, not in this roadmap.

### Retrieval extras

- **RET-09**: Hybrid search (tsvector + vector fused by reciprocal rank fusion) with a vector-only vs hybrid comparison on the golden set.
- **RET-10**: An optional explain mode returning per-result score and stage detail.

### Later weeks (Week 5 and beyond)

- **AST-10**: Persistent conversation history and campaign scheduling (beyond the bounded session context in ASST-04).

## Out of Scope

| Feature | Reason |
|---------|--------|
| Embedding appointment records, slot state, or any Patient-service data | PHI risk; live availability belongs to an API call at answer time (Week 5) |
| A separate vector database | pgvector in the existing Postgres is sufficient at this scale and avoids another service |
| Hosted embedding APIs | Sends text off the machine; the local model keeps the PHI story simple |
| OCR, LLM chunking, rerankers | Cost and complexity beyond Week 4; image-only pages fail loudly instead |
| Admin PDF upload endpoint | Week 4 ingests seeded documents from the CLI; upload adds an attack surface |
| LLM provider calls and LangGraph agents | Now in scope as Phases 10-12 (ASST, BOOK, COMM, AIOBS); Week 4 had no generation step |
| NFR-01..06/08 closure and the v1.0 security residuals | Carried forward from v1.0 as known gaps (Phases 3.1 and 3.2 were not executed) |

## Traceability

Which phases cover which requirements. Updated during roadmap creation.

| Requirement | Phase | Status |
|-------------|-------|--------|
| KNW-01 | Phase 4 | Complete |
| KNW-02 | Phase 4 | Complete |
| KNW-03 | Phase 4 | Complete |
| KNW-04 | Phase 4 | Complete |
| KNW-05 | Phase 4 | Complete |
| ING-01 | Phase 5 | Complete |
| ING-02 | Phase 5 | Complete |
| ING-03 | Phase 5 | Complete |
| ING-04 | Phase 5 | Complete |
| ING-05 | Phase 5 | Complete |
| ING-06 | Phase 5 | Complete |
| RET-01 | Phase 6 | Complete |
| RET-02 | Phase 6 | Complete |
| RET-03 | Phase 6 | Complete |
| RET-04 | Phase 6 | Complete |
| RET-05 | Phase 6 | Complete |
| RET-07 | Phase 6 | Complete |
| FRESH-01 | Phase 7 | Complete |
| FRESH-02 | Phase 7 | Complete |
| KOBS-01 | Phase 8 | Complete, with a gap: see note below (diagnosability drills not shown) |
| KOBS-02 | Phase 8 | Complete: the owner checked the rendered Grafana dashboard, recorded in 08-VERIFICATION.md (2026-12-14); see the note below for the open drills gap of KOBS-01 |
| RET-06 | Phase 8 | Complete |
| RET-08 | Phase 8 | Complete |
| KDOC-01 | Phase 9 | Complete: verified in 09-VERIFICATION.md (2026-12-14); planner resolutions OD-9-2, OD-9-3, OD-9-5 were accepted by the owner on 2026-12-14 |
| KDOC-02 | Phase 9 | Complete, with an accepted deviation: runbook and dashboard delivered and the owner approved the dashboard visual check; the rollback half of ROADMAP criterion 2 is a known deviation (OD-9-1) that the owner accepted on 2026-12-14. No re-activation tool exists and the runbook was not rehearsed live; the ROADMAP text is unchanged |
| KDOC-03 | Phase 9 | Complete: verified in 09-VERIFICATION.md (2026-12-14); 26 mapped rows, every path exists; planner resolution OD-9-2 (PRD location and gate) and OD-9-5 were accepted by the owner on 2026-12-14 |
| ASST-01 | Phase 10 | Complete |
| ASST-02 | Phase 10 | Complete |
| ASST-03 | Phase 10 | Complete |
| ASST-04 | Phase 10 | Complete |
| ASST-05 | Phase 10 | Complete |
| BOOK-01 | Phase 11 | Pending |
| BOOK-02 | Phase 11 | Pending |
| COMM-01 | Phase 11 | Pending |
| COMM-02 | Phase 11 | Pending |
| COMM-03 | Phase 11 | Pending |
| AIOBS-01 | Phase 12 | Pending |
| AIOBS-02 | Phase 12 | Pending |
| AIOBS-03 | Phase 12 | Pending |
| AIDOC-01 | Phase 12 | Pending |
| AIE2E-01 | Phase 12 | Pending |

**Coverage:**

- v2.0 requirements: 41 total (26 Week 4, 15 Week 5)
- Mapped to phases: 41
- Unmapped: 0

The Part B PRD, with code-and-test traceability for every v2.0 requirement, is `docs/part-b-prd.md`.

Notes on placement: the golden-query set behind RET-04 is written in Phase 5 alongside the corpus and scored in Phase 6. KOBS-01 metrics are added as each component lands (Phases 4-7) and completed and verified in Phase 8. RET-06 and RET-08 sit in Phase 8 so that search, ingestion and freshness all exist to be measured.

**Phase 8 close-out note (plan 08-09, 2026-12-14).** KOBS-01 and KOBS-02 stay ticked because their stated content is met on the live stack: four knowledge jobs up, the listed metric families present, spans carrying counts and ids only, one connected 21-span trace, and a provisioned dashboard whose 19 panels all returned data (`08-LIVE-PROOF.json`). One gap is open and is NOT closed by that tick: (1) roadmap criterion 2, that an embedder outage or a slow search stage can be traced to its stage from the dashboard and the trace, is **not shown**: the owner declined the drills in plan 08-08 (`08-DRILLS.json`); (2) the human check of the rendered dashboard is closed: the owner checked the rendered Grafana dashboard and found it visible and showing data, recorded in `08-VERIFICATION.md` (`owner_resolutions`, 2026-12-14). RET-06 is complete as defined (each NFR is measured and recorded met or not met): KNFR-01 and KNFR-03 are met, KNFR-02 and KNFR-04 are **not met** (`08-NFR-MEASUREMENTS.json`). RET-08 passed on one live run (`08-RET08-RUN.json`).

---
*Requirements defined: 2026-12-06*
*Last updated: 2026-12-06 after roadmap creation (traceability filled: 26 of 26 requirements mapped to Phases 4-9)*
