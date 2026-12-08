"""Knowledge service status API (Phase 4, API role only; D-10, D-13).

    GET /api/knowledge/status   authenticated detail view (any role)

Any authenticated user may read it: the body is the fixed key set `service`,
`database`, `vector_extension` and `embedder`, no request content and no
connection detail. Authentication is the shared local JWKS verification
(`get_current_user`: RS256, denylist, access tokens only, so a service token is 401).

`/health` (mounted from `libs.health`) is DATABASE-ONLY and drives the Compose
healthcheck: an embedder that is still loading its model must not mark the service
unhealthy (research Pitfall 12), so the embedder is reported here and nowhere else.
"""

from __future__ import annotations

from typing import Literal

import httpx
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from libs.auth.current_user import AuthenticatedUser, get_current_user
from libs.http import get_internal_http_client
from libs.observability.logging import get_logger
from services.knowledge.config import settings
from services.knowledge.db import get_db
from services.knowledge.embedder_probe import EmbedderState, probe_embedder

log = get_logger(__name__)

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])

_VECTOR_VERSION_SQL = text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")


class KnowledgeStatus(BaseModel):
    service: Literal["knowledge"]
    database: Literal["ok", "unreachable"]
    vector_extension: str | None
    embedder: EmbedderState


async def vector_version(db: AsyncSession) -> str | None:
    """The installed `vector` extension version, or None when the row is absent."""
    return (await db.execute(_VECTOR_VERSION_SQL)).scalar_one_or_none()


@router.get("/status", response_model=KnowledgeStatus)
async def knowledge_status(
    _user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    http: httpx.AsyncClient = Depends(get_internal_http_client),
) -> KnowledgeStatus:
    database: Literal["ok", "unreachable"]
    try:
        version = await vector_version(db)
        database = "ok"
    except (SQLAlchemyError, OSError, TimeoutError):
        version = None
        database = "unreachable"

    embedder = await probe_embedder(http, settings.embedder_url, settings.embedder_probe_timeout_seconds)

    # Outcome states only, never request content (D-13).
    log.info("knowledge.status", database=database, embedder=embedder, outcome="served")
    return KnowledgeStatus(
        service="knowledge", database=database, vector_extension=version, embedder=embedder
    )
