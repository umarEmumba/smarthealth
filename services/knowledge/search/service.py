"""Search orchestration: scope, embed, scoped SQL, cited response (Phase 6, RET-01, RET-02).

Order of `SearchService.search`, fixed on purpose:

1. `resolve_scope` first, so a foreign clinic is refused before any embedder call or SQL.
2. The query is embedded BEFORE a database session opens: a slow embedder (one attempt, the
   search timeout) must never hold a pooled connection.
3. One session and one transaction for the single scoped statement.

Failures map to fixed exceptions that carry no text: the query, a driver message (it can embed
the DSN) and a vector never travel in an exception or a log line (T-6-04, T-6-06). The single
`knowledge.search` log event carries role, k, result count, mode, outcome, duration and, on
failure, the error class name.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any, Literal, Protocol

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from libs.db.postgres import get_session_factory
from libs.observability.logging import get_logger
from services.knowledge.embedder_client import (
    EmbedderContractError,
    EmbedderUnavailable,
    TruncatedChunkError,
    build_search_embedder_client,
)
from services.knowledge.scope import Principal, ScopeDenied, resolve_scope
from services.knowledge.search.models import Citation, SearchHit, SearchRequest, SearchResponse
from services.knowledge.search.repository import scoped_search

log = get_logger(__name__)


class QueryEmbedder(Protocol):
    async def embed_query(self, query: str) -> list[float]: ...


class SearchUnavailable(Exception):
    """The embedder or the database could not serve the search. `reason` names which."""

    def __init__(self, reason: Literal["embedder", "database"]) -> None:
        self.reason = reason
        super().__init__("search unavailable")


class QueryTooLong(Exception):
    """The embedder reported the query as truncated: longer than the model window."""

    def __init__(self) -> None:
        super().__init__("query exceeds the embedding model window")


class SearchService:
    def __init__(
        self,
        embedder: QueryEmbedder,
        session_factory: Callable[[], AsyncSession],
        *,
        mode: Literal["ann", "exact"],
        ef_search: int,
        abstain_threshold: float,
    ) -> None:
        self._embedder = embedder
        self._session_factory = session_factory
        self._mode = mode
        self._ef_search = ef_search
        self._abstain_threshold = abstain_threshold

    async def search(self, principal: Principal, request: SearchRequest) -> SearchResponse:
        started = time.monotonic()
        role = getattr(principal.role, "value", str(principal.role))
        try:
            scope = resolve_scope(principal, request.clinic_id)
        except ScopeDenied as exc:
            self._log(role, request.k, 0, "denied", started, exc)
            raise

        try:
            try:
                vector = await self._embedder.embed_query(request.query)
            except TruncatedChunkError:
                raise QueryTooLong from None
            except (EmbedderUnavailable, EmbedderContractError):
                raise SearchUnavailable("embedder") from None

            try:
                async with self._session_factory() as session:
                    async with session.begin():
                        found = await scoped_search(
                            session,
                            scope,
                            vector,
                            request.k,
                            ef_search=self._ef_search,
                            mode=self._mode,
                        )
            except (SQLAlchemyError, OSError, TimeoutError):
                raise SearchUnavailable("database") from None
        except (QueryTooLong, SearchUnavailable) as exc:
            self._log(role, request.k, 0, "failed", started, exc)
            raise

        hits = [
            SearchHit(
                text=row.text,
                score=1.0 - row.distance,
                ordinal=row.ordinal,
                citation=Citation(
                    document_id=row.document_id, title=row.title, page=row.page, section=row.section
                ),
            )
            for row in found.rows
        ]
        abstain = not hits or hits[0].score < self._abstain_threshold
        self._log(role, request.k, len(hits), "served", started, None, mode=found.mode)
        return SearchResponse(results=hits, abstain=abstain)

    def _log(
        self,
        role: str,
        k: int,
        count: int,
        outcome: str,
        started: float,
        exc: BaseException | None,
        *,
        mode: str | None = None,
    ) -> None:
        fields: dict[str, Any] = {
            "role": role,
            "k": k,
            "count": count,
            "mode": mode or self._mode,
            "outcome": outcome,
            "duration_ms": round((time.monotonic() - started) * 1000, 1),
        }
        if exc is not None:
            fields["error"] = type(exc).__name__
        log.info("knowledge.search", **fields)


def build_search_service(settings: Any) -> SearchService:
    """The production composition: the search embedder client plus the knowledge_db session factory."""
    return SearchService(
        build_search_embedder_client(settings),
        get_session_factory(settings.database_url),
        mode=settings.search_mode,
        ef_search=settings.hnsw_ef_search,
        abstain_threshold=settings.abstain_threshold,
    )


__all__ = [
    "QueryEmbedder",
    "QueryTooLong",
    "SearchService",
    "SearchUnavailable",
    "build_search_service",
]
