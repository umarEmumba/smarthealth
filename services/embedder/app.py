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
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from prometheus_client import Counter, Gauge, Histogram
from pydantic import BaseModel, Field, StringConstraints
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from libs.embedding import EmbeddingBackend, FastembedBackend
from libs.observability.http_metrics import instrument_http
from libs.observability.logging import configure_logging, get_logger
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


# Metric labels are limited to mode and outcome (D-13): never text, never a request id.
REQUESTS = Counter("embedder_requests_total", "Embed requests by mode and outcome.", ["mode", "outcome"])
EMBED_SECONDS = Histogram(
    "embedder_embed_seconds",
    "Seconds spent in one embed call (queueing on the inference lock included).",
    ["mode"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0),
)
TEXTS = Counter("embedder_texts_total", "Texts embedded, by mode.", ["mode"])
TRUNCATED = Counter(
    "embedder_truncated_total", "Texts that overflowed the model token window, by mode.", ["mode"]
)
MODEL_INFO = Gauge(
    "embedder_model_info", "The loaded model (value is always 1).", ["model", "revision", "dim"]
)


class _BodyTooLarge(Exception):
    pass


_TOO_LARGE_BODY = b'{"detail":"request body too large"}'


class BodyLimitMiddleware:
    """413 for a request body above `max_bytes` (T-04-22).

    A declared Content-Length over the cap is refused before a single body byte is read; a
    body with no length (chunked) is counted as it streams and refused the moment it passes
    the cap, so an oversized request never reaches JSON parsing.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        limit = settings.max_body_bytes
        declared = dict(scope["headers"]).get(b"content-length")
        if declared is not None:
            try:
                too_large = int(declared) > limit
            except ValueError:
                too_large = True
            if too_large:
                await self._reject(scope, receive, send)
                return

        seen = 0
        exceeded = False
        started = False

        async def counting_receive() -> Message:
            nonlocal seen, exceeded
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > limit:
                    exceeded = True
                    raise _BodyTooLarge
            return message

        async def tracking_send(message: Message) -> None:
            # FastAPI turns an error raised while reading the body into its own 400. When the
            # cap was the cause, that response is replaced by a 413 so the status is truthful.
            nonlocal started
            if exceeded:
                if message["type"] == "http.response.start" and not started:
                    started = True
                    await send(
                        {
                            "type": "http.response.start",
                            "status": 413,
                            "headers": [
                                (b"content-type", b"application/json"),
                                (b"content-length", str(len(_TOO_LARGE_BODY)).encode()),
                            ],
                        }
                    )
                elif message["type"] == "http.response.body" and started:
                    if not message.get("more_body", False):
                        await send(
                            {"type": "http.response.body", "body": _TOO_LARGE_BODY, "more_body": False}
                        )
                return
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, counting_receive, tracking_send)
        except _BodyTooLarge:
            if started:
                raise
            await self._reject(scope, receive, send)

    @staticmethod
    async def _reject(scope: Scope, receive: Receive, send: Send) -> None:
        response = JSONResponse(status_code=413, content={"detail": "request body too large"})
        await response(scope, receive, send)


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
        MODEL_INFO.labels(
            model=backend.model_id, revision=backend.revision, dim=str(backend.dim)
        ).set(1)
        app.state.ready = True
        yield

    app = FastAPI(title="SmartHealth Embedder Service", lifespan=lifespan)
    app.state.ready = False

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        # FastAPI's default body echoes the offending input; a text must never come back
        # in an error (D-13), so only location, message and type are returned.
        errors = [
            {"loc": list(error["loc"]), "msg": error["msg"], "type": error["type"]}
            for error in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": errors})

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
        mode = body.mode
        count = len(body.texts)
        started = time.perf_counter()
        # One line per request: mode, counts, duration and outcome. NEVER the text (D-13).
        log = get_logger("embedder")

        if not state.ready:
            REQUESTS.labels(mode=mode, outcome="not_ready").inc()
            raise HTTPException(status_code=503, detail="embedder not ready")
        backend: EmbeddingBackend = state.backend
        # The instruction is applied exactly once, here, in query mode only (D-06).
        prepared = (
            [backend.query_instruction + text for text in body.texts]
            if mode == "query"
            else list(body.texts)
        )
        try:
            async with state.lock:  # one inference at a time
                vectors, truncated = await asyncio.to_thread(backend.embed, prepared)
        except Exception as exc:  # noqa: BLE001 - mapped to a fixed, text-free 503
            elapsed = time.perf_counter() - started
            REQUESTS.labels(mode=mode, outcome="error").inc()
            EMBED_SECONDS.labels(mode=mode).observe(elapsed)
            log.error(
                "embed",
                mode=mode,
                count=count,
                truncated=0,
                duration_ms=round(elapsed * 1000, 1),
                outcome="error",
                error_type=type(exc).__name__,
            )
            raise HTTPException(status_code=503, detail="embedding failed") from None

        elapsed = time.perf_counter() - started
        truncated_count = sum(1 for flag in truncated if flag)
        REQUESTS.labels(mode=mode, outcome="ok").inc()
        EMBED_SECONDS.labels(mode=mode).observe(elapsed)
        TEXTS.labels(mode=mode).inc(count)
        TRUNCATED.labels(mode=mode).inc(truncated_count)
        log.info(
            "embed",
            mode=mode,
            count=count,
            truncated=truncated_count,
            duration_ms=round(elapsed * 1000, 1),
            outcome="ok",
        )
        return EmbedResponse(
            model=backend.model_id,
            revision=backend.revision,
            dim=backend.dim,
            mode=mode,
            vectors=vectors,
            truncated=truncated,
        )

    app.add_middleware(BodyLimitMiddleware)

    # No request/response body capture anywhere (see libs/observability/otel.py).
    setup_tracing(app, service_name="smarthealth-embedder")
    instrument_http(app).expose(app)

    return app


app = create_app()
