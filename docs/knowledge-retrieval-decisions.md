# Knowledge retrieval: decision record (Part B, Phase 4 to Phase 9)

This is the one decision record for Part B (the knowledge service). It opens with the nine stack choices of Phases 4 to 7 (PB-1 to PB-9), each judged against the defined stack; the Phase 6, Phase 7 and Phase 8 parts below are unchanged except where a part says so, and the Phase 9 part at the end records the documentation phase's own decisions and corrections.

Scoped semantic search over the knowledge store (RET-01 to RET-05, RET-07). This file records the
decisions taken in Phase 6 with the numbers that justify them. Every number names its source:
**run** is the real-model evaluation of plan 06-09 on 2026-12-13 (`python -m services.knowledge.evaluate
--format json --live-diagnostic`, inside the `knowledge` container, embedder service, model
`sentence-transformers/all-MiniLM-L6-v2`, revision `d13954661f83248295ba75c1ed411eef3b7b936e`); **preview** is the
research spike of 2026-12-11 (a throwaway probe, not the shipped pipeline, so its values differ slightly from the run);
**06-NN** is a plan summary. The document names golden queries by id only and quotes no query text.

All data is synthetic. Nothing here is claimed as production-hardened.

## Part B stack decisions (PB-1 to PB-9)

These nine choices were made in Phases 4 to 7 and are compiled here with their reasons, so a reviewer can read the whole stack argument in one place. This part copies reasons that already exist in `.planning/PROJECT.md` (Key Decisions), the Phase 4 and 5 context files, `.planning/research/` and the Phase 6 and 7 parts of this record; it does not add new ones. "Decided by" names the owner answer or planner resolution as the source records it. A planner resolution with no owner answer on record reads "pending owner acceptance". No control is claimed as implemented here and no compliance standard is assessed; all data is synthetic.

**The defined stack they are judged against.** The project's mandated stack is Python, FastAPI, PostgreSQL, a NoSQL database, Redis, Celery with RabbitMQ, Kafka with Schema Registry, Temporal, Docker Compose, and Prometheus, Grafana, Jaeger and OpenTelemetry for observability; deviations must be justified (`.claude/CLAUDE.md`, Constraints). The Part B problem statement (`docs/smarthealth_part_b.md`, Tech Stack) names LangGraph and LangChain, an LLM provider and a Vector DB. This milestone is Week 4: data preparation and retrieval. LangGraph and the LLM provider are Week 5 and are not built here (REQUIREMENTS.md, Out of Scope).

| ID | Decision | Outcome | Decided by |
|----|----------|---------|------------|
| PB-1 | Vector store | pgvector inside the existing Postgres, in its own `knowledge_db` | planner under delegation (Phase 4 D-03), pending owner acceptance |
| PB-2 | Embedding model | Local `all-MiniLM-L6-v2`, 384 dimensions, after a measured comparison with `bge-small-en-v1.5` | owner (Phase 4 owner decision 3, 2026-12-07) |
| PB-3 | Retrieval code | Own SQL and pgvector retrieval, with a `langchain-core` retriever adapter now; LangGraph and the LLM provider in Week 5 | owner approved the package pin (06-02, 2026-12-12); the shape is the planner's (OD-4) |
| PB-4 | Orchestration | Temporal for ingestion and sync, Celery not used for them | planner (research, ROADMAP notes), pending owner acceptance |
| PB-5 | Embedder topology | A separate, memory-capped embedder container | owner confirmed (04-09, `04-TOPOLOGY.json`) |
| PB-6 | De-identification and appointments | Appointment policy and vocabulary only; no appointment rows, slot state or Patient-service data | recorded at v2.0 start, pending owner acceptance |
| PB-7 | Availability | Weekly availability templates rendered as sentences, never slot rows | planner (Phase 5 D-19), pending owner acceptance |
| PB-8 | Authorization | Role and clinic predicates in the same SQL statement as the vector ordering | planner (OD-2), with an owner amendment of 2026-12-12 |
| PB-9 | Freshness | A scheduled sync plus a Kafka change signal; content re-read from the export routes | planner (Phase 7), except retention (owner, OD-7-1); the rest pending owner acceptance |

### PB-1 pgvector as the vector store

**Decision:** Store vectors in pgvector, inside the existing Postgres server, in a new database `knowledge_db` that only the knowledge service writes. Only the `postgres` service image moved, to `pgvector/pgvector:0.8.7-pg15-trixie`, on the existing volume (same major version and Debian base, so no collation or libc change). The vector column is 384-dimensional with an HNSW index.

**Defined stack:** PostgreSQL is already the system of record, and the Part B statement asks for "a Vector DB" without naming one. pgvector satisfies it with a service the stack already runs and the project already backs up.

**Alternatives considered:** MongoDB vector search (the NoSQL store is mandated, but it holds audit and log documents and has no SQL predicate to put in the same statement as the ordering); a separate vector database or a hosted vector service (another service to run, secure and back up, and a hosted one sends text off the machine; REQUIREMENTS.md lists "A separate vector database" as out of scope).

**Why this:** One fewer service. The role and clinic predicate sits in the same SQL statement as the vector ordering (see PB-8). Backups, roles and the Compose bootstrap are reused. The scale is small (about 38,000 chunks on the live index at the Phase 8 measurement), so pgvector is sufficient.

**Assumptions:** The corpus stays in the tens of thousands of chunks, the knowledge service stays within its share of the Postgres connection budget (pool 3 plus 2 overflow per worker, two workers; 251 of 297 connections in the Compose worst case, derived by a test), and the existing Postgres host can carry the extra index memory.

**Tradeoffs and costs:** The image swap was a blocking, costly-to-reverse change: it needed a full logical backup of every database and a cold volume tarball first, and its rollback is two steps (previous tag, then dump restore). The knowledge service shares the Postgres server, so a heavy sync round competes with other services for the same host. HNSW recall on the live store was below the golden floors (KNFR-02 not met in Phase 8); the cause is unproven and the exact-scan or REINDEX decision is still open.

**Evidence:** `infra/postgres-init/create-service-databases.sh`, `infra/docker-compose.yml`, `services/knowledge/repository/models.py`, `tests/infra/test_pgvector_bootstrap.py`, `tests/knowledge/test_compose_knowledge.py`, `scripts/pg_backup.sh`; PROJECT.md rows "Postgres image for pgvector (Phase 4, D-03)" and "Knowledge connection pools".

**Decided by:** planner under the owner's delegation of the Phase 4 discussion (D-03); no separate owner acceptance is quoted in a plan summary, so pending owner acceptance.

**Open or unverified:** Live HNSW recall (about 0.614 overlap with an exact scan in Phase 7) and the choice between exact mode, a REINDEX and a recall gate are open owner decisions. A `knowledge_db`-only restore from backup was not exercised; Phase 4 tested the backup tooling for the image swap.

### PB-2 Local embedding model

**Decision:** Embed locally with `sentence-transformers/all-MiniLM-L6-v2` (384 dimensions), served by the embedder service. The first choice, `bge-small-en-v1.5`, was replaced after the Phase 4 measurement.

**Defined stack:** The Part B statement asks for an LLM provider, but retrieval needs embeddings, not generation. A local model keeps the text on the machine; REQUIREMENTS.md lists "Hosted embedding APIs" as out of scope for that reason.

**Alternatives considered:** `bge-small-en-v1.5` (14.80 chunks per second at the container limits, 1.3 percent under the 15 threshold, peak RSS 298.6 MiB, hit@1 17); `bge-base` (the research sample showed the same quality at about four times the cost); hosted embedding APIs (text leaves the machine).

**Why this:** Measured on this machine at the embedder container's limits (768 MiB, 2 CPUs, no network, three runs, medians; `04-EMBEDDER-BENCH.json`): MiniLM 25.54 chunks per second, p95 3.78 ms, peak RSS 346.5 MiB, passing every threshold, hit@1 18 against 17. The owner accepted the computed outcome.

**Assumptions:** Quality on the research sample (20 queries over 22 chunks) carries over to the synthetic corpus, which the Phase 6 golden set later supported on a clean store; both candidates are 384-dimensional, so the swap before Phase 5 stored vectors needed no schema change.

**Tradeoffs and costs:** The 256-token window. Chunks are capped near 200 tokens to fit, which limits how much context one chunk can carry. A model change after vectors are stored is a full re-embed (the model is part of every content hash), and during the re-embed the index holds a mixed-vector window: some sources hold new-model vectors while others still hold old-model vectors, and search does not filter by model. The re-embed and its revert are in the runbook. The dimension (384) is fixed by a check constraint and the column type, so a model with another dimension needs a migration. The Dockerfile default model differs from the shipped one: the embedder `Dockerfile` argument default and the `services/embedder/config.py` default still read `bge-small-en-v1.5`, and MiniLM is set by the Compose build arguments; a reader of the code defaults alone gets the wrong model.

**Evidence:** `libs/embedding.py`, `services/embedder/config.py`, `services/embedder/Dockerfile`, `infra/docker-compose.yml`, `scripts/embedder_bench.py`, `tests/embedder/test_bench.py`, `data/golden/relevance_bar.json`, `tests/knowledge/relevance/test_bar_pins.py`; `04-EMBEDDER-BENCH.json`.

**Decided by:** owner (Phase 4 owner decision 3, 2026-12-07: the owner accepted the computed switch-minilm outcome of the D-07 rule).

**Open or unverified:** No full model-change re-embed has been run on the live stack; the roughly 696 s duration is derived from the measured throughput, not observed. A different dimension is a one-way door with no tooling and no test.

### PB-3 Own retrieval code with a LangChain adapter

**Decision:** The search path is the project's own SQL and pgvector code. A `ScopedKnowledgeRetriever` wraps the same search service as the API and implements the `langchain-core` retriever interface, so Week 5 can plug retrieval into LangGraph without a rewrite. LangGraph, the agents and the LLM provider are Week 5.

**Defined stack:** The Part B statement names LangGraph and LangChain. The adapter uses LangChain where it is needed (the retriever contract); the retrieval itself is not built on LangChain.

**Alternatives considered:** LangChain or LlamaIndex end to end (one framework for parsing, chunking, storing and retrieving).

**Why this:** The scope rule has to run in the same SQL statement as the vector ordering, with fail-closed handling of the claims and a no-query-text-logging rule. Own code makes those properties directly testable (PB-8). Research recommended no LangChain or LlamaIndex for ingestion and storage.

**Assumptions:** The Week 5 assistant needs a retriever interface and a principal, not framework-owned storage.

**Tradeoffs and costs:** More own code to maintain than a framework would need. `langchain-core` 1.9.4 lives in a separate `retriever` extra with a 13-package dependency tree that was approved per package, installed in the host environment only; no service image installs it yet. The adapter is async only and refuses to run when a LangChain or LangSmith tracing variable is set, because a tracing callback would receive the query text.

**Evidence:** `services/knowledge/retriever.py`, `tests/knowledge/search/test_retriever_adapter.py`, `services/knowledge/search/repository.py`; section 9 of this record (OD-4).

**Decided by:** owner approved the package pin and tree per package at the 06-02 gate on 2026-12-12; the own-code-plus-adapter shape is the planner's (OD-4) with no separate acceptance quoted, so that part is pending owner acceptance.

**Open or unverified:** The adapter has not been exercised inside a LangGraph graph or with an LLM provider; that is Week 5.

### PB-4 Temporal over Celery for ingestion and sync

**Decision:** Ingestion and catalog sync run as Temporal workflows on the `knowledge-tq` task queue in a `knowledge-worker` service. One `ingest-corpus` run fans out child workflows per document and per catalog entity type; every sync round is such a child, so there is one catalog writer. Two Temporal Schedules drive the sync.

**Defined stack:** Temporal and Celery are both mandated. The project's rule is Temporal for durable multi-step work and Celery for discrete background jobs such as notification sends.

**Alternatives considered:** Celery chains with a beat schedule for ingestion and sync.

**Why this:** Durable per-document status, recovery after a worker kill (a staged generation is not lost and an activity retry cannot duplicate rows), Schedules with an overlap policy, deterministic workflow ids that stop two runs of the same id overlapping, and visibility in the Temporal UI. Research found "Temporal only" the safer choice over mixing both for one pipeline.

**Assumptions:** The Temporal history stays small because chunk text and vectors never travel through it; activities exchange ids, hashes and counts, and data is handed over through staged rows.

**Tradeoffs and costs:** One more worker service to run. The drain Schedule starts about 2,880 idle executions a day by its interval, which is history volume that has not been measured (P8.5 item 11).

**Evidence:** `services/knowledge/workflows/ingest.py`, `services/knowledge/workflows/sync.py`, `services/knowledge/schedules.py`, `tests/knowledge/ingest/test_kill_recovery.py`, `tests/knowledge/sync/test_single_writer.py`.

**Decided by:** planner (research summary conflict table, ROADMAP cross-cutting notes, Phase 5 D-27 to D-30), pending owner acceptance.

**Open or unverified:** Temporal history volume from idle drain rounds, and why the recorded drain count is below what the interval implies, were not examined.

### PB-5 Separate memory-capped embedder

**Decision:** The embedder runs as its own container with a hard memory limit, reached over the Compose network only, with no published host port. The knowledge service calls it over HTTP and returns 503 when it is down.

**Defined stack:** The mandated stack runs every service as a container under Docker Compose with its own Prometheus job; a separate embedder fits that shape and gets its own `embedder_embed_seconds` metric.

**Alternatives considered:** Embedding inside the knowledge process or image with one worker (the D-08 fallback, planned as 04-10 and not built).

**Why this:** The topology rule of Phase 4 D-08 chose a separate container if the Docker VM stayed at or under the band at idle. The projection before deployment was 72.9 percent against 58.2 percent idle, within the 83 percent band, and the owner confirmed it at 04-09. Realized after deployment: 61.16 percent of the VM with 30 containers idle, 11.74 points under the projection (informational, not re-decided). A separate process also keeps the model's memory out of the API workers.

**Assumptions:** The host keeps its memory headroom; the embedder's network hop is small beside the model time (MiniLM p95 3.78 ms at the container limits).

**Tradeoffs and costs:** One more container and a network hop on the search path. When the embedder is down, search is unavailable (503), not degraded. The in-process fallback was not built, so there is no second path.

**Evidence:** `services/embedder/app.py`, `services/knowledge/embedder_client.py`, `tests/embedder/test_compose_limits.py`, `infra/docker-compose.yml`; `04-D08-PROJECTION.json`, `04-TOPOLOGY.json`.

**Decided by:** owner confirmed the topology at 04-09 (`04-TOPOLOGY.json`); the rule and projection method are the planner's (D-08, amended by owner decision 3).

**Open or unverified:** The outage and slow-stage drills of Phase 8 were not run (owner no-go), so the behaviour with the embedder down is covered by unit tests and by design, not by a live drill.

### PB-6 De-identification and the appointment interpretation

**Decision:** The knowledge service embeds appointment policy and vocabulary (statuses, the check-in window, the no-show grace, cancellation rules) from documents only. It holds no appointment rows, no slot state and no Patient-service data, and it has no client for the Patient service. A PHI guard and a canary test keep patient-shaped strings out of the index.

**Defined stack:** The platform keeps PHI confined to the Patient service (Phase 1.1). The knowledge layer is built so it cannot reach it.

**Alternatives considered:** Embedding appointment rows, de-identified appointment aggregates, or slot rows.

**Why this:** Appointment and slot state is both PHI-adjacent and fast-moving. A vector copy of a slot can only be stale or wrong, and live availability belongs to an API call at answer time in Week 5. An allow-list of fields per entity type drops anything else, and a test builds records from a fixture with decoy patient, appointment and slot ids and asserts none reaches the output.

**Assumptions:** The Week 5 assistant will answer "is there a slot" by calling the scheduling API with the caller's own token, not from the index.

**Tradeoffs and costs:** The index cannot answer a question about a specific appointment or free slot. A rule-based PHI scrubber was deliberately not built (the allow-list and the canary cover the requirement; a scrubber is a later extra layer). The name-safety rule refuses some real names: 1,691 catalog entities fail it and are not indexed (P8.5 item 8).

**Evidence:** `services/knowledge/phi_guard.py`, `services/knowledge/records/renderers.py`, `tests/knowledge/ingest/test_phi_canary.py`, `tests/knowledge/test_no_patient_client.py`, `tests/knowledge/test_phi_guard.py`.

**Decided by:** recorded at the start of v2.0 (STATE.md decision list and REQUIREMENTS.md Out of Scope); the research summary left appointment aggregates to an owner decision, and no owner answer is quoted in a plan summary, so pending owner acceptance.

**Open or unverified:** This is design intent on synthetic data only and has not been assessed against HIPAA or ISO/IEC 27001:2022 Annex A; any mapping is for the control owner to verify against the official text.

### PB-7 Availability as templates

**Decision:** Provider availability is indexed as the weekly template ("Mondays 09:00 to 13:00, clinic local time", with the clinic's timezone from the Organization export), never as slot rows, dates or booked or free state. A separate Provider export route carries the templates.

**Defined stack:** Scheduling owns `ProviderSlot` and the conflict-prevention work (holds, reconcilers); the knowledge service must not hold a second copy of slot state.

**Alternatives considered:** Embedding open and booked slot rows ("find the next free slot semantically").

**Why this:** Slot state changes on every booking. A vector copy goes stale at once, and under a peak booking window it would trigger thousands of re-embeds. The template is stable, so it re-embeds only when a provider changes it.

**Assumptions:** Questions about when a provider usually works are answerable from the template; questions about a free slot go to the scheduling API in Week 5.

**Tradeoffs and costs:** No slot-level answer from retrieval. Creating a template emits no event (OD-7-4): the new template reaches the index through the full Schedule only, so it can take up to the scheduled bound (960 s by default) to appear. Provider was not changed to emit one.

**Evidence:** `services/knowledge/records/renderers.py`, `services/provider/api/internal.py`, `tests/knowledge/records/test_renderers.py`, `tests/provider/test_catalog_export.py`.

**Decided by:** planner (Phase 5 D-19 and D-20), pending owner acceptance; OD-7-4 is a planner resolution, pending owner acceptance.

**Open or unverified:** The Provider-outbox-to-Kafka leg was not verified while Debezium was down (OD-7-3), so how fast a template edit reaches the index through the event path is not shown.

### PB-8 SQL-level authorization

**Decision:** The caller's role and clinic come from the verified token, and the audience and clinic predicates are in the same SQL statement as the vector ordering, together with the active-generation join. Filtering is never done after the nearest-neighbour step.

**Defined stack:** Every service verifies the token itself against the cached JWKS (Phase 1.1). The knowledge service applies the four-role RBAC model (patient, provider, front desk, admin) inside the query.

**Alternatives considered:** Post-filtering the top results in application code.

**Why this:** A post-filter after an approximate search can return fewer than k rows or leak a row that was filtered late; with the predicate in the statement, a row a caller may not see is never selected. A malformed clinic claim fails closed (403) and is never read as "no clinic".

**Assumptions:** The role and clinic claims in the token are authoritative; roles outside the four known ones are denied.

**Tradeoffs and costs:** OD-2 is a clinic-unbound exception: a patient with no clinic claim sees public rows of every clinic, because two reviewed golden queries ask that way and expect clinic-specific public documents. Staff and admin rows never cross clinics for a non-admin. The filtered HNSW search needs iterative scan settings per transaction (`relaxed_order` and `ef_search` 40, set with `set_config`, materialized re-sort) and recall under a filter is limited (PB-1).

**Evidence:** `services/knowledge/scope.py`, `services/knowledge/search/repository.py`, `tests/knowledge/search/test_scope_matrix.py`, `tests/knowledge/test_scope.py`, `tests/knowledge/search/test_filtered_hnsw.py`; sections 4 and 6 of this record.

**Decided by:** planner (OD-2 table), with the owner amendment of 2026-12-12 that a malformed clinic claim fails closed; the clinic-unbound patient exception itself has no separate owner answer quoted, so it is pending owner acceptance.

**Open or unverified:** The matrix covers four roles by two clinics against seeded data; it is not a penetration test, and live ANN recall under a filter is below the golden floors.

### PB-9 Sync-plus-event freshness

**Decision:** Two Temporal Schedules (a drain round every 30 s and a full round every 900 s) keep the index in step with Organization and Provider data. The `knowledge-index` Kafka consumer only claims an event and marks a dirty row per provider; index text always comes from the owners' export routes, never from an event payload.

**Defined stack:** Kafka with Schema Registry carries id-only events (Phase 3); Temporal runs the rounds (PB-4). Delivery is at-least-once with an idempotent effect through a processed-event row in the same transaction.

**Alternatives considered:** Using the Kafka payload as the content; an event-only design with no scheduled sync.

**Why this:** Events carry ids and timestamps only and Clinic, Department and provider-profile edits emit none, so content has to be re-read from the owners. The scheduled full round also backstops lost or skipped events. The documented delays are 120 s on the event path and one full interval plus one round (960 s by default) on the scheduled path.

**Assumptions:** A provider-level change is small enough to rewrite that provider's rows, and a full re-walk of the exports every 900 s is affordable.

**Tradeoffs and costs:** Delta activation is deferred (OD-7-2): every changed provider rewrites its rows, with a measured carry-over of about 5 s per change-bearing round. Catalog retention is keep-0 (`RETIRED_KEEP` for the catalog is 0): a catalog rollback is a re-sync, not a re-activation, and rows superseded after the rollout are not recoverable. Template creation emits no event (OD-7-4). The consumer starts from `earliest` in code and `latest` with pinned offsets in Compose (OD-7-6). Every round re-walks all exports, and the idle drain Schedule's Temporal history was not measured.

**Evidence:** `services/knowledge/consumer.py`, `services/knowledge/schedules.py`, `services/knowledge/repository/generations.py`, `tests/knowledge/sync/test_catalog_sync.py`, `tests/knowledge/store/test_generations.py`, `tests/knowledge/consumer/test_consumer.py`; P7.1 to P7.7 of this record.

**Decided by:** owner for retention (OD-7-1, option b-and-c, 2026-12-13) and for skipping the one-time purge (07-08); planner for the rest (OD-7-2 to OD-7-8), pending owner acceptance.

**Open or unverified:** KNFR-04 is not met on the fixed cadence rule (68 ok full rounds in 24 h against 90, because the Schedule had run about 14.2 h); the event path (43.8 s) and the overlap case (13.8 s) are single samples inside 120 s; the 900 s scheduled wait was never observed end to end; the Debezium leg is unverified (OD-7-3); Phase 7 remains `human_needed`.

## 1. Decisions summary

| # | Decision | Outcome | Evidence |
|---|----------|---------|----------|
| 1 | RET-09 hybrid search (tsvector plus RRF) | **Defer, flagged for the owner**: the measured RRF gain is larger than the preview predicted, so the owner may want to revisit | section 2 |
| 2 | Live store pollution and OD-1 | Gate on an isolated clean eval store; exact-scan fallback; `KNOWLEDGE_SEARCH_MODE` switch; shipped default is `KNOWLEDGE_SEARCH_MODE=ann`; live data untouched | section 3 |
| 3 | Filtered HNSW (RET-03) | `relaxed_order` and `ef_search` 40 set per transaction with `set_config`, materialized re-sort, no index or migration change | section 4 |
| 4 | Chunk size tuning | No lever on this corpus; no change made | section 5 |
| 5 | Scope rule (OD-2, RET-02) | Table in section 6, with an explicit exception for clinic-unbound patients and a fail-closed rule for a malformed claim | section 6 |
| 6 | Abstain operating point (A6) | 0.55 on top-1 cosine similarity, advisory only; 7 of 7 out-of-scope queries below it, 8 of 36 in-scope queries also below it | section 7 |
| 7 | Request bounds (A2) | query 500 characters, k default 5 and maximum 20, body 8 KiB, embed timeout 2 s, one attempt | section 8 |
| 8 | Retriever adapter and tracing (OD-4) | `langchain-core` 1.9.4 in a separate `retriever` extra, async only, refuses to run with tracing variables set | section 9 |
| 9 | Real-model gate topology (OD-3) | CLI runs inside the `knowledge` container, pytest shells out with `docker compose exec -T`, fails rather than skips, no embedder host port | section 10 |

## 2. RET-09 hybrid search

The roadmap asked for the eval numbers to decide whether hybrid search is worth a later pass. `rrf_fuse` (k 60) exists only
inside the evaluation; the search API never calls it. Numbers from the **run**, clean eval store (262 chunks), 36 scored
queries (12 paraphrase, 8 exact-term, 8 cross-document, 8 filtered; 7 out-of-scope queries are held out). Each query is
2.8 points of an overall rate. "BM25" is the Python keyword baseline over the same scoped candidate set, with no stemming
and no stop words.

| Ranker | hit@1 | hit@3 | hit@5 | MRR |
|--------|-------|-------|-------|-----|
| Dense (shipped) | 0.6667 | 0.8889 | 0.9722 | 0.8003 |
| BM25 | 0.6944 | 0.7500 | 0.8611 | 0.7529 |
| RRF (dense + BM25) | 0.7500 | 0.9722 | 1.0000 | 0.8542 |
| Random (seed 20261211) | 0.1389 | 0.1944 | 0.2778 | 0.1944 |
| Exact scan (same as dense on this store) | 0.6667 | 0.8889 | 0.9722 | 0.8003 |

Per bucket, MRR (hit@1 in brackets):

| Bucket (n) | Dense | BM25 | RRF |
|------------|-------|------|-----|
| paraphrase (12) | 0.8917 (0.8333) | 0.5702 (0.5000) | 0.7500 (0.5833) |
| exact_term (8) | 0.8264 (0.7500) | 1.0000 (1.0000) | 1.0000 (1.0000) |
| cross_document (8) | 0.6250 (0.3750) | 0.6326 (0.5000) | 0.7812 (0.6250) |
| filtered (8) | 0.8125 (0.6250) | 0.9000 (0.8750) | 0.9375 (0.8750) |

Preview (research, for comparison only): dense hit@1/3/5 and MRR 0.69 / 0.94 / 0.97 / 0.828, RRF 0.78 / 0.92 / 0.97 / 0.864,
BM25 0.69 / 0.81 / 0.89 / 0.764.

**Decision: defer, and mark it for the owner.** The research recommendation (assumption A10) was "defer" because the RRF
gain was 0.036 MRR and paraphrase queries regressed. The run does not fully agree: the RRF gain is 0.054 MRR and 0.083 at
hit@3 (three queries), and RRF does not lose at hit@3 or hit@5 in the paraphrase bucket (hit@3 0.9167 to 1.0). What still
holds: paraphrase hit@1 falls from 0.8333 to 0.5833 (three queries: para-001, para-006 and para-008 move from rank 1 to
rank 2 or 3), and the one clear and unambiguous win is the exact-term bucket, where BM25 and RRF both reach 1.0
(exact-003 and exact-004 are dense misses at rank 2 and 9). Dense already clears the committed bar and beats BM25 on
MRR and hit@3, so no Phase 6 requirement needs hybrid. Deferring costs nothing against the requirements; adopting it
would add a tsvector column, an index and a fusion path to the search statement and a second set of scope tests.

Because the measured outcome is better than the preview for RRF, this is a recommendation, not a closed question. The
owner can reasonably choose to schedule it. **Revisit condition:** add a stemmed tsvector leg (the BM25 here has no
stemming, which probably understates a database full-text leg), re-run the same gate, and adopt hybrid only if the
paraphrase bucket does not regress at hit@1 while exact-term stays at 1.0. With n = 36 a one-query change is 2.8 points,
so a decision on a margin this small should not be treated as statistically firm.

## 3. Live store pollution and OD-1

**Finding (research, 2026-12-11).** The live `knowledge_db` holds 32,066 active chunks: 244 document chunks plus 31,822
catalog chunks, of which about 21,706 are test-fixture records ("Seed Clinic", "Pagination Invalid", "Analytics
Clinic"). On that index, preview HNSW search (relaxed, `ef_search` 40) scored MRR 0.617 against 0.828 for an exact scan,
and returned fewer than 10 rows for 2 of 43 queries. For some queries the graph neighbourhood is a closed cluster of
near-duplicates and the iterative scan stops early.

**Live diagnostic: the first result was invalid, the corrected one shows recall loss (06-REVIEW CR-01, fixed).** The
diagnostic originally reported `overlap_at_10_mean` 1.0, `ann_short_results` 0 and `fallback_needed` 0 and was recorded
here as "no recall loss observed". That figure was produced by a bug and is void. The runner ran the exact search and
then the "ann" search in the same transaction; the exact path turns index scans off with a transaction-local
`set_config`, the ann path never turns them back on, so the "ann" statement was an exact scan too and the overlap was
1.0 by construction. The same bug made the eval-store overlap (A27) vacuous. The runner now runs each mode in its own
transaction and gives the ann leg `enable_seqscan` and `enable_sort` off (transaction-local, diagnostic only; production
never sets them), because at a few hundred rows the planner otherwise prefers the `generation_id` index plus a sort,
which is again an exact scan. A regression test (`tests/knowledge/relevance/test_ann_diagnostic.py`) fails on the old
code and checks the planner state and that the plan uses `ix_chunks_embedding_hnsw` for every ann leg.

Corrected numbers (43 golden queries, 2026-12-13, `ef_search` 40, ANN without fallback versus exact; the live store now
holds 33,267 active catalog chunks and 244 active document chunks, and 31,822 retired catalog chunks that HNSW still
indexes):

| Measurement | overlap@10 mean | short results | fallback needed |
|---|---|---|---|
| Eval store, ann leg forced onto HNSW (262 chunks) | 1.0 (min 1.0) | 0 | n/a |
| Live store, transactions split, planner's own plan (single run, plan not recorded) | 0.9465 | 0 | 0 |
| Live store, ann leg forced onto HNSW (three runs) | 0.4465, 0.4488, 0.4488 | 1 | 1 |

So the research preview's recall loss is reproduced on the live store when the query goes through the HNSW graph: only
about 45 percent of the exact top 10 comes back on average, and one query returns a short result that the fallback
would repair. The first and third rows differ because the planner does not always pick the index for a scoped statement
on the live store; which statements it picks is not recorded, so how much of production traffic sees the 0.45 figure is
not measured. The eval-store row is now a real HNSW measurement but at 262 chunks the graph is close to exact, so it is a
weak guard and says nothing about the live store. The live figure is not gated by any test. No default was changed:
`KNOWLEDGE_SEARCH_MODE` stays `ann`, `relevance_bar.json`, the golden set and the calibrated threshold are untouched.
The decision to keep `ann` as the default, or to switch to `exact`, deserves the owner's re-evaluation in the light of
these numbers.

**Resolution taken (OD-1).**

- The relevance gate runs on an isolated clean eval store: a schema `eval_<hex>` built from the live store (13 manifest
  documents, 244 document chunks, plus 18 catalog chunks of the two corpus clinics; embeddings copied), dropped
  afterwards. Live data is never modified, deactivated or re-ingested; the live diagnostic is read only. 06-08 proved
  this with before and after snapshots of `public.chunks`, `generations` and `documents`.
- `scoped_search` falls back to an exact scan when the ANN statement returns fewer than k rows
  (`knowledge_search_fallback_total` counts it) and `KNOWLEDGE_SEARCH_MODE` switches the whole service between `ann` and
  `exact`.

**The shipped default is `KNOWLEDGE_SEARCH_MODE=ann`.** On the live store a search therefore returns k rows through the
HNSW graph whenever the graph yields k rows. The fallback repairs short answers only. A full answer can still have the
lower recall the research measured on the polluted index (06-05, A4). The relevance gate does not cover this, because it
runs on the clean eval store, where the graph and an exact scan agree (ANN-vs-exact overlap@10 mean 1.0 and minimum 1.0
with the ann leg forced onto HNSW; at 262 rows the graph is close to exact, so this says nothing about HNSW recall on
the live store, where the corrected diagnostic above measured about 0.45). An operator who needs exact recall on the live store, for example for a mentor demo, sets
`KNOWLEDGE_SEARCH_MODE=exact`; exact scans measured 18 to 102 ms at 32k rows (preview) against 2 to 70 ms for ANN.

**Options not taken (owner options for a later pass):** re-ingest the corpus with a corpus-clinics-only catalog scope
(removes the 21,706 fixture records from the index); deactivate the fixture clinics' catalog generations; default the
service to `exact`. None was done: OD-1 forbids modifying live data in this phase.

## 4. Filtered HNSW settings (RET-03)

`scoped_search` runs one statement. `hnsw.iterative_scan` is set to `relaxed_order` and `hnsw.ef_search` to 40 with
`set_config(name, value, true)`, so they revert at the end of the transaction and cannot leak through a pooled
connection (06-05 proves the settings are back at their prior values on the next use of the same backend). Relaxed order
can return rows slightly out of distance order, so the ANN select is wrapped in
`WITH hits AS MATERIALIZED (... ORDER BY c.embedding <=> CAST(:q AS vector) LIMIT :k) SELECT * FROM hits ORDER BY distance,
document_id, ordinal`; the preview found 0 of 43 out of order on the clean store and 1 of 43 on the live store without it.
Evidence pattern (06-05): 3,000 seeded unit vectors, 45 rows in scope for a patient of clinic A, `k` 10: `relaxed_order`
returns 10 rows, iterative scan off returns 1, and `EXPLAIN (FORMAT JSON)` lists `ix_chunks_embedding_hnsw`. The test
forces the index with `enable_seqscan` and `enable_sort` off, because on 3,000 rows the planner otherwise picks a
sequential scan and the proof would pass for the wrong reason; production never sets either. No index parameter (`m`,
`ef_construction`) and no btree on `(clinic_id, audience)` was changed (A3, A18): no migration in Phase 6. The preview
saw no benefit from `m` 32 and `ef_construction` 200 on the polluted index.

## 5. Chunk size

The roadmap asked to tune chunk size on the golden set. Document chunks are p50 39, p90 63 and at most 188 tokens, and
only 2 of 244 are above 150 (research, measured on the live store). Changing the chunker budget would change almost
nothing on this corpus, so there is no lever to tune against and no tuning change was made.

## 6. Scope rule (OD-2, RET-02)

Scope is derived only from the verified token (role and clinic claim) plus, at most, a requested clinic. The rule table,
evaluated in this order (`services/knowledge/scope.py`):

| Caller | Scope | Result |
|--------|-------|--------|
| role outside the four known roles | none | `ScopeDenied`, 403 |
| admin, no requested clinic | every audience, every clinic, whatever its clinic claim | allowed |
| admin, requested clinic X | admin audiences, clinic X plus network-wide rows | allowed |
| non-admin, clinic claim present but malformed | none | **403, fail closed** (owner amendment 2026-12-12) |
| non-admin with clinic C | role audiences, clinic C plus network-wide rows | allowed; requesting any other clinic is 403 |
| patient, claim absent | public rows across all clinics | allowed (exception below) |
| provider or front_desk, claim absent | network-wide rows only | allowed |
| non-admin, claim absent, requests a clinic | none | 403 |

Audiences per role: patient `public`; provider and front_desk `public`, `staff`; admin all three.

**OD-2 is an explicit exception to the RET-02 and ROADMAP success-criterion-2 wording "none from another clinic".** A
clinic-unbound patient (an absent clinic claim) sees public-audience rows of every clinic, because the reviewed golden
queries exact-007 and cross-003 ask as a patient with no clinic and expect clinic-specific (Riverside) public documents.
Staff and admin-audience rows never cross clinics for any non-admin. Every clinic-bound caller in the 4 roles by 2
clinics matrix (06-04) still sees nothing from another clinic, and admin is unrestricted by design. The malformed-claim
rule closes the other way: a claim that is present but unparseable is never read as "no clinic", so a broken token cannot
widen a clinic-bound caller to the unbound rows. Only an absent claim follows the unbound rows. 06-04 proves the oracle
with its own literal audience table, the 403s before embedding, and that every statement touching `chunks` carries the
audience, clinic and active-generation predicates.

## 7. Abstain operating point

`abstain` is advisory (A12): results are always returned and the response carries `abstain: true` when the top-1 cosine
similarity is below the threshold. The calibration rule (A6) is the lowest 0.01-grid value strictly above every
out-of-scope top-1.

Out-of-scope top-1 similarities (run): oos-006 0.2832, oos-004 0.3358, oos-003 0.4688, oos-005 0.4700, oos-002 0.4775,
oos-001 0.5304, oos-007 0.5447. The lowest in-scope top-1 is 0.3253 (exact-003). Sweep (run):

| Threshold | Out-of-scope abstain rate (of 7) | In-scope false-abstain rate (of 36) | Balanced accuracy |
|-----------|----------------------------------|-------------------------------------|-------------------|
| 0.30 | 0.1429 | 0.0000 | 0.5714 |
| 0.35 | 0.2857 | 0.0278 | 0.6290 |
| 0.40 | 0.2857 | 0.0556 | 0.6151 |
| 0.45 | 0.2857 | 0.0833 | 0.6012 |
| 0.50 | 0.7143 | 0.1389 | 0.7877 |
| **0.55** | **1.0000** | **0.2222** | **0.8889** |
| 0.60 | 1.0000 | 0.3889 | 0.8056 |

The calibrated threshold is **0.55**, equal to the research default, recorded in `data/golden/relevance_bar.json` with
the model, model revision, golden version and corpus manifest SHA-256 it was calibrated on. All 7 out-of-scope queries
fall below it, at the cost of 8 of 36 valid queries (0.2222) also falling below it. **Caveat (Pitfall 9, T-6-36):** the
threshold was fitted on the same 43 queries it is scored on, with only 7 out-of-scope ones, so it is a recorded
operating point, not a generalisation claim, and the false-abstain rate is high enough that a consumer should treat
`abstain` as a hint. `tests/knowledge/relevance/test_bar_pins.py` fails if the model, the manifest, the golden version or
the code default in `services/knowledge/config.py` drifts from the bar file.

## 8. Request bounds (A2)

| Bound | Value | Behaviour |
|-------|-------|-----------|
| query length | 500 characters | longer is 422; a query the embedder reports as truncated is 422 `query_too_long` (A13) |
| `k` | default 5, maximum 20 | outside the range is 422 |
| body | 8 KiB | declared or streamed oversize is 413 from the shared `BodyLimitMiddleware` (`libs/body_limit.py`, 06-06) |
| embed timeout | 2.0 s, one attempt | any embedder failure is 503 with `Retry-After`, never a 200 |

Validation errors carry only `loc`, `msg` and `type`; no response, log, span or metric carries the query text (06-07
canary over seven sinks).

## 9. Retriever adapter and tracing (OD-4)

`ScopedKnowledgeRetriever` (06-07) wraps the same `SearchService` the API uses, takes a `Principal` rather than a token,
and returns the same scoped results. `langchain-core` 1.9.4 lives in a separate `retriever` extra, installed in the host
virtual environment only; no service image installs it (the Week 5 assistant image will). The pin and the 13-package tree
were approved per package at the 06-02 gate on 2026-12-12. LangSmith tracing stays off: the adapter refuses to construct
and refuses every `ainvoke` when `LANGSMITH_TRACING`, `LANGSMITH_TRACING_V2`, `LANGCHAIN_TRACING_V2` or
`LANGCHAIN_TRACING` is truthy; no Compose service or `.env.example` sets a LangChain or LangSmith variable (static test).
It is async only (A21), converts bounds errors into a fixed message with no cause (A22), and an explicit callback handler
would still receive the query by framework design, which is why the default configuration has none.

## 10. Real-model gate topology (OD-3)

The embedder container publishes no host port, and the compose tests assert that. The real-model gate therefore runs where
the embedder is reachable: `python -m services.knowledge.evaluate --format json --live-diagnostic` inside the `knowledge`
container, started by `tests/knowledge/relevance/test_real_model_bar.py` with `docker compose -f infra/docker-compose.yml
exec -T knowledge ...`. The test has no marker and no skip; a missing Docker, a stopped stack, stdout that is not exactly
one JSON line, or a stale image (the report's `bar_sha256` differs from the working tree's bar file, which names the
rebuild command) fails the test (T-6-35, T-6-37). The CLI exits 0 when the bar passes, 1 when it fails, 2 for a store
precondition or golden pin failure, 3 for an unavailable embedder. Run result on 2026-12-13: exit 0, dense hit@3 0.8889
against the 0.85 floor, hit@5 0.9722 against 0.90, MRR 0.8003 against 0.75, dense above BM25 on MRR and hit@3, and above
random on every metric; broken controls (06-08) fail the same bar: hash embedder dense MRR 0.1519, constant embedder 0.0418.
The bar floors were chosen before the run (A5) and were not changed, and the golden set was not edited (D-36).

## 11. Assumptions with final values

| # | Assumption | Final value |
|---|------------|-------------|
| A1 | scope for callers without a clinic claim | OD-2 table in section 6, amended 2026-12-12 |
| A2 | request bounds | section 8 |
| A3 | `ef_search` and iterative scan | 40, `relaxed_order`, no index parameter change |
| A4 | fallback and mode switch | fallback on `len(rows) < k` in `ann` mode; `KNOWLEDGE_SEARCH_MODE` `ann` (default) or `exact` |
| A5 | quality floors | hit@3 0.85, hit@5 0.90, MRR 0.75, dense at least BM25 on MRR and hit@3; unchanged |
| A6 | abstain threshold | 0.55, calibrated on the real model; false-abstain rate 0.2222 recorded |
| A7 | `retriever` extra | separate extra, in no image |
| A8 | `langchain-core` pin | 1.9.4, owner approved |
| A9 | gate location | inside the `knowledge` container, via `docker compose exec -T` |
| A10 | RET-09 | defer, flagged for the owner (section 2) |
| A11 | eval store | 244 document chunks plus 18 catalog chunks of the two corpus clinics |
| A12 | abstain is advisory | unchanged; results are always returned |
| A13 | truncated query | 422 `query_too_long` |
| A14 | query vector binding | text parameter cast in SQL; the API import graph never imports pgvector |
| A15 | response fields | no clinic id and no audience |
| A16 | rank depth | 10; no relevant item in the top 10 scores 0 |
| A17 | fallback trigger | `len(rows) < k` in `ann` mode only |
| A18 | btree on clinic and audience | not added; no migration |
| A19 | body cap scope | whole knowledge app |
| A20 | middleware limit | read per request |
| A21 | retriever sync call | raises `NotImplementedError` |
| A22 | retriever bounds errors | fixed message, no cause |
| A23 | corpus clinic ids | one UUID per manifest clinic slug or the precondition fails |
| A24 | golden role and clinic | the token claims of a `Principal`, never a requested clinic |
| A25 | random baseline seed and RRF | seed 20261211, RRF k 60, evaluation only |
| A26 | CLI exit codes | 0 passed, 1 bar failed, 2 store or pin, 3 embedder |
| A27 | ANN vs exact on the eval store | mean overlap at least 0.95, minimum at least 0.8; run 1.0 and 1.0 (valid only after the CR-01 fix: before it the ann leg was an exact scan; at 262 chunks it is a weak guard) |
| A28 | image rebuilds | one image at a time (see the build note in the 06-09 summary) |
| A29, A30 | baseline and Semgrep configuration | owned by 06-10 |

---

## Phase 7: index freshness

Phase 7 keeps the knowledge index in step with Organization and Provider data (FRESH-01, FRESH-02). Sources of numbers: **07-NN** is a plan summary and the phase JSON records beside it in `.planning/phases/07-index-freshness/` (`07-ROUNDS.json`, `07-D08.json`, `07-PURGE.json` and the others named below); **e2e** is the live run of `tests/e2e/test_knowledge_freshness.py` in plan 07-09 on 2026-12-13 against the real Compose stack through the gateway. All data is synthetic. "Pending owner acceptance" means the planner resolved the question and no owner answer is on record in a plan summary. This section states what the code does and what was measured; nothing here claims a control is in place, and items that were not verified sit next to the claim they qualify.

### P7.1 Decisions summary

| # | Decision | Outcome | Decided by | Evidence |
|---|----------|---------|------------|----------|
| 1 | Change signal and writer | The `knowledge-index` consumer only claims an event and marks one `dirty_sources` row per provider; a Temporal drain Schedule turns due markers into one catalog round; a full Schedule re-walks every export; every round is an `ingest-corpus` child, so there is one catalog writer | planner (research Q1 to Q3) | P7.2, 07-01, 07-02, 07-05, 07-06 |
| 2 | Delay promises | Event path 120 s; scheduled path one full interval plus one round (960 s by default) | planner (OD-7-5, pending owner acceptance) | P7.3 |
| 3 | Retention | Catalog sources keep zero retired generations; documents keep one | owner (OD-7-1, option b-and-c, 2026-12-13) | P7.5 |
| 4 | One-time purge of retired catalog rows | Skipped by the owner: nothing was left to purge | owner (07-08, 2026-12-13) | P7.5 |
| 5 | Debezium and the event proof | FRESH-02 proven with a directly produced event; the Provider-outbox-to-Kafka leg is unverified | planner (OD-7-3, pending owner acceptance) | P7.4, P7.7 |
| 6 | Template creation | Emits no event; reaches the index through the full Schedule only | planner (OD-7-4, pending owner acceptance) | P7.4, P7.7 |

### P7.2 Architecture

A `provider.schedule_changed` event carries ids only. The `knowledge-index` consumer (group `knowledge-index`, DLQ topic `smarthealth.dlq.knowledge-index`) claims the event id in `processed_events` and upserts one `dirty_sources` row per provider in the same transaction, so a burst of N events is one row whose `event_count` is N and a redelivery changes nothing; it never reads a payload field as content, never calls the embedder and never starts a workflow. The knowledge worker registers two Temporal Schedules at start: `knowledge-catalog-sync-drain` (every 30 s) and `knowledge-catalog-sync-full` (every 900 s), both with overlap policy SKIP. Each runs `CatalogSyncWorkflow`: a drain tick either returns `idle` or, when a marker is older than the debounce (20 s) or the oldest marker has waited the max wait (120 s), runs one round and then clears the markers it saw; a full tick always runs a round. A round is an `ingest-corpus` child workflow under the fixed id `ingest-corpus`, so the CLI, a drain round and a full round can never write the catalog at the same time (an open run makes the round busy, a failed child fails it). The text in the index always comes from the owners' export routes, never from an event.

### P7.3 Delay promises, derivation and measured values

The e2e prints the event path time as `event_path_seconds` and the scheduled path round time as `scheduled_path_round_seconds`. The promise constants and bounds are in `services/knowledge/schedules.py` and are derived from the same settings the Schedules use.

| Path | Promise | Derivation (defaults) | Measured |
|------|---------|----------------------|----------|
| Event path: a template update or deactivation, or a provider deactivation, searchable after the event | `EVENT_DELAY_PROMISE_SECONDS` = 120 s | event lag 5 + debounce 20 + drain interval 30 + round allowance 60 = 115 s | 07-07 live tracer: 59 s (one sample, the marker was cleared 59 s after the produce, including about 1 s of script start-up). e2e: 54.4 s in the dedicated run and 51.7 s in the wave-gate run, from the produce to a search hit holding the new end time (two single samples, one provider) |
| Starvation: a provider re-marked continuously | bounded by the max wait | event lag 5 + max wait 120 + drain interval 30 + round allowance 60 = 215 s | not measured |
| Scheduled path: any catalog edit no event announces | one full interval plus one round | 900 + 60 = 960 s | **the 900 s wait was not measured.** The e2e triggers the full Schedule instead of waiting up to 15 minutes, so it measures one round after the trigger: 54.8 s (dedicated run) and 79.4 s (wave-gate run) for a specialty edit to appear in a search hit, and 22.0 s in both runs for a clinic deactivation to remove the clinic, its department and its provider from search and from the active chunks. The scheduled-path promise rests on the interval pinned by the 07-06 test and these round times |

Round time for context (07-07, `07-ROUNDS.json`): three full rounds that found no changed content took 11.6, 10.6 and 11.1 s; the tracer drain round that embedded 1,649 chunks took 33.8 s. The `Measured` values are single samples on one dev machine, not distributions. Phase 8 (RET-06) measures these promises as NFRs with the other retrieval figures. **Search latency while a sync round is running** is an explicit Phase 8 measurement: no Phase 7 plan measured it. Phase 8 measured these on 2026-12-14; the event path, the overlap case, the deactivation round and search latency during a round are in P8.2.

### P7.4 Open decisions OD-7-1 to OD-7-8

| # | Question | Resolution | Decided by | Applied in |
|---|----------|-----------|------------|-----------|
| OD-7-1 | Retired-row policy | b-and-c: catalog keeps zero retired generations (amends Phase 5 D-25 for catalog only) plus an owner-gated, archive-first purge tool | owner, umar.hanif@emumba.com, 2026-12-13 (07-03 Task 0, `07-03-OD-7-1-DECISION.md`) | 07-03, 07-07, 07-08 |
| OD-7-2 | Delta activation | Deferred; every changed provider rewrites the provider generation's rows | planner, pending owner acceptance | 07-03, 07-05 |
| OD-7-3 | Debezium is down on the live stack | Prove FRESH-02 by producing the Avro event directly; state the Provider-outbox-to-Kafka leg as unverified | planner, pending owner acceptance | 07-07, 07-09 |
| OD-7-4 | Template creation emits no event | Document the gap; Provider is not changed in this phase | planner, pending owner acceptance | 07-09 |
| OD-7-5 | Interval numbers and promise wording | Full 900 s, drain 30 s, debounce 20 s, max wait 120 s; promise wording as in P7.3 | planner, pending owner acceptance | 07-05, 07-06 |
| OD-7-6 | Consumer start position | Code default `earliest`; Compose `latest` with pinned offsets (analytics convention, v1.0 D-13) | planner, pending owner acceptance | 07-01, 07-06 |
| OD-7-7 | Moving FRESH-02 out of v2.0 | Not taken; FRESH-02 stays in v2.0 | planner, pending owner acceptance | roadmap unchanged |
| OD-7-8 | Audit entry per no-change run | Keep: every round that starts a child keeps the Phase 5 run audit entry (about 96 a day from the full Schedule); an idle drain tick starts no child and writes none | planner, pending owner acceptance | 07-02 |

No other open question in `07-RESEARCH.md` ("Open Questions") exists beyond OD-7-1 to OD-7-8.

#### Pending owner acceptance

Each row is a planner resolution that is applied in code or documentation but has no owner answer on record. A row leaves this list only when the owner's answer is on record in a plan summary.

| Item | Planner's resolution | Applied by |
|------|----------------------|-----------|
| OD-7-3 | Provider-outbox-to-Kafka leg unverified while Debezium is down; FRESH-02 proven with a directly produced event. Repairing Debezium is a Phase 3 carry-over needing the owner | 07-07 (live tracer), 07-09 (e2e) |
| OD-7-4 | Template creation emits no event (Provider `create_availability_template` does not call `record_schedule_change`); a new template reaches the index through the full Schedule only; Provider unchanged | 07-09 (this record) |
| OD-7-2 | Delta activation deferred; carry-over write amplification accepted for now | 07-03, 07-05 |
| OD-7-5 | 900 s, 30 s, 20 s, 120 s and the promise wording in P7.3 | 07-05, 07-06 |
| OD-7-6 | `earliest` in code, `latest` with pinned offsets in Compose; events produced before the first consumer start are skipped and the full Schedule backstops them | 07-01, 07-06 |
| OD-7-7 | FRESH-02 kept in v2.0 | roadmap |
| OD-7-8 | Keep one audit entry per round that starts a child | 07-02 |

### P7.5 Retention, purge and recall

**Retention change.** `RETIRED_KEEP = {"document": 1, "catalog": 0}` in `services/knowledge/repository/generations.py`: after a catalog activation no retired generation of that source exists; documents still keep one. It is a code rule, not a setting.

**Recovery statement (from 07-03).**

1. Active catalog content is always recoverable by a catalog-only re-sync (`python -m services.knowledge.ingest_cli --catalog-only`, or a run of the `knowledge-catalog-sync-full` Schedule), because the catalog is derived from the owners' exports; `test_catalog_rollback_is_a_reingest` proves a re-ingest returns the store to the pre-bad-activation hashes and texts without a retired generation.
2. Retired catalog generations that existed before the rollout are recoverable from the 07-07 pre-roll archive with `restore-purged-catalog --archive <path> --apply`, which skips any generation still present.
3. A catalog generation superseded after the rollout is not recoverable: it is deleted in the transaction that activates its successor and no export still serves its content. The owner accepted this at 07-03 Task 0.
4. The rule is not reversible by configuration. Reversing it is a code change (`RETIRED_KEEP["catalog"]` back to 1) and a worker image rebuild, and affects later activations only.

**Catalog rollback by re-sync** (input for the KDOC-02 runbook): trigger `knowledge-catalog-sync-full`, or run the ingest CLI with `--catalog-only`, and wait for the run to complete; the e2e measured one such round at 54.8 s and 79.4 s after the trigger.

**Purge and archive.** The pre-roll archive (07-07, `07-ROLLOUT.json`) holds 3 generations and 31,822 chunks outside the repository, mode 0600, SHA-256 `417f2fbaae6c4ee566dd8aec6a75776ffc7c704e25285b1217fe9152f1602478`; its restore dry run reported `archive_ok` true both before and after the roll. The owner then chose to skip the purge (07-08, 2026-12-13): the first change-bearing live activation at the 07-07 rollout had already pruned all 31,822 retired catalog chunks under the keep-0 rule, so the purge dry run found 0 generations and 0 chunks, and nothing was purged, vacuumed, reindexed or restored. The archive's restore was checked by dry run only; no restore was applied.

**BEFORE and AFTER (07-03 and 07-08, read-only; no threshold claimed).**

| Measure | BEFORE (07-03) | AFTER (07-08) |
|---------|----------------|---------------|
| Recall@10, all rows in the graph | 0.4987 | 0.6312 |
| Recall@10, active rows only | 0.7275 | 0.7075 |
| Live diagnostic ANN versus exact overlap@10, mean | 0.4512 | 0.614 |
| Short ANN results / fallback needed | 1 / 1 | 0 / 0 |
| Rows in the recall copy (all / active) | 65,577 / 33,511 | 35,404 / 35,160 |

Improved: recall over all rows, the live overlap, and the short-result and fallback counts. **Not improved: active-only recall went down (0.7275 to 0.7075), and a live overlap of 0.614 is far from 1.0.** The reason was not established (unverified candidates in 07-08: the 244 remaining retired document rows, different seeded query vectors, the script measuring the data shape rather than the live graph). No VACUUM or REINDEX ran; whether either is worth running is an owner decision. 07-09 also recorded a gateway search answering 200 with 5 results (`07-PURGE.json`).

### P7.6 Memory (07-07, `07-ROUNDS.json`, `07-D08.json`)

| Measure | Value |
|---------|-------|
| Worker peak over three full rounds (docker stats, 1 s samples) | 233.9, 234.2 and 231.8 MiB of the 384 MiB limit (61 percent); no OOM kill, restart count unchanged |
| Worker cgroup `memory.peak` since start (covers the heaviest round, the 1,649-chunk tracer drain) | 249.0 MiB, 64.8 percent of 384 MiB |
| `knowledge-consumer` idle | 86.8 MiB of 192 MiB (45.2 percent); cgroup peak 95.3 MiB |
| VM use after the roll | 80.14 percent of 8,217,665,536 bytes; projection before the container started was 78.9 percent, below the 83.0 percent separate-container ceiling |

No `mem_limit` moved. The three timed rounds found no changed content (embedded 0), so they are light; a round embedding a larger changed set was not measured.

### P7.7 Stated gaps and unverified items

- **The Provider-outbox-to-Kafka leg is unverified (OD-7-3).** Debezium is down on this stack (all four connector tasks failed, replication slots lost: a Phase 3 carry-over). The 07-07 tracer and every e2e event were produced directly by a script or by the test, so FRESH-02 is proven from the Kafka topic onward (consumer, marker, drain round, index), not from a Provider API call. The e2e does edit the window through the gateway first, so the indexed text is what Provider stores and not text from an event, but the event itself is synthetic.
- **Template creation emits no event (OD-7-4).** A new availability template reaches the index through the full Schedule only (up to one full interval plus one round). Provider is not changed in this phase.
- **Effective-date changes are caught only by the full sync.** The rendered windows depend on the date the round runs; no event announces a template becoming effective or expiring.
- **Carry-over write amplification (OD-7-2 deferred).** A round re-walks every export and a changed provider rewrites the provider generation's rows (about 5 s in the research measurement); autovacuum scale factors on `chunks` were lowered to 0.02 in `knowledge_0003`. Phase 8 measures the effect under editing sessions.
- **Idle drain cost.** The drain Schedule starts one `CatalogSyncWorkflow` execution per 30 s tick, about 2,880 a day at the default interval; each idle one is a begin activity with no child round and no audit entry. Its Temporal history volume is for Phase 8 to measure.
- **Scheduled-path wait unmeasured.** See P7.3: the e2e triggers the Schedule; the 900 s wait is derived, not observed.
- **Search latency during a sync round** is not measured by any Phase 7 plan (Phase 8, RET-06).
- **Partial queries on the live stack (found in 07-09, cause unproven).** A search for a freshly indexed provider by its name, or by its name with its department and clinic, returned 20 other chunks, abstained and did not return it, while a query that mirrors the whole rendered record returned it first. The e2e therefore queries with the full record text and asserts on the text that comes back. This is consistent with the Phase 6 live HNSW recall follow-up (overlap 0.614 after Phase 7), but it was not isolated whether the ANN leg or the query embedding is the cause.
- **Catalog entities that fail to render.** The catalog stage log reports hundreds of failing entities (592 clinics, 492 departments, 607 providers at 07-07); whether this predates Phase 7 was not established. The e2e entities use plain-word names so they are not among them.
- **Samples.** Every measured delay is one or two samples on a dev machine; none is a distribution. Phase 8 added single samples and the drain executions per day; see P8.2 and P8.5.
- **Jaeger is not running** on this stack, so the knowledge containers log OTLP export errors; this is noise, not a Phase 7 effect.

---

## Phase 8: retrieval observability and measured NFRs

Phase 8 makes a failure in the retrieval pipeline diagnosable from metrics, a trace and a provisioned dashboard (KOBS-01, KOBS-02), defines the retrieval NFRs in one registry and measures them on the real Compose stack (RET-06), and proves scoped, cited answers through the gateway for a staff and a public user (RET-08). Sources of numbers: **08-NN** is a plan summary, and the four records beside them in `.planning/phases/08-retrieval-observability-and-measured-nfrs/` are the only source of a measured number in this part: `08-LIVE-PROOF.json` (plan 08-05), `08-RET08-RUN.json` (08-06), `08-NFR-MEASUREMENTS.json` (08-07) and `08-DRILLS.json` (08-08). All measurements were taken on 2026-12-14 on one developer host (macOS, a Docker Desktop VM of 8 CPUs and 7.65 GiB, every service a container on it). All data is synthetic. "Pending owner acceptance" means the planner resolved the question and no owner answer is on record in a plan summary. The part names golden queries by id only and quotes no query text. **Two of the four NFRs are recorded not met, and the embedder outage and slow-stage drills were not run (the owner declined); both are stated in plain words below and are not softened.**

### P8.1 Decisions summary

| # | Decision | Outcome | Decided by | Evidence |
|---|----------|---------|------------|----------|
| 1 | One registry for the retrieval numbers | `loadtest/knowledge_nfr.json` holds the new numbers (8 targets, each with a unit and a one-line justification); numbers that another file owns (the golden floors in `data/golden/relevance_bar.json`, the 120 s event promise, the 60 s round allowance and the 960 s scheduled bound in `services/knowledge/schedules.py`) are 6 references resolved by a test, never copies, so a copy cannot drift | planner (08-01) | `docs/knowledge-nfr.md`, 08-01 |
| 2 | Demand model and the search load rate | About 4.2 searches per second at peak, from the Part A model (50,000 bookings a day, 60 percent in a 2-hour peak, at most one search per booking), applied as 4 requests per second, the highest rate one client can send through the gateway's per-client budget (300 per minute) without a 429. An engineering estimate, not observed traffic | planner (08-01); pending owner acceptance | `docs/knowledge-nfr.md`, 08-01 |
| 3 | Live golden scorer | `scripts/live_golden_score.py` runs the 43 golden queries through the production search path on the live index, read-only, piped into the `knowledge` container with no image rebuild and with `PROMETHEUS_MULTIPROC_DIR` unset (it refuses to run when it is set, because importing the metric modules would create files in that directory) | planner (08-02) | 08-02, `08-NFR-MEASUREMENTS.json` |
| 4 | Dashboard on existing metrics only | `infra/grafana/dashboards/smarthealth-knowledge-retrieval.json`, uid `smarthealth-knowledge-retrieval`, 19 panels, no new metric. CONTEXT D-01 said an embedder latency histogram was needed; that was stale, because `embedder_embed_seconds` has existed since Phase 4 (`services/embedder/app.py`, commit 2fb2cef) | planner (08-01) | 08-01, 08-03 |
| 5 | Prometheus config reload | `promtool` check, then SIGHUP to the running container (no restart); the knowledge-consumer job loaded and all four knowledge jobs came up | owner approved the reload (08-05, 2026-12-14); the SIGHUP method is the planner's | `08-LIVE-PROOF.json` |
| 6 | Jaeger | Brought up with `docker compose up -d jaeger` so the trace could be queried, and left running afterwards; it was not running on the stack before 08-05 | owner (08-05, go-throwaway, items A, B, C2, D1, 2026-12-14) | `08-LIVE-PROOF.json` |
| 7 | RET-08 placement and account policy | The test sits in `tests/e2e/test_knowledge_ingest.py`; staff user is a front_desk with the clinic-b claim, public user a patient with the clinic-b claim; credentials from the environment if supplied, else two test-created accounts deleted in a `finally` with a 0-row assertion. The owner chose go-create (throwaway admin and two test-created accounts); a fresh backup was not approved | placement planner (08-04); account policy owner (08-06, go-create, 2026-12-14) | `08-RET08-RUN.json` |
| 8 | Overlap case measured, not asserted | The D-09 test with a full round in progress prints the delay and asserts only the hard scheduled bound; the 120 s verdict is made in the NFR page, so a miss is recorded and not hidden | planner (08-04) | 08-04, `08-NFR-MEASUREMENTS.json` |
| 9 | Live measurement scope | Owner answered go for items A to F on 2026-12-14; B2 (a gateway budget change and recreation) was not approved and the gateway was not touched; no fresh backup was taken (the Phase 7 backup of 07-07 is the restore point) | owner (08-07) | `08-NFR-MEASUREMENTS.json` |
| 10 | Verdict rules fixed before measuring | Each NFR is met only if its rule holds (for example KNFR-04: both freshness samples within 120 s, at least 90 ok full rounds in 24 h and a full-round share of 0.95 or more); a rule that fails is recorded not met with its number and not reinterpreted | planner (08-07 plan); pending owner acceptance | `08-NFR-MEASUREMENTS.json` |
| 11 | Drill method and the drills themselves | `scripts/knowledge_drill.py`: dry run by default, only four Compose actions on the embedder (stop, start, pause, unpause), restore in a `finally`, outage capped at 120 s. The method is the planner's (08-03). **The owner answered no-go on 2026-12-14 (reply "no-go"), so the drills were not run** | method planner (08-03); not running them: owner (08-08) | P8.3, `08-DRILLS.json` |

### P8.2 Measured results (RET-06)

Copied from `08-NFR-MEASUREMENTS.json`, never re-derived. All rows are dated 2026-12-14. "Single" marks a one-sample figure that never changes a verdict.

| NFR | Verdict | Numbers | Sample size | Host state |
|-----|---------|---------|-------------|------------|
| KNFR-01 search latency through the gateway, 4 requests per second for 120 s, k 5 | **met** | p95 67.8, 53.2 and 51.0 ms against 200; p99 245.2, 284.5 and 152.5 ms against 500; error rate 0, 0 and 0 against 0.01; no 429. Server-side total p95 (service only, no gateway) 36.3, 24.8 and 24.9 ms | n=3 quiet runs of 480 requests each | quiet: load averages 2.49, 4.86 and 5.63 (1, 5, 15 minutes) on 8 CPUs, containers idle |
| KNFR-01, during a full sync round | single sample, no verdict | 240 searches in 60 s: p95 43.8 ms, p99 127.3 ms, max 339.2 ms, 0 errors. The 13.1 s full round overlapped the first 13 s (about 22 percent, 52 of the 240 searches); it changed nothing in the index (0 generations created), so it was a light round | n=1 run of 240 requests | as above |
| KNFR-02 golden relevance on the live index (mode ann, ef_search 40, 38,361 active chunks) | **not met** | hit@3 0.6389 against 0.85, hit@5 0.6944 against 0.9, MRR 0.5542 against 0.75, in all three runs; 17 of the 36 in-scope queries abstained (0.4722). For context only, the Phase 6 clean-store run scored 0.889, 0.972 and 0.800 (not re-run) | n=3 runs over the 36 in-scope golden queries, identical, so three reads of one state and not three independent samples | contended at that moment (1-minute load 13 to 16 on 8 CPUs from host indexing); relevance does not depend on timing |
| KNFR-03 ingest throughput | **met** | 55.131 chunks per embed-second against 10 (41,630 chunks over 755 embed-seconds, 144 embed calls); full-round share within 60 s 0.98529 (about 67 of 68 rounds) against 0.95; full-round p95 29.4 s, mean 46.1 s; one round exceeded the allowance and its cause was not examined | n=41,630 chunks, n=68 full rounds, from Prometheus history (the 7-day window holds about 14.2 h of round history and about 2.9 days of embed history; counts are Prometheus increase() values) | contended at that moment, history reads do not depend on timing |
| KNFR-04 freshness | **not met** | event path 43.8 s and overlap case 13.8 s (a full round open at the produce, 0 drain ticks busy), both within 120 s; full-round share 0.98529; but 68 ok full rounds in the last 24 h against the required 90 of 96, because the full Schedule had run for only about 14.2 h (first sample 2026-12-13T17:59Z). The 960 s scheduled path is derived from cadence and round time, not observed end to end | n=1 event-path and n=1 overlap sample (both single); n=68 full rounds in 24 h | quiet by the plan's rule at the start (1-minute load 5.44 below 8 CPUs), after about 25 minutes of waiting; the 5 and 15 minute averages were still 11.27 and 12.57 |
| KNFR-04, deactivation | single sample | the deactivated clinic left search 25.0 s after the deactivation, in the next full round; `test_deactivated_clinic_leaves_search` passed on this one run, which does not explain its Phase 7 flakiness | n=1 | as above |
| P7.7 idle drain cost | measured, no target | 756.284 drain Schedule executions in the last 24 h (728.274 idle, 25.009 ok, 3.001 busy, 0 failed). The Schedule had existed for only about 14.2 h of that window, and the P7.7 estimate from the 30 s interval was about 2,880 a day, so the recorded count is below what the interval alone would give; why was not examined. Temporal history volume was not measured | Prometheus increase() over 1 day | as KNFR-03 |

Earlier Phase 7 freshness samples recorded beside these: 59, 54.4, 51.7 and 64.4 s. The 07-09 scheduled-path round times of 54.8 and 79.4 s are in P7.3.

### P8.3 Observability proof (KOBS-01, KOBS-02, and what was not shown)

Shown on the live stack by plan 08-05 (`08-LIVE-PROOF.json`, 2026-12-14):

- **Four jobs up.** `smarthealth-knowledge`, `smarthealth-embedder`, `smarthealth-knowledge-worker` and `smarthealth-knowledge-consumer`, 5 targets in all. The consumer job loaded after a SIGHUP reload with no container restart. `tests/e2e/test_knowledge_metrics.py`: 4 passed; 12 KOBS-01 metric families present, 3 consumer-lag series, no id or text label on any knowledge series, search `stage` values `db`, `embed`, `total` and `outcome` value `ok` only.
- **One connected trace.** Trace id `05921f64b8f353dfcbdb9b0565fa7270`, 21 spans, services `smarthealth-embedder`, `smarthealth-gateway`, `smarthealth-identity` and `smarthealth-knowledge`; the embedder hop sits under `knowledge.search.embed`; span attributes are counts and enums only (a static scan of span names and attribute keys is in `tests/knowledge/test_metric_labels.py`, and the live test asserts no tag or log value holds the query text). One search, one trace: a single sample.
- **Dashboard.** Uid `smarthealth-knowledge-retrieval`, title "SmartHealth · Knowledge retrieval", served by Grafana on `127.0.0.1:3001` with `meta.provisioned` true; 19 of 19 panels returned series (instant queries about one minute after the trace test search). Grafana's log holds one unrelated startup error line from 2026-12-06 that does not name this dashboard.

**Not shown, stated plainly:**

- **The embedder outage drill and the slow-stage drill were not run.** In plan 08-08 the owner answered no-go on 2026-12-14 after the live actions were listed; nothing was stopped, paused or probed, no admin was created and no search was sent (`08-DRILLS.json`: `outage` and `slow` both `executed` false, `status` "not shown", `reason` "owner declined"). So the D-07 demonstration, and roadmap success criterion 2's second sentence ("an embedder outage or a slow search stage can be traced to its stage from the dashboard and the trace"), are **not shown** by this phase. The dashboard and trace are built and show data for healthy searches; whether they localise a failure was not exercised. No naturally slow stage was cited either.
- **No failure outcome has been seen on the live metrics.** The search outcome series carried only `ok` at the time of the proof, so the panels for non-ok outcomes have not been exercised.
- **The dashboard was checked by the owner, as a statement and not a test.** The owner checked the Grafana dashboard "SmartHealth · Knowledge retrieval" and found it visible and showing data; this is recorded in `08-VERIFICATION.md` (`owner_resolutions`, 2026-12-14). The executor had only evaluated the panel expressions as instant queries. The owner statement does not say which panels or threshold lines were inspected, and no test checks the rendered page.
- **RET-08 passed once** (`08-RET08-RUN.json`, one run, `1 passed`): a front_desk user with the clinic-b claim got cited answers including both expected staff documents (`staff_hits` 20); a patient user was cited no restricted document and received no chunk matching a restricted fingerprint (`public_hits` 40, `public_restricted_cited` 0, `public_abstained` 2). One sample on a 38,361-chunk ANN index; the staff positive control did not miss on this run.

### P8.4 Deviations

- **D-15, full suites not run (a known deviation, not a gap).** Phase 8 ran only targeted tests for the files each plan touched and never the full non-e2e or e2e suites, on the owner's instruction of 2026-12-14; the owner runs one full regression after all remaining work. The phase's gates are in `08-SECURITY-GATE.json` (`full_suites_run` false). Phase 7's own full-suite result, including its one new e2e failure, is in `07-SECURITY-GATE.json`; Phase 8 does not re-state it.
- **Drills not run (owner no-go, 08-08).** See P8.3. The 08-08 plan's own verify assertions on `08-DRILLS.json` do not pass, because its `final_state` fields (`search_status`, `schedules_unpaused`, `running_services_unchanged`) are null, not asserted: those probes would have been live actions or were not taken.
- **08-03:** the span-name scan treats a function that forwards one of its own parameters to a span opener (`SearchService._span`) as a wrapper and requires every call to it to pass a string literal; nothing in the allow-list was weakened. The drill script reads the failed search's trace after the embedder is restored; it was never run with `--execute`.
- **08-04:** the RET-08 helper `_search` returns results and the abstain flag; a helper was renamed `_chunk_digest` so the plan's literal grep had no false positive.
- **08-05:** `provisioning_errors` is recorded 0 on the reading "no error naming the knowledge dashboard file", with the one unrelated 2026-12-06 line described beside it; the trace has four services, not three (identity is in it).
- **08-06 and 08-07:** the fresh logical backup (item D) was not approved, so none was taken; the gateway budget change (B2) was not approved. Host state for KNFR-02 and KNFR-03 was contended (timing-independent measurements); KNFR-04 waited about 25 minutes for the 1-minute load to fall.
- **Requirements traceability** was annotated rather than left silently Complete for KOBS-01 and KOBS-02 (see the note in `.planning/REQUIREMENTS.md`).

### P8.5 Carried forward and owner decisions

Listed, not fixed (D-16):

1. **KNFR-02 live ANN recall.** The floors are missed on the live index. The live ANN-versus-exact overlap of about 0.614 (07-VERIFICATION) is the leading suspect and is unproven. Exact mode, a REINDEX or a live-recall gate is an owner decision; no floor, abstain threshold or golden expectation was changed.
2. **KNFR-04 re-measure.** Re-read `scripts/measure_knowledge_nfr.py prom` after both Schedules have run unpaused for 24 h; the 900 s wait itself has still not been observed end to end.
3. **Four Phase 7 Freshness test clinics are still active, and so still indexed:** 6392624e-f677-456e-9703-5c4cdb37b751, 7016b622-7ae1-4a5b-819a-40a9ca82dd00, e454c374-bfe2-4627-9dae-1da23e27331c and 1d0d7d64-18ba-4f5c-a966-c686acab083d. They were only read. Deactivating them is an owner decision.
4. **Chunk count drift.** The registry justification for ingest throughput quotes about 35,160 chunks; the live index holds 38,361. A full re-embed at the measured 55.1 chunks per embed-second is about 696 s, inside the one-hour reasoning.
5. **One full round exceeded the 60 s allowance** (share 0.98529, about 67 of 68); the cause was not examined.
6. **Dashboard check:** the owner checked the Grafana dashboard and found it visible and showing data (`08-VERIFICATION.md`, `owner_resolutions`, 2026-12-14); an owner statement, not a test (P8.3).
7. **Drills not run** (P8.3). The steps to run them later (outage, slow stage, rollbacks, preconditions) are in `08-08-SUMMARY.md`.
8. **Phase 7 items unchanged:** the flaky `test_deactivated_clinic_leaves_search` (passed once in Phase 8, 25.0 s, cause still unknown), Phase 7's `human_needed` status, the Debezium leg (OD-7-3: the Provider-outbox-to-Kafka leg is still unverified, so the 120 s promise is measured from the Kafka produce), the Phase 7 leftovers (`p3test.*` topics, one `dirty_sources` marker), and the 1,691 catalog entities that fail the name-safety rule.
9. **Jaeger keeps traces in memory** (an unverified qualifier: the Compose service sets no storage variable, and the all-in-one image defaults to memory), so traces do not survive a Jaeger restart. It was left running at the owner's request.
10. **Single-client gateway budget.** The gateway budget caps one client's through-gateway load at 5 requests per second; B2 (changing it) was not approved, so KNFR-01 is measured at 4 requests per second and nothing above the budget is shown.
11. **Idle drain Temporal history volume** was not measured, and the recorded drain executions per day (P8.2) are lower than the interval implies for a reason not examined.
12. **Alerting rules for the retrieval layer** are not done and not planned (deferred; not in the roadmap criteria).
13. **No fresh backup.** The Phase 7 backup (07-07) is the restore point.
14. **Code review notes (non-blocking, `08-SECURITY-GATE.json`).** The Phase 8 review verdict is APPROVED with three non-blocking notes: the e2e `_psql` helper and two `IN (...)` lists build SQL from trusted test ids by string formatting (test-only; parameterising is a hardening task), and the drill's restore has no second attempt if `compose start` itself fails (the drill was never run live). Three info items concern a private import, a bearer token that is only sent and never recorded, and a global settings override restored in `finally`. Semgrep scanned the 13 Python files of the phase: 0 findings.

### P8.6 Pending owner acceptance

These were resolved by the planner and have no owner answer on record in a plan summary: the registry shape with referenced numbers (P8.1 #1); the demand model and the 4 requests per second load rate (#2); the proposed targets (search p95 200 ms and p99 500 ms, error rate 0.01, 10 chunks per embed-second, 120 s event promise, 960 s scheduled bound, the three golden floors) as the numbers the verdicts are judged against; the verdict rules, including the fixed 90 of 96 cadence condition for KNFR-04 and the three-run rule for KNFR-01 (#10); the live golden scorer approach (#3); the dashboard design and its threshold lines (#4); the RET-08 test design and its query ids (#7); the overlap-case method (#8); and the drill method (#11, the method only, the owner declined running it). The two KOBS requirement annotations in `.planning/REQUIREMENTS.md` also await the owner's reading.


## Phase 9: Part B documentation

Phase 9 writes documentation and tests, no product code. This part records the decisions the phase took, the corrections it made to statements the evidence had overtaken, and the items it carries forward without changing their status. "Pending owner acceptance" has the same meaning as in P7.4 and P8.6: the planner resolved the question and no owner answer is on record. OD-9-2, OD-9-3, OD-9-5 and the guard design were accepted by the owner on 2026-12-14, and OD-9-1 and OD-9-4 are owner decisions; OD-7-2 to OD-7-8 and the P8.6 items were not addressed by the owner and stay pending. The full non-e2e and e2e regression (D-15) was not run in Phase 9; see OD-9-4. The mapping of every Part B requirement to code and tests is in `docs/part-b-prd.md`; the re-embed and revert procedure is in `docs/knowledge-runbook.md`.

### P9.1 Decisions

| # | Question | Resolution | Decided by |
|---|----------|-----------|------------|
| OD-9-1 | What the runbook says about rolling back | The runbook documents what exists: revert the embedder build arguments and the setting, then re-ingest (a second full re-embed), the automatic rollback of a run that fails or is killed before activation, and `RETIRED_KEEP` retention (documents keep one retired generation, catalog sources none). It says plainly that no re-activation or rollback tool exists. No tool is built and no live rehearsal is run. Recorded as a known deviation from ROADMAP Phase 9 criterion 2: "rolls back to the previous generation" is met only as the documented revert-and-re-ingest plus the automatic rollback of a failed run, accepted by the owner on 2026-12-14 (override recorded in `09-VERIFICATION.md`; the ROADMAP text is not edited) | owner, 2026-12-14 |
| OD-9-2 | Where the Part B PRD lives and what gates it | `docs/part-b-prd.md`; the traceability gate parses the PRD table, so the document and the gate cannot drift | planner; accepted by the owner, 2026-12-14 |
| OD-9-3 | Header of the runbook | Purpose, Objectives and Scope at the top, with Scope listing HR, Admin, Finance and IT & Cyber Security, to follow the organization's document structure even though the runbook is an engineering document | planner; accepted by the owner, 2026-12-14 |
| OD-9-4 | The D-15 full regression in Phase 9 | Not run in Phase 9. The owner runs one full non-e2e and e2e regression after the Week 5 work; until then the full suites stay unverified | owner, 2026-12-14 |
| OD-9-5 | Who ticks the KDOC requirement boxes | The plans do not tick KDOC-01 to KDOC-03 in `.planning/REQUIREMENTS.md`; the verifier does. The plans do correct the stale statements the research named (P9.2) | planner; accepted by the owner, 2026-12-14 |
| Guard design | How the Part B guards are added | New Part B test modules import the Phase 3 helpers and do not edit `tests/docs/test_phase3_docs.py`, so one existing test file keeps one owner | planner; accepted by the owner, 2026-12-14 |

### P9.2 Corrections

Statements the evidence had overtaken, corrected in Phase 9 and cited to a record rather than to a test:

- `docs/knowledge-retrieval-decisions.md`, P8.3: the bullet that called the dashboard check pending now says the owner checked the Grafana dashboard and found it visible and showing data, citing `08-VERIFICATION.md` (`owner_resolutions`, 2026-12-14). It is an owner statement, not a test.
- `docs/knowledge-retrieval-decisions.md`, P8.5 item 6: reworded the same way.
- `docs/knowledge-nfr.md`, the "What the evidence shows, and what it does not" paragraph: the visual-check clause only. No KNFR-01 to KNFR-04 requirement row and no verdict was touched.
- `README.md`: the stale scrape-target and dashboard counts were corrected by plan 09-03.
- `docs/architecture-dashboard.html`: the roadmap block that marked Phase 3 as the active phase was corrected by plan 09-06 (Phase 8 reads complete with owner overrides, Phase 7 reads executed with verification `human_needed`, Phase 9 is the active phase).
- `.planning/REQUIREMENTS.md` (the KOBS-02 traceability status and gap (2) of the Phase 8 close-out note) and the matching Phase 8 row of Key Decisions in `.planning/PROJECT.md`: corrected by plan 09-07 to say the owner checked the rendered dashboard, citing `08-VERIFICATION.md`. The owner accepted that wording edit on 2026-12-14 (OD-9-5, OP-2). No KDOC checkbox was ticked by plan 09-07; the verifier ticked KDOC-01 and KDOC-03, and KDOC-02 was ticked after the owner accepted the criterion 2 deviation.

### P9.3 Carried forward

Each item keeps the status it had before Phase 9. Phase 9 closes none of them.

- **KNFR-02 and KNFR-04 are not met** (P8.2). No target or floor was lowered.
- **The embedder outage and slow-stage drills were not run** (owner override recorded in Phase 8, P8.3); failure diagnosis is not shown.
- **The D-15 full regression was not run** (OD-9-4).
- **Phase 7 is still `human_needed`,** including the flaky `test_deactivated_clinic_leaves_search`.
- **The Debezium leg is unverified** (OD-7-3).
- **OD-7-2 to OD-7-8 and the P8.6 items are pending owner acceptance.**
- **Live HNSW recall and the exact-mode decision are open** (P8.5 item 1).
- **No re-activation tool exists** for a retired generation (OD-9-1); a model change is rolled back by reverting and re-ingesting, and a full model-change re-embed was never run on the live stack.
- **Design intent on synthetic data only:** no part of this record has been assessed against a compliance standard.
