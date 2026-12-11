# Project Research Summary

**Project:** SmartHealth — v2.0 Part B GenAI Layer, Week 4 (Data Preparation + Retrieval)
**Domain:** Local-first RAG ingestion and semantic retrieval for a healthcare-operations platform
**Researched:** 2026-12-06
**Confidence:** MEDIUM

Synthesized from `STACK.md`, `FEATURES.md`, `ARCHITECTURE.md` and `PITFALLS.md` in this directory. The synthesis was returned as text by the synthesizer agent (its file write was blocked) and persisted by the orchestrator; nothing was added beyond the four files.

## Executive Summary

A local-first RAG layer: synthetic clinic PDFs and stable operational facts (clinics, departments, providers, specialties, availability templates) are parsed, chunked, embedded locally, stored in pgvector in a new `knowledge_db`, and searched through an authenticated, role-scoped API.

- **Stack:** `pgvector/pgvector:0.8.7-pg15-trixie` (drop-in for `postgres:15-trixie`); `fastembed 0.9.1` (ONNX, no torch) with `BAAI/bge-small-en-v1.5` (384-d, int8); `pdfplumber 0.11.11`; `semchunk 4.1.1`; SQLAlchemy 2.0.52 + asyncpg 0.31.0 + `pgvector` 0.5.1. No LangChain/LlamaIndex, no separate vector DB, no hosted embedding API.
- **Architecture:** a new `knowledge` service owns `knowledge_db`. Ingestion and sync run as Temporal workflows on `knowledge-tq`. Kafka is a change signal only (events are id-only; Clinic, Department and provider-profile edits emit no events), so content is pulled from new internal catalog export routes. Content-hash diff, then a generation swap in one transaction.
- **Authorization** is a SQL predicate in the same statement as `ORDER BY embedding <=> q`, never post-filtering.
- **Main risks:** memory headroom (binding), query/document prefix mismatch and filtered-HNSW under-return, PHI leakage via appointment data, cross-service scope creep.

## Key Findings

### Recommended Stack
See `STACK.md`. Versions verified by the stack researcher. Embedding model chosen from a 20-query, 22-chunk sample on the research machine (bge-small hit@1 18/20, MRR 0.950; same as bge-base at 4x the cost); fallback all-MiniLM-L6-v2. HNSW (m=16, ef_construction=64) with `vector_cosine_ops`. `CREATE EXTENSION vector` must run as superuser in `infra/postgres-init/create-service-databases.sh`, not in Alembic. New libraries go in optional extras so the other service images do not grow. Do not add: sentence-transformers/torch, PyMuPDF (AGPL), docling/unstructured/OCR, LangChain/LlamaIndex, a separate vector DB, hosted embedding APIs, rerankers, eval frameworks.

### Expected Features
See `FEATURES.md`. Table stakes: layout-aware parsing, table rows rewritten as sentences, one chunk per unit of meaning, idempotent content-hash upsert, SQL metadata filters, effective-date handling, citations, golden-query set with recall@k and MRR. Differentiators in priority order: hybrid search (tsvector + vector, RRF k=60), a `provider.schedule_changed` consumer, a scheduled hash reconciler, metrics/explain mode, a rule-based PHI scrubber behind a source allow-list. Anti-features: embedding Patient-service data or any patient-keyed record, per-appointment rows, concrete slot state, post-filtering, OCR, embedding on the write path.

### Architecture Approach
See `ARCHITECTURE.md`. One image with three roles (api, worker, consumer), shaped like `services/analytics`. Separate `embedder` container with an `EmbeddingProvider` interface. `POST /api/knowledge/search` (POST keeps queries out of URLs and logs). New internal export routes on Organization and Provider; Identity gets a `knowledge` service client. Prometheus jobs, one Grafana dashboard, RAG-specific metrics; never log or trace query text.

### Critical Pitfalls
See `PITFALLS.md` (20 pitfalls). Top five mitigations: (1) a two-function embed API with a token budget and zero truncated chunks; (2) `SET LOCAL hnsw.iterative_scan = relaxed_order`, never session `SET`; (3) role and clinic predicates in the same SQL statement as the vector search; (4) a source allow-list with no Patient client, `patient_id` dropped at the consumer, ids/hashes/counts only in logs, canary and isolation tests; (5) deterministic chunk keys, generation swap in one transaction, run-twice/shrink/kill-mid-ingest tests.

## Conflicts Between the Research Files and Recommendations

| Topic | Conflict | Recommendation |
|-------|----------|----------------|
| "Appointments" scope | ARCHITECTURE includes de-identified `appointment_daily` aggregates; FEATURES defers them and calls per-appointment rows an anti-feature | Week 4 embeds appointment policy and vocabulary only (statuses, check-in window, no-show grace, cancellation rules, from documents). Aggregates need an explicit owner decision. If deferred, the consumer handles `provider.schedule_changed` only |
| Temporal vs Celery | ARCHITECTURE: Temporal, citing a repo rule not reproduced in the four files; PITFALLS: do not use both | Temporal only; confirm the rule in the project's own docs |
| Embedder topology | ARCHITECTURE/PITFALLS: separate container; STACK: model baked into the knowledge image, `WEB_CONCURRENCY=1`, mem_limit about 900 MB | Separate `embedder` container behind the interface; decide in Phase A from the measured budget; fall back to in-process single-worker if it does not fit |
| Embedding model | STACK chose bge-small from measurements on the research machine; others rate it LOW until measured on the target VM | Keep provisional; Phase A benchmark on the target VM (peak RSS, chunks/s, query p50, offline start, query/passage prefix handling). The golden set on the finished corpus is the real judge |
| PDF parser | pdfplumber (STACK, PITFALLS) vs pypdf (ARCHITECTURE) vs PyMuPDF4LLM/Docling (FEATURES) | pdfplumber; avoid PyMuPDF (AGPL); pypdf fallback; confirm on hard-case fixtures |
| Chunk size | 200-350 / 300-450 / 150-350 tokens | Start at 200-350 minus prefix tokens; tune on the golden set |
| asyncpg vector codec | PITFALLS: `register_vector` required; STACK verified it is not with pgvector-py 0.5.1 | Follow the verified result; keep a round-trip test |
| Upload endpoint | ARCHITECTURE: admin `POST /documents`; PITFALLS: none in Week 4 | CLI seed ingestion for Week 4; admin upload optional, admin-only, with size/MIME/magic-byte checks |
| Hybrid search timing | FEATURES: right after the baseline; ARCHITECTURE: after the first eval | Decide at the end of the retrieval phase from eval numbers |

## Implications for Roadmap

Binding constraint: the Docker VM has about 1.7 GiB free (27 containers use about 5.9 of 7.65 GiB). No file sums the four new containers; measure first. Connection budget is 241 of 297 now and about 275 after the change; the test and the compose comment must be updated together. The Postgres image swap (never the bookworm tag; never `down -v`) is the first, blocking step.

### Phase A: Foundation
pgvector image swap and `knowledge_db` bootstrap; service skeleton, Alembic baseline, JWKS auth, gateway route; embedder (or fallback) with benchmark and offline start; Identity/Organization/Provider export routes with allow-list tests; connection-budget test update; a `docker stats` snapshot. Research spike: embedder benchmark, topology, prefix handling.

### Phase B: Corpus and ingestion
Synthetic PDF generator with a seed and committed PDFs including hard cases (two-column, multi-page table with repeated header, header/footer, an image-only page that must fail loudly); pdfplumber parse with a quality gate; structure-aware chunking; fact-card renderers; a shared hash-diff pipeline; `IngestDocumentWorkflow`; golden-query v0 drafted alongside the corpus. Research spike: extractor choice on hard-case fixtures.

### Phase C: Retrieval, RBAC and eval
Pure `resolve_scope`; `POST /api/knowledge/search` with citations and no vectors in the response; scoped SQL with `SET LOCAL`; negative RBAC tests (4 roles, 2 clinics); no-query-text-logging canary; eval CLI with hit@1/3/5 and MRR, a random-embedder sanity check and a non-skippable pytest marker; `EXPLAIN` test with seqscan off. Light spike: filtered-HNSW settings.

### Phase D: Catalog sync and events
`SyncCatalogWorkflow` on a Schedule; entity snapshots and deactivation handling; consumer for `provider.schedule_changed` (appointment handling only if the owner approves); `DrainDirtyWorkflow`; replay-idempotency and O(distinct dirty) embed tests. Can be cut back to the reconciler if time is short. Owner decision needed on appointments.

### Phase E: Hybrid, observability and docs
tsvector/GIN with RRF behind a flag and a vector-only vs hybrid comparison; domain metrics; OTel spans with counts and ids only; Grafana dashboard; explain mode; architecture doc section, README, decision record, re-embed runbook.

## Confidence Assessment

| Area | Confidence | Notes |
|------|------------|-------|
| Stack | HIGH on versions and the pgvector path (verified); MEDIUM on embedding quality | Small relevance sample; research machine is not the target VM |
| Features | MEDIUM | The PHI legal position is practitioner-based; confirm with a compliance reviewer |
| Architecture | MEDIUM-HIGH | Integration points read from the repo; sizing MEDIUM/LOW |
| Pitfalls | MEDIUM-HIGH | pgvector facts verified; torch RAM estimates LOW-MEDIUM |

### Gaps to Address
- Memory budget for the four new containers (Phase A measurement).
- Embedding model on the target VM (Phase A benchmark) and embedder topology.
- Appointment scope (owner decision before Phase D).
- Filtered HNSW at this corpus size (Phase C); chunk size (Phase C eval).
- Realistic PDF layouts (Phase B spike); golden-set quality (hand-written in Phase B, not generated by the embedder).
- PHI legal position (compliance review).
- Week 5 prompt-injection hygiene: keep doc_id and page provenance and strip hidden text in Week 4.

## Sources
- `.planning/research/STACK.md`, `FEATURES.md`, `ARCHITECTURE.md`, `PITFALLS.md` (this milestone's researchers; each lists its own sources and confidence).

---
*Research completed: 2026-12-06*
*Ready for roadmap: yes, subject to the owner decisions on appointments and embedder topology and the Phase A measurements.*
