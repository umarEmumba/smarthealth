# Phase 4: Knowledge Foundation - Research

**Researched:** 2026-12-07
**Domain:** Postgres image swap on a live volume (pgvector), a new FastAPI service on the existing microservice pattern, a CPU-only ONNX embedding container under a hard memory cap, and guarded internal catalog export routes
**Confidence:** MEDIUM-HIGH (repo facts, the image swap and the offline/pinning behaviour were reproduced this session; embedder throughput is NOT yet trustworthy, see "Embedder measurements")

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions

**Image swap safety (KNW-01)**
- **D-01:** Take a full backup before touching the volume: `pg_dump -Fc` of every database on the server (the eight service databases, the legacy `smarthealth` database, and Temporal's two) plus `pg_dumpall --globals-only`, written to a mode-0700 directory outside the repository (for example `~/smarthealth-backups/<timestamp>/`), never committed. The synthetic data contains no real PHI but still stays out of git. — **Reversibility:** reversible — the dumps are the rollback.
- **D-02:** Record a before/after "data intact" check: a small script prints, per database, the table list with row counts and the server version, and the run compares the two outputs. The after-run must match before-run exactly except the Postgres minor version (15.19 to 15.20 is expected). Include the Debezium replication slots and the Connect connectors (all `RUNNING`) in the after-check, because the outbox relay depends on the slots surviving a Postgres restart.
- **D-03:** Only the `postgres` service moves to `pgvector/pgvector:0.8.7-pg15-trixie` (full tag pinned, never `latest`, never the bookworm variant, which has a different libc and risks index corruption on the existing volume). `db-init` keeps the stock image because it only runs `psql` against the server; the extension files only need to exist on the server. The swap is `docker compose up -d --no-deps postgres` followed by waiting for the health check. No `down -v`, ever; the plan records this as a hard rule.
- **D-04:** `knowledge_db` and `CREATE EXTENSION vector` are created by `infra/postgres-init/create-service-databases.sh` as the superuser (add `knowledge` to the `SERVICES` array and a superuser extension step, mirroring how `btree_gist` is handled). The service's own Alembic migration never creates the extension (it fails for a non-superuser owner).
- **D-05:** Rollback is two-step: (1) change the tag back to `postgres:15-trixie` (same major and base, so the volume is compatible) and recreate the container; (2) if data is damaged, restore the dumps into a fresh volume. The swap runs only when no load test or long job is running, and the plan states the backup location in its summary so it can be found later. — **Reversibility:** costly — the volume is shared by every service; the backup is what makes it recoverable.

**Embedder choice rule and budget (KNW-03)**
- **D-06:** Provisional model stays `BAAI/bge-small-en-v1.5` on fastembed (ONNX, int8), served by a separate `embedder` container with a small HTTP API (`POST /embed` with distinct document and query modes, `GET /health`), no published host port, reachable only on the Compose network. The model is baked into the image at a pinned revision, with `HF_HUB_OFFLINE=1` so runtime needs no network. The API exposes document mode and query mode as two separate operations so the BGE query instruction is applied to queries only.
- **D-07:** Decision thresholds, measured on this machine at the container's real limits (cpus 2, threads capped to match): peak RSS at most 600 MiB with the container `mem_limit` at 768 MiB; throughput at least 15 chunks per second on ~250-token chunks; warm query latency p95 at most 50 ms; vectors have dimension 384 and unit length; the container starts and serves with the network disabled. A small sanity set (about 20 hand-written queries over about 20 chunks) must show bge-small no worse than one query below the fallback on hit@1. If every threshold passes, keep bge-small. If any fails, switch to the fallback `all-MiniLM-L6-v2` (256-token window; Phase 5 then caps chunks near 200 tokens) and record why. The measured numbers and the choice are written into the phase summary and later into `docs/`. — **Reversibility:** one-way for the vector column dimension (384 either way for the two candidates, so the column type survives the fallback; a different dimension would need a migration and a full re-embed).
- **D-08:** Topology rule: a separate container if, with its limit added, the total Docker VM memory measured by `docker stats` stays at or under about 85 percent (about 6.5 of 7.65 GiB) at idle. Otherwise fall back to the embedder inside the knowledge image with one gunicorn worker. Take a `docker stats` snapshot before adding any new container and another after, and record both. Every new container gets a `mem_limit`. Retrofitting limits on existing containers (Jaeger and Kafka were OOM-killed before) is out of scope here and noted as deferred.
- **D-09:** Do not stop or restart existing services to make room without telling the user first; if the measured budget needs something stopped for demos, that is documented as a runbook step, not done silently.

**Service skeleton scope (KNW-02, KNW-05)**
- **D-10:** Phase 4 delivers the API role only: `services/knowledge` modelled on `services/analytics` with health and readiness endpoints, JWKS-verified auth through the shared `libs.auth` dependency, and one authenticated `GET /api/knowledge/status` (any authenticated role) that reports service name, database reachability, extension version and embedder reachability. No chunk schema, no worker or consumer containers yet (Phases 5 and 7 add those roles).
- **D-11:** The Alembic baseline is deliberately minimal (a schema-version marker and a check that the `vector` extension exists). The chunk, document and generation tables arrive with the ingestion design in Phase 5, so the vector column is not fixed prematurely. The database role is `knowledge_svc`, connection pools are small (3 plus 2 overflow per worker, two gunicorn workers), and the Compose connection-budget test and its explanatory comment are updated in the same commit as the new containers (about 241 of 297 now, staying at or under about 275).
- **D-12:** One shared `pyproject.toml` with optional extras: `knowledge` (pgvector binding and API needs) and `embedder` (fastembed and its HTTP server), so the other service images do not grow. The knowledge Dockerfile installs `.[knowledge]`; the embedder Dockerfile installs `.[embedder]`. A test asserts no existing service image dependency list changed.
- **D-13:** Gateway row `/api/knowledge` is added the same way as the other services, Prometheus gets jobs for the knowledge API and the embedder (and the Prometheus config test is updated), and the service logs ids, counts and hashes only. Never log query text.

**Catalog export contract (KNW-04)**
- **D-14:** New internal routes, never routed by the gateway: Organization `GET /internal/catalog/clinics` and `GET /internal/catalog/departments`; Provider `GET /internal/catalog/providers`. The existing Provider availability-template route is widened so `knowledge` is an allowed caller. Responses use an explicit field allow-list: ids, names, descriptions, types, IANA timezone, relationships (department to clinic, provider to department), specialties, and an `active` flag. They never include account links (`user_id`), emails, phone numbers or any Patient-service data.
- **D-15:** Include deactivated entities with `active=false` so the freshness sync in Phase 7 can detect deactivation; default `include_inactive=true` for the knowledge caller. Paging is keyset-based and stable: `limit` (default 100, max 500) and `after=<id>`, returning `{items: [...], next_after: <id>|null}`, ordered by id. This differs from the public lists' plain-array and `X-Total-Count` convention on purpose (internal export, no total needed, stable under concurrent writes), and the decision is recorded.
- **D-16:** Authorization follows the Phase 2 service-token pattern: Identity gets a `knowledge` client and `SERVICE_TOKEN_AUDIENCES["knowledge"] = {organization, provider}` with its client secret delivered as a Compose secret; each export route requires its own `aud` and `allowed_services={"knowledge"}`. Tests: 401 with no token, 403 for any other caller and for a wrong audience, 200 for the knowledge token. An architecture test fails if the knowledge package imports a Patient client or has a Patient URL setting.

### Claude's Discretion
- Exact port, container names and Compose file placement, test file layout, the health-check commands, how the before/after check script is structured, and the specific benchmark harness, as long as the decisions above hold.
- Whether the embedder uses uvicorn directly or gunicorn with one worker.

### Deferred Ideas (OUT OF SCOPE)
- Retrofitting memory limits on Jaeger, Kafka and other existing containers (OOM-killed before) — separate hardening work.
- Embedder authentication beyond the private Compose network (a service-token check) — revisit if the embedder ever becomes reachable outside the network.
- A gateway-level request-body cap (v1.0 WR-11) — carried forward; Phase 6 bounds the body inside the knowledge service itself.
- Running the corpus generator, parser and chunker (ING-01..03) in parallel with this phase — possible since they are pure code, left to planning.
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|------------------|
| KNW-01 | Postgres runs `pgvector/pgvector:0.8.7-pg15-trixie` on the existing volume, every database intact, `knowledge_db` with `vector` created at bootstrap by the superuser | Swap rehearsed on a clone of the live volume (starts, crash-recovers, all 12 databases and 10 roles present, `vector 0.8.7` available, no collation warnings); bootstrap snippet and its isolation behaviour verified; two baseline surprises (lost Debezium slots, cluster not cleanly shut down) documented |
| KNW-02 | `knowledge` service: own role, Alembic migrations, behind the gateway, JWKS auth, health, no other service can connect to `knowledge_db` | analytics service pattern read in full; every test file that pins an exact table or list identified (route table, isolation suite, multiprocess Dockerfile suite, conftest harness); REVOKE-PUBLIC isolation verified on the clone |
| KNW-03 | Separate `embedder` container, baked local model, no network at runtime, memory limit and thread caps; peak memory, throughput, query latency measured and recorded with a fallback | fastembed 0.9.1 behaviour verified (no BGE instruction added, silent 512-token truncation, `specific_model_path` pinning, offline start under `--network none`); first measurements on this machine and why the D-07 thresholds need re-measuring on a quiet VM |
| KNW-04 | Knowledge reads clinics, departments, providers only through new internal export routes guarded by `aud` + allowed-caller (401/403); no Patient client, enforced by a test | Existing guard `require_internal_caller` read line by line (including the wrong-audience = 401 behaviour that contradicts D-16's wording); model columns for the allow-list; keyset pattern; Patient-URL inheritance trap in `SharedSettings` |
| KNW-05 | Existing suite stays green: connection-budget test (updated with its comment) and Prometheus config test | Budget test run this session (241 of 297; Phase 4 adds 10 = 251); all tests that must change in the same commit enumerated |
</phase_requirements>

## Summary

The plan has five moving parts and most of the risk is not in the code but in the operating state of this machine. **The Docker stack is currently mostly down** (only 8 containers run; Kafka, Postgres and all APIs show `Exited` since a Docker restart about 2 hours before this research, Kafka Connect is crash-looping at 370-620 % CPU because Kafka is down). The plan must start with a "bring the stack to a known idle state, then take the baseline" step, and every number in D-07/D-08 must be measured after that. I rehearsed the image swap on a byte-for-byte clone of the live volume: the pgvector image opens the data directory, runs crash recovery, shows all 12 databases and 10 roles, reports no collation warnings (all databases carry `datcollversion 2.41`, trixie's glibc), offers `vector 0.8.7`, and the bootstrap snippet creates `knowledge_db` with the extension as superuser while the service role cannot create it and other service roles are refused. The same clone showed that **all four Debezium slots (`dbz_*`) are already `wal_status = lost`** before any change, so D-02's "slots survive, connectors RUNNING" cannot be a pass criterion as written; it must be "same as the recorded baseline".

The embedder is feasible on memory but not on the D-07 throughput threshold as measured so far. In a container with `--network none --memory 768m --cpus 2`, fastembed 0.9.1 serves 384-dim unit vectors with `HF_HUB_OFFLINE=1`; peak RSS depends strongly on batch size (about 290 / 390 / 590 MiB at batch 8 / 16 / 32 for 250-token chunks) and **batch 32 over ~305-token chunks was OOM-killed (exit 137) at 768 MiB**, so the embedder must cap its internal batch at 8-16 whatever the request size. Throughput measured 5-9 chunks/s for bge-small and 9-11 chunks/s for MiniLM, against a 15/s threshold, but these runs shared the VM with a crash-looping Kafka Connect, so they are lower bounds, not results. If the quiet-VM re-measurement also lands below 15/s, the D-07 mechanical rule would flip to MiniLM, which is no faster in any meaningful way, so the threshold should be re-derived from the workload (a few hundred chunks) instead.

Six contradictions between CONTEXT.md and what the code or library actually does are listed in "Open Questions" and the Assumptions Log; the two that change test code are: a wrong-audience service token gets **401, not 403** (decode fails before the allowed-caller check), and fastembed adds **no BGE query instruction** (`query_embed` is just `embed`), so the embedder must apply it itself.

**Primary recommendation:** Execute in this order: (0) bring the stack to idle and record baseline tests, `docker stats` and DB integrity; (1) cold-backup and swap the image behind a clone rehearsal; (2) land the pure-code pieces (Identity client, export routes, embedder app, knowledge skeleton) in parallel; (3) wire Compose, gateway, Prometheus and the budget test in one commit; (4) benchmark on a quiet VM, decide model and topology from the recorded numbers.

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| pgvector extension and `knowledge_db` creation | Database / Storage (bootstrap job as superuser) | — | Extension needs superuser (verified: service role gets `permission denied to create extension "vector"`), so it cannot live in the service migration |
| Database isolation of `knowledge_db` | Database / Storage (REVOKE PUBLIC + owner role) | — | Same mechanism as the other eight services; verified on the clone |
| JWT verification for `/api/knowledge/*` | API / Backend (knowledge, local JWKS verification) | Gateway (routing only) | Every service verifies for itself; gateway does not authenticate (gateway/config.py) |
| Catalog content (names, timezone, relationships, specialties) | API / Backend (Organization and Provider own the data) | — | Database-per-service: knowledge may never read `organization_db`/`provider_db`; content comes only through guarded `/internal/catalog/*` |
| Service-to-service authorization of export routes | API / Backend (callee: `require_internal_caller`) | Identity (mints token with `aud`) | Callee enforces `aud` and allowed caller; Identity only issues |
| Embedding computation | Separate container (embedder, CPU, ONNX) | — | One model copy, one memory cap; knowledge API (2 gunicorn workers) must not load a model |
| Query/passage asymmetry (BGE instruction) | Embedder (inside the container) | — | fastembed does not apply it; keeping it in one place prevents the query/document mismatch pitfall |
| Memory and CPU limits | Compose (`mem_limit`, `cpus`) plus thread caps inside the container | — | `nproc` inside a `--cpus 2` container still reports 8 (verified), so limits do not cap library thread pools by themselves |
| Metrics scraping | Prometheus (static jobs) | each service's `/metrics` | Static test pins job and port rules |
| Edge routing `/api/knowledge` | Gateway (route table row) | — | `/internal/*` is deliberately absent from the table, so export routes stay unreachable from outside |

## Standard Stack

### Core

| Library / image | Version | Purpose | Why Standard |
|-----------------|---------|---------|--------------|
| `pgvector/pgvector` image | `0.8.7-pg15-trixie` | Postgres 15.20 + vector extension 0.8.7 | `[VERIFIED: docker inspect + clone run this session]` same `StopSignal SIGINT`, entrypoint, `PGDATA=/var/lib/postgresql/data` as `postgres:15-trixie` (15.19); Docker Hub tag updated 2026-11-12, `amd64` and `arm64` `[VERIFIED: hub.docker.com v2 API]`; already pulled locally (683 MB) |
| fastembed | 0.9.1 (PyPI 2026-10-24, `>=3.10`) | ONNX CPU embeddings | `[VERIFIED: PyPI JSON API + installed in a scratch py3.12 venv]`. `[WARNING: flagged as suspicious by the legitimacy seam: no download data. Verify before using.]` |
| pgvector (Python) | 0.5.1 (PyPI 2026-10-09, `>=3.10`) | SQLAlchemy `VECTOR` binding (used from Phase 5; declared now) | `[VERIFIED: PyPI JSON API; dry-run resolution against the repo's pins succeeded]`. `[WARNING: flagged as suspicious by the legitimacy seam: no download data. Verify before using.]` |
| BAAI/bge-small-en-v1.5 via `Qdrant/bge-small-en-v1.5-onnx-Q` | HF revision `aa8f8b060edb00e03bfdd08813a2949946c8ba55` (main as downloaded 2026-12-07) | 384-dim int8 ONNX model, 5 files, 64 MB | `[VERIFIED: own download]`; fastembed registry entry reads `'dim': 384`, `'hf': 'Qdrant/bge-small-en-v1.5-onnx-Q'`, `'model_file': 'model_optimized.onnx'`, `'license': 'mit'` |
| Existing stack (unchanged pins) | FastAPI 0.141.1, SQLAlchemy 2.0.52, asyncpg 0.31.0, Alembic 1.19.2, gunicorn + uvicorn 0.52.4, prometheus-client 0.26.0, httpx | Knowledge API and embedder HTTP app | `[VERIFIED: /Users/emumba/smart Health/pyproject.toml:8-44]` |

### Supporting

| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| onnxruntime | 1.32.0 (transitive of fastembed 0.9.1, PyPI 2026-11-13) | Inference engine | Do not pin separately (fastembed excludes some 1.24.x versions). `[WARNING: flagged by the seam as too-new, no download data; it is transitive and Microsoft-published, install only through fastembed]` |
| numpy | 2.5.5 (resolver-chosen, only in the extras) | Required by pgvector and fastembed | Never add to the base `dependencies` |
| huggingface-hub | 1.33.0 (resolver-chosen) | `snapshot_download(revision=...)` at image build | Build step only |
| pytest 9.1.1, pytest-asyncio (auto mode), pyyaml | existing in `.venv` | Tests | `[VERIFIED: .venv import run]` |

### Alternatives Considered

| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| bge-small-en-v1.5 (int8) | all-MiniLM-L6-v2 (fp32 ONNX, `Qdrant/all-MiniLM-L6-v2-onnx`, revision `d13954661f83248295ba75c1ed411eef3b7b936e`) | Measured here: faster per chunk (9-11 vs 5-9/s under contention) and lower query latency (p50 3.6-5.0 ms vs 11.3 ms) but a 256-token window, and **higher peak RSS at batch 32 (718 MiB vs bge 590 at 64 chunks)** because it is fp32. Same 384 dim, so the column type survives the switch |
| Separate `embedder` container | Embedder in the knowledge image, one gunicorn worker | Saves one container's fixed overhead (about 190 MiB resident after load) but couples API restarts to model load and violates "API never loads the model" |

**Installation (extras in the one shared `pyproject.toml`, base `dependencies` untouched):**
```toml
[project.optional-dependencies]
dev = ["pytest", "pytest-asyncio"]          # existing
knowledge = ["pgvector==0.5.1"]
embedder = ["fastembed==0.9.1"]
```
`[VERIFIED: uv pip compile of the repo pyproject plus both extras, python 3.12, resolved with no conflict: fastembed 0.9.1, onnxruntime 1.32.0, numpy 2.5.5, pgvector 0.5.1, tokenizers 0.23.3, huggingface-hub 1.33.0, pillow 13.0.0]`

**Version verification:** `curl https://pypi.org/pypi/<pkg>/json` run 2026-12-07: fastembed 0.9.1 (2026-10-24), pgvector 0.5.1 (2026-10-09), onnxruntime 1.32.0 (2026-11-13). Image tag via `https://hub.docker.com/v2/repositories/pgvector/pgvector/tags/0.8.7-pg15-trixie`.

## Package Legitimacy Audit

Seam output (`gsd-tools query package-legitimacy check --ecosystem pypi fastembed pgvector onnxruntime`): all three returned `SUS`; the only reasons were `unknown-downloads` (the seam has no PyPI download counts, `weeklyDownloads: null`) and, for onnxruntime, `too-new` (release 2026-11-13). Source repositories match the official organisations. No `postinstall` exists for PyPI packages.

| Package | Registry | Age | Downloads | Source Repo | Verdict | Disposition |
|---------|----------|-----|-----------|-------------|---------|-------------|
| fastembed 0.9.1 | PyPI | latest release 2026-10-24 (first release date not checked) | not available from the seam | github.com/qdrant/fastembed | SUS | Flagged: planner adds `checkpoint:human-verify` before the first install (pin 0.9.1) |
| pgvector 0.5.1 | PyPI | latest release 2026-10-09 (first release date not checked) | not available from the seam | github.com/pgvector/pgvector-python | SUS | Flagged: planner adds `checkpoint:human-verify` |
| onnxruntime 1.32.0 | PyPI | latest release 2026-11-13 | not available from the seam | onnxruntime.ai | SUS | Transitive only; installed through fastembed, never pinned directly; covered by the fastembed checkpoint |

**Packages removed due to SLOP verdict:** none.
**Packages flagged as suspicious (SUS):** fastembed, pgvector, onnxruntime (transitive). The SUS verdict rests on missing download data, not on a malicious signal; both direct packages were also installed and exercised in a scratch environment this session. The planner still inserts the human gate the protocol requires.

*Package names fastembed and pgvector came from the milestone STACK.md research and were confirmed against the registry and the packages' own source repositories; none was introduced by this research from a non-authoritative source.*

## Architecture Patterns

### System Architecture Diagram

```
 operator (host)                         Docker Compose network (smarthealth_default)
 ───────────────                         ───────────────────────────────────────────────
 curl / tests ──:8000──▶ gateway ──/api/knowledge/*──▶ knowledge (gunicorn x2, API role only)
                           │  (no /internal row)        │  │   GET /api/knowledge/status
                           │                            │  │   GET /health (db only)
                           ├─▶ organization            │  │
                           └─▶ provider                │  ├──JWKS (cached)──▶ identity
                                                        │  ├──denylist───────▶ redis
        mints token (Basic <svc>:<secret>)              │  ├──SQL (knowledge_svc)──▶ postgres:knowledge_db (vector ext, superuser-created)
 identity ◀──POST /internal/service-tokens──────────────┘  └──GET /health (1 s timeout)──▶ embedder (no host port)
    ▲ aud ∈ {organization, provider}                                                          │ POST /embed {mode: document|query}
    │                                                                                          ▼
 knowledge catalog client (Phase 4: tests;                                       fastembed + ONNX, bge-small int8 baked at pinned rev
 Phase 5/7: ingestion/sync) ──Bearer(aud=organization)──▶ organization /internal/catalog/{clinics,departments}
                            ──Bearer(aud=provider)──────▶ provider     /internal/catalog/providers, /internal/providers/{id}/availability
                                                        (keyset: limit/after, include_inactive; 401 no token, 403 other caller)

 db-init (one-shot, stock postgres:15-trixie client, superuser) ─▶ role knowledge_svc, knowledge_db, REVOKE PUBLIC, CREATE EXTENSION vector
 postgres service (pgvector image) ◀── Temporal (2 DBs), Debezium (replication), 8 service DBs, grafana_ro
```

### Recommended Project Structure

```
services/knowledge/
├── Dockerfile                  # copy of analytics' pattern; `pip install ".[knowledge]"`; CMD keeps `-w ${WEB_CONCURRENCY:-2}`
├── __init__.py
├── app.py                      # create_app(): health router, status router, JwksClient, instrument_http, tracing
├── config.py                   # KnowledgeSettings(SharedSettings): KNOWLEDGE_DATABASE_URL, KNOWLEDGE_EMBEDDER_URL, KNOWLEDGE_CLIENT_SECRET_PATH
├── db.py                       # make_session_dependency(lambda: settings.database_url)
├── api/status.py               # GET /api/knowledge/status (get_current_user, any role)
├── catalog_client.py           # ServiceTokenProvider + keyset paging walker (used by tests now, ingestion later)
├── repository/models.py        # KnowledgeBase(DeclarativeBase) with NO tables in Phase 4
└── migrations/{alembic.ini,env.py,script.py.mako,versions/knowledge_0001_baseline.py}
services/embedder/
├── Dockerfile                  # `pip install ".[embedder]"`; bakes the model at build; single uvicorn process
├── __init__.py
├── app.py                      # lifespan loads model, /health 503 until warm, POST /embed, /metrics
├── backend.py                  # FastembedBackend (lazy fastembed import) + FakeBackend for tests
└── selfcheck.py                # `python -m services.embedder.selfcheck`: load, embed 2 texts, assert dim, exit code
infra/postgres-init/create-service-databases.sh     # + knowledge in SERVICES, + CREATE EXTENSION step
scripts/db_integrity_snapshot.py (or .sh)           # per-DB table/row-count/version/slot/connector snapshot + diff
scripts/embedder_bench.py                           # benchmark harness, writes JSON next to the phase docs
tests/{knowledge,embedder}/                         # new; plus edits to tests listed under Common Pitfalls
```

### Pattern 1: Guarded knowledge-only export route
**What:** The route accepts only a service token whose `aud` is this service and whose `sub` is `service:knowledge`; every user token is refused.
**When to use:** `/internal/catalog/*` on Organization and Provider.
**Verified behaviour of the guard:** `require_internal_caller(*allowed_roles, audience=..., allowed_services=...)`. With `allowed_roles` empty, every user token falls through to `if role not in allowed_roles: ... 403`; a service token whose name is not in `allowed_services` gets 403; no token gets 401; a service token minted for another audience fails `decode_token(..., audience=audience)` and gets **401**.
```python
# Source: libs/auth/internal.py:91-204 (read this session); route shape mirrors services/organization/api/internal.py
@router.get("/catalog/clinics", response_model=CatalogPage[ClinicExport])
async def export_clinics(
    limit: int = Query(default=100, ge=1, le=500),
    after: uuid.UUID | None = Query(default=None),
    include_inactive: bool = Query(default=True),
    caller: InternalCaller = Depends(
        require_internal_caller(audience="organization", allowed_services=frozenset({"knowledge"}))
    ),
    db: AsyncSession = Depends(get_db),
) -> CatalogPage[ClinicExport]:
    rows, next_after = await org_repo.page_clinics(db, after=after, limit=limit, include_inactive=include_inactive)
    log.info("internal.catalog_export", entity="clinics", count=len(rows), outcome="listed")   # ids/counts only
    return CatalogPage(items=[ClinicExport.model_validate(r, from_attributes=True) for r in rows], next_after=next_after)
```
```python
# Keyset page (D-15): ORDER BY id, fetch limit+1 to learn whether another page exists
async def page_clinics(db, *, after, limit, include_inactive):
    stmt = select(Clinic).order_by(Clinic.id).limit(limit + 1)
    if after is not None:
        stmt = stmt.where(Clinic.id > after)
    if not include_inactive:
        stmt = stmt.where(Clinic.is_active.is_(True))
    rows = list((await db.execute(stmt)).scalars())
    return rows[:limit], (rows[limit - 1].id if len(rows) > limit else None)
```
Export models carry the explicit allow-list; `response_model` is the second line of defence, and a test asserts the exact key set (the provider availability test at `tests/provider/test_internal_providers.py` does the same with `AVAILABILITY_KEYS`).

### Pattern 2: Baseline-only Alembic revision under the service role
**What:** `knowledge_0001_baseline` creates no table. It only asserts the extension exists; `alembic_version` is the schema-version marker.
```python
def upgrade() -> None:
    bind = op.get_bind()
    present = bind.execute(sa.text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")).scalar()
    if present is None:
        raise RuntimeError("extension 'vector' is missing: run the db-init job (superuser) first")
def downgrade() -> None:
    pass
```
Why no table: `tests/libs/test_service_isolation.py::test_metadata_owns_exactly_its_tables` compares each base's `metadata.tables` to `OWNED_TABLES[service]`; an empty metadata and `OWNED_TABLES["knowledge"] = set()` satisfy it. `[VERIFIED: the service owner role can create tables in its database on the clone, so Phase 5 tables are not blocked.]`

### Pattern 3: Single-process embedder with bounded work
**What:** uvicorn, one process, model loaded in lifespan and warmed, `/health` returns 503 until warm, the model call runs off the event loop under a lock, and the internal batch size is capped regardless of request size.
```python
# services/embedder/app.py (shape; lazy fastembed import lives in backend.py so tests need no model)
BGE_QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "
class EmbedRequest(BaseModel):
    mode: Literal["document", "query"]
    texts: list[constr(min_length=1, max_length=8000)] = Field(min_length=1, max_length=32)

@app.post("/embed")
async def embed(req: EmbedRequest) -> EmbedResponse:
    prepared = [BGE_QUERY_INSTRUCTION + t for t in req.texts] if req.mode == "query" else req.texts
    async with app.state.lock:                                   # one inference at a time
        vectors, truncated = await asyncio.to_thread(app.state.backend.embed, prepared)   # batch_size=8 inside
    EMBED_SECONDS.labels(mode=req.mode).observe(...)              # histogram, no text in any label
    return EmbedResponse(model=MODEL_ID, revision=REVISION, dim=len(vectors[0]), mode=req.mode, vectors=vectors, truncated=truncated)
```
`truncated[i]` must come from `len(tokenizer.encode(text).overflowing) > 0`. `[VERIFIED: own run]` the tokenizer is configured with `{'max_length': 512, 'stride': 0, 'strategy': 'longest_first', 'direction': 'right'}`, `encode()` of a long text returns exactly 512 ids with 3 overflowing pieces, and `TextEmbedding.token_count` also returns 512 for that text, so neither ids length nor `token_count` can reveal truncation. The tokenizer is reached as `model.model.tokenizer`, an internal attribute that works in 0.9.1 (guard it with a startup self-test).

### Pattern 4: Pinned, offline model baked at build
`[VERIFIED: own run]` fastembed always resolves the repo's latest `main` sha at download time and cannot pin a revision. A plain `snapshot_download(revision=...)` cache is **rejected** by fastembed offline (`ValueError: Could not load model BAAI/bge-small-en-v1.5 from any source.`). What works offline is `specific_model_path=<snapshot dir>`:
```dockerfile
ARG MODEL_REPO=Qdrant/bge-small-en-v1.5-onnx-Q
ARG MODEL_REVISION=aa8f8b060edb00e03bfdd08813a2949946c8ba55
RUN python -c "from huggingface_hub import snapshot_download as s; s(repo_id='${MODEL_REPO}', revision='${MODEL_REVISION}', cache_dir='/opt/hf', allow_patterns=['config.json','model_optimized.onnx','special_tokens_map.json','tokenizer.json','tokenizer_config.json'])"
ENV HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false
# runtime: TextEmbedding("BAAI/bge-small-en-v1.5", specific_model_path=<snapshots/<sha> dir>, threads=2)
```
The verified variant used the `cache_dir` snapshot directory (symlinked layout). `local_dir=` should be equivalent but was not run `[ASSUMED]`; keep `cache_dir=` or add a build-time smoke load.

### Anti-Patterns to Avoid
- **Reading the stack state from CONTEXT.md.** The numbers there (27 containers, 5.9 GiB) describe the stack when it was up; it is not up now.
- **Loading the model in the knowledge API.** Two gunicorn workers would load it twice, and the API process then pays model start-up on every restart.
- **Letting `/health` of knowledge depend on the embedder.** A restarting embedder would make the gateway's `depends_on` and Compose report knowledge unhealthy. `/health` stays DB-only; embedder reachability is reported by `/api/knowledge/status` only.
- **Using the `*app-depends-on` anchor for knowledge.** It includes `schema-init`, which waits for `schema-registry`, which waits for Kafka (OOM-killed before; down now). The knowledge API needs only `db-init` (completed), `postgres` and `redis` (denylist) healthy.
- **Setting `WEB_CONCURRENCY` in Compose.** `tests/libs/test_multiprocess_metrics.py::test_no_compose_service_carries_the_directory_or_a_worker_count_variable` fails on it. Put the embedder's single worker in its Dockerfile command, and keep the knowledge Dockerfile's `-w ${WEB_CONCURRENCY:-2}` default.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Service-token verification and allowed-caller check | A new auth dependency | `libs.auth.internal.require_internal_caller` | Already handles `aud` presence (python-jose skips a missing `aud`), denylist, fail-closed 503; tested |
| Service token minting and caching | A token fetch loop | `libs.auth.service_tokens.ServiceTokenProvider` + `load_client_secret` | Per-audience cache, refresh margin, fail-closed |
| One-attempt internal GET with typed outcomes | httpx glue with retries | `libs.internal_client.internal_request` | 404/409/422 mapping, `UpstreamServiceUnavailable` for 401/403/5xx, no hidden retry |
| Async engine per (URL, loop), pools, ping | An engine module | `libs.db.postgres.make_session_dependency` / `ping` | Loop-aware registry, `hide_parameters=True`; the budget test assumes it |
| `/health` | A custom handler | `libs.health.build_health_router("knowledge", lambda: settings.database_url)` | Never leaks the DSN |
| HTTP metrics and `/metrics` | Custom middleware | `libs.observability.http_metrics.instrument_http(app).expose(app)` | Buckets on the NFR thresholds; multiprocess-aware |
| Query-vs-passage prefixing | Trust `query_embed()` | A named constant applied once, inside the embedder | `[VERIFIED: fastembed 0.9.1 text_embedding_base.py:46-61]` the base `query_embed` is `self.embed([query])`; BGE's `onnx_embedding.py` defines no `query_embed`, `passage_embed` or prefix |
| Truncation detection | `len(ids) == 512` | `len(encoding.overflowing) > 0` | An exact-512 text is not truncated |
| Database before/after comparison | Eyeballing psql | One script that emits the same JSON before and after, then a diff | D-02; row counts alone miss slot and connector state |

**Key insight:** every cross-cutting concern in this phase already has a tested shared implementation in `libs/`. The new code is wiring plus three genuinely new behaviours: the pgvector bootstrap, the keyset export, and the embedder.

## Runtime State Inventory

Included because this phase swaps the image under a live data volume.

| Category | Items Found | Action Required |
|----------|-------------|------------------|
| Stored data | Volume `smarthealth_postgres_data`, 1.1 GB, `PG_VERSION 15`. 12 databases on a clone of it: `analytics_db 11 MiB, billing_db 41, identity_db 18, organization_db 9, patient_db 14, postgres 7, provider_db 19, scheduling_db 104, smarthealth 7, temporal 249, temporal_visibility 562, visit_db 8` (all `datcollversion 2.41`). Row counts seen: `scheduling_db.provider_slots 80693`, `appointments 30755`. The last shutdown was **not clean** ("database system was not properly shut down; automatic recovery in progress", last up 2026-12-06 19:13 UTC) and recovery completed under the pgvector image | Backup first (see Pitfall 1); `CHECKPOINT` and a long `docker compose stop -t 120 postgres` before the recreate; code edit only for new DB, no data migration |
| Live service config | Four Debezium connector files (`patient-outbox`, `provider-outbox`, `scheduling-outbox`, `visit-outbox`, `snapshot.mode: initial`, `publication.name: dbz_outbox`) are registered in Kafka Connect's own topics. `connect-init` last exited 1 four days ago. **All four slots (`dbz_patient`, `dbz_provider`, `dbz_visit`, `dbz_scheduling`) are `active=f`, `wal_status=lost` in the clone** | Record this as the baseline; the after-check compares to it. Repairing slots/connectors is v1.0 work (carried gap), not Phase 4, unless the owner wants the e2e suite |
| OS-registered state | None: nothing outside Docker is registered (verified by reading Compose; restart policies are Compose-level: workers, consumers and `connect` are `unless-stopped`, APIs and infra have none, which is why only 8 containers came back after the Docker restart) | None |
| Secrets / env vars | New: `KNOWLEDGE_DB_PASSWORD` (db-init env; **if missing, `create-service-databases.sh` exits 1 and every app container is blocked, because `x-app-depends-on` requires db-init to complete**), a new Compose secret file `infra/secrets/service-clients/knowledge.secret` (gitignored; Compose refuses to start services that mount a missing secret file). `.env` files were not read | Add the env var with the established `changeme-knowledge-local-dev-only` default; create the secret file before the first `compose up` (see Pitfall 7) |
| Build artifacts | `pgvector/pgvector:0.8.7-pg15-trixie` already pulled (683 MB); the 18 existing `smarthealth-*` images are 1.04 GB each and are not rebuilt by this phase; host venv `.venv` (py 3.12.15) lacks `fastembed` and `pgvector` | Build only the two new images; do not rebuild others at once (Kafka was OOM-killed during a seven-image rebuild) |

## Common Pitfalls

### Pitfall 1: A pg_dump backup does not restore the replication slots, and the cluster is not clean
**What goes wrong:** D-01/D-05 treat dumps as the rollback. Dumps hold schemas and rows, not replication slots, roles' passwords are only in `--globals-only`, and the Postgres-owned state (slots, `pg_control`) is lost. Restoring into a fresh volume then needs the connectors re-registered with a new snapshot.
**Why it happens:** `pg_dump` is logical. The live cluster also already crash-recovers at every start.
**How to avoid:** Keep D-01 as the logical backup and ALSO take a cold physical copy while Postgres is stopped for the swap: `docker compose stop -t 120 postgres`, then `docker run --rm -v smarthealth_postgres_data:/v:ro -v <backup dir>:/b busybox tar czf /b/pgdata.tgz -C /v .` (1.1 GB, 15 GiB free on the host disk at research time). Rollback then is: retag to `postgres:15-trixie`, recreate; if damaged, restore the tarball into a fresh named volume. Run `CHECKPOINT;` before the stop.
**Warning signs:** `pg_replication_slots` empty after a restore; `database system was not properly shut down` in logs after a graceful stop (means the stop timed out and was killed; the image's `StopSignal` is SIGINT, i.e. fast shutdown).

### Pitfall 2: The data-intact check passes against a baseline that was already degraded
**What goes wrong:** D-02's after-check demands "slots survive" and "connectors `RUNNING`". In the clone every `dbz_*` slot is `lost`, Kafka is `Exited (137)`, `connect-init` last failed.
**How to avoid:** The snapshot script records slot `wal_status` and connector states before the swap and the comparison asserts equality with that baseline. State this in the plan explicitly so a red `lost` slot is not mistaken for a regression caused by the swap. If the owner wants `RUNNING` connectors, add a separate, explicitly scoped repair task (drop slots, restart Kafka, re-register) and the e2e tests.

### Pitfall 3: db-init ordering and a missing password variable block the entire stack
**What goes wrong:** (a) `CREATE EXTENSION vector` before the server runs the new image fails (`could not open extension control file`). (b) Adding `knowledge` to `SERVICES` without `KNOWLEDGE_DB_PASSWORD` in the db-init environment makes the script exit 1, and every app container depends on `db-init: service_completed_successfully`.
**How to avoid:** Swap first, `up -d db-init` second (it is `restart: "no"`, so re-run it explicitly: `docker compose up db-init`), and add the env var in the same commit as the `SERVICES` edit. A static test asserts the three together (image tag, `knowledge` in `SERVICES`, `KNOWLEDGE_DB_PASSWORD` in db-init env).

### Pitfall 4: Thread caps do not follow `--cpus`
**What goes wrong:** `[VERIFIED: own run]` `docker run --cpus 1 busybox nproc` prints `8`. ONNX Runtime, OpenMP and the tokenizers library size their pools from the visible core count, so a 2-CPU container spawns 8 threads and is throttled by the CFS quota.
**How to avoid:** Set caps explicitly and visibly in Compose: `EMBEDDER_THREADS: "2"` (passed as `threads=`), `OMP_NUM_THREADS: "2"`, `TOKENIZERS_PARALLELISM: "false"`, plus `cpus: 2`, `mem_limit: 768m`, `memswap_limit: 768m` (no swap). A static test reads them.

### Pitfall 5: Batch size, not model size, decides peak memory
**What goes wrong:** `[VERIFIED: own run]` peak RSS for bge-small at 250-token chunks: after load 186-191 MiB; batch 4: 237; batch 8: 288; batch 16: 392; batch 32: 590 MiB (64 chunks). A run of batch 16 then 32 over 128 chunks of ~305 tokens was OOM-killed (exit 137) at `--memory 768m`; with batch 8 and 16 the same chunks peaked at 512 MiB (RSS) / 538 MiB (cgroup `memory.peak`). A request of 32 texts passed straight to `embed(batch_size=32)` would kill the container.
**How to avoid:** `batch_size=8` inside the backend (16 at most), request cap 32 texts, a hard limit per text, and a memory-peak assertion in the benchmark (`/sys/fs/cgroup/memory.peak` exists in this VM, kernel 6.12.65-linuxkit, cgroup v2).

### Pitfall 6: A pure-code benchmark taken now is contaminated
**What goes wrong:** Kafka Connect restart-loops at 370-620 % CPU of the 8-CPU VM while Kafka is down, so throughput numbers are understated (and threads 2 vs 4 vs 8 showed no difference, 5.5-6.8 chunks/s, which is what contention looks like).
**How to avoid:** Run the benchmark only after the stack is at a recorded idle steady state, record `docker stats` CPU alongside, repeat three times, and report the median. Peak-RSS numbers are not affected by CPU contention and can be trusted now.

### Pitfall 7: Adding `knowledge` to the secrets script locks you out
**What goes wrong:** `scripts/generate_service_secrets.py` exits 1 and writes nothing if ANY of its target files exists, and `--force` rotates every client secret (scheduling and visit lose access until reloaded). Adding `"knowledge"` to `SERVICE_CLIENTS` therefore breaks the normal `python scripts/generate_service_secrets.py` run on an existing machine.
**How to avoid:** Add a skip-existing mode (write only missing files) and make it the way the knowledge secret is created; keep the 0600/0700 and never-print rules. `tests/conftest.py` also has its own `SERVICE_CLIENTS` tuple (line 65): add `"knowledge"` there so the in-process Identity can mint for it.

### Pitfall 8: Tests that pin exact tables or lists break unless edited in the same commit
`[VERIFIED: files read this session]`

| Test | What pins it | Required edit |
|------|--------------|---------------|
| `tests/gateway/test_routing.py:66` `test_route_table_maps_owners_and_has_no_internal_prefix` | exact dict equality of `ROUTE_TABLE` | add `"/api/knowledge": "knowledge"` and parametrized path cases (`/api/knowledgeX` -> None, `/internal/knowledge/x` -> None) |
| `tests/libs/test_postgres_registry.py::test_compose_connection_budget` | derived total must equal the `Worst-case connection total: N of M` comment (`docker-compose.yml:40`) | knowledge adds `2 workers x (3+2) = 10`: 241 -> **251 of 297**; update the comment lines 33-40 |
| `tests/libs/test_service_isolation.py` | `OWNED_TABLES` (line 49), `BASES`, `SETTINGS`, `ALL_SERVICE_PACKAGES = (*OWNED_TABLES, "gateway", "notification")` (line 99), parametrized role-isolation | add `knowledge` (empty table set) and add `"embedder"` to `ALL_SERVICE_PACKAGES`; the parametrization then proves every other role is refused on `knowledge_db` |
| `tests/libs/test_multiprocess_metrics.py` `API_DOCKERFILES` | each API Dockerfile CMD must contain `-w ${WEB_CONCURRENCY:-2}`, the multiproc export, the gunicorn config and `alembic ... upgrade head` before the export | add `knowledge`; the embedder is not an API Dockerfile entry |
| `tests/infra/test_prometheus_config.py` `EXPECTED_JOBS` | superset check plus "every target host is a Compose service", "no scraped port published" | add `smarthealth-knowledge` (`knowledge:8000`) and `smarthealth-embedder` (`embedder:8000`) |
| `tests/infra/test_compose_ports.py` | only infra services and the gateway publish ports | no edit if the two new services publish nothing (they must not) |
| `tests/conftest.py:113` `HARNESS_SERVICES`, `:65` `SERVICE_CLIENTS` | in-process mesh, `service_base_url(name)` reads `shared_settings.<name>_service_url` | add `knowledge`; add `knowledge_service_url: str = "http://knowledge:8000"` to `SharedSettings` |

### Pitfall 9: Importing the extras at module import breaks the whole suite
**What goes wrong:** The host `.venv` has neither `fastembed` nor `pgvector` (`ModuleNotFoundError` verified). The conftest harness imports `services.<name>.app` for every harness service. If `services/knowledge` or `services/embedder` import them at module import, **every test in the repository fails at collection**.
**How to avoid:** Phase 4's knowledge code needs neither package (baseline has no vector column); declare the extras but do not import them until Phase 5, and import fastembed lazily inside `backend.py`. Embedder tests use a fake backend; real-model tests use `pytest.importorskip("fastembed")`. If the owner wants the real-model tests on the host, `uv pip install -e ".[dev,knowledge,embedder]"` is a documented one-time step.

### Pitfall 10: The "no Patient client" test cannot assert on a settings field
**What goes wrong:** `SharedSettings` already defines `patient_service_url` (`libs/config.py:57`), and `KnowledgeSettings` subclasses it, so the field exists on knowledge by inheritance. A test asserting `"patient_service_url" not in KnowledgeSettings.model_fields` can never pass, and removing the field from the shared class would break the other services.
**How to avoid:** Assert on usage: (a) no import of `services.patient` (the existing `test_no_cross_service_imports` already covers cross-service imports once knowledge is in `ALL_SERVICE_PACKAGES`), (b) an AST scan of `services/knowledge/**` for the identifier `patient_service_url`, any `/internal/patients` string, and class names containing `Patient`, (c) the `knowledge` Compose service environment has no key or value containing `patient`, (d) `SERVICE_TOKEN_AUDIENCES["knowledge"]` does not contain `"patient"`, and minting for it returns 403.

### Pitfall 11: Keyset by random UUID misses rows inserted mid-walk
Ids are `gen_random_uuid()` (random), so a clinic created during a walk with an id below the cursor is skipped until the next walk. Stable (no duplicates, no shifting) is true; "complete" is not. Acceptable for Phase 7's periodic sync (the next pass sees it), but state it in the decision record and never assume one walk is a snapshot.

### Pitfall 12: Compose `depends_on` chain on `embedder` stalls knowledge
If knowledge `depends_on: embedder: service_healthy`, a slow or failing embedder blocks the API and, through the gateway's `depends_on`, the whole edge. Give knowledge no embedder dependency; `/api/knowledge/status` reports `embedder: "unreachable"` honestly (use `get_internal_http_client` with a 1 s timeout so tests can inject a fake).

## Code Examples

### Bootstrap addition (verified behaviour on the clone)
```bash
# infra/postgres-init/create-service-databases.sh
SERVICES=(identity organization provider patient scheduling visit billing analytics knowledge)   # line 27
...
# after the btree_gist step (line 62-63), as the superuser:
psql -v ON_ERROR_STOP=1 --dbname knowledge_db -c 'CREATE EXTENSION IF NOT EXISTS vector'
echo "vector ready in knowledge_db"
```
Verified results on the clone, in order: superuser `CREATE EXTENSION` OK (`vector | 0.8.7`); `knowledge_svc` connects to `knowledge_db`, reads `extversion`, creates and drops a table; `provider_svc` to `knowledge_db` -> `FATAL: permission denied for database "knowledge_db" ... User does not have CONNECT privilege.`; `knowledge_svc` `CREATE EXTENSION vector` in a database it owns -> `ERROR: permission denied to create extension "vector"` / `HINT: Must be superuser to create this extension.`

### Compose blocks (shape)
```yaml
  embedder:
    build: {context: .., dockerfile: services/embedder/Dockerfile}
    environment:
      HF_HUB_OFFLINE: "1"
      EMBEDDER_THREADS: "2"
      OMP_NUM_THREADS: "2"
      TOKENIZERS_PARALLELISM: "false"
    mem_limit: 768m
    memswap_limit: 768m
    cpus: 2
    healthcheck: *app-healthcheck        # /health is 503 until the model is loaded and warmed
    restart: unless-stopped
    # no `ports:` (tests/infra/test_compose_ports.py), no WEB_CONCURRENCY (test_multiprocess_metrics.py)

  knowledge:
    build: {context: .., dockerfile: services/knowledge/Dockerfile}
    environment:
      <<: *app-env
      DB_POOL_SIZE: "3"                  # 2 gunicorn workers x (3 + 2) = 10 connections
      DB_MAX_OVERFLOW: "2"
      KNOWLEDGE_DATABASE_URL: postgresql+asyncpg://knowledge_svc:${KNOWLEDGE_DB_PASSWORD:-changeme-knowledge-local-dev-only}@postgres:5432/knowledge_db
      KNOWLEDGE_EMBEDDER_URL: http://embedder:8000
      KNOWLEDGE_CLIENT_SECRET_PATH: /run/secrets/knowledge.secret
    depends_on:                          # NOT *app-depends-on (it chains to Kafka via schema-init)
      db-init: {condition: service_completed_successfully}
      postgres: {condition: service_healthy}
      redis: {condition: service_healthy}
    healthcheck: *app-healthcheck
    mem_limit: 384m                      # starting value; set from the measured idle RSS of 1 master + 2 workers [ASSUMED]
    secrets: [{source: knowledge_client_secret, target: knowledge.secret}]
```
Also: Identity gets the same secret (`target: knowledge.secret`), the gateway gets `depends_on: knowledge: service_healthy`, `db-init` gets `KNOWLEDGE_DB_PASSWORD`, Prometheus gets two jobs.

### Before/after integrity snapshot (what the script must emit)
```bash
# per database: server version, tables with exact counts, slot state, connector state
psql -At -d <db> -c "select current_setting('server_version')"
psql -At -d <db> -c "select schemaname||'.'||relname, n_live_tup from pg_stat_user_tables"   # NOT exact: use count(*) per table
psql -At -d postgres -c "select slot_name, active, wal_status from pg_replication_slots order by 1"
curl -s http://connect:8083/connectors?expand=status                                          # from inside the compose network
```
Use `SELECT count(*)` for exact counts (`n_live_tup` is an estimate). Row counts of live tables change while workers run: pause or tolerate only tables the running stack writes (Temporal's two databases churn), and diff the rest exactly; say so in the plan.

### Architecture test sketch (no Patient client)
```python
def test_knowledge_has_no_patient_client():
    hits = []
    for path in _py_files(SERVICES_DIR / "knowledge"):
        text = path.read_text()
        tree = ast.parse(text)
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        if "patient_service_url" in names or "/internal/patients" in text:
            hits.append(str(path))
        hits += [f"{path}: imports {m}" for m in _imported_modules(path) if _service_of(m) == "patient"]
    assert not hits
    env = compose["services"]["knowledge"]["environment"]
    assert not [k for k, v in env.items() if "patient" in f"{k}{v}".lower()]
    assert "patient" not in SERVICE_TOKEN_AUDIENCES["knowledge"]
```

## Embedder measurements (this machine, 2026-12-07; preliminary)

Setup: Docker Desktop VM aarch64, 8 CPUs, 7.653 GiB; `python:3.12-slim` + `fastembed==0.9.1` (image 497 MB); `docker run --network none --memory 768m --memory-swap 768m --cpus 2 -e HF_HUB_OFFLINE=1 -e OMP_NUM_THREADS=2 -e TOKENIZERS_PARALLELISM=false`, model cache mounted read-only, `threads=2`. **Concurrent load: Kafka Connect restart loop at 370-620 % CPU.** Scratch harness only; the plan must produce its own harness in `scripts/`.

| Measure | bge-small-en-v1.5 (int8, 67 MB) | all-MiniLM-L6-v2 (fp32, 90 MB) | D-07 threshold |
|---------|----------------------------------|--------------------------------|-----------------|
| Starts and serves with the network disabled | yes (`--network none`) | yes | required |
| Vector dim / norm | 384 / 1.0 | 384 / 1.0 | 384, unit |
| RSS after load + warm-up | 186-191 MiB | 222-224 MiB | n/a |
| Peak RSS, 250-token chunks, 64 chunks | bs 4: 237; bs 8: 288; bs 16: 392; bs 32: 590 MiB | bs 32 over 128 chunks: 715-718 MiB (cgroup peak 765-768, at the limit) | at most 600 MiB |
| Peak RSS, ~305-token chunks (bge) / 256-token (MiniLM), 128 chunks, bs 8 then 16 | 512 MiB (cgroup 538) | 470 MiB (cgroup 517) | at most 600 MiB |
| OOM-killed at 768 MiB | **yes**: batch 16 then 32 over 128 ~305-token chunks, exit 137 | no (peaked at the limit) | n/a |
| Throughput (contended) | 5.0-9.3 chunks/s | 9.0-11.8 chunks/s | at least 15/s |
| Query embed latency (contended, warm, 200 queries) | p50 11.3 ms, p95 22.3 ms | p50 3.6-5.0 ms, p95 8.2-13.0 ms | p95 at most 50 ms |
| Prefix handling | `query_embed()` returns the same vector as `embed()` (verified `allclose`); **no instruction is applied** | not checked | explicit |

Reading the table: memory passes only with a capped batch; latency passes; throughput does not pass in either model and cannot be judged until re-run quiet. Threads 2, 4 and 8 gave 5.5-6.8 chunks/s for bge under contention, i.e. the result was dominated by the competing load. `[ASSUMED]` Under an idle VM both models will be faster; whether bge reaches 15/s at 250 tokens on two threads is unknown.

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| `sentence-transformers` + torch for embeddings | ONNX Runtime via fastembed | v2.0 milestone research | 497 MB image vs 9.86 GB (milestone STACK.md measurement); idle RSS about 190 MiB (measured here) |
| Pin a model by trusting the library's download | `snapshot_download(revision=<sha>)` + `specific_model_path` | this research | The only way to bake a pinned revision with fastembed 0.9.1 |
| Session-level `SET hnsw.*` | `SET LOCAL` per transaction | Phase 6 concern | Not needed in Phase 4 (no vector query) |

**Deprecated/outdated:** `docker compose down -v` anywhere in this phase (destroys the live volume); the bookworm `pgvector/pgvector:pg15` tag (glibc change); fastembed `query_embed` as a source of the BGE instruction.

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A1 | Knowledge API (1 gunicorn master + 2 workers) idles around 200-260 MiB, so `mem_limit: 384m` is a safe starting value | Compose blocks, Environment | If higher, the API is OOM-killed; set from a measured `docker stats` before fixing the limit |
| A2 | On an idle VM both models will be faster than the contended figures; bge may or may not reach 15 chunks/s | Embedder measurements | The D-07 rule could flip to the fallback for a reason that does not help |
| A3 | Idle `docker stats` of the full running stack is about 5.9 GiB (from STATE.md, not re-measured because the stack is down), so adding about 0.25 GiB (knowledge) plus about 0.2 GiB (embedder idle) lands near 6.35 GiB (83 %), just under D-08's 85 % line, and 6.9 GiB (90 %) if the embedder sits at its limit | Summary, Open Questions | The topology rule could pass or fail on noise; measure before deciding |
| A4 | `snapshot_download(local_dir=...)` is equivalent to the verified `cache_dir=` snapshot path for `specific_model_path` | Pattern 4 | Image build or offline start fails; run a build-time smoke load |
| A5 | A knowledge-only export route should allow no user role at all (`allowed_roles` empty), so an ADMIN token is 403 | Pattern 1 | If operators need to hit the route by hand with an admin token, a role must be added; D-16 says `allowed_services={"knowledge"}` only |
| A6 | The BGE query instruction is applied by default (per D-06) and its value is decided by hit@1 on the sanity set with and without it | Pattern 3 | Model card says v1.5 works without it; default may flip |
| A7 | `is_active` (the repo's existing name) is better than D-14's `active` for the export field | Open Questions | Consumers written against `active` would break; needs a planner/owner nod |
| A8 | Host disk (15 GiB free) is enough for the 1.1 GB tarball plus dumps | Pitfall 1 | Backup fails midway; check `df` first |

## Open Questions (RESOLVED)

All six questions are resolved. Questions 1 to 5 were settled by the owner on 2026-12-07 (decisions recorded verbatim in "Owner decisions (2026-12-07)" below); question 6 was settled at planning from the verified database list.

1. **Wrong audience is 401, not 403 (contradicts D-16).** RESOLVED (owner decision 1, 2026-12-07): accept 401 for a wrong audience; the shared guard in `libs/auth/internal.py` stays unchanged. This is an owner-approved amendment to D-16. Tests assert 401 with no token, 401 for a wrong audience, 403 for any other service and for any user token, 200 for the knowledge token (plans 04-03 and 04-04).
   - What we know: `decode_token(..., audience=audience)` raises `TokenError` on an audience mismatch, mapped to 401 (`libs/auth/internal.py:117-130`); the Provider internal route's own docstring says "a service token for another audience, is 401". 403 is returned for a service whose name is not allowed (for example a `scheduling` token with `aud=organization`).
   - What was unclear: whether the owner wants the shared guard changed. Not recommended: it would change every internal route. The owner chose not to change it.

2. **Field names and fields that do not exist (D-14).** RESOLVED (owner decision 2, 2026-12-07): export the columns that exist only, with the flag named `is_active`. Clinic `{id, name, timezone, is_active}`; department `{id, clinic_id, name, is_active}`; provider `{id, department_id, full_name, specialties, is_active}`. The route docstrings state that D-14's description and type fields are omitted because the schemas have no such columns. Owner-approved amendment to D-14 (plans 04-03 and 04-04).
   - What we know: `Clinic` has `id, name, timezone, created_at, is_active, deactivated_at`; `Department` has `id, clinic_id, name, created_at, is_active, deactivated_at`; `Provider` has `id, user_id, department_id, full_name, created_at, is_active, deactivated_at` plus a `specialties` relationship (`organization/repository/models.py:43-80`, `provider/repository/models.py:120-129`). There is no description or type column anywhere, and the repo names the flag `is_active` everywhere.

3. **D-07's throughput threshold and its fallback rule.** RESOLVED (owner decision 3, 2026-12-07): amended D-07. When bge-small fails only the 15 chunks/s threshold and MiniLM fails it too, the outcome is `indeterminate-throughput`, reported with a workload-derived threshold (about 600 Phase 5 chunks re-embedded within 180 s, about 3.3 chunks/s; both inputs recorded so Phase 5 can correct them), and the owner decides at the model checkpoint. The amended rule is recorded in the plans and encoded in the harness before any number is read; harness output stays labelled provisional until the owner's checkpoint (plan 04-11).

4. **D-08 topology margin.** RESOLVED (owner decision 3, 2026-12-07): amended D-08. The rule is computed BEFORE the embedder container is deployed, at the pre-add snapshot step (plan 04-08 Task 1): projected percent = (idle total of the running stack before any Phase 4 container + the knowledge `mem_limit` + the embedder's 768 MiB `mem_limit`) / VM total. At or under 83 %: separate container; above 87 %: in-process fallback; 83-87 % is borderline and decided by the owner. The band is an owner-approved amendment recorded before numbers are read (the rule is coded and tested in plan 04-01). The owner confirms the topology at a checkpoint before the embedder is deployed (plan 04-09), and the in-process fallback is a conditional plan in the set (plan 04-10), so the fallback is executable without re-planning. The "after" snapshot is still taken and recorded (plan 04-11).

5. **Should Phase 4 repair the lost Debezium slots and Kafka?** RESOLVED: no repair in Phase 4 (v1.0 carried work). Owner decision 4 (2026-12-07) fixes the regression gate: the pre-swap baseline and every later comparison run BOTH `pytest tests/ -m "not e2e"` and the v1.0 e2e tests (`pytest tests/e2e -m e2e` with `SMARTHEALTH_E2E_REQUIRE_STACK=1`), with the stack up for both runs; no test may fail that did not fail in the baseline. Both outcomes are recorded in `04-TEST-BASELINE.txt`. Slot and connector states are compared for equality with the recorded baseline (every `dbz_*` slot was already `lost`), which the owner acknowledged (plans 04-01, 04-02, 04-11).

6. **D-01's database list.** RESOLVED (planning): the dump list is dynamic, every database except `template0`, `template1` and `postgres`, which on the verified server is the eleven named below; roles go through `pg_dumpall --globals-only`, and the cold tarball covers the whole cluster including `postgres`, roles and slots (plans 04-01 and 04-02). The server holds 12 databases (verified on the clone): the eight service databases (`identity_db`, `organization_db`, `provider_db`, `patient_db`, `scheduling_db`, `visit_db`, `billing_db`, `analytics_db`), the legacy `smarthealth`, `temporal`, `temporal_visibility`, and the `postgres` maintenance database.

### Owner decisions (2026-12-07)

Given by the owner in the planning session (AskUserQuestion), binding on every Phase 4 plan:

1. **D-16 amendment:** ACCEPT 401 for a wrong audience; the shared guard stays unchanged. Tests assert 401 for a wrong audience and 403 for any other service or any user token.
2. **D-14 amendment:** export existing columns only, with the flag named `is_active`: clinic `{id, name, timezone, is_active}`, department `{id, clinic_id, name, is_active}`, provider `{id, department_id, full_name, specialties, is_active}`. Route docstrings state that the description and type fields are omitted.
3. **D-07 and D-08 amendments:** the workload-derived throughput threshold (the `indeterminate-throughput` outcome) and the 83-87 % borderline band are owner-approved, recorded before numbers are read. The D-08 computation moves to before the embedder container is deployed (the pre-add snapshot step), and the in-process fallback is executable from the plan set (conditional plan 04-10).
4. **Regression gate:** include the v1.0 e2e tests (`tests/e2e`) in the pre-swap baseline and in every post-change comparison, in addition to `-m "not e2e"`; no new failures are allowed against the baseline; the stack is up for both runs.

## Environment Availability

| Dependency | Required By | Available | Version | Fallback |
|------------|------------|-----------|---------|----------|
| Docker Engine / Compose | everything | yes | 29.1.5 / 5.0.1 (`docker compose config -q` passes) | none |
| Docker VM resources | budget | yes | 8 CPUs, 7.653 GiB, cgroup v2, kernel 6.12.65-linuxkit, aarch64 | none |
| Running stack | baseline, snapshots, integration tests | **partial: 8 of 33 containers running** (Postgres, Mongo, Redis, Kafka, all APIs, Temporal, gateway `Exited` since a Docker restart about 2 h before; Connect crash-looping) | n/a | `docker compose up -d` in dependency order, owner to confirm (D-09 spirit) |
| `pgvector/pgvector:0.8.7-pg15-trixie` | KNW-01 | yes, pulled locally | 15.20 / 0.8.7 | pull (network available) |
| `postgres:15-trixie` | rollback, db-init | yes | 15.19 | pull |
| Host venv `.venv` | tests | yes, py 3.12.15, pytest 9.1.1 | no fastembed, no pgvector | install extras (Pitfall 9) |
| Host disk | backups | 15 GiB free | tarball 1.1 GB | external drive |
| HF Hub network | model bake | yes | n/a | none needed at runtime |
| `uv` | scratch environments | yes | /opt/homebrew/bin/uv | pip |

**Missing dependencies with no fallback:** none.
**Missing with fallback:** running stack (bring it up and let it settle before any measurement or integrity baseline).

Scratch artifacts from this research were removed (clone container and volume, the benchmark image); a scratch venv and model cache remain under the session scratchpad only.

## Validation Architecture

### Test Framework
| Property | Value |
|----------|-------|
| Framework | pytest 9.1.1, pytest-asyncio (`asyncio_mode = "auto"`), pyyaml; markers `integration`, `e2e` |
| Config file | `/Users/emumba/smart Health/pyproject.toml` `[tool.pytest.ini_options]`, `testpaths = ["tests"]` |
| Quick run command | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge tests/embedder tests/infra tests/gateway/test_routing.py tests/libs/test_postgres_registry.py::test_compose_connection_budget -x -q` (the static `tests/infra` plus budget test ran 68 passed in 2.6 s this session) |
| Full suite command | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/ -x -m "not e2e"` (README; needs live Postgres, Mongo, Redis) |

### Phase Requirements -> Test Map
| Req ID | Behavior | Test Type | Automated Command | File Exists? |
|--------|----------|-----------|-------------------|-------------|
| KNW-01 | Compose pins the exact image, `db-init` stays stock, no `bookworm`/`latest`/`down -v` in infra files | static | `pytest tests/infra/test_pgvector_bootstrap.py -k static` | no, Wave 0 |
| KNW-01 | Bootstrap script lists `knowledge`, creates the extension, db-init has the password env, migration has no `CREATE EXTENSION` | static | same file | no, Wave 0 |
| KNW-01 | `knowledge_db` has `vector` and every old database keeps its tables | integration + script | `pytest tests/infra/test_pgvector_bootstrap.py -m integration`; `scripts/db_integrity_snapshot` before/after diff | no, Wave 0 |
| KNW-02 | 401 without token, 200 with valid token through the gateway, status body fields | integration | `pytest tests/knowledge/test_status.py` | no, Wave 0 |
| KNW-02 | Own Alembic revision applies under `knowledge_svc`, idempotent re-run | integration | `pytest tests/knowledge/test_migrations.py` | no, Wave 0 |
| KNW-02 | Every other role refused on `knowledge_db`; knowledge role refused elsewhere | integration | `pytest tests/libs/test_service_isolation.py::test_database_roles_are_isolated` | edit existing |
| KNW-02 | Route table row, `/internal` absent, Dockerfile CMD contract | static | `pytest tests/gateway/test_routing.py tests/libs/test_multiprocess_metrics.py` | edit existing |
| KNW-03 | `/embed` contract (modes distinct, limits, 422/413, 503 not ready, no text in logs/metric labels) | unit (fake backend) | `pytest tests/embedder/test_api.py` | no, Wave 0 |
| KNW-03 | Real model: dim 384, unit norm, query vector equals embedding of instruction + text, document unchanged, truncated flag | unit (`importorskip`) | `pytest tests/embedder/test_model.py` | no, Wave 0 |
| KNW-03 | Compose declares `mem_limit`, `memswap_limit`, `cpus`, thread env, `HF_HUB_OFFLINE`, no ports | static | `pytest tests/embedder/test_compose_limits.py` | no, Wave 0 |
| KNW-03 | Offline start and benchmark numbers recorded | operational script | `docker run --rm --network none <embedder image> python -m services.embedder.selfcheck`; `scripts/embedder_bench.py` writes JSON + phase doc | no, Wave 0 |
| KNW-04 | 401 none / 401 wrong audience / 403 other service / 403 user / 200 knowledge, on all three routes; allow-list key sets; keyset paging; `include_inactive`; not reachable via the gateway | integration | `pytest tests/organization/test_catalog_export.py tests/provider/test_catalog_export.py` | no, Wave 0 |
| KNW-04 | Identity mint: knowledge may get `organization` and `provider`, `patient` is 403, wrong secret 401 | integration | `pytest tests/identity/test_knowledge_client.py` | no, Wave 0 |
| KNW-04 | Knowledge has no Patient client | static | `pytest tests/knowledge/test_no_patient_client.py` | no, Wave 0 |
| KNW-05 | Connection budget derived 251 of 297 and comment matches | static | `pytest tests/libs/test_postgres_registry.py::test_compose_connection_budget -s` | edit existing (comment) |
| KNW-05 | Prometheus jobs and ports | static | `pytest tests/infra/test_prometheus_config.py tests/infra/test_compose_ports.py` | edit existing |
| KNW-05 | Whole suite green vs recorded baseline | full | full suite command above | existing |

### Sampling Rate
- **Per task commit:** the quick run command (static tests plus the touched service's directory).
- **Per wave merge:** full suite command with the stack up and idle.
- **Phase gate:** full suite green (or identical to the recorded pre-swap baseline, caveats from STATE.md: the macOS fork SIGTRAP class and the deselected `tests/provider/test_provider_tracer.py::test_admin_registers_provider_through_gateway`), plus the data-intact diff, plus the recorded benchmark file, before `/gsd-verify-work`.

### Wave 0 Gaps
- [ ] Baseline: stack brought up, `docker stats` "before" snapshot, full non-e2e suite run recorded (pass/fail list), DB integrity snapshot, backups taken
- [ ] `tests/knowledge/__init__.py` and conftest; `tests/embedder/__init__.py` and a `FakeBackend`
- [ ] `tests/conftest.py`: add `knowledge` to `HARNESS_SERVICES` and `SERVICE_CLIENTS`
- [ ] `libs/config.py`: `knowledge_service_url`
- [ ] `scripts/generate_service_secrets.py`: skip-existing mode, then `infra/secrets/service-clients/knowledge.secret`
- [ ] Framework install: none for pytest; `uv pip install -e ".[dev,knowledge,embedder]"` only if the owner wants real-model tests on the host

## Security Domain

### Applicable ASVS Categories (level 1, `security_enforcement` on)

| ASVS Category | Applies | Standard Control |
|---------------|---------|-----------------|
| V2 Authentication | yes | JWT RS256 verified locally against Identity's JWKS; service-to-service via client-credentials mint, per-client secret file, `hmac.compare_digest` (existing) |
| V3 Session Management | partial | Redis `jti` denylist checked by `get_current_user` and `require_internal_caller`, fail closed 503 |
| V4 Access Control | yes | `require_internal_caller(audience, allowed_services)` on export routes; `get_current_user` (any role) on status; DB-level REVOKE PUBLIC on `knowledge_db`; no Patient client |
| V5 Input Validation | yes | Pydantic with bounds: `limit` 1..500, `after` UUID, embedder `texts` count and length caps, `mode` enum |
| V6 Cryptography | no new use | Secrets are Compose secret files (0600), never env values or images; model revision pinned by sha |
| V7 Error handling / logging | yes | ids, counts and hashes only; never query or chunk text; no DSN in health output |
| V14 Configuration | yes | Every new container has `mem_limit`; embedder has no published port; Dockerfile `USER` hardening is optional here (STATE.md lists it as an open class for the new images) |

### Known Threat Patterns for this stack

| Pattern | STRIDE | Standard Mitigation |
|---------|--------|---------------------|
| Any internal caller (or an admin user token) reads the catalog export | Elevation of privilege | `allowed_services={"knowledge"}`, no roles; test 403 for scheduling/visit/billing service tokens and for admin, front desk, provider, patient user tokens |
| Replay of a knowledge token against another service | Spoofing | `aud` must name the callee; mint only for `{organization, provider}`; wrong audience is 401 |
| Export leaks PHI or account links | Information disclosure | Explicit field allow-list and `response_model`; exact-key-set test; no `user_id`; knowledge has no Patient client and its mint refuses `patient` |
| Unauthenticated embedder on the Compose network | Spoofing / Tampering | Accepted and recorded (deferred in CONTEXT): no host port, static test asserts no `ports:`; revisit if exposed |
| Text sent to the embedder ends up in logs or metric labels | Information disclosure | Log mode and counts only; histogram labels limited to `mode`; test with a canary string |
| Oversized embed request exhausts memory (verified OOM at batch 32) | Denial of service | Request cap 32 texts, per-text length cap, internal batch 8, `mem_limit` + `memswap_limit`, lock |
| Model supply chain (floating `main`) | Tampering | Build pins `revision=<sha>`; fail the build if files are missing; HF is contacted only at build time |
| Swap damages the shared volume | Tampering / Denial of service | Cold tarball plus logical dumps in a 0700 directory outside the repo; clone rehearsal; no `down -v` |
| Role bleed into `knowledge_db` | Elevation of privilege | `REVOKE ALL ... FROM PUBLIC`; role-isolation test parametrized over every service role (verified refusal message) |
| `generate_service_secrets.py --force` rotates other clients' secrets | Denial of service | Skip-existing mode for the new secret |

## Project Constraints (from CLAUDE.md)

From `/Users/emumba/smart Health/.claude/CLAUDE.md` and `/Users/emumba/.claude/CLAUDE.md`:
- Mandated stack (Python 3.12, FastAPI, PostgreSQL, Redis, Docker Compose, Prometheus/Grafana/Jaeger/OTel); deviations must be justified. pgvector in Postgres, a local ONNX embedder and a separate embedder container are Part B decisions already recorded; the decision record is Phase 9.
- Pin exact versions of new dependencies; do not float `latest`.
- Async SQLAlchemy 2.0 + asyncpg only; no sync driver in `async def` routes; Alembic with `run_sync` bridging in `env.py` (copy analytics' env.py).
- `httpx` for outbound calls, never `requests`; OTLP-only tracing (no legacy Jaeger exporter).
- Health checks and `depends_on: condition: service_healthy` matter more than bare `depends_on`.
- One `.env` shared by app settings and Compose; secrets never in env values or images (project history: `.env` is not read into conversations).
- GSD workflow: file changes go through a GSD command (`/gsd-execute-phase` for planned phase work).
- Global Atlas rules: never log PHI; never push to the base branch; never make destructive DB changes without a rollback script (the image swap's rollback is the retag plus the cold tarball); always document Semgrep status for BE changes; the code-review gate is not skipped.

## Sources

### Primary (HIGH confidence)
- Own runs 2026-12-07 on this machine: clone of the live Postgres volume started under `pgvector/pgvector:0.8.7-pg15-trixie` (databases, roles, slots, collation, extension, isolation, non-superuser failure); `uv pip compile` of the repo pyproject plus extras; fastembed 0.9.1 API, source and behaviour probes (supported model entries, `query_embed`, truncation, offline start with unreachable `HF_ENDPOINT`, `specific_model_path`, plain `snapshot_download` cache rejected); containerised benchmark under `--network none --memory 768m --cpus 2`; `nproc` and `memory.peak` inside a limited container; the existing static test suites (`tests/infra`, budget test: 68 passed, 241 of 297).
- Repo files read this session: `infra/docker-compose.yml` (full), `infra/postgres-init/create-service-databases.sh`, `infra/prometheus.yml`, `libs/auth/internal.py`, `libs/auth/service_tokens.py`, `libs/auth/current_user.py`, `libs/config.py`, `libs/health.py`, `libs/http.py`, `libs/db/postgres.py`, `libs/internal_client.py`, `libs/observability/*`, `services/analytics/*`, `services/identity/api/internal.py`, `services/organization/{api,repository,domain}/*`, `services/provider/{api,repository}/*`, `services/gateway/routing.py`, `scripts/generate_service_secrets.py`, `tests/conftest.py`, `tests/libs/{test_postgres_registry,test_service_isolation,test_multiprocess_metrics,test_shared_settings,test_config}.py`, `tests/infra/*`, `tests/gateway/test_routing.py`, `tests/provider/test_internal_providers.py`, `tests/organization/test_internal_lookups.py`.
- PyPI JSON API (fastembed, pgvector, onnxruntime) and Docker Hub v2 API (pgvector tag), queried 2026-12-07.
- `.planning/research/{STACK,ARCHITECTURE,PITFALLS,SUMMARY}.md` (milestone research, 2026-12-06).

### Secondary (MEDIUM confidence)
- https://huggingface.co/BAAI/bge-small-en-v1.5 (fetched): query instruction `Represent this sentence for searching relevant passages:`; optional for v1.5 ("you can generate embedding without instruction in all cases for convenience"); passages need none.

### Tertiary (LOW confidence)
- None used. Items tagged `[ASSUMED]` are listed in the Assumptions Log.

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH on versions and the swap (reproduced), MEDIUM on legitimacy verdicts (seam returned SUS on missing download data).
- Architecture: HIGH on repo patterns and the guard behaviour (read in full), MEDIUM on exact Compose limits.
- Embedder performance: LOW-MEDIUM: memory behaviour reproduced, throughput contaminated by CPU contention.
- Pitfalls: HIGH for the repo-pinned tests and the swap findings (reproduced), MEDIUM for budget borderline (depends on a re-measurement).

**Research date:** 2026-12-07
**Valid until:** 2026-12-14 for the stack state and benchmark figures (the VM state changes by the hour); 30 days for versions and repo patterns.
