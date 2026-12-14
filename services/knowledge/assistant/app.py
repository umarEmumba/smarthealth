"""Assistant app factory: `POST /api/assistant/chat` as a Server-Sent Events stream (Phase 10, 10-01).

Mirrors services/knowledge/app.py (health, a 422 handler that never echoes input, a body cap,
tracing, HTTP metrics). Every bearer token is verified LOCALLY with the shared `JwksClient`; the
retrieval scope (role, clinic) comes from the verified token only (C-3).

Stream contract (OD-10-7): three event names, `token`, `final`, `error`; exactly one terminal event
(`final` or `error`) ends every stream and nothing follows it. Frames are `event: <name>` newline
`data: <one-line JSON>` blank line, written by `encode_sse` (no third-party SSE library). The route
logs one outcome event with counts only, never the question, history or answer (C-2).
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import aclosing, asynccontextmanager
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from libs.auth.current_user import AuthenticatedUser, get_current_user
from libs.auth.jwks_client import JwksClient
from libs.body_limit import BodyLimitMiddleware
from libs.health import build_health_router
from libs.observability.http_metrics import instrument_http
from libs.observability.logging import configure_logging, get_logger
from libs.observability.otel import setup_tracing
from services.knowledge.assistant.config import settings
from services.knowledge.assistant.graph import GraphDeps, build_graph
from services.knowledge.assistant.providers import build_provider
from services.knowledge.scope import Principal
from services.knowledge.search.service import SearchService, build_search_service

log = get_logger(__name__)

SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
SSE_MEDIA_TYPE = "text/event-stream; charset=utf-8"
TERMINAL_EVENTS = frozenset({"final", "error"})

router = APIRouter(prefix="/api/assistant", tags=["assistant"])


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=settings.chat_message_max_chars)

    @field_validator("message")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message is blank")
        return value


def encode_sse(event: str, data: dict[str, Any]) -> str:
    """One SSE frame. Compact JSON escapes every newline, so `data` is always a single line."""
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


async def get_search_service(request: Request) -> SearchService:
    """The process's search service, composed once on the first request and reused (same pattern as knowledge)."""
    service = getattr(request.app.state, "search_service", None)
    if service is None:
        service = build_search_service(settings)
        request.app.state.search_service = service
    return service


async def _event_stream(graph: Any, state: dict[str, Any], role: str) -> AsyncIterator[str]:
    terminal: tuple[str, dict[str, Any]] | None = None
    token_events = 0
    failure: str | None = None
    try:
        async with aclosing(graph.astream(state, stream_mode="custom")) as events:
            async for item in events:
                event, data = item["event"], item["data"]
                yield encode_sse(event, data)
                if event == "token":
                    token_events += 1
                elif event in TERMINAL_EVENTS:
                    terminal = (event, data)
                    break
    except Exception as exc:  # noqa: BLE001 - reported as a fixed code; the class name only is logged
        failure = type(exc).__name__
    if terminal is None:
        terminal = ("error", {"code": "internal", "retryable": False})
        yield encode_sse(*terminal)
    event, data = terminal
    log.info(
        "assistant.chat",
        role=role,
        outcome=data.get("kind") if event == "final" else "error",
        error_code=data.get("code") if event == "error" else None,
        token_events=token_events,
        citations=len(data.get("citations", [])) if event == "final" else 0,
        failure=failure,
    )


@router.post("/chat")
async def chat(
    body: ChatRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    search_service: SearchService = Depends(get_search_service),
) -> StreamingResponse:
    state = {
        "message": body.message,
        "principal": Principal(role=user.role, clinic_id=user.clinic_id),
        "clinic_id": None,
        "search_service": search_service,
    }
    return StreamingResponse(
        _event_stream(request.app.state.assistant_graph, state, user.role.value),
        media_type=SSE_MEDIA_TYPE,
        headers=SSE_HEADERS,
    )


async def _close_quietly(resource: Any, name: str) -> None:
    """Await `resource.aclose()`; a failing closer is logged by class name only and never raised (WR-04)."""
    if resource is None:
        return
    try:
        await resource.aclose()
    except Exception as exc:  # noqa: BLE001 - shutdown must finish; only the class name is logged
        log.warning("assistant.shutdown.close_failed", resource=name, error=type(exc).__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    try:
        yield
    finally:
        # The search embedder's HTTP client and the provider's SDK client (Phase 6 review WR-04,
        # for this process). Each closer is independent: one failing does not skip the other.
        await _close_quietly(getattr(app.state, "search_service", None), "search_service")
        await _close_quietly(getattr(app.state, "llm_provider", None), "llm_provider")


def create_app() -> FastAPI:
    app = FastAPI(title="SmartHealth Assistant Service", lifespan=lifespan)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        # FastAPI's default 422 body echoes the offending input, and the input here is a patient
        # question; only location, message and type are returned (T-10-02).
        errors = [
            {"loc": list(error["loc"]), "msg": error["msg"], "type": error["type"]} for error in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": errors})

    # No database getter: the container stays healthy when the database is slow; retrieval
    # failures surface per request as an `error` event.
    app.include_router(build_health_router("assistant"))
    app.include_router(router)

    app.state.key_resolver = JwksClient.from_settings(settings)
    app.state.internal_http_client = None
    app.state.llm_provider = build_provider(settings)
    app.state.assistant_graph = build_graph(
        GraphDeps(provider=app.state.llm_provider, max_output_tokens=settings.max_output_tokens)
    )

    app.add_middleware(BodyLimitMiddleware, max_bytes=lambda: settings.chat_max_body_bytes)

    setup_tracing(app, service_name="smarthealth-assistant")
    instrument_http(app).expose(app)
    return app


app = create_app()
