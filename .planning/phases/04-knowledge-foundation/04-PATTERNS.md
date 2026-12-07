# Phase 4: Knowledge Foundation - Pattern Map

**Mapped:** 2026-12-07
**Files analyzed:** 27 new/modified
**Analogs found:** 25 / 27 (all analog paths verified git-tracked: services/, infra/, tests/, libs/)

## File Classification

| New/Modified File | Role | Data Flow | Closest Analog | Match |
|---|---|---|---|---|
| `services/knowledge/app.py` | app factory | request-response | `services/analytics/app.py` | exact |
| `services/knowledge/config.py` | config | n/a | `services/analytics/config.py` | exact |
| `services/knowledge/db.py` | session dep | CRUD | `services/analytics/db.py` | exact |
| `services/knowledge/api/status.py` | route | request-response | `services/analytics/api/analytics.py` (header, router, auth) | role-match |
| `services/knowledge/catalog_client.py` | client | request-response | `libs/internal_client.py` + `libs/auth/service_tokens.py` | role-match |
| `services/knowledge/repository/models.py` | model (no tables) | n/a | `services/analytics/repository/models.py` | role-match |
| `services/knowledge/migrations/{alembic.ini,env.py,script.py.mako,versions/knowledge_0001_baseline.py}` | migration | batch | `services/analytics/migrations/*` | exact |
| `services/knowledge/Dockerfile` | config | n/a | `services/analytics/Dockerfile` | exact |
| `services/embedder/{app,backend,selfcheck}.py`, `Dockerfile` | service | request-response | `services/analytics/app.py` (health/metrics/logging scaffolding only) | partial |
| `infra/postgres-init/create-service-databases.sh` (modify) | config | batch | itself, lines 27 and 59-63 | exact |
| `infra/docker-compose.yml` (modify: postgres image, db-init env, knowledge, embedder, secrets, gateway dep) | config | n/a | `analytics` service block lines 706-725 | exact |
| `infra/prometheus.yml` (modify) | config | n/a | job `smarthealth-analytics` lines 53-55 | exact |
| `services/gateway/routing.py` (modify) | config | request-response | `ROUTE_TABLE` row `/api/analytics` | exact |
| `services/identity/api/internal.py` (modify) | route | request-response | `SERVICE_TOKEN_AUDIENCES` lines 61-65 | exact |
| `services/organization/api/internal.py` (add catalog routes) | route | request-response (keyset page) | same file, `lookup_clinic` / `lookup_department` lines 62-95 | exact |
| `services/provider/api/internal.py` (add catalog route, widen availability) | route | request-response | same file | exact |
| `services/{organization,provider}/repository/*_repo.py` (page_* funcs) | repository | CRUD read | `org_repo.get_clinic` / `provider_repo.list_availability` | role-match |
| `libs/config.py` (add `knowledge_service_url`) | config | n/a | existing `patient_service_url` line 57 | exact |
| `scripts/generate_service_secrets.py` (skip-existing mode, add knowledge) | utility | file-I/O | itself | exact |
| `pyproject.toml` (extras) | config | n/a | existing `[project.optional-dependencies] dev` | exact |
| `scripts/db_integrity_snapshot.*`, `scripts/embedder_bench.py` | utility | batch | `scripts/compose_healthcheck.sh`, `scripts/loadtest_seed.py` | partial |
| `tests/organization/test_catalog_export.py`, `tests/provider/test_catalog_export.py` | test | request-response | `tests/organization/test_internal_lookups.py`, `tests/provider/test_internal_providers.py` | exact |
| `tests/knowledge/*`, `tests/embedder/*` | test | request-response | `tests/analytics` (if present) plus `tests/conftest.py` harness | role-match |
| `tests/libs/test_postgres_registry.py`, `test_service_isolation.py`, `test_multiprocess_metrics.py`, `tests/infra/test_prometheus_config.py`, `tests/gateway/test_routing.py`, `tests/conftest.py` (edits) | test | n/a | themselves | exact |

## Pattern Assignments

### `services/knowledge/app.py` (app factory)
**Analog:** `services/analytics/app.py` lines 10-52. Copy whole structure; rename, drop the analytics router, add the status router. Keep `/health` DB-only (do not call the embedder there).
```python
from libs.auth.jwks_client import JwksClient
from libs.health import build_health_router
from libs.observability.http_metrics import instrument_http
from libs.observability.logging import configure_logging
from libs.observability.otel import setup_tracing

def create_app() -> FastAPI:
    app = FastAPI(title="SmartHealth Knowledge Service", lifespan=lifespan)
    app.include_router(build_health_router("knowledge", lambda: settings.database_url))
    app.include_router(status_router)
    app.state.key_resolver = JwksClient.from_settings(settings)
    app.state.internal_http_client = None      # harness injects in-process mesh
    setup_tracing(app, service_name="smarthealth-knowledge")
    instrument_http(app).expose(app)
    return app
app = create_app()
```

### `services/knowledge/config.py`
**Analog:** `services/analytics/config.py` lines 13-26, 52.
```python
class KnowledgeSettings(SharedSettings):
    database_url: str = Field(
        default="postgresql+asyncpg://knowledge_svc:changeme-knowledge-local-dev-only@localhost:5433/knowledge_db",
        validation_alias="KNOWLEDGE_DATABASE_URL",
    )
    # add: embedder_url (KNOWLEDGE_EMBEDDER_URL), client_secret_path (KNOWLEDGE_CLIENT_SECRET_PATH)
settings = KnowledgeSettings()
```
No bare `DATABASE_URL`, no Patient field of its own (note Pitfall 10: `patient_service_url` is inherited, so the architecture test must scan usage, not fields).

### `services/knowledge/db.py`
**Analog:** `services/analytics/db.py` (whole file, 8 lines): `get_db = make_session_dependency(lambda: settings.database_url)` with `from libs.db.postgres import make_session_dependency`.

### `services/knowledge/api/status.py`
**Analog:** `services/analytics/api/analytics.py` lines 1-40 (docstring style, `APIRouter(prefix=..., tags=...)`, imports `AuthenticatedUser`, `require_role`, `Role`, `get_db`).
```python
from libs.auth.current_user import AuthenticatedUser
from libs.auth.rbac import require_role
from libs.auth.roles import Role
router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])
```
For "any authenticated role" use `require_role(*Role)` or `get_current_user` (check `libs/auth/rbac.py` signature before use). Embedder probe: `get_internal_http_client` with 1 s timeout (RESEARCH Pitfall 12). Extension version: `SELECT extversion FROM pg_extension WHERE extname='vector'`. Log ids/counts only, never query text.

### `services/knowledge/migrations/*`
**Analog:** `services/analytics/migrations/env.py` lines 15-68 (async engine, `run_sync` bridge, `target_metadata = models.<Base>.metadata`, URL from `settings.database_url`). Copy verbatim, replace `AnalyticsBase` with `KnowledgeBase` (empty metadata). Revision `knowledge_0001_baseline.py` follows RESEARCH Pattern 2 (checks `pg_extension`, never creates it). Copy `alembic.ini` and `script.py.mako` from analytics.

### `services/knowledge/Dockerfile`
**Analog:** `services/analytics/Dockerfile` lines 9-35. Change: `COPY services/knowledge ./services/knowledge`, `RUN pip install --no-cache-dir ".[knowledge]"`, CMD with `services/knowledge/migrations/alembic.ini` and keep `-w ${WEB_CONCURRENCY:-2}`, the `PROMETHEUS_MULTIPROC_DIR` export and gunicorn config exactly as analytics (pinned by `test_multiprocess_metrics.py`). Copy the full CMD line from analytics line 29 (truncated in this map; read it before copying).

### `services/embedder/*`
**Partial analog only:** reuse `configure_logging`, `instrument_http(app).expose(app)` and `setup_tracing` from `services/analytics/app.py`. Core pattern comes from RESEARCH Patterns 3 and 4 (lifespan load, `/health` 503 until warm, `asyncio.to_thread` under a lock, batch_size 8, query instruction constant applied once). Single uvicorn process in Dockerfile (no `WEB_CONCURRENCY` in Compose). Lazy fastembed import only inside `backend.py` (Pitfall 9).

### `infra/postgres-init/create-service-databases.sh`
**Analog:** itself. Line 27: append `knowledge` to `SERVICES`. After line 63 add, mirroring btree_gist:
```bash
psql -v ON_ERROR_STOP=1 --dbname knowledge_db -c 'CREATE EXTENSION IF NOT EXISTS vector'
echo "vector ready in knowledge_db"
```
Add `KNOWLEDGE_DB_PASSWORD` to the db-init environment in the same commit (script exits 1 otherwise; see line 32-35). Never `set -x`.

### `infra/docker-compose.yml`
**Analog:** `analytics` block lines 706-725. Copy `env_file` block, `environment: <<: *app-env`, `healthcheck: *app-healthcheck`. Deviations per RESEARCH Code Examples: explicit `depends_on` (db-init, postgres, redis; not `*app-depends-on`), `DB_POOL_SIZE: "3"`, `DB_MAX_OVERFLOW: "2"`, `mem_limit`, secrets mount. Embedder block: no `ports`, no `WEB_CONCURRENCY`, `mem_limit: 768m`, `memswap_limit: 768m`, `cpus: 2`, thread caps. Update connection-budget comment (lines 33-40, 241 -> 251 of 297) in the same commit. Postgres image tag swap only on `postgres` service, `db-init` untouched.

### `infra/prometheus.yml`
**Analog:** lines 53-55:
```yaml
  - job_name: "smarthealth-analytics"
    static_configs:
      - targets: ["analytics:8000"]
```
Add `smarthealth-knowledge` (`knowledge:8000`) and `smarthealth-embedder` (`embedder:8000`); update `EXPECTED_JOBS` in `tests/infra/test_prometheus_config.py`.

### `services/gateway/routing.py`
Add `("/api/knowledge", "knowledge"),` after the `/api/analytics` row (line 46). Update docstring; add `knowledge_service_url` to `SharedSettings` (analog `patient_service_url`, `libs/config.py:57`); `tests/gateway/test_routing.py:66` pins the exact table.

### `services/identity/api/internal.py`
**Analog:** lines 61-65. Add `"knowledge": frozenset({"organization", "provider"}),`. Also add `"knowledge"` to `SERVICE_CLIENTS` in `tests/conftest.py:65` and `scripts/generate_service_secrets.py`.

### `services/organization/api/internal.py` (catalog clinics/departments)
**Analog:** same file lines 25-76. Same router (`prefix="/internal"`, `include_in_schema=False`), imports, `log`, `get_db`. Guard (note: no user roles, so every user token gets 403):
```python
caller: InternalCaller = Depends(
    require_internal_caller(audience="organization", allowed_services=frozenset({"knowledge"}))
)
```
Response models: explicit allow-list (`CatalogPage[ClinicExport]`: id, name, timezone, is_active exposed as `active`, relationships). Keyset query: see RESEARCH Pattern 1 (`order_by(id).limit(limit+1)`, `where id > after`). Log `entity`, `count`, `outcome` only. Model columns: `Clinic` (id, name, timezone, is_active) and `Department` (id, clinic_id, name, is_active) at `services/organization/repository/models.py:43-82`. Note: a wrong-audience token returns 401, not 403 (RESEARCH).

### `services/provider/api/internal.py` (catalog providers; widen availability)
**Analog:** same file (header lines 1-50; availability route at line 117). Provider model: `services/provider/repository/models.py:112-142`; export id, department_id, full_name, specialties (names), is_active; never `user_id`. Widen the availability guard's `allowed_services` to include `"knowledge"`. Use `selectinload(Provider.specialties)` for the page query.

### Tests for export routes
**Analog:** `tests/provider/test_internal_providers.py` (imports lines 20-35, `_auth`, `_internal`, `service_base_url`, `pytestmark = pytest.mark.integration`, exact-key-set assertion like `AVAILABILITY_KEYS`) and `tests/organization/test_internal_lookups.py` (`_account_tokens`, `_create_clinic`, `_create_department` helpers, `mesh` fixture). Matrix: 401 no token, 401 wrong audience, 403 other service and every user role, 200 knowledge token, keyset paging, `include_inactive`, no `user_id`/email keys.

### Existing test edits (same commit as Compose changes)
See RESEARCH Pitfall 8 table; analog is each file itself:
- `tests/libs/test_service_isolation.py`: add `knowledge` to `OWNED_TABLES` (empty set), `BASES`, `SETTINGS` (line ~85-93), and `"embedder"` to `ALL_SERVICE_PACKAGES` (line 99).
- `tests/libs/test_postgres_registry.py::test_compose_connection_budget`: total 251, comment lines 33-40.
- `tests/libs/test_multiprocess_metrics.py` `API_DOCKERFILES`: add knowledge.
- `tests/conftest.py`: `HARNESS_SERVICES` (line 113), `SERVICE_CLIENTS` (line 65).

## Shared Patterns

### Service-token guard
**Source:** `libs/auth/internal.py` (`require_internal_caller`), usage at `services/organization/api/internal.py:65-67`. Apply to all three catalog routes and the widened availability route.

### Internal routes hidden
`APIRouter(prefix="/internal", tags=["internal"], include_in_schema=False)` plus absence from `ROUTE_TABLE`. Apply to catalog routes.

### Logging
`from libs.observability.logging import get_logger`; `log.info("internal.<event>", <ids/counts>, outcome=...)`. Never log query text, names or emails.

### DB isolation and sessions
Per-service role `<name>_svc`, `make_session_dependency`, `ping` through `build_health_router`. Superuser creates extensions in the bootstrap script only.

### Extras isolation
Do not import `fastembed` or `pgvector` at module import in anything the conftest harness imports (host `.venv` lacks them); lazy import in `services/embedder/backend.py`.

## No Analog Found

| File | Role | Data Flow | Reason |
|---|---|---|---|
| `services/embedder/backend.py`, `app.py` core | service | CPU-bound inference | No model-serving service exists; use RESEARCH Patterns 3 and 4 |
| `scripts/db_integrity_snapshot.*` (before/after diff) | utility | batch | No existing DB snapshot tool; use RESEARCH snapshot sketch (count(*), slots, connectors) |

## Metadata

**Analog search scope:** `services/`, `libs/`, `infra/`, `tests/`, `scripts/`
**Files scanned:** about 20 read in full or in part; tracked-source gate satisfied (all paths from `git ls-files`)
**Pattern extraction date:** 2026-12-07
**Caveat for planner:** the full Dockerfile CMD (analytics line 29) and `libs/auth/rbac.py` `require_role` signature were not fully read; read them before copying.
