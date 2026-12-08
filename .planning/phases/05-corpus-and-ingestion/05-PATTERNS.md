# Phase 5: Corpus and Ingestion - Pattern Map

**Mapped:** 2026-12-08
**Files analyzed:** 41 (new and modified, incl. tests that change with production code)
**Analogs found:** 33 exact or role-match / 41. The 8 with no analog are pure-logic modules (generator, parser, chunker, renderers) with no PDF/text precedent in the repo; planner uses RESEARCH.md Patterns 1-2 and the spike settings.

All analog paths below were checked as git-tracked source (no gitignored mirror paths). `data/` has no tracked files yet, so there is no corpus analog.

## File Classification

### Half A (pure code, no SQLAlchemy / Temporal / embedder client imports)

| New/Modified File | Role | Data Flow | Closest Analog | Match |
|---|---|---|---|---|
| `scripts/generate_corpus.py` | utility (host script) | batch / file-I/O | `scripts/loadtest_seed.py` (CLI shape, docstring, exit codes, pure/impure split) | role-match |
| `data/corpus/*.pdf`, `data/corpus/manifest.json`, `data/corpus/fixtures/` | config/data | file-I/O | none | none |
| `services/knowledge/corpus/manifest.py` | model (strict schema) | transform | `services/knowledge/config.py` (pydantic) + `libs/embedding.py` (frozen dataclass) | partial |
| `services/knowledge/parsing/pdf_parser.py` | utility | transform (bytes -> blocks) | none (use RESEARCH spike settings) | none |
| `services/knowledge/chunking/chunker.py` | utility | transform, injected counter | `libs/embedding.py` (`ModelSpec`, `token_count`, `truncated`) | partial |
| `services/knowledge/assets/minilm-l6-v2/tokenizer.json` | config asset | file-I/O | `services/embedder/Dockerfile` (model revision pinning) | partial |
| `services/knowledge/records/renderers.py` | utility | transform (allow-list) | `services/provider/api/internal.py` `ProviderExport` field-by-field allow-list | role-match |
| `services/provider/api/internal.py` (modify: add `/catalog/availability-templates`) | route | request-response, keyset | same file `export_providers` (lines 198-229) | exact |
| `services/provider/repository/provider_repo.py` (modify: `page_availability_templates`) | repository | keyset CRUD read | same file `page_providers` (lines 175-198) | exact |
| `services/knowledge/catalog_client.py` (modify: `CATALOG_ROUTES`) | service client | request-response, keyset | itself | exact |
| `data/golden/golden_queries_v0.yaml` + validator test | config/test | transform | none | none |
| `scripts/seed_corpus_clinics.py` (A2 seed) | utility | request-response via gateway | `scripts/loadtest_seed.py` | exact |

### Half B (durable)

| New/Modified File | Role | Data Flow | Closest Analog | Match |
|---|---|---|---|---|
| `services/knowledge/repository/models.py` (modify: 3 tables) | model | CRUD | `services/provider/repository/models.py` (`AvailabilityTemplate`, lines 146-176) | role-match |
| `services/knowledge/migrations/versions/knowledge_0002_chunks.py` | migration | batch | `knowledge_0001_baseline.py` (header, revision ids, no extension creation) | exact |
| `services/knowledge/repository/generations.py` | repository | CRUD, transaction | `services/provider/repository/provider_repo.py` | role-match |
| `services/knowledge/embedder_client.py` | service client | request-response | `services/knowledge/embedder_probe.py` | role-match |
| `libs/embedding.py` (modify: `ModelSpec.passage_prefix`) | utility | transform | itself | exact |
| `services/knowledge/workflows/contracts.py`, `workflows/ingest.py` | workflow | event-driven | `services/visit/workflows/visit_completed.py` | exact |
| `services/knowledge/activities/ingest.py` | activity | CRUD / batch | `services/visit/activities/downstream.py` | role-match |
| `services/knowledge/worker.py` | worker | event-driven | `services/visit/worker.py` | exact |
| `services/knowledge/ingest_cli.py` | CLI | request-response | `services/knowledge/catalog_client.py` `_main` (stdout counts only) | role-match |
| `libs/temporal.py` or `libs/temporal_ingest.py` (modify: ingestion starter FAIL + ALLOW_DUPLICATE) | utility | request-response | `libs/temporal.py` `start_once` | exact |
| `libs/temporal_policies.py` (modify: `KNOWLEDGE_TASK_QUEUE = "knowledge-tq"`) | config | n/a | same file constants lines 33-35 | exact |
| `services/knowledge/config.py` (modify: worker settings) | config | n/a | itself | exact |
| `services/knowledge/Dockerfile` (modify: `COPY data/corpus`) | config | n/a | itself; must keep exactly one `CMD` | exact |
| `infra/docker-compose.yml` (modify: `knowledge-worker`) | config | n/a | `visit-worker` service (lines 655-682) | exact |
| `infra/prometheus.yml` (modify: job) | config | n/a | existing worker jobs | exact |
| `pyproject.toml` (modify: extras) | config | n/a | existing `knowledge`/`embedder` extras | exact |
| Tests: PHI canary, generation swap, kill/recovery, parser, chunker, determinism, renderers, golden validator, provider export route | test | n/a | `tests/knowledge/test_catalog_client.py`, `tests/knowledge/test_no_patient_client.py` | role-match |

### Existing tests that must change in the same commit (Pitfall 11)

| Test | Change | Pairs with |
|---|---|---|
| `tests/libs/test_postgres_registry.py:374-377` and `infra/docker-compose.yml:35,41` comment | 251 of 297 becomes 256 of 297; add `knowledge-worker, 1 process x (3 + 2) = 5` | Compose service commit |
| `tests/infra/test_prometheus_config.py:25-52` | add `smarthealth-knowledge-worker` to `EXPECTED_JOBS`, `TEMPORAL_WORKER_JOBS` | `infra/prometheus.yml` |
| `tests/knowledge/test_compose_knowledge.py:81-89` | mounted secrets `{"identity","knowledge","knowledge-worker"}`; parametrise other checks over both services | Compose |
| `tests/libs/test_dependency_extras.py:57, 79-82` | knowledge extra exact list grows; install line stays `RUN pip install --no-cache-dir ".[knowledge]"`; add `corpus` extra test | `pyproject.toml` |
| `tests/knowledge/test_migrations.py:57-58, 70-71` | head `knowledge_0002`; three tables plus `alembic_version` | migration |
| `tests/libs/test_service_isolation.py:75` | `"knowledge": {"generations","documents","chunks"}`; needs `pgvector` in `.venv` first | models |
| `tests/knowledge/test_catalog_client.py:173-177` | route dict gains `availability_templates` (owner `provider`); token audiences list | `CATALOG_ROUTES` |
| `tests/libs/test_multiprocess_metrics.py:99-103` | knowledge Dockerfile keeps exactly one `CMD` | Dockerfile |
| `tests/knowledge/test_no_patient_client.py` | extend scan to new subpackages (`corpus`, `parsing`, `chunking`, `records`, `workflows`, `activities`); keep positive controls | any new package |

## Pattern Assignments

### `services/provider/api/internal.py` new route `GET /internal/catalog/availability-templates` (route, keyset)

**Analog:** same file, `export_providers` (lines 198-229). Copy verbatim, swapping model and repo call.

**Guard + params** (lines 198-207):
```python
@router.get("/catalog/providers", response_model=ProviderCatalogPage)
async def export_providers(
    limit: int = Query(default=100, ge=1, le=500),
    after: uuid.UUID | None = Query(default=None),
    include_inactive: bool = Query(default=True),
    _caller: InternalCaller = Depends(
        require_internal_caller(audience="provider", allowed_services=frozenset({"knowledge"}))
    ),
    db: AsyncSession = Depends(get_db),
) -> ProviderCatalogPage:
```
**Allow-list build + log (ids/counts only)** (lines 209-229): build `ProviderExport(...)` from named row attributes, then
```python
log.info("internal.catalog_export", entity="providers", count=len(items), has_more=next_after is not None, outcome="ok")
return ProviderCatalogPage(items=items, next_after=next_after)
```
New export model fields per A1: `{id, provider_id, day_of_week, start_time, end_time, effective_from, effective_to, is_active}` only (no `slot_duration_minutes`, no `department_id`). Names mirror `AvailabilityRef` (lines 175-195 of the same file use `day_of_week`). Update the module docstring header (lines 28-58) to list the new route. Route path must be declared before any `/{provider_id}` catch-alls (check ordering).

**Repo analog** `provider_repo.page_availability_templates` copy `page_providers` (provider_repo.py 175-198): fetch `limit + 1`, `where(Model.id > after)`, `order_by(Model.id)`, `next_after = page[-1].id if len(rows) > limit else None`; no eager loading needed.

**Test analog:** the existing provider internal catalog export tests (grep `catalog/providers` under `tests/provider`) for 401 wrong audience, 403 other caller / user role, pagination, `include_inactive`.

---

### `services/knowledge/catalog_client.py` (modify)

**Analog:** itself, lines 47-51.
```python
CATALOG_ROUTES: dict[str, tuple[str, str]] = {
    "clinics": ("organization", "/internal/catalog/clinics"),
    "departments": ("organization", "/internal/catalog/departments"),
    "providers": ("provider", "/internal/catalog/providers"),
}
```
Add `"availability_templates": ("provider", "/internal/catalog/availability-templates")`; update module docstring lines 6-8. `_walk_counts` iterates `CATALOG_ROUTES`, so its output gains a key (check any test asserting the CLI JSON). All reads use `iter_pages` (lines 83-125); never bypass it (bounded retries, cursor checks). Logging pattern: `log.info("catalog.walk", entity=..., pages=..., count=..., outcome=...)`.

---

### `services/knowledge/records/renderers.py` (utility, transform, allow-list)

**Analog:** `ProviderExport` construction in `services/provider/api/internal.py` lines 212-221: output built field-by-field from named attributes, never `**row`. Do the same for dict rows: a per-entity `ALLOWED_FIELDS` tuple, `{k: row[k] for k in ALLOWED_FIELDS}`, and render text from that. Test with decoy `patient_id`, `appointment_id`, `slot_id` keys. Name fields bounded (length cap, reject 6+ digit runs and `@`) per A9. Inject clinic timezone from the clinic row (`ClinicExport` is `{id, name, timezone, is_active}`); day_of_week 0=Monday..6=Sunday; no import of SQLAlchemy/Temporal/httpx in this module (D-01).

---

### `services/knowledge/repository/models.py` (modify) and `migrations/versions/knowledge_0002_chunks.py`

**Model analog:** `services/provider/repository/models.py` `AvailabilityTemplate` (146-176): `Mapped[...]`/`mapped_column`, `PG_UUID(as_uuid=True)`, `_uuid_pk()`, server defaults via `text(...)`, own base. Keep knowledge's own `KnowledgeBase` (models.py line 17); update the docstring (it says "owns no table"). Add `from pgvector.sqlalchemy import Vector` and `embedding: Mapped[...] = mapped_column(Vector(384), nullable=True)` (nullable per C8: staged rows get embeddings later). Add partial unique index (one `building` generation per source, A6) with `postgresql_where`.

**Migration analog:** `knowledge_0001_baseline.py`:
```python
revision: str = "knowledge_0002"
down_revision: Union[str, None] = "knowledge_0001"
```
Keep the docstring style (Revision ID/Revises/Create Date), `from alembic import context, op`, and the rule "never create or alter an extension" (lines 11-16); offline-mode guard `if context.is_offline_mode()` applies only to the extension check, `op.create_table` works offline. HNSW: `op.execute("CREATE INDEX ... USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)")`. `downgrade()` drops the three tables only (the rollback script required by global rules). `env.py` already uses the `run_sync` bridge; do not modify.

---

### `services/knowledge/workflows/ingest.py` + `contracts.py` (workflow)

**Analog:** `services/visit/workflows/visit_completed.py`.

**Sandbox import pattern** (lines 67-91):
```python
from temporalio import workflow
from temporalio.exceptions import ActivityError, ApplicationError, TimeoutError

with workflow.unsafe.imports_passed_through():
    from libs.temporal_policies import COMPENSATION_ACTIVITY, NOTIFY_ACTIVITY
    from services.visit.domain.contracts import (...)
```
Rules to copy: workflows import only `temporalio`, stdlib, pure dataclass contracts and `libs.temporal_policies` (never `libs.temporal`/`libs.config`); one branch catching its own `ActivityError` and reporting a status string instead of failing (use for per-document `failed` status so one document does not abort the others, D-28); no run timeout. Contracts are dataclasses with activity-name constants (`ACT_*`) in a sandbox-safe module like `services/visit/domain/contracts.py`; activities exchange ids/hashes/counts only (A8). Use `workflow.patched` only if a deployed history exists (not needed yet). Children: `workflow.execute_child_workflow(..., id=f"ingest-document-{doc_id}", id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE)`; no conflict policy on children in temporalio 1.34.0 (A11).

**Retry presets:** `libs/temporal_policies.py` `MAINTENANCE_ACTIVITY` (60 s attempt, 5 min cap, 5 attempts, backoff to 30 s) fits write/activate; add an `EMBED_ACTIVITY` / `INGEST_ACTIVITY` preset beside it in the same dict style, with `non_retryable_error_types` including `OcrRequiredError`, `ClinicNotFound`, `ManifestHashMismatch` (add to `NON_RETRYABLE`, lines 38-39) so a parse/validation failure is not retried.

---

### `services/knowledge/worker.py` (worker)

**Analog:** `services/visit/worker.py` (copy structure; drop Mongo, audit indexes and schedules).

**Reuse verbatim:** `_connect_with_retry` (78-92), `_heartbeat` (95-102, path `/tmp/knowledge-worker.alive`), signal handling (138-142), `configure_logging()`, `configure_tracer_provider("smarthealth-knowledge-worker")`, `start_worker_metrics_server()` (131-136), `ServiceTokenProvider("knowledge", load_client_secret(...), identity_url, http=http)` wiring (119-125), `ServiceTokenUnavailable` -> `log.error("worker.client_secret_unavailable")` -> return 1 (150-154), Worker context:
```python
async with Worker(
    client,
    task_queue=VISIT_TASK_QUEUE,   # -> KNOWLEDGE_TASK_QUEUE
    workflows=WORKFLOWS,
    activities=activities.all(),
    graceful_shutdown_timeout=GRACEFUL_SHUTDOWN,
):
```
Differences: add `activity_executor=ThreadPoolExecutor(max_workers=2)` and `max_concurrent_activities=2` for the sync CPU-bound parse activity (D-30); raise `pdfminer`, `pdfplumber`, `PIL`, `httpx` loggers to WARNING/ERROR at bootstrap (Pitfall 13; `catalog_client._main` lines 168-171 shows the quieting technique). Never run migrations in the worker (visit docstring lines 25-26). Database: `libs.db.postgres.get_session_factory(settings.database_url)` as in `build_activities` (lines 114-128), pool 3+2 via Compose env.

---

### `libs/temporal.py` ingestion starter (utility)

**Analog:** `start_once` (lines 107-134). Copy signature and `rpc_timeout=START_RPC_TIMEOUT`; change policies:
```python
id_conflict_policy=WorkflowIDConflictPolicy.FAIL,
id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE,
```
Do not reuse `start_once` (`REJECT_DUPLICATE` refuses every re-run, C11). Let `WorkflowAlreadyStartedError` surface or map it to a clear "run already in progress" for the CLI. Add to `__all__` (line 49). Update the docstring header. Keep it out of workflow modules (reads `libs.config`).

---

### `services/knowledge/ingest_cli.py` (CLI)

**Analog:** `catalog_client._main` (lines 161-186): `python -m` entry, lazy imports of settings/http inside `_main`, `contextlib.redirect_stdout(sys.stderr)` so stdout carries only the JSON result, quiet `httpx`/`httpcore`, catch named exceptions to produce `{"error": type(exc).__name__}` with exit code 1, `print(json.dumps(result))`, `sys.exit(asyncio.run(_main()))`. Output ids/statuses/counts only, never text.

---

### `services/knowledge/embedder_client.py` (service client)

**Analog:** `services/knowledge/embedder_probe.py` (httpx async, caller-supplied `http` and `base_url.rstrip('/')`, explicit `timeout=`). Differences: raises on failure (not never-raises), 30 s timeout, batches at most 32 texts of 8000 chars, validate response `dim == 384`, `model` matches the stored model, and every `truncated` flag is false (else raise non-retryable). Request/response shape lives in `services/embedder/app.py`; read it before writing. Use `libs.http._get_default_client` for the process client, as `catalog_client._main` does. No text in logs or exception messages.

---

### `infra/docker-compose.yml` `knowledge-worker` (config)

**Analog:** `visit-worker` (lines 655-682):
```yaml
  visit-worker:
    build:
      context: ..
      dockerfile: services/visit/Dockerfile
    command: ["python", "-m", "services.visit.worker"]
    env_file:
      - path: .env
        required: false
    environment: *visit-env
    depends_on: {visit: {condition: service_healthy}, temporal: {condition: service_healthy}, ...}
    secrets: *visit-secrets
    restart: unless-stopped
    healthcheck:  # mtime of /tmp/visit-worker.alive < 30 s
```
Mirror with the knowledge anchors (`*knowledge-env`, `*knowledge-secrets`), `DB_POOL_SIZE "3"`, `DB_MAX_OVERFLOW "2"`, a `knowledge-worker.alive` heartbeat healthcheck, depends on knowledge, temporal and embedder. No patient setting, no multiprocess dir, own database/embedder/secret paths. Same commit as the budget, prometheus and secret-mount tests listed above.

---

### `scripts/seed_corpus_clinics.py` and `scripts/generate_corpus.py`

**Analog:** `scripts/loadtest_seed.py`: docstring with numbered steps, Usage and exit codes (1 gateway failure, 2 missing env), env-var admin login, `SeedError`, stdout counts only, never prints a token/secret, `argparse`, `httpx`, pure planning functions separated from I/O. Make the seed idempotent (look up by exact clinic name before create, per A2). Generator: pure template functions with `random.Random(seed)`; reportlab `invariant=1`, `pageCompression=0`, Standard-14 fonts, image pixels from seeded raw bytes; write bytes and manifest SHA-256 pins; the `--include-image-only` flag.

## Shared Patterns

### Allow-list at the export boundary (PHI, ING-04/06)
**Source:** `services/provider/api/internal.py` lines 41-44 (docstring: "export model is built from named row attributes, never from the ORM row, and `response_model` is the second line of defence"). **Apply to:** new Provider route, record renderers, manifest schema (`extra="forbid"`), and the PHI canary test.

### Service-token guard on internal routes
**Source:** `require_internal_caller(audience="provider", allowed_services=frozenset({"knowledge"}))` (internal.py lines 203-205). 401 wrong audience, 403 other caller.

### Ids/counts-only structured logging
**Source:** `libs.observability.logging.get_logger`; call sites such as `log.warning("catalog.walk", entity=entity, pages=pages, count=count, outcome=type(exc).__name__)` (catalog_client.py line 123) and `log.warning("worker.heartbeat_failed", error=type(exc).__name__)`. Event-name dotted style, kwargs only, error class name never message. **Apply to:** every ingestion module; the canary test captures structlog, stdout, caplog and Temporal history.

### Keyset pagination
**Source:** `provider_repo.page_providers` (175-198) and `CatalogClient.iter_pages` (83-125). **Apply to:** new repo function and all catalog reads.

### Temporal sandbox and payload discipline
**Source:** `libs/temporal_policies.py` docstring (lines 1-24, sandbox-safe imports only) and `visit_completed.py` header. **Apply to:** all workflow modules; payloads are dataclasses/dicts of ids, hashes and counts.

### Same-commit test and config coupling
**Source:** Pitfall 11 table above. Production change and its pinning test land in one commit.

### No Patient path
**Source:** `tests/knowledge/test_no_patient_client.py` `scan_patient_references` (AST scan over `services/knowledge`; flags `patient_service_url`, patient route strings, classes named *Patient*, patient imports) with `tests/libs/test_service_isolation.py` helpers `_py_files`, `_CodeNames`. New subpackages are scanned automatically if the scan walks the package dir; confirm and add a positive control for each new subpackage. Avoid the word "Patient" in class names (decoy fixtures must be dict keys or strings, not classes).

## No Analog Found

| File | Role | Data Flow | Reason |
|---|---|---|---|
| `services/knowledge/parsing/pdf_parser.py` | utility | transform | No PDF code in repo; use RESEARCH spike settings (furniture before OCR gate, hidden text filter, 2-column crop split) |
| `services/knowledge/chunking/chunker.py` | utility | transform | No chunker exists; use RESEARCH Pattern 2 (injected counter, semchunk fallback, 254-token effective budget) |
| `scripts/generate_corpus.py` core | utility | file-I/O | No generator; only CLI shape from `loadtest_seed.py` |
| `data/corpus/*`, `data/golden/*.yaml` | data | n/a | `data/` has no tracked files; golden validator test modelled loosely on existing config-parsing tests |
| `tests/knowledge/test_phi_canary.py` harness | test | n/a | RESEARCH Pattern 7; closest is `test_no_patient_client.py` positive-control style |
| Crash/kill recovery test | test | n/a | RESEARCH Pattern 8 |
| `services/knowledge/activities/ingest.py` | activity | batch | Closest is `services/visit/activities/downstream.py` (class with `.all()` and injected session factory/http/tokens); not read in detail, planner should read before writing |

## Metadata

**Analog search scope:** `services/knowledge`, `services/provider`, `services/visit`, `libs`, `scripts`, `tests/knowledge`, `tests/libs`, `infra/docker-compose.yml`.
**Not fully read (planner should open before editing):** `services/visit/activities/downstream.py`, `services/embedder/app.py`, `services/provider/repository/models.py` lines 1-145, `libs/db/postgres.py`, `infra/prometheus.yml`, RESEARCH.md lines 259-432 and 488-566 (Patterns 1-8, code examples) which hold the verified settings for parser, chunker, generation SQL and the worker/Compose snippets.
**Pattern extraction date:** 2026-12-08
