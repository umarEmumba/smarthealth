# Phase 4: Knowledge Foundation - Context

**Gathered:** 2026-12-07
**Status:** Ready for planning

<domain>
## Phase Boundary

The platform runs a pgvector-enabled Postgres with every existing database intact, and a new authenticated `knowledge` service on its own `knowledge_db`. A local, memory-capped `embedder` serves vectors with its cost on this machine measured. The knowledge service can read catalog data only through guarded Organization and Provider export routes. The whole existing test suite stays green. (KNW-01..05.)

Out of this phase: PDFs, chunking, the chunk schema and ingestion (Phase 5), search and RBAC scoping (Phase 6), freshness (Phase 7), the full metrics set and dashboard (Phase 8), docs (Phase 9).

**How these decisions were made:** the user delegated this discussion ("complete what's required, use best practices, make judgment call"). Every decision below is a judgment call by Claude, made against the research files and the existing code. The user can override any of them before `/gsd-plan-phase 4`.

</domain>

<decisions>
## Implementation Decisions

### Image swap safety (KNW-01)
- **D-01:** Take a full backup before touching the volume: `pg_dump -Fc` of every database on the server (the eight service databases, the legacy `smarthealth` database, and Temporal's two) plus `pg_dumpall --globals-only`, written to a mode-0700 directory outside the repository (for example `~/smarthealth-backups/<timestamp>/`), never committed. The synthetic data contains no real PHI but still stays out of git. — **Reversibility:** reversible — the dumps are the rollback.
- **D-02:** Record a before/after "data intact" check: a small script prints, per database, the table list with row counts and the server version, and the run compares the two outputs. The after-run must match before-run exactly except the Postgres minor version (15.19 to 15.20 is expected). Include the Debezium replication slots and the Connect connectors (all `RUNNING`) in the after-check, because the outbox relay depends on the slots surviving a Postgres restart.
- **D-03:** Only the `postgres` service moves to `pgvector/pgvector:0.8.7-pg15-trixie` (full tag pinned, never `latest`, never the bookworm variant, which has a different libc and risks index corruption on the existing volume). `db-init` keeps the stock image because it only runs `psql` against the server; the extension files only need to exist on the server. The swap is `docker compose up -d --no-deps postgres` followed by waiting for the health check. No `down -v`, ever; the plan records this as a hard rule.
- **D-04:** `knowledge_db` and `CREATE EXTENSION vector` are created by `infra/postgres-init/create-service-databases.sh` as the superuser (add `knowledge` to the `SERVICES` array and a superuser extension step, mirroring how `btree_gist` is handled). The service's own Alembic migration never creates the extension (it fails for a non-superuser owner).
- **D-05:** Rollback is two-step: (1) change the tag back to `postgres:15-trixie` (same major and base, so the volume is compatible) and recreate the container; (2) if data is damaged, restore the dumps into a fresh volume. The swap runs only when no load test or long job is running, and the plan states the backup location in its summary so it can be found later. — **Reversibility:** costly — the volume is shared by every service; the backup is what makes it recoverable.

### Embedder choice rule and budget (KNW-03)
- **D-06:** Provisional model stays `BAAI/bge-small-en-v1.5` on fastembed (ONNX, int8), served by a separate `embedder` container with a small HTTP API (`POST /embed` with distinct document and query modes, `GET /health`), no published host port, reachable only on the Compose network. The model is baked into the image at a pinned revision, with `HF_HUB_OFFLINE=1` so runtime needs no network. The API exposes document mode and query mode as two separate operations so the BGE query instruction is applied to queries only.
- **D-07:** Decision thresholds, measured on this machine at the container's real limits (cpus 2, threads capped to match): peak RSS at most 600 MiB with the container `mem_limit` at 768 MiB; throughput at least 15 chunks per second on ~250-token chunks; warm query latency p95 at most 50 ms; vectors have dimension 384 and unit length; the container starts and serves with the network disabled. A small sanity set (about 20 hand-written queries over about 20 chunks) must show bge-small no worse than one query below the fallback on hit@1. If every threshold passes, keep bge-small. If any fails, switch to the fallback `all-MiniLM-L6-v2` (256-token window; Phase 5 then caps chunks near 200 tokens) and record why. The measured numbers and the choice are written into the phase summary and later into `docs/`. — **Reversibility:** one-way for the vector column dimension (384 either way for the two candidates, so the column type survives the fallback; a different dimension would need a migration and a full re-embed).
- **D-08:** Topology rule: a separate container if, with its limit added, the total Docker VM memory measured by `docker stats` stays at or under about 85 percent (about 6.5 of 7.65 GiB) at idle. Otherwise fall back to the embedder inside the knowledge image with one gunicorn worker. Take a `docker stats` snapshot before adding any new container and another after, and record both. Every new container gets a `mem_limit`. Retrofitting limits on existing containers (Jaeger and Kafka were OOM-killed before) is out of scope here and noted as deferred.
- **D-09:** Do not stop or restart existing services to make room without telling the user first; if the measured budget needs something stopped for demos, that is documented as a runbook step, not done silently.

### Service skeleton scope (KNW-02, KNW-05)
- **D-10:** Phase 4 delivers the API role only: `services/knowledge` modelled on `services/analytics` with health and readiness endpoints, JWKS-verified auth through the shared `libs.auth` dependency, and one authenticated `GET /api/knowledge/status` (any authenticated role) that reports service name, database reachability, extension version and embedder reachability. No chunk schema, no worker or consumer containers yet (Phases 5 and 7 add those roles).
- **D-11:** The Alembic baseline is deliberately minimal (a schema-version marker and a check that the `vector` extension exists). The chunk, document and generation tables arrive with the ingestion design in Phase 5, so the vector column is not fixed prematurely. The database role is `knowledge_svc`, connection pools are small (3 plus 2 overflow per worker, two gunicorn workers), and the Compose connection-budget test and its explanatory comment are updated in the same commit as the new containers (about 241 of 297 now, staying at or under about 275).
- **D-12:** One shared `pyproject.toml` with optional extras: `knowledge` (pgvector binding and API needs) and `embedder` (fastembed and its HTTP server), so the other service images do not grow. The knowledge Dockerfile installs `.[knowledge]`; the embedder Dockerfile installs `.[embedder]`. A test asserts no existing service image dependency list changed.
- **D-13:** Gateway row `/api/knowledge` is added the same way as the other services, Prometheus gets jobs for the knowledge API and the embedder (and the Prometheus config test is updated), and the service logs ids, counts and hashes only. Never log query text.

### Catalog export contract (KNW-04)
- **D-14:** New internal routes, never routed by the gateway: Organization `GET /internal/catalog/clinics` and `GET /internal/catalog/departments`; Provider `GET /internal/catalog/providers`. The existing Provider availability-template route is widened so `knowledge` is an allowed caller. Responses use an explicit field allow-list: ids, names, descriptions, types, IANA timezone, relationships (department to clinic, provider to department), specialties, and an `active` flag. They never include account links (`user_id`), emails, phone numbers or any Patient-service data.
- **D-15:** Include deactivated entities with `active=false` so the freshness sync in Phase 7 can detect deactivation; default `include_inactive=true` for the knowledge caller. Paging is keyset-based and stable: `limit` (default 100, max 500) and `after=<id>`, returning `{items: [...], next_after: <id>|null}`, ordered by id. This differs from the public lists' plain-array and `X-Total-Count` convention on purpose (internal export, no total needed, stable under concurrent writes), and the decision is recorded.
- **D-16:** Authorization follows the Phase 2 service-token pattern: Identity gets a `knowledge` client and `SERVICE_TOKEN_AUDIENCES["knowledge"] = {organization, provider}` with its client secret delivered as a Compose secret; each export route requires its own `aud` and `allowed_services={"knowledge"}`. Tests: 401 with no token, 403 for any other caller and for a wrong audience, 200 for the knowledge token. An architecture test fails if the knowledge package imports a Patient client or has a Patient URL setting.

### Claude's Discretion
- Exact port, container names and Compose file placement, test file layout, the health-check commands, how the before/after check script is structured, and the specific benchmark harness, as long as the decisions above hold.
- Whether the embedder uses uvicorn directly or gunicorn with one worker.

</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Requirements and scope
- `.planning/ROADMAP.md` (Phase 4 section) — goal, success criteria and the notes on the image swap and the embedder spike.
- `.planning/REQUIREMENTS.md` — KNW-01..05.
- `docs/smarthealth_part_b.md` and `docs/smarthealth_execution_guidelines.md` — Part B scope and the evaluation criteria (correct use of the defined stack, reliability, observability).

### Research for this milestone
- `.planning/research/SUMMARY.md` — synthesis, conflicts and open questions.
- `.planning/research/STACK.md` — pinned versions, pgvector image verification, fastembed and model measurements, Alembic and asyncpg notes.
- `.planning/research/ARCHITECTURE.md` — service shape, export routes, Compose changes, build order.
- `.planning/research/PITFALLS.md` — image swap, connection budget, WAL and Debezium interaction, resource exhaustion, extension creation.

### Existing code to mirror or change
- `infra/docker-compose.yml` — the `postgres` and `db-init` services (both currently `postgres:15-trixie`), connection and WAL settings, Prometheus and gateway wiring.
- `infra/postgres-init/create-service-databases.sh` — database-per-service bootstrap (`SERVICES` array); add `knowledge` and the superuser extension step.
- `services/analytics/` — the closest service pattern (api, worker and consumer roles, scoping).
- `services/identity/api/internal.py` — `SERVICE_TOKEN_AUDIENCES` and the client-credentials mint endpoint.
- `libs/auth/internal.py`, `libs/internal_client.py`, `libs/service_client.py` — service-token verification and clients.
- `tests/libs/test_postgres_registry.py` and the Compose connection-budget test, `tests/**/test_prometheus_config.py` — must be updated with the new containers.
- `docs/architecture.md` — existing service and data-flow description to extend later (Phase 9).
- `.planning/MILESTONES.md` (Known Gaps) and `.planning/v1.0-DEFERRED-ITEMS-SWEEP.md` — v1.0 gaps carried forward (for example the gateway has no request-body cap, WR-11).

</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets
- `services/analytics` for service layout, Dockerfile pattern, gunicorn setup and scoped reads.
- `libs/auth` (JWKS verification, `require_role`, internal caller checks) and `libs/service_client.py` (retry-bounded, trace-propagating client).
- `libs/observability` (structured logging, tracing, Prometheus multiprocess mode) already wired in every API.
- The Phase 2 internal-route tests (401/403/200 matrix) as a template for the export route tests.

### Established Patterns
- Database per service with its own role and Alembic migrations; no cross-service database reads.
- Internal routes are `/internal/*`, 404 at the gateway, guarded by service tokens with `aud` and `allowed_services`.
- Compose secrets for service client credentials; `.env` never read into conversations.
- Tests that pin Compose budgets (connections, Prometheus targets) must change in the same commit as the Compose change.

### Integration Points
- Postgres image and `db-init` (new database and extension), Identity (new service client), Organization and Provider (new export routes), gateway (new route row), Prometheus (new jobs), Compose (embedder and knowledge services with limits).

</code_context>

<specifics>
## Specific Ideas

No specific requirements from the user beyond the roadmap and the two source documents; the user asked for best-practice judgment calls. Priorities that follow from the project's history: never risk the live volume, keep the memory budget honest (this laptop was already saturated), and write measured numbers down rather than claiming them.

</specifics>

<deferred>
## Deferred Ideas

- Retrofitting memory limits on Jaeger, Kafka and other existing containers (OOM-killed before) — separate hardening work.
- Embedder authentication beyond the private Compose network (a service-token check) — revisit if the embedder ever becomes reachable outside the network.
- A gateway-level request-body cap (v1.0 WR-11) — carried forward; Phase 6 bounds the body inside the knowledge service itself.
- Running the corpus generator, parser and chunker (ING-01..03) in parallel with this phase — possible since they are pure code, left to planning.

</deferred>

---

*Phase: 4-Knowledge Foundation*
*Context gathered: 2026-12-07*
