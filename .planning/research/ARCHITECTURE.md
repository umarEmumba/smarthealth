# Architecture Research

**Domain:** GenAI data-preparation + semantic-retrieval layer added to an existing event-driven, database-per-service healthcare platform (SmartHealth v2.0, Part B Week 4)
**Researched:** 2026-12-06
**Confidence:** MEDIUM-HIGH. Integration points are HIGH (read directly from the repo: compose file, `libs/`, Identity/Provider/Organization internals, event catalogue). Embedding-runtime sizing and pgvector filtered-search tuning are MEDIUM/LOW (web sources, vendor blogs; must be measured locally, see "Gaps").

Scope: only how the NEW layer integrates. Part A is not re-researched. Decisions already made by the user and treated as fixed: local open embedding model, pgvector in the existing Postgres server (own database, consistent with database-per-service), synthetic clinic PDFs. Week 5 (assistant, streaming, AI monitoring) is out of scope but the Week 4 shape is chosen so Week 5 plugs in without rework.

---

## Headline Recommendations (read this first)

| Question | Recommendation | One-line why |
|---|---|---|
| New service or extend one? | **New `knowledge` service** with its own `knowledge_db` (pgvector). Do not extend Analytics or Patient. | Database-per-service is asserted by tests; Analytics is a read-only metrics projection; Patient is the only PHI holder and must stay narrow. |
| How does operational data get in? | **Hybrid: Kafka is the change signal, internal HTTP (service token) is the content source, a Temporal Schedule is the safety net.** Never read another service's database. | Existing events are deliberately id-only (no names), and clinic/provider profile edits emit no event at all, so Kafka alone cannot produce chunk text. |
| How do PDF jobs run? | **Temporal workflow on a new `knowledge-tq`**; a thin CLI only *starts* workflows. Not Celery, not a CLI doing the work. | Multi-step, resumable, idempotent by deterministic id, visible in Temporal UI (demo value); matches the project's own rule "Temporal for multi-step, Celery for single-step jobs". |
| Where does the model run? | **Separate `embedder` container** (internal HTTP, one copy of the model), behind an `EmbeddingProvider` interface that also has an in-process implementation for tests/CLI. | API (2 gunicorn workers) + worker + CLI would otherwise each load the model; one pinned model/revision, one place to measure and scale. |
| Retrieval API + RBAC | `POST /api/knowledge/search`, routed through the gateway, JWT verified locally like every service. **Clinic scope and role visibility are SQL `WHERE` predicates derived from the token, never request-supplied and never applied after top-k.** | Post-filtering leaks via starvation and is the classic RAG authorization bug. |
| Observability | New Prometheus jobs + one provisioned Grafana dashboard; spans around embed and vector query; **never log or trace query text.** | Patient queries ("chest pain since Tuesday") are PHI-adjacent; the repo already enforces "no PHI in logs" by test. |
| Compose | Swap Postgres image to `pgvector/pgvector:0.8.7-pg15-trixie` (same major + same Debian base, existing volume keeps working), add `embedder`, `knowledge`, `knowledge-worker`, `knowledge-consumer`. | One image swap, four small containers, no new infra products. |

---

## Standard Architecture

### System Overview (new components marked `NEW`, touched existing marked `MOD`)

```
Clients (patient / provider / front_desk / admin)
        |  Bearer JWT
        v
┌──────────────────────────────────────────────────────────────────────────────┐
│ API Gateway (MOD: +1 route-table row "/api/knowledge" -> knowledge)          │
└───────────────┬──────────────────────────────────────────────────────────────┘
                v
┌──────────────────────────────────────────────────────────────────────────────┐
│ knowledge API (NEW)  FastAPI, gunicorn+uvicorn, local JWKS verification      │
│  POST /api/knowledge/search      (all four roles, scoped)                    │
│  POST/GET /api/knowledge/documents  (admin upload, status)                   │
│  GET  /api/knowledge/stats       (staff: counts, freshness)                  │
└───────┬───────────────────────────────┬──────────────────────────────────────┘
        │ embed query (HTTP, internal)  │ SQL (own role only)
        v                               v
┌───────────────────┐        ┌─────────────────────────────────────────────────┐
│ embedder (NEW)    │        │ knowledge_db (NEW database, pgvector extension) │
│ fastembed/ONNX    │<───────│ documents, document_blobs, chunks(vector 384),  │
│ POST /embed       │ embed  │ dirty_sources, entity_snapshot,                 │
│ model baked in    │ batches│ appointment_daily, processed_events             │
└───────────────────┘        └──────────▲──────────────────────▲───────────────┘
        ^                               │ writes               │ writes
        │ embed batches                 │                      │
┌───────┴───────────────────────────────┴──────┐   ┌───────────┴──────────────┐
│ knowledge-worker (NEW) Temporal, knowledge-tq│   │ knowledge-consumer (NEW) │
│  IngestDocumentWorkflow  (parse>chunk>embed> │   │ Kafka group              │
│    upsert generation>activate)               │   │ "knowledge-index"        │
│  SyncCatalogWorkflow     (Schedule, pull)    │   │ claim event + upsert     │
│  DrainDirtyWorkflow      (Schedule, batches) │   │ dirty marker / daily cnt │
└───────┬──────────────────────────────────────┘   └───────────▲──────────────┘
        │ service token (aud organization/provider)            │ Avro + Schema Registry
        v                                                      │
┌──────────────────────────────────┐        ┌─────────────────┴────────────────┐
│ Organization (MOD) Provider (MOD)│        │ smarthealth.appointment.events   │
│ NEW internal list/export routes; │        │ smarthealth.provider.events      │
│ allowed_services += knowledge    │        │ (existing topics, unchanged)     │
└──────────────────────────────────┘        └──────────────────────────────────┘

Identity (MOD): SERVICE_TOKEN_AUDIENCES["knowledge"] = {organization, provider, scheduling}
Observability (MOD): +4 Prometheus jobs, +1 Grafana dashboard, spans to Jaeger
Postgres container (MOD): pgvector image, db-init creates knowledge_db + extension
```

### Component Responsibilities

| Component | New/Mod | Responsibility | Implementation |
|---|---|---|---|
| `knowledge` API | NEW | Auth, RBAC scoping, query embedding call, vector search, document upload/status, stats. Owns `knowledge_db`. Holds no URL/role/import for any other service's DB. | `services/knowledge/` copy of the `services/analytics/` shape (app factory, `config.py` with only `KNOWLEDGE_DATABASE_URL`, Alembic, `build_health_router`, `instrument_http`, `setup_tracing`). |
| `embedder` | NEW | The only process that loads the model. `POST /embed {texts[], kind: query\|passage}` returns vectors + `model_id` + `dim`. | Tiny FastAPI + `fastembed` (ONNX Runtime, CPU). Model files baked into the image at build time (offline, no first-request download). No DB, no JWT (internal Compose network only, same trust level as Kafka/Connect on the dev network; documented limitation). |
| `knowledge-worker` | NEW | Temporal worker on `knowledge-tq`: ingestion, catalog sync, dirty drain. All embedding batches originate here. | Same pattern as `services/visit/worker.py` and `services/notification/temporal_worker.py` (eager connect with retry, heartbeat file, metrics on 9100, graceful shutdown). CPU-bound parsing runs in the activity thread-pool executor. |
| `knowledge-consumer` | NEW | Kafka consumer, group `knowledge-index`: records *that something changed*, cheaply, in the same DB transaction as the idempotency claim. Never embeds. | Subclass use of `libs.events.consumer.EventConsumer` exactly like `services/analytics/consumer.py`; `claim_event` + upsert in one tx; DLQ `smarthealth.dlq.knowledge-index`. |
| Organization / Provider | MOD | Expose *content* for indexing through new internal routes (see "Existing services: exact modifications"). | Additive `/internal/...` list routes behind `require_internal_caller(..., allowed_services={"knowledge"})`. |
| Identity | MOD | Mint `aud=organization|provider|scheduling` service tokens for client `knowledge`. | One dict entry in `SERVICE_TOKEN_AUDIENCES` + one client secret via `scripts/generate_service_secrets.py`. |
| Gateway | MOD | Route `/api/knowledge/*` to the knowledge API. | One row in `ROUTE_TABLE`; `/internal` stays unroutable. |
| Postgres container | MOD | pgvector available server-side. | Image swap; `vector` extension created by the superuser in `db-init` (same pattern as `btree_gist` for `scheduling_db`). |

---

## Decision 1: New `knowledge` service, not an extension of an existing one

**Recommendation: new service + new database `knowledge_db` (role `knowledge_svc`).**

| Candidate home | Verdict | Reason |
|---|---|---|
| Analytics | Reject | It is explicitly "read-only metrics API over projections" with `ANLY-06` asserting it holds no OLTP URL. Vectors, uploads and an embedder dependency change its availability profile, scaling and blast radius. Mixing would also muddy the graded "bounded contexts" story. |
| Patient | Reject | The only PHI holder; must stay minimal. The knowledge layer is deliberately PHI-free. |
| Scheduling / Provider / Organization | Reject | Their databases are system-of-record OLTP under booking-path NFRs (NFR-01..05 are already not met locally). Embedding load and pgvector index maintenance must never share a pool, WAL, or deploy with them. |
| New service | **Accept** | Matches the repo's invariants: its own role/DB with `REVOKE ALL ... FROM PUBLIC`, its own `DeclarativeBase` and Alembic baseline, no imports of other services, one image per service. Isolation tests (`each service's database role is refused by every other service's database`) extend naturally by adding `knowledge`. |

Name it `knowledge` (not `retrieval`): it owns both write side (ingestion, index) and read side (search) of one data set. Splitting ingest and retrieve into two services in Week 4 would create two services sharing one database, which violates the very rule that motivated the split.

One image, several roles (api, worker, consumer), exactly like `analytics`/`analytics-consumer` and the notification image. The embedder is a **separate image** because it carries the heavy dependency (ONNX Runtime + model) that no other process should pay for.

### Postgres/pgvector specifics (verified)

- Current image is `postgres:15-trixie`. `pgvector/pgvector:0.8.7-pg15-trixie` exists on Docker Hub (verified against the Docker Hub v2 API, HIGH) and is built on the same major and the same Debian trixie base, so the existing `postgres_data` volume is reusable with no dump/restore and no collation change. Do **not** pick a `-bookworm` tag (glibc change on an existing volume).
- Create the extension in `infra/postgres-init/create-service-databases.sh`: `psql --dbname knowledge_db -c 'CREATE EXTENSION IF NOT EXISTS vector'` as the superuser, directly after the existing `btree_gist` block, so the service role never needs extension privileges. Add `knowledge` to the `SERVICES` array and `KNOWLEDGE_DB_PASSWORD` to the `db-init` environment (and the same default-placeholder convention).
- Do not put a `CREATE EXTENSION` in the Alembic migration (it fails for a non-superuser role). A migration may assert the extension exists.
- The `db-init` container image itself can stay `postgres:15-trixie` (it only runs `psql` as a client).
- pgvector >= 0.8.0 is required for iterative index scans (see retrieval section). 0.8.7 satisfies this (MEDIUM, cross-checked across AWS, PostgreSQL.org and pgEdge documentation).
- Connection budget: the repo has a test (`test_compose_connection_budget`) that fails until the compose comment states the new worst case. Current worst case is 241 of 297. Adding the knowledge API (2 workers x (5+5) = 20), worker (10) and consumer (2+2 = 4) gives about 275 of 297: still under, but tight. Prefer smaller pools for the knowledge API (e.g. 3+2) and update the test/comment in the same commit.
- Dependency hygiene: the Dockerfiles run `pip install .` against the single `pyproject.toml`, so **anything added to `dependencies` lands in every service image.** Add `fastembed`, `pypdf`, `pgvector` under new optional extras (`knowledge`, `embedder`) and have only the new Dockerfiles run `pip install ".[knowledge]"` / `".[embedder]"`. Otherwise all ten existing images grow by the ONNX runtime.

---

## Decision 2: How operational data reaches the knowledge service

### What the existing system actually provides (ground truth from the repo)

| Source | What is available today | Consequence |
|---|---|---|
| Kafka `smarthealth.appointment.events` | 6 event types, **ids + slot times + timestamps only** (`clinic_id`, `patient_id`, `provider_id`, `slot_start`, ...). PHI-free by design. | Great trigger, no human-readable text. |
| Kafka `smarthealth.provider.events` | Only `provider.schedule_changed` (template updated/deactivated, provider deactivated). | **No event exists when a clinic or provider profile (name, specialty, department) is created or edited.** |
| Kafka `visit` / `patient` | Ids and timestamps; patient events are PHI-adjacent identifiers. | Not useful for retrieval content; do not consume `patient.*` (see PHI rule). |
| Organization / Provider internal routes | By-id lookups returning minimal refs (`{id, is_active, timezone}`, `{id, department_id, is_active}`) on purpose: "no name, no specialties". | Not enough for chunk text; need new export routes. |
| Public list APIs | `/api/clinics`, `/api/providers` paginated (limit <= 200), admin-gated, user-token only. | Usable in a pinch, but a background worker has no user token (same reason Temporal activities use service tokens, architecture.md 5a). |
| Per-entity `updated_at` | Not present on clinics/providers (only `created_at`, `is_active`, `deactivated_at`). | No cheap `updated_since` delta. Use render-hash-diff (below). |

### Options

| Option | Verdict |
|---|---|
| A. Kafka only (events carry content) | Reject for Week 4. Would require new outbox + Debezium connector for Organization (it has none), new Avro subjects carrying names, and a PHI review of every payload. Large blast radius across three services for a week-long layer. Reasonable Week-5+ evolution (see "Future"). |
| B. Pull only (scheduled full sync over internal APIs) | Works, simplest, but freshness is bounded by the poll interval and ignores the `appointment.*` firehose that already exists. |
| C. Direct DB reads | **Forbidden.** Breaks the database-per-service rule that is asserted by tests (role isolation). |
| **D. Hybrid (recommended)** | Kafka = *signal* ("provider X's schedule changed", "appointment activity occurred"); internal API with service token = *content*; Temporal Schedule = *safety net* for what no event covers. Identical in spirit to the repo's own M2 pattern (outbox signal, pull the content) and the reconcilers. |

### The hybrid, concretely

**Content pull (catalog).** `SyncCatalogWorkflow` runs on a Temporal Schedule (`knowledge-catalog-sync`, overlap `SKIP`, e.g. every 5 minutes, plus one pass at worker start; same shape as `scheduling-reconciler`). Activities page through new internal export routes in Organization and Provider using a `knowledge` service token (`ServiceTokenProvider.get("organization")`, `get("provider")`, reusing `libs/service_client.py` / `libs/internal_client.py`; fail closed on 401/403/5xx, retry via Temporal). For each entity it:

1. renders the chunk text deterministically (`clinic`, `provider`, `availability` templates),
2. computes `sha256(rendered text + model_id)`,
3. compares to the stored chunk hash and **embeds only changed/new chunks**,
4. writes the new generation and deactivates chunks of entities that disappeared or became inactive.

This is idempotent and needs no `updated_at`, no cursor and no event. It is also what makes deletions/deactivations converge (the soft-delete convention means "inactive" is an explicit flag to honour, never a vanishing row).

**Signal (events).** `knowledge-consumer` (group `knowledge-index`, topics `appointment` and `provider`):

- `provider.schedule_changed` -> upsert `dirty_sources(source_type='provider_availability', source_id=provider_id)` in the same transaction as the processed-event claim. (Nothing else consumes this event today, `docs/architecture.md` 10.9, so this finally gives it a use and shortens availability freshness from the sync interval to the drain interval.)
- `appointment.booked|cancelled|rescheduled|completed|no_show|checked_in` -> upsert counters in `appointment_daily(clinic_id, provider_id, day, booked, cancelled, no_show, completed)` plus a dirty marker for `(provider, day)`. **`patient_id` is dropped at the consumer boundary and never stored** (see PHI rule).
- Everything is a cheap DB write inside one transaction; the Kafka effect-idempotency rule from architecture 10.2 (claim in the same tx as a database effect) is reused unchanged via `libs.events.idempotency.claim_event`.

**Drain (decouple events from embeddings).** `DrainDirtyWorkflow` on a Schedule (e.g. every 30-60 s, overlap `SKIP`, batch cap) re-renders dirty sources, hash-diffs, embeds only what changed in batches, and clears markers conditionally. This is the single most important scaling decision: **one booking must never mean one embedding call.** At "tens of thousands of appointment requests in a peak window" a 1:1 mapping would saturate the embedder and lag the consumer. Coalescing by `(provider, day)` bounds embedding work to the number of distinct dirty chunks, not events.

**Where the event consumer starts.** Recommend `earliest` for the new group: topics retain forever (`retention.ms=-1`), the consumer is idempotent, and it backfills the demo with real history (Analytics chose `latest` for metric-cutover reasons that do not apply to a rebuildable index). Caveat from architecture 10.6: replay includes throw-away test events; events for ids the catalog has not yet synced render nothing and are absorbed, not dead-lettered.

### Representing "appointments" and "availability" semantically (important design call)

Embeddings of live slot rows are stale on creation (every booking changes them) and burn the embedder. Split the two meanings:

| Need | Representation in the index | Freshness mechanism |
|---|---|---|
| "Which clinics / specialists / services exist?" | One chunk per clinic, department, provider (name, specialties, department, clinic). Atomic, never split. | Catalog sync + (future) provider profile event. |
| "When does Dr X work?" | **Availability template chunks** per provider ("Mon/Wed 09:00-13:00, 30-minute visits, Main Clinic, timezone ...") built from `GET /internal/providers/{id}/availability` (already exists). Stable. | `provider.schedule_changed` -> dirty -> drain; Schedule as backstop. |
| "Show available appointments this week" | **Not RAG.** Live slot availability is a tool call to `GET /api/slots` with the caller's token in Week 5. Do not embed slot rows. | n/a (document this explicitly as a design decision; mentors will probe it). |
| "Operational activity" (appointments in the corpus) | **De-identified per-(provider, day) activity summaries** ("On 2026-12-10, Dr X at Clinic Y: 14 booked, 2 cancelled, 1 no-show"), staff/admin visibility only. | Events -> `appointment_daily` -> dirty -> drain. |

This still satisfies the milestone line "chunking of operational data (clinics, providers, availability, appointments)" while keeping the vector store small, stable and PHI-free.

### Existing services: exact modifications (everything else untouched)

| Service | Change | Why / constraint |
|---|---|---|
| Organization | New `GET /internal/catalog/clinics?limit&after` and `/internal/catalog/departments?...` (names, timezone, is_active, clinic_id; keyset on `(created_at, id)` following the repo's pagination convention). `allowed_services=frozenset({"knowledge"})`, `audience="organization"`. | Content must come from the owner. Clinic and department names are not PHI. |
| Provider | New `GET /internal/catalog/providers?limit&after` returning `id, full_name, department_id, specialties[], is_active`. Extend `GET /internal/providers/{id}/availability` `allowed_services` from `{"scheduling"}` to `{"scheduling","knowledge"}`. | Specialties are the semantic payload for "which specialist for my symptoms". Provider names are staff data, not patient PHI. |
| Identity | `SERVICE_TOKEN_AUDIENCES["knowledge"] = frozenset({"organization","provider"})` (add `"scheduling"` only if a future route needs it); generate and mount one client secret for `knowledge-worker`. | Existing client-credentials mechanism (architecture 5a). |
| Gateway | `("/api/knowledge", "knowledge")` row + `KNOWLEDGE_URL` setting. | No `/internal` prefix exists, so internal routes stay unreachable from outside. |
| `libs/events/catalog.py` | Add `"knowledge-index"` to `CONSUMER_GROUPS` (DLQ topic derived). | One DLQ per consumer group (D-08). |
| `infra/kafka/create-topics.sh` | Add `smarthealth.dlq.knowledge-index`. | Same. |
| Prometheus / Grafana | 4 scrape jobs + 1 dashboard. Update `tests/infra/test_prometheus_config.py` target counts (currently 20 targets / 17 jobs). | See observability. |
| No change | Scheduling, Visit, Billing, Patient, Notification, Analytics, Debezium connectors, Avro schemas. | Knowledge consumes existing events; it publishes none in Week 4, so **no outbox and no connector for `knowledge_db`.** |

Optional, cheap, recommended if time allows: Provider already has an outbox; adding a `provider.profile_changed` event type (ids only, one Avro schema + `schema-init` registration) removes the need to wait for the 5-minute sync for provider edits. Organization has no outbox, so clinic edits stay on the Schedule. Do not build this before the pipeline works; the Schedule alone is correct.

---

## Decision 3: How ingestion jobs run

**Recommendation: Temporal workflows on `knowledge-tq` (own worker container). A CLI exists only to start them.**

| Option | Verdict | Reason |
|---|---|---|
| Celery + RabbitMQ | Reject for ingestion | Celery is already scoped by the user's own decision log to single-step jobs (notification sends, follow-up). Ingestion is parse -> chunk -> embed batches -> upsert -> activate: multi-step, partially resumable, with a visible failure story. Doing it in Celery means hand-rolling the retry/resume/state the project already got from Temporal. (Web evidence that Temporal suits this is mostly vendor blogs: directional, LOW.) |
| **Temporal** | **Accept** | Per-activity retry policies, heartbeats for long embedding batches, deterministic workflow ids give idempotent starts, Temporal UI shows each document's stages for mentor demos, reuses `libs/temporal.py`, `libs/temporal_policies.py` and the Schedules + reconciler pattern. |
| CLI doing the work | Reject | Not durable, not observable, not triggerable from the upload API. A CLI that *starts* workflows (`python -m services.knowledge.cli ingest seed_docs/`, `... reindex`, `... eval`) is the right seam for repeatable demos and CI. |

**Workflow contract (follows the existing rule: plain ids and hashes only in Temporal history, never content or bytes):**

| Workflow | Task queue | Workflow id | Started by |
|---|---|---|---|
| `IngestDocumentWorkflow(document_id, content_sha256)` | `knowledge-tq` | `ingest-<document_id>-<sha256[:12]>` (reject-duplicate) | `POST /api/knowledge/documents` after commit; CLI seed |
| `SyncCatalogWorkflow` | `knowledge-tq` | Schedule `knowledge-catalog-sync` | Temporal Schedule |
| `DrainDirtyWorkflow` | `knowledge-tq` | Schedule `knowledge-drain-dirty` | Temporal Schedule |

**Pipeline stages (activities, each idempotent):**

1. `load_blob(document_id)` -> bytes read inside the activity (never passed through Temporal; payload limit is ~2 MB).
2. `parse_pdf` -> page-tagged text (`pypdf`, BSD, pure Python; avoid PyMuPDF's AGPL). Sync CPU work runs in the activity executor thread pool. Fail non-retryable on unreadable/encrypted PDFs; record `failure_reason` on the document row.
3. `chunk` -> section-aware split (headings from font/regex, then recursive split to roughly 300-450 tokens with 10-15% overlap), keep `page_start/page_end` and `section_path`; prepend a `title > section` header to the text that is embedded (not necessarily to the text shown). Pure function, fully testable offline.
4. `embed_missing` -> hash-diff against existing chunks, call the embedder in batches (cap batch size; heartbeat after each batch).
5. `write_generation` -> insert chunks as `generation = N+1` with `ON CONFLICT (chunk_key) DO NOTHING` where `chunk_key = sha256(source_type, source_id, ordinal, text_sha, model_id)`.
6. `activate` -> **one transaction** flips `sources.active_generation` to N+1 and removes the old generation's visibility. Readers join on `chunk.generation = source.active_generation`, so a document is never half-visible; a failed run leaves the previous generation serving. This is the same "database is the final arbiter" principle as the booking constraints.

Document identity is `(source_key, content_sha256)`: re-uploading identical bytes is a no-op; changed bytes create a new generation. Store raw PDF bytes in `knowledge_db.document_blobs (bytea)`: small synthetic PDFs, transactional with the metadata row, no shared volume coupling the API and worker containers (a shared volume would be the second cross-container coupling this architecture otherwise avoids). Ship the synthetic PDFs in `services/knowledge/seed_docs/` (the Dockerfile convention copies only `libs/` and the service package) with a committed generator `scripts/generate_clinic_docs.py` (reportlab, dev-only) so the corpus is repeatable.

---

## Decision 4: Where the embedding model runs

| Option | Memory / startup | Verdict |
|---|---|---|
| In-process in the knowledge API | Model loaded per gunicorn worker (2 workers = 2 copies) plus a third in the worker and a fourth for any CLI run. Slow, memory-multiplying API cold start; first request blocks the loop unless offloaded to threads. | Reject. |
| In-process in worker only, API calls the worker | API depends on a Temporal worker for synchronous queries: wrong tool. | Reject. |
| **Separate `embedder` container** | One copy. Startup cost (a few seconds to load a ~130 MB ONNX model, model files baked into the image) is paid once and hidden behind a health check. The API and worker only need an HTTP client (already `httpx` + OTel instrumentation). | **Accept.** |
| Off-the-shelf inference server (e.g. Hugging Face TEI) | Less code, but a new third-party image/protocol to pin and justify. | Valid alternative; choose only if the thin FastAPI wrapper becomes a time sink. Not verified in this research. |

Design rules for the embedder:

- Interface: `EmbeddingProvider` protocol (`embed_passages(list[str])`, `embed_query(str)`, `model_id`, `dim`) with `HttpEmbedder` (production) and `InProcessEmbedder` (unit tests, CLI) so the topology is a configuration choice and tests need no container.
- Runtime: ONNX Runtime via `fastembed` rather than PyTorch/sentence-transformers. One source puts the footprint at about 98 MB versus about 1.1 GB for the torch stack, but this is a blog comparison (LOW); the direction (ONNX is much lighter to ship) is well established, the exact RAM and throughput must be **measured on the target machine**. The stack already ran Jaeger out of memory once during the phase gate (architecture 10.7), so set a `mem_limit` on `embedder` and record peak RSS during the first ingestion.
- Model: a 384-dimension English retrieval model (e.g. `BAAI/bge-small-en-v1.5`, 512-token limit) fits synthetic English clinic documents, small vectors keep HNSW cheap. Final pick belongs to the stack researcher/benchmark; the architecture only requires: `vector(384)` column, `embedding_model` recorded per chunk, query prefix handled inside the embedder (BGE-style models are trained with a query instruction; confirm how `fastembed` applies it before relying on it).
- Model identity is data: `chunks.embedding_model` and a `model_id` check on every search. Never mix vectors from two models in one comparison; a model change is a new generation of every source (re-embed all), not an in-place edit. The dimension is baked into the column type, so a different-dimension model is a migration.
- API contract: bounded request size (max texts and max characters), per-process concurrency limit (semaphore) so a bulk ingest cannot starve interactive query embedding. Give query embedding priority by running the worker's batch calls at lower concurrency or via a separate small queue.
- Failure behavior: embedder down -> search returns 503 (fail closed, same convention as reference checks), ingestion activities retry with backoff under Temporal. No degraded "keyword-only silently" mode.
- Trust boundary: embedder is internal-only with no published host port. It sees only chunk text and query text, never leaves the machine (the reason the user chose a local model). Document in architecture that it has no authentication on the dev network (same stated limitation as Kafka/Connect).
- Observability: it needs `setup_tracing(...)` and a `/metrics` endpoint so embed latency is visible as a span and a histogram (it is the likeliest bottleneck).

---

## Decision 5: Retrieval API and RBAC scoping

### Endpoints

| Method + path | Roles | Notes |
|---|---|---|
| `POST /api/knowledge/search` | patient, provider, front_desk, admin | Body `{query (1..500 chars), top_k (1..20, default 5), source_types?, clinic_id?, min_score?}`. **POST, not GET**, so the query text never lands in URLs, gateway/uvicorn access logs or proxies. |
| `POST /api/knowledge/documents` (multipart PDF, `clinic_id?`, `visibility`) | admin | 202 + `document_id`, starts `IngestDocumentWorkflow`. Size cap and `application/pdf` + magic-byte check. |
| `GET /api/knowledge/documents`, `GET /api/knowledge/documents/{id}` | admin (list), staff in scope (status) | Ingestion status, stage, chunk count, failure reason. Pagination per `libs.pagination` convention. |
| `GET /api/knowledge/stats` | provider, front_desk, admin | Chunk counts by source type, newest index time, dirty backlog (also feeds the dashboard). |

Response (search): `results[{chunk_id, score, content, source:{type, id, title, page_start, page_end, section}, clinic_id, visibility}]` plus `meta{model_id, embed_ms, search_ms}`. Return the **similarity score** and the citation fields: they are the "way to check relevance" and what Week 5 needs to ground and cite answers.

### Authorization model

Two orthogonal predicates, both derived from the verified token, both in SQL:

```
visibility  (role-aware)     patient            -> {public}
                             provider|front_desk -> {public, staff}
                             admin              -> {public, staff, admin}

clinic scope (tenant)        admin              -> any clinic, or all (optional clinic_id filter)
                             everyone else      -> clinic_id = token.clinic_id  OR  clinic_id IS NULL (network-wide docs)
                             requested clinic_id != own clinic  ->  403  (reuse the Analytics resolve_clinic rule)
```

Rules that must hold (each should be a test with a *negative* assertion):

1. The predicate is part of the same SQL statement as the vector ordering (`WHERE clinic_id = ... AND visibility = ANY(...) AND embedding_model = ... AND generation = active_generation ORDER BY embedding <=> :q LIMIT :k`). Filtering the top-k in Python afterwards is a leak (a restricted chunk displaces authorized ones, and its presence is observable).
2. `clinic_id` for non-admins comes only from the token. A request-supplied other clinic is 403, never "empty result", and a clinic with no data answers the same as one with data (no existence oracle, mirrors Analytics).
3. A user token with no `clinic_id` (non-admin) is 403 (Analytics precedent).
4. Service tokens never authenticate public routes (`get_current_user` accepts access tokens only). When Week 5's assistant calls retrieval it forwards the end user's access token (existing `require_internal_caller` forwarding convention) so the same filters apply; do not add a god-mode service route.
5. Visibility is assigned at ingestion: documents carry it from the upload form; operational chunks carry it from their source type (clinics/providers/availability templates = `public`; appointment-activity summaries = `staff`; cross-clinic or utilisation summaries = `admin`).
6. **Seed the synthetic corpus so RBAC tests have teeth:** at least one `public` network-wide doc, one clinic-A-only doc, one clinic-B-only doc, one `staff` SOP, one `admin` ops summary. An RBAC test that only ever has public data proves nothing.

### Query path

```
auth + RBAC (local JWKS, denylist)  ->  embed query (embedder)  ->  SET LOCAL hnsw.iterative_scan  ->  scoped vector query  ->  citations  ->  response
```

- **Filtered HNSW pitfall.** With a plain HNSW index the `WHERE` filter is applied after one index pass, so a selective clinic/visibility filter can return fewer than `top_k` rows (MEDIUM: pgvector docs and AWS/PostgreSQL.org writeups). Mitigation, in order: `SET LOCAL hnsw.iterative_scan = relaxed_order` (and a sane `hnsw.ef_search`, watch `hnsw.max_scan_tuples` default 20000), re-sort relaxed results in an outer query with the filter inside a materialized CTE; for a corpus of a few thousand chunks the planner will often choose an exact sequential scan anyway and recall is perfect. Keep the HNSW index (`vector_cosine_ops`, 384 dims is far below the index dimension limit) because the milestone is "vector storage and search in pgvector", and prove with the eval harness that filtered recall did not regress.
- Cosine distance (`<=>`), return `1 - distance` as score. Normalize-at-write if the model does not already return unit vectors.
- Optional differentiator (cheap, same DB, add after the core works): hybrid search with a generated `tsvector` column + GIN and reciprocal-rank fusion, because dense models are weak on exact names (a patient typing "Dr Rahman"). Include a dense-vs-hybrid comparison in the eval report.
- Optional: cache query embeddings in Redis keyed by `sha256(model_id + normalized_query)` (hash only, short TTL), useful under peak search traffic; skip until measured.

### Relevance checking (the milestone's "way to check relevance")

- A versioned golden set `services/knowledge/eval/golden_queries.yaml`: `{query, role, clinic_id, expected_source_ids | expected_doc_titles, must_not_return}`. Include vague/misspelled queries and negative cases ("what is the cafeteria menu" must score below `min_score` or return empty).
- `python -m services.knowledge.cli eval` computes hit@1/hit@3/hit@5 and MRR per query type and per role, prints a table, exits non-zero below a threshold, and exports the same numbers as Prometheus gauges for the dashboard. Also runs as a pytest (`integration` marker).
- `must_not_return` doubles as the RBAC regression suite.
- Surface score distributions in metrics (see below) so "retrieval got worse" is visible without rerunning eval.

---

## Recommended Project Structure

```
services/knowledge/
├── Dockerfile                 # pip install ".[knowledge]"; copies libs/ + this package only
├── app.py                     # create_app(): health, routers, JWKS key_resolver, tracing, http metrics
├── config.py                  # KnowledgeSettings(SharedSettings): KNOWLEDGE_DATABASE_URL only,
│                              #   EMBEDDER_URL, model id, chunk sizes, consumer/worker knobs
├── api/
│   ├── search.py              # POST /api/knowledge/search, scope resolution (resolve_scope)
│   ├── documents.py           # upload + status
│   └── stats.py
├── domain/
│   ├── scope.py               # role -> visibility set; clinic scope rules (pure, unit-tested)
│   ├── chunking.py            # pure functions: sections -> chunks
│   ├── render.py              # entity -> deterministic chunk text (clinic/provider/availability/activity)
│   └── contracts.py           # workflow inputs/results: ids and hashes only (test-enforced like Part A)
├── ingest/
│   ├── pdf_parse.py
│   ├── pipeline.py            # hash-diff, generation write, activate (shared by every source type)
│   └── embedder_client.py     # EmbeddingProvider protocol + HttpEmbedder + InProcessEmbedder
├── sync/
│   ├── catalog_client.py      # internal-API pulls with ServiceTokenProvider (fail closed)
│   └── projections.py         # appointment_daily upserts, dirty markers (consumer side)
├── workflows/                 # IngestDocumentWorkflow, SyncCatalogWorkflow, DrainDirtyWorkflow
├── activities/
├── worker.py                  # python -m services.knowledge.worker
├── consumer.py                # python -m services.knowledge.consumer   (group knowledge-index)
├── cli.py                     # ingest | reindex | eval  (starts workflows; no direct pipeline work)
├── repository/                # models.py (own DeclarativeBase), queries.py (scoped vector SQL)
├── migrations/                # own Alembic baseline knowledge_0001
├── eval/golden_queries.yaml
└── seed_docs/*.pdf            # committed synthetic corpus (generated by scripts/generate_clinic_docs.py)
services/embedder/
├── Dockerfile                 # pip install ".[embedder]"; model baked at build; non-root
└── app.py                     # POST /embed, /health, /metrics; bounded batch + concurrency
tests/knowledge/               # unit (chunking, scope, render), integration (pgvector), rbac, eval
```

### Structure rationale

- Mirrors `services/analytics/` and `services/notification/`, so reviewers recognise it and the isolation tests (no cross-service imports, own `DeclarativeBase`, own migrations) extend by adding a directory name.
- `domain/` is pure and infrastructure-free so chunking, rendering and scope rules are unit-testable without Docker; `ingest/pipeline.py` is the single shared "render -> hash-diff -> embed -> generation -> activate" stage so documents, catalog sync and event drain cannot drift apart.
- `cli.py` only starts workflows, so there is one code path to test.

### Core tables in `knowledge_db` (sketch)

| Table | Key columns | Purpose |
|---|---|---|
| `sources` | `(source_type, source_id)` PK, `clinic_id null`, `visibility`, `title`, `active_generation`, `content_sha256` | One row per indexable thing (document, clinic, provider, provider_availability, activity day). The atomic-activation pivot. |
| `chunks` | `id`, `chunk_key unique`, `source_type`, `source_id`, `generation`, `ordinal`, `content`, `text_sha256`, `embedding vector(384)`, `embedding_model`, `clinic_id null`, `visibility`, `page_start/end`, `section`, `metadata jsonb` | HNSW (`vector_cosine_ops`) on `embedding`; btree on `(clinic_id, visibility, source_type)`. Clinic/visibility are denormalized onto chunks so the vector query needs no join before filtering. |
| `documents`, `document_blobs` | status, stage, failure_reason, page_count; bytea | Upload metadata and raw bytes. |
| `dirty_sources` | `(source_type, source_id)` PK, `marked_at` | Coalescing queue for the drain. |
| `entity_snapshot` | `(entity_type, entity_id)`, `name`, `payload jsonb`, `fetched_at` | Local reference copy so event-driven chunks can be rendered without synchronous cross-service calls (the "event-fed copy" Part A deferred, D-08). |
| `appointment_daily` | `(clinic_id, provider_id, day)` + counters | De-identified activity projection. **No patient or appointment ids.** |
| `processed_events` | `(event_id, consumer)` | Via `libs.events.idempotency.create_processed_events_table`. |

---

## Architectural Patterns

### Pattern 1: Signal, then pull (thin events, content via owner API)
**What:** Kafka event says an aggregate changed; the consumer records "dirty" and a worker later pulls current content from the owner through a service-token internal route.
**When:** Events are intentionally PHI-free/id-only (true here) and the consumer needs human-readable content.
**Trade-offs:** + no PHI/names on the bus, + reads current truth not a stale event copy, + reuses the M2 poller idea. - eventual consistency and an extra hop; needs new export routes on owners.

### Pattern 2: Hash-diff + generation swap (idempotent re-index)
**What:** Deterministic render -> `text_sha256` -> embed only changed -> write a new generation -> atomically flip `active_generation`.
**When:** Every ingestion path (upload, sync, drain).
**Trade-offs:** + retries and replays are safe, + no half-visible documents, + re-embedding cost proportional to change. - old generations need a janitor (a small reconcile step in the drain workflow).

### Pattern 3: Coalescing dirty queue between events and embeddings
**What:** Consumer writes a dirty marker (PK-deduplicated) and counters; a Schedule-driven drain batches the embedding work.
**When:** Event rate far exceeds useful re-index rate (booking storms).
**Trade-offs:** + bounded embedder load, + consumer never blocks on the model, + failure of the embedder never lags Kafka. - freshness floor equal to the drain interval (state it: seconds to a minute).

### Pattern 4: Authorization in the query, not after it
**What:** Role and clinic predicates are bound parameters in the vector SQL.
**Example:**
```python
# services/knowledge/repository/queries.py (sketch)
SEARCH_SQL = text("""
  WITH hits AS MATERIALIZED (
    SELECT c.id, c.content, c.source_type, c.source_id, c.page_start, c.page_end,
           c.clinic_id, c.visibility, 1 - (c.embedding <=> :qvec) AS score
    FROM chunks c
    JOIN sources s ON s.source_type = c.source_type AND s.source_id = c.source_id
                  AND s.active_generation = c.generation
    WHERE c.embedding_model = :model_id
      AND c.visibility = ANY(:visibilities)
      AND (:all_clinics OR c.clinic_id = :clinic_id OR c.clinic_id IS NULL)
    ORDER BY c.embedding <=> :qvec
    LIMIT :candidates
  )
  SELECT * FROM hits ORDER BY score DESC LIMIT :top_k
""")
# before executing: await db.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
```
**Trade-offs:** + no leak by construction, + testable with negative cases. - needs the iterative-scan setting for recall; a join to `sources` is on the hot path (denormalize `active` onto chunks if it measures slow).

### Pattern 5: Provider interface for the embedder
**What:** `EmbeddingProvider` protocol with HTTP and in-process implementations.
**When:** Always; keeps tests container-free and keeps the model swappable.
**Trade-offs:** small indirection; prevents the model from leaking into API code.

---

## Data Flow

### Key Data Flows

1. **PDF upload:** admin `POST /api/knowledge/documents` -> row + blob committed -> start `ingest-<doc>-<sha12>` (reject-duplicate) -> worker: parse -> chunk -> embed missing (embedder) -> write generation -> activate -> document `ready`. Status via `GET`.
2. **Seed/demo:** `cli ingest seed_docs/` calls the same upload path for each committed PDF; `cli reindex` starts the catalog sync once; `cli eval` runs the golden set.
3. **Catalog (clinics, providers, departments):** Schedule -> `SyncCatalogWorkflow` -> Organization/Provider internal export routes (service token) -> render -> hash-diff -> embed changed -> generation swap; deactivated entities drop out.
4. **Schedule change:** Provider writes `provider.schedule_changed` (existing outbox/Debezium) -> `knowledge-consumer` claims event + marks `(provider_availability, provider_id)` dirty -> next drain pulls `/internal/providers/{id}/availability` -> re-render -> embed -> activate.
5. **Appointment activity:** `appointment.*` -> consumer claims event, increments `appointment_daily`, marks `(activity, provider, day)` dirty (drops `patient_id`) -> drain renders summary using `entity_snapshot` names -> embed -> activate (visibility `staff`).
6. **Search:** gateway -> knowledge API (verify JWT locally, denylist) -> scope from token -> embedder -> scoped HNSW query -> results with scores and citations. Trace spans: gateway > knowledge > embedder + SQL (one trace, W3C `traceparent` through the existing httpx instrumentation).

```
Search:  Client -> Gateway -> knowledge API -> embedder      (query vector)
                                   └──────-> knowledge_db    (WHERE role+clinic, ORDER BY <=>)
Ingest:  Admin  -> knowledge API -> documents+blob -> start workflow -> knowledge-worker
                                   parse/chunk -> embedder(batches) -> chunks(gen N+1) -> activate
Freshness: Kafka(provider/appointment) -> knowledge-consumer -> dirty_sources/appointment_daily
           Schedule -> DrainDirty / SyncCatalog -> owners' /internal routes -> embedder -> chunks
```

---

## Observability

**Prometheus jobs (new, all scraped inside the Compose network, metrics ports never published to the host, no entity ids in labels, per the existing test):** `smarthealth-knowledge` (API, multiprocess mode like the other APIs via the image default command), `smarthealth-knowledge-worker` (9100 app + 9464 Temporal SDK, as for the other workers), `smarthealth-knowledge-consumer` (base metrics already provide `events_consumed_total`, `event_processing_seconds`, `event_end_to_end_lag_seconds`, `dlq_events_total`, `kafka_consumer_lag`), `smarthealth-embedder`.

**Domain metrics to add (RAG-specific; the repo's dashboards cover none of this):**

| Metric | Type / labels | Why |
|---|---|---|
| `knowledge_search_seconds` | histogram `{stage=embed\|vector\|total}` | Where the latency is; NFR-style threshold lines like the booking dashboard. |
| `knowledge_search_results` / `knowledge_search_top_score` | histograms | Retrieval-quality drift without rerunning eval. |
| `knowledge_search_empty_total` | counter `{reason=no_match\|below_min_score}` | Gaps in the corpus. |
| `knowledge_search_denied_total` | counter `{reason=role\|clinic}` | RBAC denials visible. |
| `knowledge_ingest_documents_total` | counter `{outcome}` | Success/failure. |
| `knowledge_ingest_stage_seconds` | histogram `{stage=parse\|chunk\|embed\|write\|activate}` | Bottleneck per stage. |
| `knowledge_chunks` | gauge `{source_type}` | Index size. |
| `knowledge_dirty_sources` | gauge | Backlog; alert-worthy if it never drains. |
| `knowledge_index_freshness_seconds` | gauge | Age of the oldest dirty marker (the honest freshness number). |
| `knowledge_embedder_request_seconds`, `knowledge_embedder_batch_size` | histograms | Embedder is the likely bottleneck. |
| `knowledge_eval_hit_at_k`, `knowledge_eval_mrr` | gauges `{k}` | Last eval run results on the dashboard. |

**Traces:** spans for `embed_query`, `vector_search`, and per ingest stage; consumer spans follow the existing `traceparent` header convention (consumer base already makes them children of the producer span). Do not install the OTel confluent-kafka instrumentation (the repo deliberately avoids it, architecture 10.7).

**Logs (PHI rule, enforce by test like Part A):** never log or put in a span attribute the query text, chunk content or document text; log `query_len`, `query_sha256[:8]`, `top_k`, role, result count, scores, ids. Patient queries about symptoms are PHI-adjacent even though the corpus is synthetic. Add the seeded-sentinel test the repo already uses ("none of six seeded PHI values appeared in any log") with a sentinel query string.

**Grafana:** one provisioned dashboard `smarthealth-knowledge` (allowUiUpdates false, uid/metric names checked by the existing static dashboard test): search latency by stage, top-score distribution, empty-result rate, ingest outcomes and stage time, dirty backlog + freshness, embedder latency, consumer lag/DLQ, eval hit@k. Reuses the Prometheus and Jaeger datasources; no new datasource needed (do not give Grafana a DB role on `knowledge_db`).

---

## Docker Compose Changes (`infra/docker-compose.yml`)

| Change | Detail |
|---|---|
| `postgres` image | `postgres:15-trixie` -> `pgvector/pgvector:0.8.7-pg15-trixie` (verified tag). Existing `max_connections`, `wal_level=logical`, `max_slot_wal_keep_size` command unchanged. |
| `db-init` | Add `KNOWLEDGE_DB_PASSWORD`; `knowledge` in `SERVICES`; `CREATE EXTENSION IF NOT EXISTS vector` in `knowledge_db` as superuser. |
| `embedder` (new) | Own image, no `depends_on` on app infra, healthcheck on `/health` that only passes after the model is loaded (long `start_period`), `mem_limit`, no published port. |
| `knowledge` (new) | Same shape as `analytics`: runs Alembic then gunicorn; `depends_on` `db-init`, `schema-init`/Kafka only as the `x-app-depends-on` anchor dictates, `embedder` healthy. Pool `3+2`. |
| `knowledge-worker` (new) | Same image, command `python -m services.knowledge.worker`; depends on `temporal`, `knowledge` healthy (migrations), `embedder` healthy; heartbeat-file healthcheck; client-secret Compose secret for the service token; no host port. |
| `knowledge-consumer` (new) | Same image, `python -m services.knowledge.consumer`; `KNOWLEDGE_CONSUMER_START=earliest`; depends on `knowledge` (migrated), Kafka, Schema Registry; heartbeat healthcheck; pool `2+2`. |
| `kafka-init` | Run the updated `create-topics.sh` (new DLQ topic). |
| `prometheus.yml`, Grafana | 4 jobs, 1 dashboard; update the target-count test and the compose connection-budget comment/test. |
| Gateway env | `KNOWLEDGE_URL`. |
| Debezium / connectors | **No change** (knowledge does not publish events in Week 4). |
| Startup order | postgres -> db-init -> knowledge (migrations) -> {knowledge-worker, knowledge-consumer}; embedder independent but gates worker and API health. Mirrors the existing two-hop pattern (e.g. analytics API before analytics-consumer). |

Host resources: 4 more containers on a stack that already OOM-killed Jaeger once. Budget Docker Desktop memory before starting the embedder work, and measure rather than assume.

---

## Anti-Patterns

### Anti-Pattern 1: Reading another service's database to build the index
**What people do:** Point the indexer at `provider_db`/`scheduling_db` read replicas because "it is only reads".
**Why it's wrong:** Violates the asserted isolation (roles are refused across DBs), couples schemas, bypasses clinic scoping and soft-delete semantics, and silently makes the knowledge layer a PHI-adjacent consumer.
**Do this instead:** Internal export routes on the owners, service token, `allowed_services={"knowledge"}`.

### Anti-Pattern 2: Embedding on the event path or 1:1 with events
**What people do:** Embed inside the Kafka handler (or inside the booking transaction/outbox path).
**Why it's wrong:** Peak booking traffic becomes embedder traffic, consumer lag grows, and an embedder outage stalls the partition; it also contradicts the repo's rule that the accept path must not gain work.
**Do this instead:** Consumer writes dirty markers; a Schedule-driven drain batches embeddings.

### Anti-Pattern 3: Filtering by role/clinic after retrieval
**What people do:** Fetch top-k then drop what the caller cannot see.
**Why it's wrong:** Restricted chunks crowd out authorized ones (starvation), timing and counts leak existence, and it breaks as soon as k changes.
**Do this instead:** Predicate in SQL from the token; iterative index scan for recall; RBAC negative tests.

### Anti-Pattern 4: Storing patient identity in the vector store
**What people do:** Embed "Patient <id> booked Dr X" appointment records.
**Why it's wrong:** Even an opaque `patient_id` plus slot times is linkable PHI; vectors and chunk text are hard to delete and are about to be fed to an LLM in Week 5. Patient deactivation would require purging embeddings.
**Do this instead:** De-identified per-(provider, day) aggregates only; drop `patient_id` at the consumer; patient-specific questions ("my appointments") are live calls with the user's token in Week 5.

### Anti-Pattern 5: Embedding slot rows as "availability"
**What people do:** One chunk per slot.
**Why it's wrong:** Stale on arrival, thousands of re-embeds, and a semantic match on a time string is worse than a SQL query.
**Do this instead:** Embed availability *templates*; answer "what is open this week" with a live slot query as an assistant tool.

### Anti-Pattern 6: Mixing vector spaces / hidden model drift
**What people do:** Upgrade or swap the embedding model and keep old chunks.
**Why it's wrong:** Distances between different models' vectors are meaningless; results degrade silently.
**Do this instead:** `embedding_model` on every chunk, filtered at query time; a model change is a full re-embed generation.

### Anti-Pattern 7: Dumping ML dependencies into the shared `pyproject.toml` dependencies
**What people do:** `pip install fastembed` into the project.
**Why it's wrong:** Every service image (all built from `pip install .`) grows by ONNX/model tooling; slower builds and larger attack surface everywhere.
**Do this instead:** Optional extras `knowledge` and `embedder`, installed only by their Dockerfiles.

### Anti-Pattern 8: Passing PDF bytes or chunk text through Temporal or Kafka
**What people do:** Put file contents in workflow input/results.
**Why it's wrong:** Payload limits, history bloat, content (potentially sensitive) in a replayed history, and it breaks the repo's "ids and hashes only" workflow contract test.
**Do this instead:** ids + content hash in, read bytes from `knowledge_db` inside the activity.

### Anti-Pattern 9: Logging queries
**What people do:** `log.info("search", query=q)` for debugging, or GET with `?q=` in the URL.
**Why it's wrong:** Free-text symptom queries land in access logs, traces and the gateway; the repo asserts no PHI in logs.
**Do this instead:** POST body, log length/hash only, sentinel test.

---

## Scaling Considerations

| Concern | Demo (hundreds of chunks) | Network (100k chunks) | Large (1M+) |
|---|---|---|---|
| Vector search | HNSW present, planner may use exact scan; recall perfect | HNSW with `iterative_scan`, tune `ef_search`; partial indexes unnecessary | Consider partitioning by `clinic_id`, larger `maintenance_work_mem` for index builds, dedicated read replica; pgvector halfvec/quantization |
| Embedding throughput | Single embedder, CPU; ingest is a one-off | Horizontal embedder replicas behind the service name, bigger batches, GPU only if needed | Dedicated inference server (TEI/vLLM-style), queue per priority |
| Freshness | Drain every 30-60 s | Shorter drain, per-source coalescing already bounds work | Event-carried content for hot entities; batch windows by clinic |
| Postgres | Shared server, own DB, small pool | Separate Postgres instance for `knowledge_db` (the DB-per-service seam already allows it: only the URL changes) | Same |
| Peak booking window | Dirty-marker upserts only; zero embedder load from events | Same | Same; consumer parallelism up to the 3 partitions |

First bottleneck: **embedder CPU** (ingest and the query-embed hop share it). Second: **filtered HNSW recall/latency** once clinic cardinality grows.

---

## Integration Points

### External services
None. No data leaves the machine (local model); the layer adds no outbound third-party dependency in Week 4. (Week 5's LLM provider is the first external call and is out of scope.)

### Internal boundaries

| Boundary | Communication | Notes |
|---|---|---|
| Gateway -> knowledge | HTTP proxy, existing route table | `/internal` remains unroutable; per-IP limits apply (consider a tighter budget for `/search`: it costs an embed call). |
| knowledge API/worker -> Organization, Provider | Sync HTTP, service token (`aud` per target), new `/internal/catalog/*` routes | Fail closed 401/403/5xx -> retry; 404 for out-of-scope is not applicable (service export is network-wide by design, scoped to the `knowledge` client only). |
| knowledge -> embedder | Internal HTTP, no auth on dev network | Bounded batch/concurrency; 503 on outage. |
| Kafka -> knowledge-consumer | Avro + Schema Registry via `libs.events.consumer`, group `knowledge-index`, DLQ per group | Idempotent by `claim_event` in the effect transaction. Existing "no non-idempotent consumers on these topics" rule holds. |
| knowledge-worker -> Temporal | `knowledge-tq`, ids/hashes only | Same worker bootstrap, heartbeat, metrics conventions. |
| knowledge -> Identity | JWKS (cached), service-token mint | Existing `JwksClient` and `ServiceTokenProvider`. |
| Week 5 assistant -> knowledge (future) | `POST /api/knowledge/search` with the user's forwarded access token | No special route; same RBAC. |

---

## Suggested Build Order (with dependencies)

```
[1] Infra + skeleton ──┬─> [3] Embedder ───────────────┐
                       │                                ├─> [5] Ingestion pipeline ─┬─> [6] Retrieval API + RBAC ─> [7] Eval harness
[2] Synthetic PDFs +   ┘                                │                           │
    pure parse/chunk ───────────────────────────────────┘                           └─> [8] Catalog sync ─> [9] Event freshness
                                                                                                          \
                                                                       [10] Observability dashboard + [11] Docs/decision record (continuous, finish last)
```

| # | Step | Depends on | Delivers / done when | Modified existing |
|---|---|---|---|---|
| 1 | **Infra + service skeleton.** pgvector image swap, `db-init` (`knowledge_db`, extension), `services/knowledge` app factory, config, Alembic `knowledge_0001`, health, JWKS auth, gateway route, Prometheus job, pyproject extras, isolation tests extended. | none | `docker compose up` still healthy on the **existing volume**; `/api/knowledge/stats` answers 200/401/403 correctly; `vector` extension present; connection-budget test updated. | postgres image, `db-init`, gateway route table, compose, prometheus, test budget |
| 2 | **Synthetic corpus + pure parse/chunk.** `scripts/generate_clinic_docs.py`, committed PDFs (service catalogue, policies incl. a staff-only SOP, provider bios, FAQs, clinic-A-only and clinic-B-only docs), `pdf_parse`, `chunking`, golden queries drafted alongside. | none (parallel with 1) | Unit-tested chunker over the real PDFs with page/section metadata; golden set v0 exists. | none |
| 3 | **Embedder.** Container + `EmbeddingProvider` (HTTP + in-process), model baked, health gating, metrics/tracing; measure RSS and chunks/s. | 1 (compose conventions) | `/embed` returns 384-d vectors for a batch; peak memory and throughput recorded in the docs. | compose, prometheus |
| 4 | **Service-token plumbing.** Identity client entry + secret, new `/internal/catalog/*` routes in Organization and Provider, `allowed_services` extension. | 1 | Token for client `knowledge` can read the exports; other clients are 403; no-token is 401; route tests like existing internal-route tests. | Identity, Organization, Provider |
| 5 | **Ingestion pipeline.** Worker, `IngestDocumentWorkflow`, activities, generation/activate logic, upload + status API, CLI `ingest`. | 1, 2, 3 | Seed PDFs become chunks with vectors; re-ingest of identical bytes is a no-op; killing the worker mid-run resumes; a failed run keeps the previous generation visible. | none |
| 6 | **Retrieval API + RBAC.** `resolve_scope`, scoped SQL, iterative scan, citations, `min_score`, no-query-logging test. | 1, 3, 5 | Semantic queries return cited chunks with scores; RBAC negative tests pass for all four roles and two clinics; filtered recall verified. | none |
| 7 | **Eval harness.** `cli eval`, hit@k/MRR, negative cases, gauges. | 6 (and golden set from 2) | Report printed and exported; threshold gate in tests; dense-vs-hybrid optional comparison. | none |
| 8 | **Catalog sync.** `SyncCatalogWorkflow` + Schedule, render functions, `entity_snapshot`, deactivation handling. | 4, 5 | Clinics/providers/availability searchable ("cardiologist at Clinic A"); deactivated provider disappears; no embeddings when nothing changed. | none |
| 9 | **Event-driven freshness.** `knowledge-consumer`, DLQ topic + catalog group entry, `appointment_daily`, dirty markers, `DrainDirtyWorkflow` Schedule. | 8 (names from snapshot), 5 | Schedule change appears in search within one drain interval; replay of the same event changes nothing; 1000 appointment events cause O(distinct dirty chunks) embeds, not 1000. | `libs/events/catalog.py`, `create-topics.sh` |
| 10 | **Observability.** Domain metrics (instrumented as you go in 5-9), Grafana dashboard, Jaeger trace gateway > knowledge > embedder, static dashboard test. | 6, 9 | One provisioned dashboard, one connected search trace verified through Jaeger's API. | grafana, prometheus |
| 11 | **Docs + decision record.** `docs/architecture.md` new section (flows, decisions, limitations), README stack/setup, dashboard decision entries. | all | Graded "defensible reasoning" deliverable: record hybrid sync, Temporal-over-Celery, separate embedder, de-identification, availability-as-templates, SQL-level RBAC with their costs. | docs |

Parallelism: 1 and 2 start together; 3 and 4 run in parallel once 1 lands; 8 can start as soon as 5 and 4 are done while 6/7 proceed.

Roadmap phase grouping suggestion: **Phase A** = steps 1-4 (foundation: infra, skeleton, embedder, token plumbing); **Phase B** = 5 (document ingestion pipeline); **Phase C** = 6-7 (retrieval + RBAC + relevance eval); **Phase D** = 8-9 (operational data: sync + events); **Phase E** = 10-11 (observability + documentation), with metrics instrumentation threaded through B-D rather than deferred.

---

## Gaps and Items Needing Phase-Level Research

| Gap | Confidence now | Resolve by |
|---|---|---|
| Embedding model choice, peak RSS, chunks/sec on the target machine, and how `fastembed` applies BGE query prefixes | LOW (blog data only) | A short benchmark spike at step 3; record numbers in the docs. |
| Filtered HNSW behavior at this corpus size (does the planner use the index; recall with `relaxed_order`; need for `materialized` re-sort) | MEDIUM | Spike in step 6 with the eval harness; choose settings from measurements. |
| PDF parsing quality on multi-column/table-heavy synthetic PDFs (`pypdf` text order, headings) | MEDIUM | Generate PDFs with simple structure first; add table cases only if the eval shows loss. |
| Temporal activity executor sizing for sync CPU work and heartbeat timeouts | MEDIUM | Follow the existing visit-worker setup; verify with a large PDF. |
| Whether Provider/Organization exports need a `knowledge`-specific rate bound under a large catalog | LOW (small data here) | Page size cap + `X-Total-Count` convention; revisit only if the catalog grows. |
| Event-carried profile events (`provider.profile_changed`) vs Schedule-only for provider edits | design choice | Defer past Phase D unless freshness of provider profile edits is demonstrated as a requirement. |
| Hybrid (tsvector + RRF) value over dense-only for name queries | MEDIUM | Decide after the first eval report. |

## Sources

- Repo ground truth (HIGH): `docs/architecture.md` (sections 2, 4e, 5a, 10.2, 10.6-10.9), `infra/docker-compose.yml`, `infra/postgres-init/create-service-databases.sh`, `infra/kafka/create-topics.sh`, `libs/events/catalog.py`, `libs/events/consumer.py`, `libs/events/idempotency.py`, `libs/events/schemas/*.avsc`, `libs/auth/internal.py`, `libs/auth/service_tokens.py`, `services/identity/api/internal.py`, `services/provider/api/internal.py`, `services/organization/api/internal.py`, `services/analytics/{app,config,consumer}.py` and `api/analytics.py` (scope rule), `services/gateway/routing.py`, `services/analytics/Dockerfile`, `pyproject.toml`, `docs/smarthealth_part_b.md`.
- Docker Hub v2 API, `pgvector/pgvector` tags: `0.8.7-pg15-trixie` present (HIGH, primary registry).
- PyPI JSON API versions at research time: fastembed 0.9.1, pgvector (python) 0.5.1, pypdf 7.3.0, sentence-transformers 6.3.0, onnxruntime 1.32.0, pymupdf 2.2 (AGPL/commercial dual license), reportlab 5.1.3, langchain-text-splitters 1.2.0 (HIGH for versions; pin only what the stack researcher selects).
- pgvector 0.8.0 iterative index scans and filtered-search behavior: [AWS Database Blog: pgvector 0.8.0 on Aurora PostgreSQL](https://aws.amazon.com/blogs/database/supercharging-vector-search-performance-and-relevance-with-pgvector-0-8-0-on-amazon-aurora-postgresql), [PostgreSQL.org pgvector 0.8.0 release](https://www.postgresql.org/about/news/pgvector-0.8.0-released-2952/), [pgEdge pgvector iterative index scans](https://docs.pgedge.com/pgvector/v0-8-5/iterative-index-scans/), [Crunchy Data hybrid search patterns](https://crunchydata.com/blog/hybrid-vector-search) (MEDIUM: several agreeing sources via web search, not read in full).
- Embedding runtime footprint: [FastEmbed vs Hugging Face comparison](https://markaicode.com/vs/fastembed-vs-hugging-face/) (LOW: unattributed blog; direction only).
- Temporal vs Celery for ingestion: [Rapidflare on Temporal ingestion](https://temporal.io/blog/how-rapidflare-built-a-million-document-ingestion-pipeline-for-agents-on-temporal), [StackAI Celery to Temporal](https://www.stackai.com/blog/how-stackai-moved-from-celery-to-temporal) (LOW: vendor-adjacent; the decision rests mainly on the repo's own recorded rule, not on these).

---
*Architecture research for: GenAI data-preparation + retrieval layer on SmartHealth (v2.0 Part B Week 4)*
*Researched: 2026-12-06*
