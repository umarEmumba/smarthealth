"""Knowledge service app factory: the API role over knowledge_db (Phase 4; D-10).

Phase 4 serves health, readiness and one authenticated status route; Phase 6 adds the
scoped search route (`POST /api/knowledge/search`). Ingestion runs in the worker and
freshness arrives in a later phase. The service owns knowledge_db and has
no URL, role or import for any other service's database (D-16).

Every bearer token is verified LOCALLY with a `JwksClient` over Identity's public JWKS.
The module imports neither pgvector, fastembed nor LangChain (the search route binds the
query vector as text and casts it in SQL): the test harness imports every
registered app at collection (research Pitfall 9), and the embedder is a separate
container reached over HTTP.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from libs.auth.jwks_client import JwksClient
from libs.body_limit import BodyLimitMiddleware
from libs.health import build_health_router
from libs.observability.http_metrics import instrument_http
from libs.observability.logging import configure_logging
from libs.observability.otel import setup_tracing
from services.knowledge.api.search import router as search_router
from services.knowledge.api.status import ops_router
from services.knowledge.api.status import router as status_router
from services.knowledge.config import settings


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="SmartHealth Knowledge Service", lifespan=lifespan)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        # FastAPI's default 422 body echoes the offending input, and the input here is a patient
        # question; only location, message and type are returned (RET-01, T-6-22).
        errors = [
            {"loc": list(error["loc"]), "msg": error["msg"], "type": error["type"]}
            for error in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": errors})

    # /health is database-only: an embedder still loading must not mark knowledge unhealthy.
    app.include_router(build_health_router("knowledge", lambda: settings.database_url))
    app.include_router(ops_router)  # /ready: database plus the vector extension
    app.include_router(status_router)
    app.include_router(search_router)  # POST /api/knowledge/search (Phase 6)

    # Every token is verified locally against Identity's cached public JWKS.
    app.state.key_resolver = JwksClient.from_settings(settings)
    # None = use the process-default timeout-bounded client; the test harness
    # injects its in-process mesh here (also what the JWKS fetch goes through).
    app.state.internal_http_client = None

    # The gateway buffers whole bodies and has no cap (v1.0 WR-11), so this service is the only
    # bound on a search body (RET-05, A19). The cap applies app-wide: no other route takes a body.
    app.add_middleware(BodyLimitMiddleware, max_bytes=lambda: settings.search_max_body_bytes)

    # No request/response body capture anywhere (see libs/observability/otel.py).
    setup_tracing(app, service_name="smarthealth-knowledge")

    instrument_http(app).expose(app)

    return app


app = create_app()
