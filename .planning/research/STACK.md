# Stack Research

**Domain:** GenAI data-preparation + retrieval layer (Part B, Week 4) added to an existing FastAPI/Postgres microservice platform
**Researched:** 2026-12-06
**Confidence:** HIGH (versions read from the PyPI JSON API and the Docker Hub v2 API on 2026-12-06; the pgvector, asyncpg, SQLAlchemy, image-swap, PDF and embedding results below were reproduced by running them, not taken from blog posts)

**Scope:** only what is NEW for this milestone. The v1.0 stack (Python 3.12, FastAPI 0.141.1, SQLAlchemy 2.0.52 async, asyncpg 0.31.0, Alembic 1.19.2, Postgres 15, Redis, Celery/RabbitMQ, Kafka, Temporal, OTel) is not re-researched and is not changed.

## Bottom line (the five decisions)

| # | Decision | Choice |
|---|----------|--------|
| 1 | Postgres image | Replace `postgres:15-trixie` with `pgvector/pgvector:0.8.7-pg15-trixie` (drop-in) |
| 2 | Embedding runtime | **fastembed 0.9.1 (ONNX Runtime), not sentence-transformers/PyTorch** |
| 3 | Embedding model | **BAAI/bge-small-en-v1.5**, 384 dim, MIT, int8 ONNX build |
| 4 | Vector index and metric | **HNSW + `vector_cosine_ops`** on a `vector(384)` column, queried with `<=>`, `hnsw.iterative_scan` on for filtered search |
| 5 | PDF parsing / chunking | **pdfplumber 0.11.11** for parsing, **semchunk 4.1.1** for token-bounded splitting; operational data is rendered to text per entity by hand-written code, no library |

## Recommended Stack

### Core Technologies (new)

| Technology | Version | Purpose | Why Recommended |
|------------|---------|---------|-----------------|
| pgvector (Postgres extension) in image `pgvector/pgvector:0.8.7-pg15-trixie` | extension 0.8.7 (released 2026-10-01); image pushed 2026-11-12; multi-arch amd64+arm64 | Vector type, HNSW/IVFFlat indexes, cosine/L2/IP operators | Same Debian trixie base and same PG major as the current `postgres:15-trixie`. Verified: a data directory initialised by `postgres:15-trixie` booted under this image with data intact, and `CREATE EXTENSION vector` worked (server goes 15.19 to 15.20, a minor bump, no dump/restore). 0.8.x gives iterative index scans (fixes filtered search) and 0.8.3/0.8.4 fixed HNSW vacuum corruption and repair errors, so pin 0.8.7, never an older 0.8.x. Supports Postgres 13+ (the 1.0 line, still unreleased, drops 13/14). |
| pgvector (Python package) | 0.5.1 (2026-10-09, MIT, needs numpy) | SQLAlchemy `VECTOR`/`HALFVEC` column types, `.cosine_distance()` comparator | Official binding. Verified with SQLAlchemy 2.0.52 + asyncpg 0.31.0: it binds vectors as text, so **no `register_vector()` and no connect-event listener is needed** with the async engine. Insert, round-trip (returns `list[float]`), HNSW index creation and ORDER BY `<=>` all worked. |
| fastembed | 0.9.1 (2026-10-24, Apache-2.0) | Local embedding generation via ONNX Runtime (pulls onnxruntime 1.32.0, tokenizers, numpy) | CPU-first, no PyTorch. Measured in `python:3.12-slim` on this machine: image 497 MB vs **9.86 GB** for sentence-transformers 6.3.0 (it resolved `torch 2.15.0+cu132` plus the full NVIDIA CUDA wheel set on linux/arm64). Peak RSS 530 MB vs 1,128 MB, and faster (33 vs 23 docs/s, though the torch run used 8 threads under a 4-CPU limit). Has `passage_embed()` and `query_embed()` so the query/document asymmetry is explicit. |
| BAAI/bge-small-en-v1.5 (model, via fastembed: `Qdrant/bge-small-en-v1.5-onnx-Q`) | 384 dim, 33.4M params, 67 MB on disk (int8 ONNX), max 512 tokens, MIT | The embedding model | See "Embedding model choice" below. |
| pdfplumber | 0.11.11 (2026-11-21, MIT; pdfminer.six 20260107, pypdfium2, Pillow>=13) | PDF text, font-size (heading detection) and ruled-table extraction | Verified on a generated PDF: per-word `size`/`fontname` gives headings (18/14 pt vs 10 pt body) and a ruled table came back as clean rows. Permissive licence (see PyMuPDF under What NOT to Use). |
| semchunk | 4.1.1 (2026-06-13, MIT, only dependency is tqdm) | Token-bounded recursive splitting of long prose | Takes any `token_counter` callable, so the budget can be measured by the embedding model's own tokenizer (the `tokenizers` package fastembed already installs). Offsets and overlap supported. Verified: splits cleanly to target size. |

### Supporting Libraries

| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| tokenizers | 0.23.3 (stable; do NOT take the 1.0.0rcN line) | Load the BGE `tokenizer.json` for exact token counts | Already pulled in by fastembed; use it as semchunk's `token_counter` so chunk sizes are real tokens (limit 512), not words. |
| reportlab | 5.1.3 (2026-12-01, BSD) | Generate the synthetic clinic PDFs deterministically | Tooling only (`scripts/`), in the `genai-dev` extra, never in a service image. Style tables with a `GRID` so pdfplumber can extract them (see Pitfall). |
| numpy | resolver-chosen (2.5.5 current; project does not pin it) | Required by pgvector and fastembed | Let the resolver pick; do not add a manual pin that fights fastembed's constraints. |
| PostgreSQL full-text search (built in) | PG 15 | Lexical leg for hybrid retrieval (`tsvector` + GIN, `websearch_to_tsquery`) | Add a generated `tsvector` column so provider names, drug/test names and codes ("Dr. Rahman", "HbA1c") are found even when the dense embedding misses. Fuse with reciprocal rank fusion in SQL. Zero new dependencies. Optional, but a cheap, defensible differentiator. |

### Development Tools

| Tool | Purpose | Notes |
|------|---------|-------|
| pytest (already present) | Relevance regression test: a golden query set with expected chunk ids, asserting hit@1 / hit@3 / MRR thresholds | This is the "way to check relevance". Plain Python, no eval framework. Seed the set from the synthetic documents, include paraphrases and symptom-style queries. |
| `EXPLAIN` in tests | Assert the HNSW index is actually used (`Index Scan using ...hnsw`) | Verified output on 20k vectors: index scan, about 1.9 ms per top-5 query. |

## Embedding model choice

**Pick: `BAAI/bge-small-en-v1.5` through fastembed (int8 ONNX).** 384 dimensions, 33.4M parameters, 67 MB, 512-token window, MIT licence, MTEB retrieval average 51.68 (model card).

Measured on this machine (arm64 Docker VM, `--cpus=4`, 900-character chunks, batch 32, fastembed 0.9.1 / onnxruntime 1.32.0):

| Model | Dim | Licence | Docs/s (4 thr) | Query p50 | Peak RSS | Verdict |
|-------|-----|---------|----------------|-----------|----------|---------|
| **bge-small-en-v1.5 (int8)** | 384 | MIT | 33 | 3 ms | 530 MB (about 190 MB right after load, about 290 MB after batch-16 ingest) | **Chosen** |
| all-MiniLM-L6-v2 | 384 | Apache-2.0 | 61 | 1 ms | 420 MB | Fastest, but 256-token window and weaker on paraphrase queries; fallback if ingest time matters |
| snowflake-arctic-embed-s | 384 | Apache-2.0 | 30 | 3 ms | 521 MB | Lower relevance in the check below; no advantage |
| bge-base-en-v1.5 (int8) | 768 | MIT | 8.6 | 10 ms | 1,073 MB | Same relevance as small in the check below at 4x slower and 2x memory; rejected |
| nomic-embed-text-v1.5 | 768 | Apache-2.0 | 5.8 | 20 ms | **2,101 MB** (OOM-killed at a 1.5 GB limit) | Rejected: does not fit the shared 7.6 GiB budget |

Relevance sanity check I ran (20 hand-written patient-style queries against 22 synthetic clinic chunks covering services, policies, FAQs, provider bios, availability; includes symptom and paraphrase queries): bge-small hit@1 18/20, hit@3 20/20, MRR 0.950; bge-base identical; MiniLM 17/20, MRR 0.925; arctic-s 16/20, MRR 0.863. **This is a small, hand-built sample (LOW-MEDIUM evidence for ranking models), so treat it as a tiebreaker only.** The milestone's own golden set should be the real judge, and it should be run against the finished corpus.

Why this matters for the machine: the existing 27 containers already use about 5.9 GiB of the 7.65 GiB Docker memory (Kafka 1.2 GiB, Temporal 650 MB, Connect 610 MB, Postgres 300 MB), leaving about 1.7 GiB. A 400-600 MB embedding process fits; a PyTorch process (1.1 GiB+) or anything 768-dim and base-sized does not.

Facts to build into the design:
- **384 is a one-way door for the column type.** Store `embedding_model` (name + revision) and `dim` on each row so a model change is a re-embed job, not a guess.
- **Use the same model build for ingest and query.** fastembed serves a quantized ONNX build; mixing it with an fp32 BGE elsewhere gives slightly different vectors.
- **BGE query instruction is optional.** Model card: v1.5 is only slightly worse without it. Use `query_embed()` for queries and `passage_embed()` for chunks and keep it consistent; measure with and without in the golden set.
- **Weights download from Hugging Face on first use.** Only the model files are fetched, never your text, but for a repeatable offline demo bake them into the image (`FASTEMBED_CACHE_PATH`, one build-time warm-up call) and set `HF_HUB_OFFLINE=1` at runtime.
- The user already has `sentence-transformers/all-MiniLM-L6-v2` in `~/.cache/huggingface` on the host (from a May 2026 experiment). That cache is on the host and is not visible inside containers; do not rely on it.

## Vector storage and search design (verified)

| Choice | Value | Why |
|--------|-------|-----|
| Column | `embedding vector(384) NOT NULL` | `vector` (fp32) is 1.5 KB per row at 384 dim; `halfvec` is unnecessary at this size (20k rows measured: table 31 MB, HNSW index 39 MB). Index limit for `vector` is 2,000 dimensions, so 384 is far inside it. |
| Index | **HNSW**, `m=16`, `ef_construction=64` (pgvector defaults) | No training step and works on an empty or growing table (IVFFlat needs data first and re-building as data drifts). Better speed/recall trade-off. At a few thousand chunks even a sequential scan is exact and fast; HNSW is for demonstrating the production path and costs nothing here. |
| Operator class and metric | `vector_cosine_ops`, query with `<=>`, similarity = `1 - distance` | BGE vectors are L2-normalised, so cosine, inner product and L2 give the same ranking. Cosine is chosen because it stays correct if an un-normalised model is swapped in and its scores are interpretable (0-1). pgvector notes inner product (`<#>`) is marginally faster for normalised vectors; that gain is not worth the loss of robustness at this scale. The query operator must match the index's operator class or the index is not used. |
| Search-time params | `SET LOCAL hnsw.ef_search = 40` (default; raise to 100 for recall tests) and `SET LOCAL hnsw.iterative_scan = relaxed_order` | **Verified failure mode:** a filter (`WHERE kind='faq'`, about 20% of rows) with the default `ef_search=40` returned **8 of the 10 requested rows**; with iterative scan it returned 10. Use `SET LOCAL` inside the transaction, never plain `SET`, because asyncpg pooled connections are reused and the setting would leak to unrelated queries. |
| Filtering | Ordinary btree/partial indexes on `source_type`, `clinic_id`, `valid_until`; metadata as columns, not only JSON | Filtered ANN queries are where recall silently drops; keep filter columns indexable. For a handful of distinct values a partial HNSW index per value is an option; do not partition at this scale. |
| Extension install | **Must be done by the superuser role in the bootstrap script, not by the service's Alembic migration** | Verified: `CREATE EXTENSION vector` as the non-superuser database owner fails with `permission denied ... Must be superuser` (the extension is not marked trusted). The repo's `infra/postgres-init/create-service-databases.sh` (run as `smarthealth`, which is the superuser) is the right place: after creating the new `knowledge_db`, run `CREATE EXTENSION IF NOT EXISTS vector` in it. Keep the migration's `CREATE EXTENSION` out, or make it conditional (`IF NOT EXISTS`) and let it be a no-op. |
| Where it lives | New `knowledge_db` (database-per-service), not a table inside an existing service's database | Matches the v1.0 convention (one role + one database per service, REVOKE from PUBLIC). The vector store has its own lifecycle (re-embed, re-index) and must never be next to PHI in `patient_db`. |

SQLAlchemy 2 / Alembic wiring:
- Model: `embedding = mapped_column(VECTOR(384), nullable=False)` with `from pgvector.sqlalchemy import VECTOR`.
- Index in `__table_args__`: `Index("ix_chunk_embedding_hnsw", "embedding", postgresql_using="hnsw", postgresql_with={"m": 16, "ef_construction": 64}, postgresql_ops={"embedding": "vector_cosine_ops"})`. Verified to render and build with `create_all`; the same arguments work in `op.create_index(...)`.
- Query: `select(Chunk.id, Chunk.embedding.cosine_distance(qvec).label("d")).order_by("d").limit(k)`, where `qvec` is a `list[float]`.
- Alembic: add `import pgvector.sqlalchemy` to the new service's `script.py.mako` (otherwise autogenerate emits `pgvector.sqlalchemy.vector.VECTOR(...)` without the import); the existing async `run_sync` env.py pattern needs no change. Hand-write the HNSW index in the migration rather than trusting autogenerate to diff operator-class options (MEDIUM confidence: Alembic's index comparison was not exercised here).
- Bulk loading: batch `insert()` with executemany in chunks of about 500-1,000 rows. Building the index after a large first load is faster than inserting into an existing HNSW graph (20k single-ORM-row inserts into a live index took 56 s); for the demo corpus either is fine, but make ingestion idempotent (unique `(source_id, chunk_index, content_hash)`) and upsert, so re-runs do not duplicate.

## Retrieval pipeline (no framework)

Parse (pdfplumber) -> normalise/clean -> chunk (structure-aware, then semchunk) -> `passage_embed` in batches of 16-32 -> upsert into `knowledge_db` -> query path: `query_embed` -> `SET LOCAL` params -> ANN SQL with filters (optionally fused with a `tsvector` match by RRF) -> top-k with similarity score and source metadata.

- **PDF parsing:** per page use `extract_words(extra_attrs=["size","fontname"])` to find headings (size above body) and keep a "section path" (title > heading > subheading) as chunk metadata and as a text prefix. Use `extract_tables()` for the service catalogue and turn each table row into a self-contained sentence ("Echocardiogram: 45 min, $180, no preparation"), one chunk per row. Fall back is not needed for synthetic, text-layer PDFs; do not add OCR.
- **Chunking documents:** split first on headings/sections, then run semchunk only on sections longer than the budget. Target 200-350 tokens, overlap 10-15%, hard cap 512 (the model window). Prefix every chunk with its section path so a chunk is understandable on its own.
- **Chunking operational data:** write small renderers that turn each entity into one natural-language record (clinic, provider with specialty and bio, service, a per-provider per-day availability summary such as "Dr. Rahman, Riverside, Mon 9-12, 6 open slots"). Do not chunk raw JSON, and do not embed one chunk per slot (thousands of near-duplicates that crowd out real answers). Hand-written code, no library.
- **Relevance check:** a pytest golden set (query -> expected source/chunk ids) with hit@1, hit@3 and MRR thresholds, run in CI against the seeded corpus. Record the numbers in the docs as the evidence for model, chunk size and `ef_search` choices.

## Installation

Keep every new dependency out of the base `[project].dependencies`. The repo's service Dockerfiles run `pip install .` from the one shared `pyproject.toml`, so anything added to the base list is installed into all ten existing service images (torch alone would add gigabytes to each).

```toml
# pyproject.toml
[project.optional-dependencies]
dev = ["pytest", "pytest-asyncio"]          # existing
genai = [
    "pgvector==0.5.1",
    "fastembed==0.9.1",
    "pdfplumber==0.11.11",
    "semchunk==4.1.1",
]
genai-dev = [                                # repo tooling only (PDF generator)
    "reportlab==5.1.3",
]
```

```dockerfile
# knowledge service Dockerfile (same pattern as the others, one different line)
RUN pip install --no-cache-dir ".[genai]"
# bake the model into the image for offline, repeatable runs
ENV FASTEMBED_CACHE_PATH=/models HF_HUB_OFFLINE=0
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5')"
ENV HF_HUB_OFFLINE=1
```

```yaml
# infra/docker-compose.yml (postgres service only; db-init can stay on postgres:15-trixie)
postgres:
  image: pgvector/pgvector:0.8.7-pg15-trixie
# knowledge service
knowledge:
  mem_limit: 900m
  environment:
    WEB_CONCURRENCY: "1"   # one worker: each worker loads its own copy of the model
```

```sql
-- infra/postgres-init/create-service-databases.sh, for the new service, run as superuser
\c knowledge_db
CREATE EXTENSION IF NOT EXISTS vector;
```

## Alternatives Considered

| Recommended | Alternative | When to Use Alternative |
|-------------|-------------|-------------------------|
| fastembed (ONNX) | sentence-transformers 6.3.0 (+ torch 2.15.0) | Only if you need a model fastembed does not ship, fine-tuning, or GPU. If so, install the CPU-only torch wheel from the PyTorch CPU index; the default PyPI resolve on linux/arm64 pulled `+cu132` and a 9.86 GB image. |
| bge-small-en-v1.5 | all-MiniLM-L6-v2 | If ingest speed matters more than recall (about 1.8x faster, 90 MB); drop-in because it is also 384-dim, but it truncates at 256 tokens, so cap chunks at about 200 tokens. |
| bge-small-en-v1.5 | EmbeddingGemma-300M, Qwen3-Embedding-0.6B, nomic v1.5 | Better multilingual or long-context needs and a machine with several GB spare. EmbeddingGemma carries the Gemma licence (not a plain permissive licence). Not benchmarked here beyond nomic; 300M+ parameter models do not fit the memory budget. |
| HNSW | IVFFlat | Large static tables where build memory and index size matter more than recall; needs data present at build time and `lists`/`probes` tuning. |
| Cosine (`<=>`) | Inner product (`<#>`) | A large corpus with strictly normalised vectors where the small speed gain matters. Same ranking for BGE. |
| pgvector in Postgres | Qdrant, Milvus, Chroma | Already decided by the user; also keeps vectors transactional next to metadata and removes another container from a memory-bound host. |
| pdfplumber | pypdf 7.2.0 (BSD, pure Python, no deps) | If you only need plain text and no table or heading extraction. Skip 7.3.0 for now: it was released on the research date. |
| semchunk | Hand-rolled splitter, or `langchain-text-splitters` 1.2.0 | Hand-roll if you want zero dependency and full explainability for the mentor review (headings then paragraphs then sentences is about 40 lines). langchain-text-splitters pulls `langchain-core` and its tree (langsmith, jsonpatch, uuid-utils, ...) for one function. |
| Sync Postgres FTS for lexical search | `rank_bm25` 0.2.2 | Never: unmaintained since 2022 and in-memory; Postgres FTS is already there and indexed. |

## What NOT to Use

| Avoid | Why | Use Instead |
|-------|-----|-------------|
| `sentence-transformers` / `torch` in any service image | Measured: 9.86 GB image, 1.1 GB RSS, CUDA wheels on arm64; on a host with about 1.7 GiB spare it can starve Kafka/Temporal | fastembed 0.9.1 |
| `PyMuPDF` / `pymupdf4llm` 2.2 | AGPL-3.0 (or paid Artifex licence). Pulling AGPL code into a service you present as production-shaped is a licensing flag a mentor can raise; 2.x also pulls onnxruntime, networkx and a layout model | pdfplumber (MIT) |
| `docling` 2.156.0, `unstructured` 0.27.39 | Layout/OCR model stacks (PyTorch, model downloads, GB images) built for scanned, messy PDFs; the inputs here are our own text-layer PDFs | pdfplumber |
| OCR (`tesseract`, `easyocr`) | The synthetic PDFs have a text layer; OCR adds a system dependency and error source for no gain | Generate PDFs with reportlab and parse the text layer |
| LangChain / LlamaIndex (`langchain` 1.5.2, `llama-index` 0.14.26) | Large dependency trees and abstraction that hide exactly the steps (chunking, embedding, SQL ranking) this assignment is graded on explaining; the pipeline is about 300 lines of plain Python; they would also be pulled again in Week 5, so decide that later with evidence | Plain functions + SQLAlchemy |
| `chonkie` 1.7.0 | Pulls numpy 2, httpx, tenacity, its own Rust core and tokenizer (`tokie`) for one splitting step | semchunk, or a hand-rolled splitter |
| A separate vector database (Qdrant/Milvus/Chroma/Weaviate) | Decided against; extra memory and a second consistency boundary | pgvector |
| `register_vector()` / psycopg3 for pgvector | Unneeded with asyncpg + pgvector's text-based `VECTOR` type (verified); psycopg is a second driver in an asyncpg-only codebase | `from pgvector.sqlalchemy import VECTOR` |
| Hosted embedding APIs (OpenAI, Cohere, Voyage) | Violates the "no data leaves the machine" decision | fastembed + a baked-in local model |
| `ragas` / `deepeval` / `trulens` | They need an LLM judge (cloud or local) and pull large trees; Week 4 has no generator | pytest golden-set metrics (hit@k, MRR) |
| Bumping SQLAlchemy to 2.1.10 or asyncpg to 0.32.0 | Both are newer than the project's pins and nothing in this milestone requires them; the pgvector path was verified on the pinned 2.0.52 / 0.31.0 | Keep the v1.0 pins |
| Embedding PHI or patient-level appointment rows | Vectors are not anonymous and can leak the text they came from; v1.0 confined PHI to the Patient service | Ingest clinics, providers, services, availability and aggregate or PHI-free appointment summaries only (consume the PHI-free Kafka events or service APIs, never read `patient_db`) |
| `rank_bm25` | Unmaintained (last release 2022), in-memory | Postgres `tsvector` + GIN |
| Raw `halfvec`, binary quantisation, `pgvectorscale` | Optimisation for millions of vectors; this corpus is thousands | Plain `vector(384)` |
| Cross-encoder reranker, query expansion, semantic caching | Out of Week 4 scope; revisit once the golden set shows a recall gap | Measure first |

## Stack Patterns by Variant

**If ingestion must run on a schedule or on data-change events:**
- Run embedding in a Celery task or Temporal activity inside the knowledge service's worker (the repo already has both), consuming the existing Kafka events; make the upsert idempotent on `(source_id, chunk_index, content_hash)` and skip re-embedding unchanged content by hash.
- Because embedding is CPU-bound background work, and the v1.0 convention is "effects are idempotent, claim and effect in one transaction".

**If the embedding call is made from an async FastAPI path:**
- Call `TextEmbedding.embed` through `asyncio.to_thread` / `run_in_executor` (ONNX Runtime releases the GIL) and cap threads with `threads=2..4`.
- Because it is the same event-loop-blocking risk the project already solved for bcrypt, and a 3 ms query embed is fine but a 32-chunk batch (about 1 s) is not.

**If the corpus grows past about 100k chunks:**
- Build the HNSW index after bulk load with a raised `maintenance_work_mem` and consider `halfvec`.
- Because HNSW builds are much faster when the graph fits in `maintenance_work_mem`; not needed at Week 4 scale.

**If the model changes later:**
- Add a new column or table keyed by `embedding_model`, backfill, switch the query side, then drop the old one.
- Because a different model means a different vector space; mixing vectors from two models in one column silently returns garbage rankings.

## Version Compatibility

| Package A | Compatible With | Notes |
|-----------|-----------------|-------|
| pgvector (ext) 0.8.7 | PostgreSQL 15.20 (`pgvector/pgvector:0.8.7-pg15-trixie`) | Verified by running it. The image is built on the official `postgres` image; the existing data volume opens unchanged. Postgres 13+ supported by 0.8.x. |
| pgvector (py) 0.5.1 | SQLAlchemy 2.0.52 + asyncpg 0.31.0 | Verified end to end (create_all, insert, cosine search, `EXPLAIN` uses HNSW). No driver registration required. |
| pgvector (py) 0.5.1 | Alembic 1.19.2 | Standard `op.create_index(..., postgresql_using="hnsw", postgresql_with=..., postgresql_ops=...)`; add `import pgvector.sqlalchemy` to `script.py.mako`. Not exercised against an Alembic autogenerate run. |
| fastembed 0.9.1 | Python 3.12, onnxruntime 1.32.0, tokenizers 0.23.3, numpy >=1.26 | Verified in `python:3.12-slim` (arm64). fastembed excludes onnxruntime 1.24.0 and 1.24.1; the resolver handles this. Do not pin onnxruntime separately. |
| fastembed 0.9.1 | existing `requires-python = ">=3.12,<3.13"` | OK. |
| pdfplumber 0.11.11 | pdfminer.six ==20260107 (hard pin), Pillow >=13.0.0, pypdfium2 >=5.15.2 | Check that no existing service pins an older Pillow before adding it to a shared extra; it is isolated in the `genai` extra, so only the knowledge image is affected. |
| semchunk 4.1.1 | tokenizers 0.23.3 (or any callable counter) | Pass `lambda s: len(tok.encode(s, add_special_tokens=False).ids)`. |
| huggingface-hub 2.6.0 | tokenizers 0.23.3 / fastembed 0.9.1 | Resolved transitively in the test environment; not a direct dependency. |
| Debezium / `wal_level=logical` | pgvector columns | No interaction: vector tables are not published and are not in any outbox. Keep `knowledge_db` out of the Debezium connector database list. |

## Integration notes for the roadmap

- **One new service** (`knowledge` or `retrieval`) with its own role and database, added to `SERVICES=(...)` in `infra/postgres-init/create-service-databases.sh` plus a `KNOWLEDGE_DB_PASSWORD`, following the existing pattern; only the extension line is new.
- **One new image** layered on the existing Dockerfile pattern; the only differences are `pip install ".[genai]"`, a baked model, and `WEB_CONCURRENCY=1`.
- **Postgres service edit is one line** (`image:`). The existing `command:` flags (`max_connections=300`, `wal_level=logical`, `max_slot_wal_keep_size=2GB`) are unaffected. The restart needed is one container restart; no data migration.
- **Memory:** budget the knowledge container at 600-900 MB; do not run it alongside a second heavy workload during demos without stopping something optional first (Grafana/Prometheus/Jaeger are the cheapest to pause).
- **Synthetic PDFs:** commit the generated PDFs plus the generator script so the demo is repeatable; generate tables with a `GRID` style (see Pitfall in the next section).

## Gotchas found during verification (hand to PITFALLS)

1. **pdfplumber returns no table for an un-ruled table.** reportlab's default `Table` draws no lines; `extract_tables()` returned `[]`. Adding `TableStyle([("GRID", ...)])` made it return clean rows. The `text` strategy on a whole page garbled prose into fake cells. Generate ruled tables and keep the default strategy, or crop to the table's bounding box before using the text strategy.
2. **`CREATE EXTENSION vector` fails for the service role.** It needs superuser; do it in the bootstrap script.
3. **Filtered HNSW search silently under-returns.** 8 of 10 rows at a 20% filter with default `ef_search`; enable iterative scan, and test with a filter, not only unfiltered queries.
4. **`SET` leaks across pooled connections.** Use `SET LOCAL` inside the query's transaction.
5. **Two gunicorn workers means two model copies** (each worker loads its own, about 190-300 MB). The default analytics-style command runs `-w 2`; override for this service.
6. **Default PyPI resolve of PyTorch on linux/arm64 includes CUDA.** If anyone later adds sentence-transformers, use the CPU index.
7. **Model weights are fetched from Hugging Face at first use.** Not a data-egress problem (only weights come in), but a cold, offline `docker compose up` fails without a baked cache.

## Sources

- PyPI JSON API (`https://pypi.org/pypi/<package>/json`, queried 2026-12-06): pgvector 0.5.1, fastembed 0.9.1, onnxruntime 1.32.0, sentence-transformers 6.3.0, torch 2.15.0, pdfplumber 0.11.11, pypdf 7.3.0, pymupdf 2.2 (AGPL), semchunk 4.1.1, tokenizers 0.23.3, reportlab 5.1.3, langchain-text-splitters 1.2.0, chonkie 1.7.0, docling 2.156.0, unstructured 0.27.39, numpy 2.5.5, SQLAlchemy 2.1.10 / asyncpg 0.32.0 (newer than the project pins). HIGH
- Docker Hub v2 API, `pgvector/pgvector` tags (queried 2026-12-06): `0.8.7-pg15-trixie`, pushed 2026-11-12, amd64 + arm64. HIGH
- pgvector README and CHANGELOG, https://github.com/pgvector/pgvector and https://raw.githubusercontent.com/pgvector/pgvector/master/CHANGELOG.md: 0.8.7 dated 2026-10-01; HNSW defaults (m 16, ef_construction 64, ef_search 40); iterative scans in 0.8.0; vector index limit 2,000 dimensions; filtering guidance; the HNSW vacuum fixes in 0.8.3 and 0.8.4. HIGH (official)
- pgvector-python README, https://github.com/pgvector/pgvector-python: SQLAlchemy `VECTOR`, comparator methods, HNSW `Index` arguments. HIGH (official); the asyncpg + SQLAlchemy behaviour is from my own run, because the README does not cover it.
- fastembed supported-models page, https://qdrant.github.io/fastembed/examples/Supported_Models/: dimensions, sizes and licences. HIGH; the int8 `-onnx-Q` source was confirmed from `TextEmbedding.list_supported_models()` inside the image.
- BAAI/bge-small-en-v1.5 model card, https://huggingface.co/BAAI/bge-small-en-v1.5: 33.4M params, 384 dim, 512 tokens, MIT, MTEB retrieval 51.68, query instruction optional. HIGH (official)
- semchunk on PyPI, https://pypi.org/project/semchunk/: API, offsets, overlap, MIT. The benchmark claims there are the author's own and were not relied on. MEDIUM
- WebSearch on small-model comparisons (aimultiple, supermemory, tigerdata, insiderllm, 2026): no head-to-head test covering these models on a CPU RAG workload; used only to shortlist candidates. LOW. Model ranking rests on my own run, which is also small (20 queries).
- Own runs, 2026-12-06, on this machine (macOS arm64, Docker 29.1.5, 8 CPUs, 7.653 GiB): pgvector 0.8.7 container + SQLAlchemy 2.0.52/asyncpg 0.31.0/pgvector-py 0.5.1 (20k vectors; HNSW used; 1.9 ms per query; filtered recall test; non-superuser `CREATE EXTENSION` failure); volume swap from `postgres:15-trixie` to the pgvector image with data intact; fastembed vs sentence-transformers image size, RSS and throughput; pdfplumber/pypdf/semchunk on a reportlab PDF. Scratch material is in the session scratchpad, not in the repo.

---
*Stack research for: Part B Week 4 data preparation and semantic retrieval*
*Researched: 2026-12-06*
