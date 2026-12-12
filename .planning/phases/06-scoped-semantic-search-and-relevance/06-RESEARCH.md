# Phase 6: Scoped Semantic Search and Relevance - Research

**Researched:** 2026-12-11
**Domain:** Scoped (role + clinic) vector search over pgvector HNSW, relevance evaluation (hit@k / MRR / baselines / abstain), LangChain retriever adapter, PHI-safe request handling
**Confidence:** HIGH on codebase facts and the measured spike results; MEDIUM on threshold values and design defaults (tagged `[ASSUMED]` where the planner or owner must confirm)

<user_constraints>
## User Constraints (from CONTEXT.md)

**No `06-CONTEXT.md` exists for this phase** (the user chose to continue without `/gsd-discuss-phase`). The binding constraints below are copied verbatim from the project files the orchestrator named as required reading. The planner must treat them as locked.

### Locked Decisions
From `.planning/REQUIREMENTS.md` (decisions made at milestone start):
- "local open embedding model (`BAAI/bge-small-en-v1.5`, provisional until benchmarked on the target stack), pgvector in the existing Postgres in its own database as the Vector DB, synthetic clinic PDFs, a separate memory-capped embedder container, appointments treated as policy and vocabulary only, a thin `langchain-core` retriever adapter with retrieval itself on our own SQL/pgvector code."
- Amended by Phase 4 (STATE.md, 04-11): "embedder model switched to all-MiniLM-L6-v2 (D-07 amended; owner accept; bge-small 14.80 vs 15 chunks/s, MiniLM 25.54)". The live embedder is MiniLM (256-token window, no query instruction).
- STATE.md: "Authorization is a SQL predicate in the same statement as the vector search."
- STATE.md: "Kafka is a change signal only" and "Ingestion and sync run as Temporal workflows (not Celery)" (context only; not Phase 6 scope).
- ROADMAP.md Phase 6 notes: "Light spike: filtered HNSW at this corpus size. Set `SET LOCAL hnsw.iterative_scan = relaxed_order` per transaction, never with a session `SET`. Tune `ef_search` and check whether a materialized re-sort is needed. Tune chunk size on the golden set." and "Use the eval numbers to decide whether hybrid search (RET-09, deferred) is worth a later pass. Record the decision."
- STATE.md blocker: "The gateway still has no request-body cap (v1.0 WR-11), so RET-05 must bound the body and query length in the knowledge service itself."

### Claude's Discretion
No CONTEXT.md exists, so no area is formally delegated. The following are open design choices this research makes recommendations on (all tagged in the Assumptions Log): the scope rule for callers with no clinic claim, request bounds, `ef_search`, quality-bar floors, abstain threshold value, how the real-model quality gate reaches the embedder, and where `langchain-core` is installed.

### Deferred Ideas (OUT OF SCOPE)
- RET-09 hybrid search (tsvector + RRF) is deferred; Phase 6 only records a go/no-go decision from eval numbers.
- RET-10 explain mode; RET-06 measured NFRs, RET-08 e2e, KOBS-01/02 dashboards (Phase 8); FRESH-01/02 (Phase 7); KDOC (Phase 9).
- Rerankers, OCR, LLM chunking, hosted embedding APIs, an upload endpoint, LLM provider calls and LangGraph agents (Week 5).
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|------------------|
| RET-01 | `POST /api/knowledge/search` returns top-k chunks with scores and citations, never vectors; query text not logged or traced | "Architecture Patterns" (response model, citation join, stage spans with counts only), "Common Pitfalls" 4 and 5 (query echo in 422 bodies, LangChain callbacks), canary test design in "Validation Architecture" |
| RET-02 | Role visibility and clinic scope from the token, applied in the same SQL statement; four roles x two clinics negative tests; other-clinic request is 403 | "Scope model" (rule table, `resolve_scope`), "Code Examples" (single statement with `generations.status='active'` join), spike finding that audience and clinic predicates compose with HNSW |
| RET-03 | Filtered search returns k results whenever k matching chunks exist (iterative scan per transaction); `EXPLAIN` test shows index path with seqscan off | Spike results (3,000-vector test pattern: iterative off returns 0, `relaxed_order` returns 10; `EXPLAIN (FORMAT JSON)` shows the HNSW index node) and the measured live-store failure that needs the exact-scan fallback |
| RET-04 | Golden set scored with hit@1/3/5 and MRR vs keyword and random baselines; CLI + non-skippable pytest; random embedder fails; abstain threshold calibrated | "Relevance evaluation design", measured preview numbers (dense / BM25 / random / RRF), calibration sweep |
| RET-05 | Bound body and query length; 503 when embedder unavailable | "Request bounds", `BodyLimitMiddleware` reuse from the embedder, error mapping table |
| RET-07 | Same scoped search exposed as a `langchain-core` `BaseRetriever` | "Retriever adapter" (verified `BaseRetriever` contract from the 1.9.4 wheel), package gate result |
</phase_requirements>

## Summary

Phase 6 is one code path with two front doors: a pure scope resolver plus one SQL statement (vector search, role audience predicate, clinic predicate and `generations.status = 'active'` join), called by a FastAPI route and by a `BaseRetriever` adapter, and scored by an evaluation harness against the Phase 5 golden set. Everything it needs already exists in Phase 5: the `chunks` table with `audience`, `clinic_id`, `page`, `section` provenance, an HNSW cosine index (`m=16, ef_construction=64`), the validating `EmbedderClient`, a reviewed golden set with a role-to-audience stand-in, the `get_current_user` JWT dependency, and a canary-test pattern. The embedder already supports `mode: "query"`; only a client method is missing.

**The most important finding is data-dependent and was measured on the live stack this session.** The live `knowledge_db` holds 32,066 active chunks, of which 31,822 are catalog records and about 21,700 of those are near-duplicate test-fixture clinics ("Seed Clinic xxxxxx", "Pagination Invalid", "Analytics Clinic A"). On that store the HNSW index (m=16, ef_construction=64) loses badly against an exact scan on the same data: golden-set MRR 0.617 with `ef_search=40` (0.773 at `ef_search=800`) against 0.828 exact, and a scoped query (`filt-003`) returns **0 rows even with `hnsw.iterative_scan = relaxed_order`** although 10 or more matching chunks exist, because the graph traversal ends inside a dense cluster of duplicates. Rebuilding with `m=32, ef_construction=200` did not fix it. On a clean copy (244 document chunks plus the catalog records of the two corpus clinics, 262 chunks) HNSW returned results identical to exact for all 43 queries. RET-03 ("k results whenever k matching chunks exist") therefore cannot rest on `iterative_scan` alone: the search needs an exact-scan fallback when fewer than k rows come back, and the quality gate must run on a deterministic clean eval store, never on the live polluted index.

The relevance bar is achievable and a broken embedder cannot pass it. Preview numbers on the clean store with the real MiniLM model: hit@1 0.69, hit@3 0.94, hit@5 0.97, MRR 0.828, against a Python BM25 baseline of 0.69/0.81/0.89/0.764 and a seeded random ranker of 0.06/0.17/0.25/0.150. Out-of-scope queries only partially separate by top-1 similarity (OOS top-1 similarity 0.283 to 0.545, in-scope minimum 0.325), so the abstain threshold is a recorded trade-off, not a clean cut. A naive RRF hybrid gave MRR 0.864 against 0.828 but hurt the paraphrase bucket (hit@1 0.83 to 0.67), so the recommended RET-09 decision is "not worth a Week 4 pass".

**Primary recommendation:** Build `scope.py` (pure) + `search/` (one SQL statement, `set_config(..., true)` transaction-local HNSW settings, exact-scan fallback on short results) + an `evaluation/` package scored on an isolated clean eval store, expose it through `POST /api/knowledge/search` and a `BaseRetriever` subclass over the same `SearchService`, and make the 403/oversize/503/canary behaviours explicit tests; treat the live-store pollution as an owner-visible decision, not a tuning detail.

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| JWT verification, role and clinic claims | API / Backend (knowledge service) | Gateway (route only) | Gateway does not verify tokens; every service verifies locally via JWKS (`get_current_user`) [VERIFIED: services/gateway/app.py:3-8] |
| Scope resolution (role to audiences, clinic predicate, 403 on foreign clinic) | API / Backend (pure module `services/knowledge/scope.py`) | Database (predicate executes in SQL) | Decision is pure and unit-testable; enforcement is the SQL predicate in the same statement |
| Query embedding | Embedder container (HTTP, `mode: "query"`) | Knowledge API (client + timeout + error mapping) | Model lives only in the embedder; the API never loads it |
| Vector search + filtering | Database (pgvector HNSW, one statement) | Knowledge API (sets per-transaction GUCs, fallback) | Same-statement filtering is what makes leakage impossible by construction |
| Request bounds (body, query length, k) | Knowledge API (ASGI middleware + pydantic) | Gateway (none: no body cap, WR-11) | Gateway buffers the whole body with `await request.body()`; the cap must live in the service |
| Relevance evaluation | Knowledge package (library + CLI) | Test suite (pytest gate) | Scoring runs the same scoped SQL as production on an isolated schema |
| LangChain retriever | Knowledge package (adapter module) | Week 5 assistant (consumer) | Adapter is a thin shell over `SearchService`; retrieval logic is not duplicated |
| Metrics for search stages | Knowledge API (prometheus_client in multiprocess mode) | Prometheus (already scrapes `knowledge:8000`) | KOBS-01 says metrics land as components land; Phase 8 completes them |

## Standard Stack

### Core (all already installed and pinned; nothing new for the search path)

| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| pgvector (server extension) | 0.8.7 | HNSW index, `<=>` cosine operator, iterative scans | [VERIFIED: live `select extversion` returned `0.8.7`; `hnsw.iterative_scan` accepts `relaxed_order` and `strict_order` in 0.8.x, https://raw.githubusercontent.com/pgvector/pgvector/v0.8.7/README.md] |
| pgvector (Python) | 0.5.1 | `Vector(384)` SQLAlchemy type, `.cosine_distance()` | [VERIFIED: pyproject.toml `knowledge` extra, `"pgvector==0.5.1"`] |
| SQLAlchemy asyncio + asyncpg | 2.0.52 / 0.31.0 | Async query execution | [VERIFIED: pyproject.toml dependencies] |
| FastAPI / pydantic | 0.141.1 / 2.13.5 | Route, request and response models | [VERIFIED: pyproject.toml dependencies] |
| httpx | unpinned | Embedder client (existing `EmbedderClient`) | [VERIFIED: pyproject.toml dependencies] |
| prometheus_client | 0.26.0 | Stage latency / score / empty-result metrics | [VERIFIED: pyproject.toml dependencies] |
| tokenizers (vendored MiniLM tokenizer) | 0.23.3 | Optional token-count guard on queries | [VERIFIED: pyproject.toml `knowledge` extra; services/knowledge/chunking/tokens.py exists] |

### Supporting (new, one package)

| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| `langchain-core` | 1.9.4 (latest, published 2026-12-10); consider pinning an older 1.9.x after the human gate | `BaseRetriever` and `Document` for RET-07 | Only the adapter module and its tests import it; keep it out of the API import graph and out of the `knowledge` image |

### Alternatives Considered

| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| Own SQL + pgvector (locked) | `langchain-postgres` `PGVector` | Locked out by the requirement: retrieval stays on our own SQL so the role/clinic predicate and fallback are ours |
| Python BM25 keyword baseline | Postgres `to_tsvector`/`ts_rank` baseline | tsvector (stemming, stop words) would be a stronger baseline and doubles as RET-09 groundwork, but needs a generated column or on-the-fly vector; Python BM25 over the same scoped candidate set is deterministic and dependency-free. Use BM25 for the gate; mention tsvector in the hybrid decision record |
| HNSW iterative scan + fallback | Exact scan only | Exact is 20-100 ms at 32k rows and immune to the duplicate-cluster failure, but the roadmap requires the HNSW path and exact scales linearly. Keep both, switchable by a setting |

**Installation (planner: gate first, see Package Legitimacy Audit):**
```bash
# new extra in pyproject.toml, NOT added to the `knowledge` extra or any service image
#   retriever = ["langchain-core==<pin chosen at the gate>"]
.venv/bin/pip install -e ".[knowledge,retriever]"
```

**Version verification:** `pip index versions langchain-core` returned 1.9.4 as latest (PyPI JSON: 1.9.4 uploaded 2026-12-10, requires Python `>=3.11.0,<4.0.0`, MIT) [VERIFIED: PyPI JSON API]. `pip install --dry-run langchain-core` would add: certifi, distro, jsonpatch, jsonpointer, langchain-protocol, langsmith, meteorjson, requests-toolbelt, sniffio, uuid_utils, xxhash, zstandard [VERIFIED: pip dry-run this session]. Older langchain-core versions (1.8.5, 1.7.7, 1.6.13) resolve the same tree, so pinning an older core does not avoid `meteorjson`.

## Package Legitimacy Audit

> `gsd-tools query package-legitimacy check --ecosystem pypi ...` was run this session. The seam returns `SUS` for every package in the tree because download counts are unavailable (`unknown-downloads`) and most were released recently (`too-new`). That is expected for a fast-moving, well-known ecosystem, but the rule stands: **SUS means the planner adds a `checkpoint:human-verify` task before the install**, one verdict per package, as Phases 4 and 5 did at their gates.

| Package | Registry | Age | Downloads | Source Repo | Verdict | Disposition |
|---------|----------|-----|-----------|-------------|---------|-------------|
| `langchain-core` | PyPI | latest release 2026-12-10 (project far older; versions back to 0.0.1) | unavailable to the seam | https://docs.langchain.com/ (repoUrl signal) | SUS (too-new, unknown-downloads) | Flagged: planner must add `checkpoint:human-verify` before install. [WARNING: flagged as suspicious, verify before using.] |
| `langsmith` | PyPI | latest release 2026-12-10 | unavailable | github.com/langchain-ai/langsmith-python | SUS (too-new, unknown-downloads) | Flagged, transitive dependency of `langchain-core` |
| `langchain-protocol` | PyPI | 2026-11-19 | unavailable | github.com/langchain-ai/agent-protocol | SUS (too-new, unknown-downloads) | Flagged, transitive |
| `meteorjson` | PyPI | 2026-12-09, single release | unavailable | none in the seam signal; PyPI project URLs point to github.com/trailofbits/meteorjson | SUS (too-new, unknown-downloads, no-repository) | Flagged: highest-attention item. Newest and least-known package in the tree; the human gate should look at it specifically |
| `uuid-utils`, `jsonpatch`, `zstandard`, `xxhash`, `requests-toolbelt` | PyPI | 2023-2026 | unavailable | github.com/aminalaee/uuid-utils, stefankoegl/python-json-patch, indygreg/python-zstandard, ifduyue/python-xxhash, requests/toolbelt | SUS (unknown-downloads; some too-new) | Flagged, transitive; long-standing well-known projects |

**Packages removed due to [SLOP] verdict:** none.
**Packages flagged as suspicious [SUS]:** `langchain-core`, `langsmith`, `langchain-protocol`, `meteorjson`, `uuid-utils`, `jsonpatch`, `zstandard`, `xxhash`, `requests-toolbelt` (all in the `langchain-core` dependency tree). The planner inserts one `checkpoint:human-verify` task before the install, listing the whole tree.

The package name `langchain-core` is mandated by REQUIREMENTS.md RET-07 and is the official LangChain core package (MIT, `docs.langchain.com`); its name provenance is the requirement document, not a web search. Whether `1.9.4` or an older pin is used is `[ASSUMED]` pending the gate. Postinstall scripts: PyPI wheels do not run install-time code (no `postinstall` concept for wheels); `meteorjson` ships a compiled extension, which the gate should note.

Existing test to update when the extra is added: `tests/libs/test_dependency_extras.py` asserts the exact contents of the `knowledge` extra and that no pre-existing service image grew [VERIFIED: tests/libs/test_dependency_extras.py:1-60]. Adding a separate `retriever` extra leaves the `knowledge` list untouched but the test should gain a case for the new extra.

## Architecture Patterns

### System Architecture Diagram

```
 client (any of 4 roles)
   │  POST /api/knowledge/search  {query, k?, clinic_id?}   Authorization: Bearer <JWT>
   ▼
 gateway :8000  ── route table ("/api/knowledge" -> knowledge) ── buffers body, 10 s upstream timeout, no JWT check, no body cap
   ▼
 knowledge API (gunicorn x2)
   ├─ BodyLimitMiddleware (413 before JSON parse)            <- NEW, reuse embedder's implementation
   ├─ get_current_user  (401 bad/revoked token, 503 JWKS down/denylist down)
   ├─ pydantic SearchRequest (query 1..N chars, k 1..20)     <- 422 handler MUST NOT echo input
   ├─ resolve_scope(role, token clinic, requested clinic)    <- pure; ScopeDenied -> 403
   │        └─ SearchScope{audiences, clinic_mode, clinic_id}
   ├─ EmbedderClient.embed_query(text)  ── HTTP mode:"query" ──► embedder :8000  (single attempt, short timeout)
   │        └─ EmbedderUnavailable / ContractError / Truncated  -> 503 (never empty 200)
   ├─ ONE DB transaction
   │     set_config('hnsw.iterative_scan','relaxed_order', true)      (transaction-local, never session)
   │     set_config('hnsw.ef_search', <int>, true)
   │     SELECT … FROM chunks JOIN generations(status='active') LEFT JOIN documents
   │       WHERE audience = ANY(:audiences) AND clinic predicate
   │       ORDER BY embedding <=> :q LIMIT :k
   │     rows < k and matching >= k?  ── fallback: same statement with index scans disabled (exact) ──┐
   │     (optional) materialized re-sort by distance                                                  │
   ├─ map rows -> {text, score=1-distance, citation{document_id,title,page,section}} (no vectors)  ◄──┘
   └─ abstain = top score < threshold ; metrics + stage spans (counts and ids only)
   ▲
   │ same SearchService
 ScopedKnowledgeRetriever(BaseRetriever)  ── Week 5 LangGraph assistant (Principal(role, clinic_id) supplied by caller)

 evaluation (CLI + pytest) ── isolated schema eval_<uuid> = copy of {active document chunks} ∪ {active catalog chunks of the 2 corpus clinics}
   └─ runs the SAME SearchService/SQL ──► hit@1/3/5, MRR, vs BM25 and seeded-random baselines, abstain sweep
```

### Recommended Project Structure
```
services/knowledge/
├── scope.py                 # PURE. ROLE_AUDIENCES moved here (golden.py re-imports it), SearchScope, resolve_scope, ScopeDenied
├── search/
│   ├── __init__.py
│   ├── models.py            # SearchRequest, SearchResponse, Citation, SearchHit (no embedding field at all)
│   ├── repository.py        # scoped_search(session, scope, vector, k, ...) -> rows; the single SQL statement; fallback
│   ├── service.py           # SearchService.search(principal, request) -> SearchResponse; shared by API and adapter
│   ├── errors.py            # SearchUnavailable (503), ScopeDenied mapped in the route
│   └── metrics.py           # Histogram per stage, top-score histogram, empty counter (labels: stage/outcome/role only)
├── api/search.py            # router: POST /api/knowledge/search
├── retriever.py             # ScopedKnowledgeRetriever(BaseRetriever); NEVER imported by app.py
├── evaluation/
│   ├── metrics.py           # PURE: hit_at_k, reciprocal_rank, aggregate by bucket
│   ├── baselines.py         # PURE: seeded random ranker, BM25 over the scoped candidate set
│   ├── relevance.py         # PURE: is_relevant(chunk, expected) (document+section path segment, entity by section+name)
│   ├── store.py             # builds the isolated eval schema from the live store (documents + corpus-clinic catalog)
│   ├── runner.py            # runs golden queries through SearchService; returns a report dict
│   └── calibration.py       # abstain sweep (top-1 similarity), writes/validates data/golden/relevance_bar.json
├── evaluate.py              # CLI: python -m services.knowledge.evaluate [--format json|table]
└── embedder_client.py       # ADD embed_query(); existing document path unchanged
data/golden/relevance_bar.json   # single source: floors, abstain_threshold, calibrated_on {model, revision, golden_version, manifest sha}
tests/knowledge/search/ , tests/knowledge/relevance/
```
Keep `app.py` free of `langchain_core`, `fastembed` and `pgvector` imports at module level (the harness imports every app at collection; Pitfall 9 in the Phase 4 research, restated in `services/knowledge/app.py:8-10`). `pgvector` is already imported by `repository/models.py`, which the status route does not import; the search route will, and that is fine because pgvector is in the knowledge image, but verify the harness venv imports it (it does: `pgvector 0.5.1` is installed in `.venv`).

### Scope model (RET-02): rule table the planner must lock

Inputs are the token's `role` and `clinic_id` (both come from the JWT; `AuthenticatedUser` carries them) and an optional `clinic_id` in the request body.

```python
# services/knowledge/golden.py:54-59 (Phase 5 stand-in, A18) [VERIFIED: read this session]
ROLE_AUDIENCES: Mapping[str, frozenset[str]] = {
    "patient": frozenset({"public"}),
    "provider": frozenset({"public", "staff"}),
    "front_desk": frozenset({"public", "staff"}),
    "admin": frozenset({"public", "staff", "admin"}),
}
# libs/auth/roles.py:14-18 [VERIFIED]: PATIENT = "patient", PROVIDER = "provider", FRONT_DESK = "front_desk", ADMIN = "admin"
# libs/auth/current_user.py:47-53 [VERIFIED]: AuthenticatedUser(sub, role: Role, clinic_id: str | None, jti, raw_token)
```

Recommendation: **confirm** this table (it is consistent with the reviewed golden set and the corpus audiences `public`, `staff`, `admin`), move it into `services/knowledge/scope.py`, and have `golden.py` import it so there is one definition. `tests/knowledge/test_golden_set.py` imports `ROLE_AUDIENCES` from `services.knowledge.golden` (lines 21, 106, 143), so keep the name importable from there.

| Caller | Request `clinic_id` | Result |
|--------|---------------------|--------|
| admin (any token clinic) | absent | audiences public+staff+admin, **no clinic restriction** (admin acts anywhere, as in scheduling `_in_scope`: "D-18: ADMIN anywhere; everyone else only in their own clinic." [VERIFIED: services/scheduling/api/appointments.py:145-147]) |
| admin | any | restrict to that clinic plus network-wide rows (`clinic_id IS NULL`) |
| non-admin with token clinic C | absent or equal to C | audiences per role, rows with `clinic_id IS NULL OR clinic_id = C` |
| non-admin with token clinic C | different clinic | **403** (`ScopeDenied`), before any embed or SQL |
| patient with **no** token clinic | absent | `[ASSUMED, A1]` audiences public, **no clinic restriction** (a clinic-unbound public visitor; the reviewed golden set needs this: `exact-007` and `cross-003` are asked as `patient` with `clinic: null` and expect Riverside documents) |
| patient with no token clinic | any clinic | `[ASSUMED, A1]` 403 (an unbound caller cannot claim a clinic) |
| provider / front_desk with **no** token clinic | absent | `[ASSUMED, A1]` fail closed: network-wide rows only (`clinic_id IS NULL`); scheduling does the same (`_in_scope` returns False when `user.clinic_id is None`) |
| non-admin, malformed token clinic (not a UUID) | any | ~~fail closed as "no clinic" for staff, same as scheduling's `_user_clinic` returning `None`~~ **Superseded (owner decision 2026-12-12, OD-2 amendment): 403 `ScopeDenied` for every non-admin role, before any embed or SQL. Only an absent claim follows the unbound rows. See Open Questions 2 (RESOLVED).** |

The golden set's `clinic` slug is the *asked-as* clinic. The evaluation maps `(role, clinic slug)` to a `Principal` whose clinic UUID is resolved from the eval store, so the same `resolve_scope` code runs in the gate.

### Pattern 1: One statement, transaction-local HNSW settings
**What:** all filtering inside the statement that carries `ORDER BY embedding <=> :q LIMIT :k`; HNSW settings set with `set_config(name, value, true)` inside the same transaction.
**When to use:** every search call and every evaluation call (the gate must exercise production SQL).
**Example:**
```python
# Source: SQL shape measured on the live stack this session; operator and index names from
# services/knowledge/migrations/versions/knowledge_0002_chunks.py:136-143 [VERIFIED]
#   op.create_index("ix_chunks_embedding_hnsw", "chunks", ["embedding"], postgresql_using="hnsw",
#       postgresql_with={"m": 16, "ef_construction": 64}, postgresql_ops={"embedding": "vector_cosine_ops"})
from sqlalchemy import text

_SET_ITER = text("SELECT set_config('hnsw.iterative_scan', 'relaxed_order', true)")
_SET_EF = text("SELECT set_config('hnsw.ef_search', :ef, true)")   # :ef is str(int) after validation

_SEARCH_SQL = text("""
SELECT c.id, c.document_id, c.ordinal, c.page, c.section, c.text, c.audience,
       d.title, (c.embedding <=> :q) AS distance
FROM chunks c
JOIN generations g ON g.id = c.generation_id AND g.status = 'active'
LEFT JOIN documents d ON d.source_kind = g.source_kind AND d.source_id = g.source_id
WHERE c.audience = ANY(:audiences)
  AND (:clinic_all OR c.clinic_id IS NULL OR c.clinic_id = :clinic_id)
ORDER BY c.embedding <=> :q
LIMIT :k
""")
# bind :q as the vector literal / pgvector Vector, :audiences as a text[] (bindparam type ARRAY(Text)),
# :clinic_id as UUID or None. Only bound parameters; nothing from the request is interpolated.
```
Why the `documents` join is shaped like that: for a document source, `generations.source_id` is the document id (equal to `chunks.document_id`); for a catalog source, `generations.source_id` is the entity-type group (`clinics`, `departments`, `providers`) and `chunks.document_id` is the entity UUID [VERIFIED: live query this session: catalog generations `source_id` = clinics / departments / providers; `services/knowledge/activities/ingest.py:700-725` `title=f"Catalog: {inp.source_id}"`]. A catalog citation is therefore `{document_id: <entity uuid>, title: "Catalog: providers", section: "provider", page: null}`. The visibility rule `generations.status = 'active'` is mandatory: HNSW indexes `building` and `retired` rows too [VERIFIED: services/knowledge/repository/models.py:7-8 "HNSW also indexes `building` and `retired` rows, so a retrieval query must join `generations.status = 'active'` in the same statement (Phase 6)"; 05-REVIEW.md:135 notes retired text stays in `chunks` and the index].

Rules that keep the index usable: `ORDER BY` must be the bare `embedding <=> :q` expression (not `1 - (...)`, not an outer re-order inside the same SELECT); compute `score = 1 - distance` in Python or in the select list. `SET LOCAL`/`set_config(...,true)` only works inside a transaction, which an `AsyncSession` opens on first execute; the request-scoped session from `get_db` is closed at request end, so settings never reach another request. Verified: after the transaction ended, `SHOW hnsw.iterative_scan` was back to `off` [VERIFIED: spike this session].

### Pattern 2: Short-result guard with exact fallback (guarantees RET-03 on any data)
**What:** after the ANN statement, if `len(rows) < k`, run the same statement in the same transaction with index scans disabled (`set_config('enable_indexscan','off',true)`; bitmap scans also off if needed) so the planner scans exactly. If the exact scan also returns fewer than k, fewer than k chunks match and the short answer is correct.
**When to use:** always on; count the event in a metric (`knowledge_search_fallback_total`) so Phase 8 can chart ANN health.
**Evidence:** on the live store `filt-003` returned 0 rows under `relaxed_order` and 10 rows under the exact scan (spike this session). Exact scoped scans measured 18-102 ms at 32k rows.
**Limit:** the guard fixes *short* results, not *wrong* results. On the polluted index, results can be k rows of poor recall. That is what the recall test on the clean eval store and the owner decision on store hygiene address (see Open Questions 1).

### Pattern 3: Materialized re-sort for `relaxed_order`
`relaxed_order` "allows results to be slightly out of order by distance, but provides better recall" [CITED: https://raw.githubusercontent.com/pgvector/pgvector/v0.8.7/README.md]. Measured: 0 of 43 queries out of order on the clean store, 1 of 43 on the live store [VERIFIED: spike this session]. A re-sort is cheap insurance: wrap in `WITH hits AS MATERIALIZED (... ORDER BY embedding <=> :q LIMIT :k) SELECT * FROM hits ORDER BY distance`. The decision for the roadmap's "check whether a materialized re-sort is needed" is therefore: needed for strict correctness of rank order (the evaluation depends on rank), negligible cost at LIMIT 20.

### Pattern 4: One service, two front doors
`SearchService.search(principal: Principal, request: SearchRequest) -> SearchResponse` owns embed + scope + SQL + mapping. The FastAPI route builds `Principal` from `AuthenticatedUser`; the retriever is constructed with a `Principal` (role, clinic) supplied by the Week 5 assistant (never a raw token). "Returns the same results as the API" becomes a parameterised test over several (role, clinic, query) tuples comparing `[(document_id, ordinal)]` lists from both paths.

### Pattern 5: Retriever adapter (RET-07)
`BaseRetriever` contract verified from the 1.9.4 wheel (`langchain_core/retrievers.py`): `_get_relevant_documents(self, query: str, *, run_manager: CallbackManagerForRetrieverRun) -> list[Document]` is `@abstractmethod`; `_aget_relevant_documents(self, query: str, *, run_manager: AsyncCallbackManagerForRetrieverRun) -> list[Document]` is optional and defaults to running the sync method in an executor; `invoke`/`ainvoke` call `callback_manager.on_retriever_start(None, input, ...)`, which hands the **query string** to every callback handler [VERIFIED: wheel source, lines 55-135, 179-236, 297-322]. `Document(page_content: str, metadata: dict, id: str | None)` [VERIFIED: langchain_core/documents/base.py:288-315].
```python
# Source: langchain-core 1.9.4 wheel (retrievers.py, documents/base.py), read this session
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever

class ScopedKnowledgeRetriever(BaseRetriever):
    service: SearchService            # arbitrary types are allowed by BaseRetriever.model_config
    principal: Principal
    k: int = 5

    def _get_relevant_documents(self, query: str, *, run_manager) -> list[Document]:
        raise NotImplementedError("use ainvoke: retrieval is async-only")   # abstract method must exist

    async def _aget_relevant_documents(self, query: str, *, run_manager) -> list[Document]:
        resp = await self.service.search(self.principal, SearchRequest(query=query, k=self.k))
        return [Document(page_content=h.text, metadata=h.citation_metadata()) for h in resp.results]
```
`metadata` carries the same fields the API returns (`document_id`, `title`, `page`, `section`, `score`, `ordinal`), never a vector.

### Anti-Patterns to Avoid
- **Session-level `SET hnsw.*`:** leaks into pooled connections (the roadmap says never). Use `set_config(..., true)`.
- **Filtering in Python after the query:** defeats RET-02's "same SQL statement" and leaks rows into app memory.
- **Calling the embedder from inside the DB transaction:** embed first, then open the transaction, so a slow embedder never holds a pooled connection (pool is small: connection budget is tight).
- **Scoring the golden set on the live polluted index:** measured to give MRR 0.617 vs 0.828; it measures the pollution, not the embedder.
- **Putting `langchain_core` in `app.py` imports:** the harness imports every app at collection.
- **Returning `[]` with 200 when the embedder is down:** RET-05 requires 503.
- **Echoing validation input:** FastAPI's default 422 body includes `input`; the embedder already overrides it for this reason (`services/embedder/app.py:186-193`).

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Request body cap | A new body-size check | Lift the embedder's `BodyLimitMiddleware` (`services/embedder/app.py`, tests `tests/embedder/test_api.py:152-175`) into `libs/` parameterised by limit, and use it from both apps | Handles declared Content-Length, chunked streams, and the FastAPI 400-to-413 rewrite; already tested |
| Bearer verification / 401 / 503 | New auth code | `get_current_user` | Already does RS256, `kid`, denylist (fail closed), service-token refusal |
| Role gate | Custom checks | Not needed: all four roles may search; `resolve_scope` is the gate | Scope, not role membership, is what varies |
| Embedder response validation | Trusting the JSON | `EmbedderClient._validate` (model, dim, count, finite floats, truncated flags) plus a new `embed_query` | Phase 5 hardened it (T-05-25) |
| Vector storage and ANN | Python cosine over rows | pgvector `<=>` + HNSW | The whole point of the phase |
| Ranking metrics | Ad-hoc loops in tests | A small pure `evaluation/metrics.py` with unit tests on hand-computed cases | hit@k/MRR are 10 lines but the edge cases (no relevant result, ties, duplicates of the same document) are where bugs hide |
| Keyword baseline | Embedding-based "baseline" | BM25 over the same scoped candidate set (about 25 lines, no dependency) | A baseline that shares the embedder proves nothing |
| LangChain callbacks / tracing config | Custom wrappers | Leave callbacks unconfigured and document that LangSmith tracing must be off (see Pitfall 5) | The framework sends the query to handlers by design |
| Per-request GUC reset | try/finally RESETs | `set_config(..., true)` (reverts at transaction end) | Cannot leak even on exceptions |

**Key insight:** every security-relevant step (token check, body cap, scope predicate, GUC lifetime) has an existing or one-line transaction-scoped mechanism. The risk is composition (a filter in the wrong place, a log field, a callback), not missing machinery.

## Spike Results (measured on the live stack, 2026-12-11)

Method: golden query vectors embedded through the real embedder container (mode `query`, p50 7.8 ms, max 87 ms across 43 calls incl. `docker exec` overhead), searched against `knowledge_db` as `knowledge_svc` (read-only, SET LOCAL only, scratch schemas dropped afterwards). Relevance judged by `is_relevant`: document id equal and expected section equal to any ` > `-separated segment of `chunks.section`; catalog expectations by `section == entity_type` and text starting `"<Type>: <name>"`. Scope per query from the golden `role` and `clinic` slug. The numbers are a preview: the real pipeline must recompute them.

**Corpus facts** [VERIFIED: live queries this session]: active chunks 32,066 = 244 document chunks (13 documents; public 203, staff 28, admin 13) + 31,822 catalog chunks (clinics 13,318, departments 9,190, providers 9,314). About 21,706 catalog chunks match test fixtures ("Seed Clinic", "Pagination Invalid", "Analytics Clinic"). The two real corpus clinics: Northbridge Family Clinic (clinic-a) and Riverside Diagnostic Centre (clinic-b); the store also holds 18 other clinics literally named "Riverside Clinic". Document chunk size: p50 39 tokens, p90 63, max 188, only 2 chunks above 150, 3 split parts (so **chunk-size tuning has essentially no lever on this corpus**: change `BUDGET_CEILING` and about nothing changes). Server defaults: `hnsw.ef_search` 40, `hnsw.iterative_scan` off, `hnsw.max_scan_tuples` 20000.

| Store / search | hit@1 | hit@3 | hit@5 | MRR | short results (<10) |
|----------------|-------|-------|-------|-----|---------------------|
| Clean store (262 chunks), HNSW relaxed, ef 40 | 0.69 | 0.94 | 0.97 | 0.828 | 0 |
| Clean store, exact scan | 0.69 | 0.94 | 0.97 | 0.828 | 0 |
| Live store (32,066 chunks), exact scan | 0.69 | 0.94 | 0.97 | 0.828 | 0 |
| Live store, HNSW relaxed, ef 40 | 0.53 | 0.69 | 0.72 | 0.617 | 2 |
| Live store, HNSW relaxed, ef 200 | 0.64 | 0.83 | 0.86 | 0.745 | 2 |
| Live store, HNSW relaxed, ef 800 | 0.67 | 0.86 | 0.89 | 0.773 | 2 |
| Live-store copy rebuilt m=32, ef_construction=200, ef 40 / 200 / 400 | 0.42 / 0.56 / 0.67 | 0.61 / 0.75 / 0.86 | 0.64 / 0.78 / 0.89 | 0.523 / 0.661 / 0.773 | 1 |
| BM25 keyword baseline (clean candidate set) | 0.69 | 0.81 | 0.89 | 0.764 | n/a |
| Random baseline (seeded, same scoped candidates) | 0.06 | 0.17 | 0.25 | 0.150 | n/a |
| RRF fusion k=60 of dense + BM25 (clean) | 0.78 | 0.92 | 0.97 | 0.864 | n/a |

Per bucket, clean store (n = 12 paraphrase, 8 exact-term, 8 cross-document, 8 filtered; 36 scored queries, 7 out-of-scope held out): dense paraphrase hit@1 0.83, exact-term hit@1 0.75 (BM25 1.00), cross-document hit@1 0.50 (hit@3 1.00), filtered hit@1 0.62 (hit@3 1.00). One dense miss within top 5: `exact-004` (rank 9).

Further measured facts:
- **Iterative-scan failure on the polluted index:** for `filt-003` (front_desk, clinic B, matching rows exist), forcing the index scan with seqscan off and `max_scan_tuples` 1,000,000, `ef_search` 200, `strict_order` or `relaxed_order`, the scan reached only 450 rows and stopped; exact returned 10. For `para-001` the same settings reached 31,167 rows. The graph around some queries is a closed cluster of near-duplicates.
- **RET-03 test pattern (deterministic, 3,000 seeded random unit vectors, 45 rows match, k=10):** `iterative_scan` off returns 0 rows; `relaxed_order` returns 10; `EXPLAIN (FORMAT JSON)` with `enable_seqscan = off` lists the HNSW index node; after the transaction, `SHOW hnsw.iterative_scan` is `off`.
- **Planner path:** without disabling seqscan the production-shaped statement already plans `Index Scan using ix_chunks_embedding_hnsw on chunks c` with a nested loop into `generations` (Memoize), so the index path is what the planner picks at 32k rows.
- **Latency:** HNSW 0.5-2 ms (clean store), 2-70 ms (live store, ef 40); exact 18-102 ms at 32k rows.
- **Abstain calibration (top-1 cosine similarity, clean exact):** OOS similarities 0.283 (oos-006), 0.336, 0.469, 0.470, 0.478, 0.530, 0.545 (oos-007); lowest in-scope top-1: 0.325 (exact-003), 0.385 (para-007), 0.449, 0.476, 0.491. Threshold sweep: t 0.35 abstains 2/7 OOS with 1/36 false abstains; 0.45 gives 2/7 and 3/36; 0.50 gives 5/7 and 5/36; 0.55 gives 7/7 and 8/36 (best balanced accuracy 0.89). So "out-of-scope queries fall below the threshold" holds at t=0.55 only at the cost of abstaining on 8 of 36 valid queries. Report both rates; do not claim clean separation.
- **Hybrid (RET-09) decision input:** RRF improved hit@1 (0.69 to 0.78) and MRR (0.828 to 0.864), fixed the exact-term bucket (hit@1 0.75 to 1.00), but dropped paraphrase hit@1 from 0.83 to 0.67 and hit@3 from 0.94 to 0.92. With n=36 each query is 2.8 points. Recommended record: "do not do RET-09 in Week 4; revisit with a tsvector (stemmed) leg because the only clear win is exact terms, which the golden set shows at 8 of 36 queries".

## Relevance Evaluation Design (RET-04)

1. **Eval store (isolated, deterministic).** Create schema `eval_<hex>` in `knowledge_db` (the `knowledge_schema` fixture in `tests/knowledge/conftest.py` already does exactly this with `KnowledgeBase.metadata.create_all(checkfirst=False)` and a per-test `search_path`; `knowledge_svc` owns the DB so `CREATE SCHEMA` works). Copy into it, **with their stored real embeddings**, the active document chunks plus the active catalog chunks whose `clinic_id` belongs to a corpus clinic. Corpus clinic UUIDs are the distinct non-null `clinic_id` values of document chunks whose manifest `clinic_slug` is `clinic-a` / `clinic-b` (document chunks carry the clinic UUID resolved at ingestion). The same DDL (hence the same HNSW parameters) is created by `create_all`. No re-embedding of chunks is needed; only the 43 query vectors need the embedder.
2. **Embedders for the gate.** Real: query vectors from the embedder container. Broken: a seeded hash/random embedder replaces both the stored chunk vectors (UPDATE in the eval schema) and the query vectors; the pytest asserts the same bar **fails** for it. A third control: an embedder that returns one constant vector must also fail (catches degenerate ties).
3. **Where the real-model gate runs.** The embedder has no host port, and `tests/embedder/test_compose_limits.py:57` and `tests/knowledge/test_compose_knowledge.py:56` assert `"ports" not in ...`. Recommended (`[ASSUMED, A9]`): the CLI `python -m services.knowledge.evaluate --format json` runs inside the `knowledge` container (it has DB and embedder reachability and the corpus), and the pytest shells out with `docker compose exec -T knowledge ...` as `tests/e2e/test_knowledge_ingest.py` already does, then asserts the JSON. "Non-skippable" means: no `skipif`, no `importorskip`, no `e2e` marker, and a missing stack or stale image is a `pytest.fail` with a clear message. The container image must be rebuilt (`docker compose build knowledge && up -d knowledge knowledge-worker`) after the evaluation module lands; make that an explicit plan step. Alternative if exec proves awkward: publish the embedder on `127.0.0.1` only and update those two compose assertions; this is a posture change, so make it an owner-visible decision.
4. **Metrics (pure).** Per query: rank of the first relevant chunk among the top 10; hit@k = rank <= k; MRR = mean of 1/rank (0 when none). Out-of-scope queries are excluded from hit@k/MRR and used only for calibration. Report overall and per bucket, and ANN-vs-exact top-10 overlap on the eval store.
5. **Baselines.** Random: `random.Random(seed)` shuffle of the scoped candidate set. Keyword: BM25 (k1 1.2, b 0.75) over the same scoped candidates with a simple lowercase alphanumeric tokenizer. Both use the same `resolve_scope`-derived candidates so the comparison is fair.
6. **Quality bar (single-sourced in `data/golden/relevance_bar.json`)** `[ASSUMED, A5]`. Suggested floors that the real model clears with headroom of about 2 queries and a random embedder cannot: hit@3 >= 0.85, hit@5 >= 0.90, MRR >= 0.75, plus relative bars "dense MRR >= BM25 MRR" and "dense hit@3 >= BM25 hit@3". Preview: 0.94 / 0.97 / 0.828 against BM25 0.81 / 0.89 / 0.764 and random 0.17 / 0.25 / 0.150. Phase 8 RET-06 reads the same file.
7. **Calibration.** `calibration.py` sweeps thresholds on top-1 similarity, records OOS-abstain rate and in-scope false-abstain rate, picks the lowest threshold that makes every OOS query fall below it (preview: 0.55), and writes `abstain_threshold` plus `calibrated_on {model, revision, golden_version, manifest_sha256}` into the bar file. A test fails if `calibrated_on.model` differs from `settings.embedding_model` or the manifest pin differs, so a model change invalidates the calibration loudly. Caveat to write into the file: calibrated on the same 43 queries it is scored on, with only 7 out-of-scope queries; treat the threshold as a recorded operating point, not a generalisation claim.
8. **API behaviour for abstain.** Return results always, plus `abstain: bool` (top score below threshold) and `scores`; let the consumer (Week 5) decide. Do not silently drop results server-side.
9. **Golden-set integrity.** The set is `status: reviewed` by "Umar Hanif Khan" on 2026-12-11 and carries `corpus_manifest_sha256`; the existing validator test keeps it pinned. D-36 still applies: never edit expectations to match a retrieval run. The eval must assert the manifest pin before scoring.

## Request Bounds and Error Mapping (RET-05)

| Condition | Response | Notes |
|-----------|----------|-------|
| Missing/invalid/revoked token | 401 | `get_current_user` |
| JWKS or denylist unavailable | 503 | `get_current_user` (fail closed) |
| Body above cap | 413 before JSON parsing | `[ASSUMED, A2]` cap 8 KiB (500 chars x up to 4 bytes plus envelope); declared and streamed bodies both checked |
| Query empty/whitespace, over the char cap, `k` out of range, extra fields | 422 with a custom handler that returns `loc`, `msg`, `type` only | never `input` |
| `clinic_id` in body is another clinic (non-admin) | 403 | before embedding |
| Embedder transport error, timeout, 5xx, contract error, truncated query | 503 fixed body, `Retry-After` | never `200 []`; log `error_type` class only |
| Fewer than k rows match and exact scan confirms | 200 with fewer rows | correct short answer |
| DB error | 503 fixed body | message may embed DSN; never pass it through |

Suggested defaults `[ASSUMED, A2]`: query max 500 characters (MiniLM window is 256 tokens, about 1,000 characters of English; 500 leaves margin, and the embedder's own per-text cap is 8,000 characters [VERIFIED: services/knowledge/embedder_client.py:28-31 `MAX_TEXTS = 32`, `MAX_TEXT_CHARS = 8000`]); `k` default 5, max 20; embed timeout 2 s, single attempt (query p95 12.5 ms for bge, 3.8 ms for MiniLM in the Phase 4 bench [VERIFIED: 04-EMBEDDER-BENCH.json `query_p95_ms`]; the gateway upstream timeout is 10 s [VERIFIED: services/gateway/config.py `gateway_upstream_timeout_seconds: float = 10.0`]). A search path must not use Temporal-style retries: one attempt, then 503. Treat `truncated: true` for a query as a 422 or 503 consistently (the chunk path treats truncation as a stored defect, T-05-25).

`embedder_client.py` today only sends `"mode": "document"` and requires `truncated` all false; add `embed_query(text) -> list[float]` (one text, `"mode": "query"`) sharing `_validate`, and a client built with the **search** timeout (the shared `build_embedder_client` uses the 30 s ingestion timeout). The embedder echoes `mode` in its response (`EmbedResponse.mode`); validate it equals the request mode.

## Common Pitfalls

### Pitfall 1: HNSW recall collapse on near-duplicate clusters
**What goes wrong:** golden MRR 0.62 instead of 0.83; scoped queries returning 0 rows under iterative scan.
**Why it happens:** 21.7k near-identical catalog records saturate neighbour lists (m=16), so traversal from some entry points never leaves the cluster; `max_scan_tuples`, `ef_search` and a bigger graph do not reopen it (measured).
**How to avoid:** (a) never score or gate on the live index; (b) short-result guard with exact fallback; (c) a `KNOWLEDGE_SEARCH_MODE=ann|exact` setting so operators can force exact; (d) an ANN-vs-exact recall check on the eval store and as a logged diagnostic on the live store; (e) owner decision on purging test-fixture clinics from the live knowledge store (Open Question 1).
**Warning signs:** `knowledge_search_fallback_total` rising; ANN top-10 overlap with exact below 0.9; scores that look plausible but top results are "Seed Clinic" records.

### Pitfall 2: Session-level `SET` leaking through the pool
**What goes wrong:** one request's `hnsw.iterative_scan`/`ef_search` value silently applies to the next request on that pooled connection.
**How to avoid:** `set_config(name, value, true)` inside the search transaction only; add a test that opens two sessions from the same engine and shows the second sees `off`.

### Pitfall 3: Visibility join forgotten
**What goes wrong:** retired or building rows (kept in `chunks` and the index) are returned; a removed document keeps being cited.
**How to avoid:** the `generations.status = 'active'` join is part of the one statement; a negative test stages a `retired` generation containing a canary chunk and asserts it never returns.

### Pitfall 4: Query text leaking through validation errors and exception messages
**What goes wrong:** FastAPI's 422 body echoes the offending `input` (the query text); an exception message built with `str(exc)` can carry it into a log line or a span exception event.
**How to avoid:** a `RequestValidationError` handler like the embedder's (`services/embedder/app.py:186-193`); log only counts, ids, outcome and `error_type`; the canary test (below) covers 200, 401, 403, 413, 422 and 503 paths and asserts the response bodies of error paths do not echo the query either. SQLAlchemy is already created with `hide_parameters=True` [VERIFIED: libs/db/postgres.py `create_async_engine(... hide_parameters=True ...)`], which keeps the bound vector out of errors.

### Pitfall 5: LangChain hands the query to callback handlers
**What goes wrong:** `BaseRetriever.invoke/ainvoke` calls `on_retriever_start(None, input, ...)` with the query. A configured handler (LangSmith tracing via `LANGSMITH_TRACING` / `LANGCHAIN_TRACING_V2`, a verbose handler) records or ships it.
**How to avoid:** the adapter does not configure callbacks, no LangSmith key is present in any image, and the adapter docstring and Week 5 notes state tracing must stay off for PHI-bearing queries. A test invokes the retriever with a recording handler to document (not hide) that the framework passes the query, and asserts the adapter itself adds no logging of it. `[CITED: langchain_core/retrievers.py in the 1.9.4 wheel]`

### Pitfall 6: Embedder called while holding a DB connection
**What goes wrong:** a slow embedder pins pooled connections (pool 3+2 per worker, 2 workers; Compose connection budget is nearly spent: 256/297 after Phase 5).
**How to avoid:** embed first, then open the DB transaction.

### Pitfall 7: Ordering by a derived expression disables the index
**What goes wrong:** `ORDER BY 1 - (embedding <=> q)` or ordering in an outer query makes the planner sort everything.
**How to avoid:** order by the bare operator expression inside the LIMITed statement, compute the score afterwards; keep the `EXPLAIN` test.

### Pitfall 8: Scoring a role/clinic mapping that the SQL does not implement
**What goes wrong:** the golden set says `clinic: null` for a patient and expects Riverside documents, but a stricter scope rule hides them; the eval then fails for a policy reason, not an embedder reason.
**How to avoid:** lock the Scope model table (A1) first; the evaluation builds principals through `resolve_scope`.

### Pitfall 9: Tuning thresholds on the evaluation set and calling it validated
**What goes wrong:** floors and the abstain threshold are fitted to the same 43 queries.
**How to avoid:** record in `relevance_bar.json` that floors were chosen with headroom from a preview and the threshold is an operating point on the same set; never edit golden expectations (D-36).

### Pitfall 10: `maintenance_work_mem` and parallel index builds in the Postgres container
**What goes wrong:** building an HNSW index in a scratch schema failed with `could not resize shared memory segment ... No space left on device` (small `/dev/shm` in the container).
**How to avoid:** set `max_parallel_maintenance_workers = 0` for any ad-hoc index build in tooling; the eval store (about 262 rows) is unaffected, but a rebuild script for the live store would hit it.

## Code Examples

### Embedder query path (extension of the existing client)
```python
# services/knowledge/embedder_client.py today builds {"mode": "document", "texts": batch}  [VERIFIED: lines 91-94]
# Add (same _validate, one text):
async def embed_query(self, query: str) -> list[float]:
    if not isinstance(query, str) or not query or len(query) > MAX_TEXT_CHARS:
        raise EmbedderContractError("a text is empty or over the character limit")
    try:
        response = await self._http.post(
            self._url, json={"mode": "query", "texts": [query]}, timeout=self._timeout
        )
    except httpx.HTTPError as exc:
        raise EmbedderUnavailable(type(exc).__name__) from None
    ...  # status mapping and self._validate(response, 1), exactly as embed_documents
```

### Scope resolution (pure, importable without SQLAlchemy)
```python
# services/knowledge/scope.py  (new; imports only libs.auth.roles)
@dataclass(frozen=True, slots=True)
class SearchScope:
    audiences: frozenset[str]
    clinic_all: bool                 # True = no clinic restriction
    clinic_id: uuid.UUID | None      # None with clinic_all False = network-wide rows only

class ScopeDenied(Exception): ...    # mapped to 403 with a fixed body

def resolve_scope(role: Role, token_clinic: str | None, requested: uuid.UUID | None) -> SearchScope: ...
```

### Same-statement test for RET-02 (shape)
```python
# four roles x two clinics, tokens minted without a user row:
# services/identity/security/signing.py:66-67 [VERIFIED]
#   def create_access_token(user_id: str, role: str, clinic_id: str | None, refresh_jti: str | None = None) -> tuple[str, str]
token, _jti = create_access_token(str(uuid.uuid4()), "front_desk", str(CLINIC_A))
# seed the eval-style schema with rows: (public, network), (public, A), (public, B), (staff, A), (staff, B),
# (staff, network), (admin, network); override get_db with the schema session and get_embedder with a fake.
# assert for each (role, clinic): every returned (audience, clinic_id) is within the allowed set, and a body
# clinic_id of the other clinic returns 403 for non-admins. Read the SQL back via a statement counter to prove
# one search statement per request (no second query that filters in Python).
```

### EXPLAIN test (RET-03)
```python
# Source pattern measured this session; asserts the index node, not text matching
async with session.begin():
    await session.execute(text("SET LOCAL enable_seqscan = off"))
    plan = (await session.execute(text("EXPLAIN (FORMAT JSON) " + inlined_statement))).scalar_one()
nodes = _walk(plan[0]["Plan"])
assert "ix_chunks_embedding_hnsw" in {n.get("Index Name") for n in nodes}
```
(For the synthetic 3,000-row table in `knowledge_schema`, the index created by `create_all` is named `ix_chunks_embedding_hnsw` [VERIFIED: models.py:128-134]; the spike table used an anonymous index name, which only matters outside the fixture.)

### Query-text canary sinks
```python
# Reuse the sink approach of tests/knowledge/ingest/test_phi_canary.py: structlog.testing.capture_logs(), capsys,
# caplog.text, the Prometheus /metrics text, plus spans via the in_memory_spans fixture
# (tests/notification/conftest.py:66-77: configure_tracer_provider + SimpleSpanProcessor(InMemorySpanExporter)).
# Query = "CANARY-QUERY-" + uuid4().hex ; run 200, 401, 403, 413, 422 and 503 paths; assert absent from every sink
# and from every error response body. Add positive controls (a deliberately leaky log line and span attribute are found).
```

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| Post-filter ANN with fixed `ef_search` (filtered queries return fewer than k) | Iterative index scans (`strict_order` / `relaxed_order`) | pgvector 0.8.0 | Fixes the "few matches" case on well-connected graphs; does not fix closed-cluster graphs (measured) |
| Motor / separate vector DBs | pgvector in Postgres | project decision | Same-statement authorization possible |
| `langchain` monolith retrievers | `langchain-core` `BaseRetriever` only | langchain 1.x | Thin adapter, small API surface |

**Deprecated/outdated:**
- pgvector `master` README now says "pgvector 1.0 enables iterative index scans by default for HNSW" [CITED: https://github.com/pgvector/pgvector/blob/master/README.md]. The pinned server is 0.8.7 where the default is `off` (measured). Do not rely on a default; set it per transaction.

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A1 | Scope rule for callers with no clinic claim: patient unbound = public rows across clinics; provider/front_desk unbound = network-wide only; unbound callers cannot request a clinic (403) | Scope model | A different owner rule changes expected leakage tests and may make `exact-007`/`cross-003` unreachable; needs owner confirmation before plans lock. **Confirmed as OD-2; amended 2026-12-12: a malformed (present, non-UUID) claim is denied with 403 for non-admins, not treated as absent.** |
| A2 | Bounds: query 500 chars, `k` default 5 max 20, body cap 8 KiB, embed timeout 2 s single attempt | Request Bounds | Too tight rejects legitimate queries; too loose weakens RET-05. Owner can adjust; tests read the same settings |
| A3 | `ef_search` default 40 is enough on a clean store; use `relaxed_order` + materialized re-sort; no change to `m`/`ef_construction` | Pattern 1-3 | Measured on 43 queries only; if the eval store grows or the corpus changes, re-measure ANN-vs-exact overlap |
| A4 | Exact-scan fallback on short results plus a `KNOWLEDGE_SEARCH_MODE` switch is the right RET-03 guarantee | Pattern 2 | Alternative (default to exact) trades latency for recall; owner may prefer it given the pollution finding |
| A5 | Floors hit@3 >= 0.85, hit@5 >= 0.90, MRR >= 0.75, dense >= BM25 on MRR and hit@3 | Evaluation design 6 | Too high and the gate flakes on a model revision; too low and a weak embedder passes. Choose with owner/mentor, record justification |
| A6 | Abstain threshold about 0.55 on top-1 cosine similarity (7/7 OOS abstain, 8/36 false abstain) | Evaluation design 7 | High false-abstain rate; the API must return results with an `abstain` flag rather than suppress them |
| A7 | `langchain-core` goes in a new `retriever` extra, not in the `knowledge` extra or the knowledge image | Standard Stack | If the Week 5 service image shares the knowledge image, the extra must be added there |
| A8 | Pin choice for `langchain-core` (1.9.4 latest vs an older 1.9.x) and acceptance of the whole dependency tree including `meteorjson` | Package Legitimacy Audit | Supply-chain risk; resolved at the human-verify gate |
| A9 | Real-model gate runs inside the `knowledge` container via `docker compose exec`, started from pytest, failing (not skipping) when the stack is missing | Evaluation design 3 | If the owner dislikes shelling out, the embedder needs a loopback port and two compose-assertion tests change |
| A10 | RET-09 decision: defer (RRF gain 0.036 MRR with a paraphrase regression; BM25 here has no stemming/stop words) | Spike Results | A stemmed tsvector leg could change the outcome; the record should say so |
| A11 | Eval store = copy of live document chunks + corpus-clinic catalog chunks (embeddings included) | Evaluation design 1 | Depends on Phase 5 data being present in the live store; the test must precondition-check and fail with an instruction, not skip |
| A12 | Out-of-scope `abstain` is advisory (flag) and not a server-side filter | Evaluation design 8 | A hard filter would drop valid hits (8/36 false abstains) |

## Open Questions (RESOLVED)

All five questions were resolved at plan time (2026-12-11, owner decisions OD-1 to OD-4 recorded in the plans; OD-2 amended by the owner on 2026-12-12). Each entry keeps the original question and names its resolution and where it is implemented.

1. **What to do about the polluted live store (owner-visible)?**
   - What we know: 99% of live chunks are catalog records, about two thirds of them test fixtures; HNSW quality on it is materially worse than exact; Phase 5 verification already flagged it ("Phase 6 relevance evaluation will run against it") and kept `KNOWLEDGE_CATALOG_SCOPE=all` by owner decision.
   - What's unclear: whether to (a) leave the store and rely on the fallback and exact mode, (b) re-ingest with `corpus-clinics` scope (needs an owner waiver recorded against D-18, as Phase 5 required), or (c) deactivate fixture clinics in the catalog (they would then be removed by the Phase 7 sync).
   - Recommendation: gate and calibrate on the clean eval store regardless; add the fallback and the exact-mode switch; present (b) or (c) to the owner at plan time and record the decision, because a mentor demo will hit the live store.
   - **RESOLVED by OD-1 (owner, option a):** the live store is left as it is and never modified, deactivated or re-ingested in Phase 6. The relevance gate and the abstain calibration run on an isolated clean eval store (06-08, 06-09); search gets the short-result exact-scan fallback counted by `knowledge_search_fallback_total` and the `KNOWLEDGE_SEARCH_MODE=ann|exact` switch, default `ann` (06-01 setting, 06-05 behaviour). Options (b) and (c) are recorded in `docs/knowledge-retrieval-decisions.md` as owner options for a later pass (06-09 Task 3).

2. **Scope rule for unbound callers (A1).** Confirm with the owner before the RET-02 tests are written.
   - **RESOLVED by OD-2 (owner confirmed A1, amended 2026-12-12):** admin is unrestricted whatever its clinic claim (a requested clinic narrows admin to that clinic plus network-wide rows); a non-admin with clinic claim C sees rows with `clinic_id IS NULL OR clinic_id = C` and gets 403 for any other requested clinic; a patient with **no** clinic claim sees public rows across clinics; a provider or front_desk with **no** clinic claim sees network-wide rows only; an unbound non-admin who requests any clinic gets 403. **Amendment (owner decision, fail closed):** a non-admin whose clinic claim is **present but malformed** (not a UUID) is refused with `ScopeDenied` (403) before any embed or SQL; only an **absent** claim follows the unbound rows. This supersedes the "malformed = no clinic" row of the Scope model table above. Implemented by `resolve_scope` in 06-01, pinned by 06-04 (pure table and API matrix), recorded in the decision document by 06-09.

3. **Where does the Week 5 assistant get its `Principal`?** The adapter takes a `Principal(role, clinic_id)`; the assistant must derive it from the verified token, never from user input. Document this in the adapter docstring; no code needed now.
   - **RESOLVED in 06-07:** the adapter accepts a `Principal` only (never a raw token or a free-form role) and its module docstring requires derivation from a verified token; recorded as the 06-07 assumption "Research Open Question 3" (next to A21, the async-only adapter) and as threat T-6-26 with disposition **transfer** to the Week 5 assistant, which owns the derivation. No further Phase 6 code.

4. **Should `chunks` get a btree on `(clinic_id, audience)`?** pgvector's docs suggest an index on the filter column can make exact search fast when conditions match few rows [CITED: README v0.8.7 "Filtering"]. At the current corpus size it is not needed; mention in the decision record, measure in Phase 8.
   - **RESOLVED by A18 (06-05):** no btree and no migration in Phase 6; the decision record (06-09 Task 3, "Filtered HNSW settings") states it, and Phase 8 (RET-06) measures whether exact or fallback latency needs it.

5. **Phase 7 interaction.** Carry-over `UPDATE generation_id` adds index entries per row (noted in `generations.py` docstring); search is unaffected, but bloat will show in the recall diagnostic. No Phase 6 action.
   - **RESOLVED: no Phase 6 action** (informational for Phase 7 and the Phase 8 recall diagnostic).

## Environment Availability

| Dependency | Required By | Available | Version | Fallback |
|------------|------------|-----------|---------|----------|
| Docker Compose stack (30 containers up) | real-model gate, e2e smoke | yes | Compose v5.0.1; knowledge, knowledge-worker, embedder, postgres, gateway all healthy | none needed |
| Postgres with pgvector | all search tests | yes | pgvector 0.8.7, PG 15.20, `localhost:5433` | none |
| Embedder container | query embedding | yes | healthy, MiniLM | fake embedder for API-shape tests |
| Host `.venv` (Python 3.12.15) | pytest | yes | pytest 9.1.1, pdfplumber 0.11.11, pgvector 0.5.1, semchunk, tokenizers | none |
| `langchain-core` on the host | RET-07 tests | no (not installed) | dry-run resolves 1.9.4 | install after the human gate |
| `fastembed` on the host | in-process real model | no | n/a | not needed: query vectors come from the container |
| Semgrep | Atlas rule "document Semgrep status" | yes | `/Library/Frameworks/Python.framework/Versions/3.14/bin/semgrep` | none |
| Rebuilt `knowledge` image with the new code | in-container CLI | no (must rebuild) | n/a | explicit plan step: `docker compose build knowledge` then recreate `knowledge` and `knowledge-worker` |

**Missing dependencies with no fallback:** none.
**Missing dependencies with fallback:** `langchain-core` host install (gate first); knowledge image rebuild (plan step).

## Validation Architecture

### Test Framework
| Property | Value |
|----------|-------|
| Framework | pytest 9.1.1 + pytest-asyncio 1.4.0, `asyncio_mode = "auto"` [VERIFIED: pyproject.toml `[tool.pytest.ini_options]`] |
| Config file | `pyproject.toml` (markers `integration`, `e2e`) |
| Quick run command | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge -q -x -m "not e2e"` (a 54-test subset ran in 10 s this session) |
| Full suite command | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest -q -m "not e2e"`, then `python scripts/compare_test_outcomes.py .planning/phases/04-knowledge-foundation/04-TEST-FINAL.txt <new>` (the Phase 5 validation convention) |

### Phase Requirements to Test Map
| Req ID | Behavior | Test Type | Automated Command | File Exists? |
|--------|----------|-----------|-------------------|-------------|
| RET-01 | Route returns top-k with scores and citations, no vector field, fixed key set; catalog and document citations correct | integration (harness gateway, schema fixture, fake embedder) | `pytest tests/knowledge/search/test_search_api.py -q` | Wave 0 |
| RET-01 | Query canary absent from logs, stdout, caplog, metrics, spans and error bodies on 200/401/403/413/422/503 | default run | `pytest tests/knowledge/search/test_query_canary.py -q` | Wave 0 |
| RET-02 | 4 roles x 2 clinics: no above-role row, no other-clinic row; other-clinic request 403; unbound caller rules; retired generation never returned; one search statement | integration | `pytest tests/knowledge/search/test_scope_matrix.py tests/knowledge/test_scope.py -q` | Wave 0 |
| RET-03 | iterative scan returns k when >= k match (3,000 seeded vectors: off returns 0, relaxed returns 10); `EXPLAIN` shows `ix_chunks_embedding_hnsw` with seqscan off; GUCs revert after the transaction; short-result fallback returns k | integration | `pytest tests/knowledge/search/test_filtered_hnsw.py -q` | Wave 0 |
| RET-04 | metrics math on hand cases; baselines deterministic; random and constant embedders fail the bar; abstain calibration logic; bar file pinned to model + manifest | default run (Postgres only) | `pytest tests/knowledge/relevance -q` | Wave 0 |
| RET-04 | Real model clears the bar, beats BM25 and random, OOS below threshold, ANN-vs-exact overlap | default run, non-skippable, in-container CLI | `pytest tests/knowledge/relevance/test_real_model_bar.py -q` (shells `docker compose exec -T knowledge python -m services.knowledge.evaluate --format json`) | Wave 0 |
| RET-05 | 413 declared and chunked over cap; 422 oversize query and bad `k`; 503 when embedder raises `EmbedderUnavailable`, contract error, truncated (never `200 []`); 422 body has no `input` | integration | `pytest tests/knowledge/search/test_search_bounds.py -q` | Wave 0 |
| RET-07 | `BaseRetriever.ainvoke` returns the same `(document_id, ordinal)` list as the API for several (role, clinic, query) tuples; no vectors in metadata; recording callback documents that the framework passes the query | integration | `pytest tests/knowledge/search/test_retriever_adapter.py -q` | Wave 0 |
| (structure) | `app.py` imports no `langchain_core`; `knowledge` extra unchanged; new `retriever` extra pinned | static | `pytest tests/libs/test_dependency_extras.py tests/knowledge/test_no_patient_client.py -q` | exists, extend |

### Sampling Rate
- **Per task commit:** the touched module's test file (each completes under 30 s except the real-model gate)
- **Per wave merge:** `pytest tests/knowledge tests/libs/test_dependency_extras.py tests/embedder tests/gateway -q -m "not e2e"`
- **Phase gate:** full non-e2e suite green against `04-TEST-FINAL.txt` baseline (no new failures), the real-model gate run after the image rebuild, Semgrep run on the changed knowledge and libs files, and the `atlas-code-reviewer-agent` gate (Phase 5 precedent: `05-SECURITY-GATE.json`)

### Wave 0 Gaps
- [ ] `tests/knowledge/search/conftest.py`: fixtures that build the schema (reuse `knowledge_schema`), seed role/clinic matrix rows with a fake deterministic embedder, mint tokens with `create_access_token`, override `get_db` and the embedder dependency on `harness_apps()["knowledge"]`
- [ ] `tests/knowledge/relevance/conftest.py`: eval-store builder fixture (copy from live store) with a precondition check that fails with an instruction when the live store lacks the corpus
- [ ] `tests/knowledge/test_scope.py`: pure unit tests for `resolve_scope`
- [ ] Package gate and `retriever` extra: `langchain-core` install after the human checkpoint
- [ ] Rebuild the `knowledge` image so the in-container CLI exists before the real-model gate

## Security Domain

`security_enforcement` is enabled with `security_asvs_level: 1` and `security_block_on: high` in `.planning/config.json` [VERIFIED: file read this session].

### Applicable ASVS Categories

| ASVS Category | Applies | Standard Control |
|---------------|---------|-----------------|
| V2 Authentication | yes (inherited) | `get_current_user`: RS256 JWKS verification, denylist, access tokens only |
| V3 Session Management | inherited | Short-lived access token; revocation through the shared denylist |
| V4 Access Control | **yes, central** | `resolve_scope` plus the same-statement SQL predicate; 403 for foreign clinic; fail closed for unbound staff |
| V5 Input Validation | yes | pydantic bounds, body cap middleware, parameterised SQL only, validation handler that does not echo input |
| V6 Cryptography | no new use | none; no secrets touched |
| V7 Logging | yes | structlog events carry counts, ids, outcome, `error_type` only; no query text in logs, spans or metric labels |
| V8/V13 Data protection / API | yes | responses carry no vectors, no clinic UUIDs of other clinics, fixed error bodies |

### Known Threat Patterns for this stack

| Pattern | STRIDE | Standard Mitigation |
|---------|--------|---------------------|
| Cross-clinic or above-role disclosure via crafted body (`clinic_id`) or token claim | Information disclosure / Elevation | scope derived from verified claims; body clinic can only equal the token clinic (non-admin); predicate in SQL; negative matrix test |
| Stale or removed content served (retired generation rows still in the index) | Information disclosure | `generations.status = 'active'` join; retired-canary test |
| SQL injection through filters | Tampering | bound parameters only; no f-string SQL; Semgrep gate |
| Query text in logs, spans, metrics, error bodies, LangChain callbacks | Information disclosure (PHI) | canary test over all sinks and error paths; custom 422 handler; adapter documentation of callback behaviour |
| Oversized body / query / `k` DoS | Denial of service | `BodyLimitMiddleware` in the service (gateway has no cap), bounded pydantic fields, embed timeout, small pool; gateway edge rate limit (default 300/min per IP) still applies |
| Embedder outage turning into silent empty results | Repudiation / integrity | 503, never `200 []` |
| Prompt-injection text inside retrieved chunks (Week 5 consumer) | Tampering | Phase 5 already strips invisible text and keeps `document_id`/`page`; Phase 6 returns provenance on every hit so the assistant can cite and delimit |
| Score oracle / membership inference across scopes | Information disclosure | scores only for rows already in the caller's scope; abstain flag derived from in-scope top score |
| Supply chain (`langchain-core` tree incl. `meteorjson`) | Tampering | human-verify gate, exact pin, separate extra, not in service images |

Project/global directives to honour (see next section): never log PHI, never weaken authorization, Semgrep status documented for BE changes, `atlas-code-reviewer-agent` gate before completion.

## Project Constraints (from CLAUDE.md)

From `/Users/emumba/smart Health/.claude/CLAUDE.md` and `~/.claude/CLAUDE.md` (the global Atlas rules apply):
- **Stack (mandated):** Python 3.12, FastAPI 0.141.1, SQLAlchemy 2.0 async + asyncpg (never sync drivers in async routes), pydantic 2, httpx for outbound calls (never `requests` in async paths), structlog JSON logging with trace ids, OpenTelemetry via OTLP (never the legacy Jaeger exporter), prometheus-fastapi-instrumentator. Deviations must be justified.
- **Async-only DB access;** Pydantic models are serialised before crossing process boundaries (the retriever and API use plain dataclasses/pydantic, not passed raw to Celery/Temporal).
- **Reliability and scalability:** partial failures must not corrupt state; search is read-only, and must stay bounded (pool, timeouts) under peak load.
- **Deliverable discipline:** clean repo structure, meaningful commits, defensible architecture reasoning (the RET-09 decision, the fallback and the pollution finding must be recorded for the mentor review).
- **GSD workflow enforcement:** file edits happen through a GSD command (`/gsd-execute-phase` for planned work).
- **Global Atlas non-negotiables:** never log PHI; never weaken authentication or authorization; never expose secrets; never skip the code review gate (`atlas-code-reviewer-agent`); always document Semgrep status for BE changes; never push to main; never make destructive database changes without a rollback script (Phase 6 adds no migration unless an index is added; if one is, it needs a downgrade).
- **Final response format for coding tasks:** summary, files changed, tests run, security/compliance review, Semgrep status, risks and rollback notes, suggested PR title, suggested Jira update.
- **Project skills:** none (`.claude/skills` and `.agents/skills` do not exist).

## Sources

### Primary (HIGH confidence)
- Codebase files read this session: `services/knowledge/{app.py, config.py, db.py, embedder_client.py, golden.py, api/status.py, repository/models.py, repository/generations.py, migrations/versions/knowledge_0002_chunks.py, chunking/chunker.py, records/renderers.py, activities/ingest.py}`, `services/embedder/{app.py, config.py}`, `services/gateway/{app.py, proxy.py, routing.py, config.py}`, `libs/auth/{current_user.py, roles.py, rbac.py}`, `libs/{embedding.py, http.py}`, `libs/db/postgres.py`, `libs/observability/{logging.py, otel.py, gunicorn_conf.py, http_metrics.py}`, `services/identity/security/signing.py`, `services/scheduling/api/appointments.py`, `tests/knowledge/{conftest.py, test_status.py, test_half_a_purity.py, ingest/test_phi_canary.py}`, `tests/conftest.py`, `tests/notification/conftest.py`, `tests/libs/test_dependency_extras.py`, `pyproject.toml`, `infra/docker-compose.yml`, `infra/prometheus.yml`, `data/corpus/manifest.json`, `data/golden/golden_queries_v0.yaml`, Phase 4/5 planning artifacts (`05-CONTEXT.md`, `05-VERIFICATION.md`, `05-REVIEW.md`, `05-09-SUMMARY.md`, `04-EMBEDDER-BENCH.json`)
- Live stack measurements this session: `knowledge_db` row counts, `SHOW hnsw.*`, `pg_extension` version, HNSW vs exact experiments, EXPLAIN plans, embedder latency, abstain sweep, RRF estimate (throwaway scripts and scratch schemas, all dropped)
- pgvector v0.8.7 README (iterative scans, filtering, ef_search, `SET LOCAL` pattern): https://raw.githubusercontent.com/pgvector/pgvector/v0.8.7/README.md
- `langchain-core` 1.9.4 wheel (`langchain_core/retrievers.py`, `documents/base.py`), downloaded from PyPI and read locally

### Secondary (MEDIUM confidence)
- PyPI JSON API for `langchain-core` and `meteorjson` metadata; `gsd-tools package-legitimacy check` verdicts
- pgvector master README note about 1.0 enabling iterative scans by default: https://github.com/pgvector/pgvector/blob/master/README.md

### Tertiary (LOW confidence)
- None used for load-bearing claims. Context7 MCP was not available in this session; official-source reading (README, wheel source) replaced it. The `research-plan` seam was run and returned `context7` for both questions; no research-store entries were written.

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH, everything but `langchain-core` is already installed and pinned; `langchain-core` verified from the wheel but gated.
- Architecture: HIGH for the single-statement/service/adapter shape (each piece verified against existing code and measured); MEDIUM for default values (bounds, floors, threshold).
- Pitfalls: HIGH for 1-4, 7, 10 (reproduced or read from code), MEDIUM for 5 (read from source, not run with a live handler), 8-9 (design judgement).

**Research date:** 2026-12-11
**Valid until:** 2026-12-18 for the live-store measurements (the store changes whenever tests seed clinics or Phase 5 re-ingests); 30 days for the architecture and library findings.
