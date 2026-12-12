# Phase 6: Scoped Semantic Search and Relevance - Pattern Map

**Mapped:** 2026-12-11
**Files analyzed:** 22 new/modified
**Analogs found:** 20 / 22 (all analog paths verified git-tracked)

## File Classification

| New/Modified File | Role | Data Flow | Closest Analog | Match |
|---|---|---|---|---|
| `services/knowledge/scope.py` (new, pure) | utility | transform | `services/scheduling/api/appointments.py:140-147` (`_user_clinic`/`_in_scope`) + `services/knowledge/golden.py:54-59` | role-match |
| `services/knowledge/golden.py` (modify: re-import ROLE_AUDIENCES) | config | transform | itself | exact |
| `services/knowledge/search/models.py` | model | request-response | `services/knowledge/api/status.py:48-52` (pydantic response) | role-match |
| `services/knowledge/search/repository.py` | repository | CRUD (read, vector) | `services/knowledge/api/status.py:45-57` (text SQL, `AsyncSession`) + `repository/models.py:118-150` (chunks columns) | partial |
| `services/knowledge/search/service.py` | service | request-response | `services/knowledge/embedder_client.py` (collaborator) | partial |
| `services/knowledge/search/metrics.py` | utility | metrics | none (see No Analog Found) | no analog |
| search exceptions (no separate `errors.py`: `SearchUnavailable`, `QueryTooLong` live in `search/service.py`, `ScopeDenied` in `scope.py`, per 06-01 Contracts) | utility | n/a | `embedder_client.py:37-62` (exception style) | role-match |
| `services/knowledge/api/search.py` | controller | request-response | `services/knowledge/api/status.py` | exact |
| `services/knowledge/app.py` (modify: router, middleware, 422 handler) | config | n/a | itself + `services/embedder/app.py:75-140, 186-193` | exact |
| Body-limit middleware lifted to `libs/` | middleware | request-response | `services/embedder/app.py:75-140` | exact (move) |
| `services/knowledge/embedder_client.py` (add `embed_query`) | service/client | request-response | itself, `embed_documents` | exact |
| `services/knowledge/config.py` (search settings) | config | n/a | itself (`embedder_timeout_seconds` etc.) | exact |
| `services/knowledge/retriever.py` | adapter | request-response | none in repo (use RESEARCH Pattern 5) | no analog |
| `services/knowledge/evaluation/{metrics,baselines,relevance,bar}.py` (`bar.py` also holds the abstain calibration: `sweep_thresholds`, `choose_threshold`, `apply_calibration`, `write_relevance_bar`; there is no separate `calibration.py`, per 06-03 Contracts) | utility | transform | `services/knowledge/golden.py` (pure, pydantic) | role-match |
| `services/knowledge/evaluation/store.py`, `runner.py` | service | batch | `tests/knowledge/conftest.py` (schema creation) | partial |
| `services/knowledge/evaluate.py` (CLI) | CLI | batch | `services/knowledge/ingest_cli.py` | exact |
| `data/golden/relevance_bar.json` | config | n/a | `data/golden/golden_queries_v0.yaml` | partial |
| `pyproject.toml` (`retriever` extra) | config | n/a | `pyproject.toml:45-100` extras | exact |
| `tests/libs/test_dependency_extras.py` (extend) | test | static | itself | exact |
| `tests/knowledge/search/conftest.py`, `test_*.py` | test | integration | `tests/knowledge/conftest.py`, `tests/knowledge/test_status.py` | exact |
| `tests/knowledge/search/test_query_canary.py` | test | multi-sink | `tests/knowledge/ingest/test_phi_canary.py` | exact |
| `tests/knowledge/relevance/test_real_model_bar.py` | test | subprocess | `tests/e2e/test_knowledge_ingest.py:88-112` | exact |
| `tests/knowledge/test_scope.py` | test | unit | `tests/knowledge/test_golden_set.py` | role-match |

## Pattern Assignments

### `services/knowledge/api/search.py` (controller, request-response)
**Analog:** `services/knowledge/api/status.py`

**Imports** (lines 21-40):
```python
from __future__ import annotations
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from libs.auth.current_user import AuthenticatedUser, get_current_user
from libs.observability.logging import get_logger
from services.knowledge.config import settings
from services.knowledge.db import get_db
log = get_logger(__name__)
router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])
```
**Auth + session + logging pattern** (lines 60-80): `_user: AuthenticatedUser = Depends(get_current_user)`, `db: AsyncSession = Depends(get_db)`, `log.info("knowledge.status", ..., outcome="served")` (outcome states only, never request content).
**Error pattern** (lines 70, 87-90): catch `(SQLAlchemyError, OSError, TimeoutError)`; log `error=type(exc).__name__` only; fixed-body `JSONResponse(status_code=503, content={...})` (lines 98-102). Never pass `str(exc)` (can embed DSN or query).
Note: `get_current_user` gives `AuthenticatedUser(sub, role, clinic_id, jti, raw_token)`; build `Principal(role, clinic_id)` from it for `SearchService`.

### `services/knowledge/app.py` (modify)
**Analog:** itself, lines 25-26, 42, 53 (router includes) and `services/embedder/app.py`.
Add `app.include_router(search_router)` next to `status_router` (line 42). Keep the module free of `langchain_core`, `fastembed` (docstring lines 7-10).
**422 handler to copy** (`services/embedder/app.py:186-193`):
```python
@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    errors = [{"loc": list(error["loc"]), "msg": error["msg"], "type": error["type"]} for error in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})
```
**Middleware registration:** `app.add_middleware(BodyLimitMiddleware)` (embedder line 270).

### Body-limit middleware (lift to `libs/`, parameterised by limit)
**Analog:** `services/embedder/app.py:70-140` (`_TOO_LARGE_BODY`, `BodyLimitMiddleware`). Currently reads `settings.max_body_bytes` (line 85); change to a constructor arg (`limit`), keep the three behaviours: declared Content-Length over cap refused before read, chunked bodies counted in `counting_receive`, FastAPI's 400 rewritten to 413 in `tracking_send`. Existing tests to keep green: `tests/embedder/test_api.py:152-175`. Scope the knowledge cap to the search path only if other routes need larger bodies.

### `services/knowledge/embedder_client.py` (add `embed_query`)
**Analog:** `embed_documents`, lines 81-106; `_validate`, lines 108-133.
```python
try:
    response = await self._http.post(self._url, json={"mode": "document", "texts": batch}, timeout=self._timeout)
except httpx.HTTPError as exc:
    raise EmbedderUnavailable(type(exc).__name__) from None
status = response.status_code
if status in (413, 422): raise EmbedderContractError("request refused", status)
if status >= 500 or status in (408, 429): raise EmbedderUnavailable("server error", status)
if status != 200: raise EmbedderContractError("unexpected status", status)
return self._validate(response, len(batch))
```
Copy with `"mode": "query"`, one text, return `vectors[0]`. Also validate echoed `mode`. `TruncatedChunkError` from `_validate` maps to 503/422 for queries. Build the search client via a second factory (`build_embedder_client`, lines 136-145, uses `embedder_timeout_seconds`; search needs a ~2 s timeout setting). Exceptions carry fixed reasons, never texts (module docstring lines 16-17).

### `services/knowledge/search/repository.py` (single scoped SQL)
**Analog for style:** `status.py:45` module-level `text(...)` constant, `(await db.execute(_SQL)).scalar_one_or_none()`. SQL shape, GUC pattern and fallback are in RESEARCH Patterns 1-3 (lines 216-257); copy those. Column names from `repository/models.py:137-150`: `id, generation_id, document_id, ordinal, page, section, clinic_id, audience, model, dimension, text, embedding`. Index name `ix_chunks_embedding_hnsw` (models.py:128-134). Rules: bound params only, `set_config(name, value, true)` never session `SET`, bare `embedding <=> :q` in ORDER BY, join `generations.status = 'active'`, embed BEFORE opening the transaction.

### `services/knowledge/scope.py` (pure)
**Analog:** `services/scheduling/api/appointments.py:140-147`:
```python
        return uuid.UUID(user.clinic_id)
    except ValueError:
        return None

def _in_scope(user, clinic_id):
    """D-18: ADMIN anywhere; everyone else only in their own clinic."""
    return user.role == Role.ADMIN or _user_clinic(user) == clinic_id
```
Reuse the UUID parse, but **not** its outcome: scheduling maps a malformed claim to `None`, while search raises `ScopeDenied` (403) for a non-admin whose claim is present but malformed. Only an absent claim (`None`) follows the unbound rows. This is the owner decision of 2026-12-12 (OD-2 amendment, 06-01 Contracts). `ROLE_AUDIENCES` moves from `golden.py:54-59` (keep re-export; `tests/knowledge/test_golden_set.py` imports it from `services.knowledge.golden`). The rule table is the 06-01 Contracts OD-2 table (research A1, confirmed and amended; the RESEARCH "Scope model" row for malformed claims is superseded). Imports only `libs.auth.roles`.

### `services/knowledge/config.py` (modify)
**Analog:** lines 40-60: `Field(default=..., validation_alias="KNOWLEDGE_...", gt=0, le=...)`. Add `KNOWLEDGE_SEARCH_MODE` (`Literal["ann","exact"]`, already imports `Literal`), query max chars, k max, search embed timeout, body cap, `hnsw_ef_search`. Tests read the same settings.

### `services/knowledge/evaluate.py` (CLI)
**Analog:** `services/knowledge/ingest_cli.py` (one JSON object on the last stdout line, nonzero exit on failure; see `tests/e2e/test_knowledge_ingest.py:105-111` which parses `lines[-1]` and asserts exactly one stdout line). Logging must go to stderr or be absent on stdout.

### `data/golden/relevance_bar.json` / golden-set evaluation modules
**Analog:** `services/knowledge/golden.py` (pydantic `ConfigDict(extra="forbid")`, `BUCKET_ID_PREFIX`, `ROLE_AUDIENCES`, manifest pin via `corpus_manifest_sha256`). Load/validate the bar file the same way; assert the manifest pin before scoring (D-36).

### Eval store builder (`evaluation/store.py`)
**Analog:** `tests/knowledge/conftest.py:36-60` (`knowledge_schema`): own schema, `CREATE SCHEMA`, `NullPool` admin engine with `hide_parameters=True`, `search_path=<schema>,public`, `KnowledgeBase.metadata.create_all(checkfirst=False)`. Copy this for `eval_<hex>` and drop the schema at the end.

### `pyproject.toml` (`retriever` extra)
**Analog:** `pyproject.toml:61-66` `knowledge = [ "pgvector==0.5.1", ...]` exact pins, plus a comment block recording the per-package verdicts from the human gate (lines 50-60). Add `retriever = ["langchain-core==<pin>"]`; do NOT touch `knowledge`. Precede with a `checkpoint:human-verify` task (SUS tree incl. `meteorjson`). Extend `tests/libs/test_dependency_extras.py` (static pyproject scan; `FORBIDDEN_IN_BASE` tuple) with a case for the new extra and add `langchain_core` to forbidden-in-base/image checks.

### Tests
- **API/scope/bounds** (`tests/knowledge/search/*`): copy `tests/knowledge/test_status.py` (harness `client`, `bootstrap_admin_and_login`, `harness_apps`, `service_base_url`, `app.dependency_overrides[get_db]`, `@pytest.mark.integration`, `_bearer()` helper, `STATUS_KEYS` fixed key-set assertion). Mint role/clinic tokens with `create_access_token(str(uuid.uuid4()), "front_desk", str(CLINIC_A))` (`services/identity/security/signing.py:66-67`). Data via `knowledge_schema`.
- **Canary** (`test_query_canary.py`): `tests/knowledge/ingest/test_phi_canary.py` (no marker so it runs by default; sinks: `structlog.testing.capture_logs()`, `capsys`, `caplog.text`, `generate_latest()` metrics, spans via `in_memory_spans` from `tests/notification/conftest.py:66-77`; positive controls with a deliberate leak).
- **Real-model gate** (`test_real_model_bar.py`): copy `_run_cli` from `tests/e2e/test_knowledge_ingest.py:88-112` with `knowledge` instead of `knowledge-worker`, `services.knowledge.evaluate`, `--format json`; use `pytest.fail` (not skip) when stack missing. No `e2e` marker. Rebuild image step required.

## Shared Patterns

### Authentication
**Source:** `libs/auth/current_user.py` (`get_current_user`), used at `status.py:62`. Apply to the search route. All four roles may search; scope, not role gating, varies.

### Logging / PHI
**Source:** `status.py:77, 89` (`log.info("knowledge.x", outcome=..., error=type(exc).__name__)`), `libs/db/postgres.py` (`hide_parameters=True`). Never log query text, vectors or `str(exc)`; spans and metrics carry counts, ids, outcome, role only.

### Error mapping
**Source:** `embedder_client.py:37-62` exception classes (`EmbedderUnavailable`, `EmbedderContractError`, `TruncatedChunkError`) and `status.py:98-102` fixed-body 503. Map `EmbedderUnavailable`, `EmbedderContractError` and `SQLAlchemyError` to 503 (never `200 []`); `TruncatedChunkError` on a query to 422 `query_too_long` (06-01 A13); `ScopeDenied` (foreign clinic or malformed non-admin clinic claim) to 403 before embed/SQL.

### Test DB isolation
**Source:** `tests/knowledge/conftest.py` `knowledge_schema` fixture. Apply to all search and relevance tests.

## No Analog Found

| File | Role | Data Flow | Reason |
|---|---|---|---|
| `services/knowledge/retriever.py` | adapter | request-response | No LangChain code exists; use RESEARCH Pattern 5 (`BaseRetriever` subclass, abstract sync method raising, async method over `SearchService`). Never imported by `app.py`. |
| `services/knowledge/search/metrics.py` | utility | metrics | No per-stage histogram precedent seen; use `prometheus_client` (0.26.0) per RESEARCH, labels stage/outcome/role only. Check `libs/observability/http_metrics.py` for registry/multiprocess conventions first. |

## Metadata

**Analog search scope:** `services/knowledge`, `services/embedder`, `services/scheduling/api`, `tests/knowledge`, `tests/e2e`, `tests/libs`, `pyproject.toml`, `data/golden`
**Tracked-source check:** all analogs are in `git ls-files` (no `.gsd/capabilities` mirrors involved)
**Pattern extraction date:** 2026-12-11
