"""Embedder service app factory: 384-dim vectors from a locally baked ONNX model (KNW-03, D-06).

A single process holds the one copy of the model (the knowledge API must never load it in
two gunicorn workers). The model is built and warmed in the lifespan; `/health` answers 503
until then. Inference runs off the event loop through `asyncio.to_thread` under one lock, so
at most one inference runs at a time and the process stays inside its memory budget.

The backend is constructed ONLY inside the lifespan, so importing this module never imports
fastembed (the host test environment has no fastembed).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StringConstraints

from libs.embedding import EmbeddingBackend, FastembedBackend
from libs.observability.http_metrics import instrument_http
from libs.observability.logging import configure_logging
from libs.observability.otel import setup_tracing
from services.embedder.config import settings

Mode = Literal["document", "query"]
Text = Annotated[str, StringConstraints(min_length=1, max_length=settings.max_text_chars)]


class EmbedRequest(BaseModel):
    mode: Mode
    texts: list[Text] = Field(min_length=1, max_length=settings.max_texts)


class EmbedResponse(BaseModel):
    model: str
    revision: str
    dim: int
    mode: Mode
    vectors: list[list[float]]
    truncated: list[bool]


def _default_backend() -> EmbeddingBackend:
    return FastembedBackend(
        model_name=settings.model_name,
        model_path=settings.model_path,
        revision=settings.model_revision,
        threads=settings.threads,
        batch_size=settings.batch_size,
    )


def create_app(backend_factory: Callable[[], EmbeddingBackend] | None = None) -> FastAPI:
    factory = backend_factory or _default_backend

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging()
        app.state.ready = False
        app.state.lock = asyncio.Lock()
        backend = await asyncio.to_thread(factory)
        await asyncio.to_thread(backend.warm)
        app.state.backend = backend
        app.state.ready = True
        yield

    app = FastAPI(title="SmartHealth Embedder Service", lifespan=lifespan)
    app.state.ready = False

    @app.get("/health")
    async def health(request: Request) -> JSONResponse:
        if not request.app.state.ready:
            return JSONResponse(status_code=503, content={"status": "starting"})
        backend = request.app.state.backend
        return JSONResponse(
            content={
                "status": "ok",
                "model": backend.model_id,
                "revision": backend.revision,
                "dim": backend.dim,
            }
        )

    @app.post("/embed", response_model=EmbedResponse)
    async def embed(request: Request, body: EmbedRequest) -> EmbedResponse:
        state = request.app.state
        if not state.ready:
            raise HTTPException(status_code=503, detail="embedder not ready")
        backend: EmbeddingBackend = state.backend
        # The instruction is applied exactly once, here, in query mode only (D-06).
        prepared = (
            [backend.query_instruction + text for text in body.texts]
            if body.mode == "query"
            else list(body.texts)
        )
        async with state.lock:  # one inference at a time
            vectors, truncated = await asyncio.to_thread(backend.embed, prepared)
        return EmbedResponse(
            model=backend.model_id,
            revision=backend.revision,
            dim=backend.dim,
            mode=body.mode,
            vectors=vectors,
            truncated=truncated,
        )

    # No request/response body capture anywhere (see libs/observability/otel.py).
    setup_tracing(app, service_name="smarthealth-embedder")
    instrument_http(app).expose(app)

    return app


app = create_app()
