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

from opentelemetry import trace
from opentelemetry.trace import Span, Status, StatusCode, Tracer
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
from services.knowledge.scope import Principal, ScopeDenied, SearchScope, resolve_scope
from services.knowledge.search import metrics
from services.knowledge.search.models import Citation, SearchHit, SearchRequest, SearchResponse
from services.knowledge.search.repository import SearchRows, scoped_search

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
        tracer: Tracer | None = None,
    ) -> None:
        self._tracer = tracer or trace.get_tracer("services.knowledge.search")
        self._embedder = embedder
        self._session_factory = session_factory
        self._mode = mode
        self._ef_search = ef_search
        self._abstain_threshold = abstain_threshold

    async def aclose(self) -> None:
        """Release the embedder's HTTP client when it has one (graceful shutdown, Phase 6 WR-04).

        The session factory is never touched: the pooled engines belong to libs.db and are released
        at process exit. An embedder without an `aclose` (the fakes in tests) is a no-op.
        """
        closer = getattr(self._embedder, "aclose", None)
        if closer is not None:
            await closer()

    def _span(self, name: str) -> Any:
        # Exception events would carry exception messages; failures are reported by class name only.
        return self._tracer.start_as_current_span(
            name, record_exception=False, set_status_on_exception=False
        )

    async def search(self, principal: Principal, request: SearchRequest) -> SearchResponse:
        started = time.monotonic()
        total_started = time.perf_counter()
        role = getattr(principal.role, "value", str(principal.role))
        role_label = role if role in metrics.ROLES else None
        stages: dict[str, float] = {}
        outcome: str | None = None
        failure: BaseException | None = None
        found: SearchRows | None = None
        count = 0

        with self._span("knowledge.search") as span:
            span.set_attribute("search.k", request.k)
            span.set_attribute("search.role", role_label or "unknown")
            try:
                try:
                    scope = resolve_scope(principal, request.clinic_id)
                except ScopeDenied as exc:
                    outcome, failure = "denied", exc
                    self._log(role, request.k, 0, "denied", started, exc)
                    raise

                try:
                    vector = await self._embed(request.query, stages)
                    found = await self._query(scope, vector, request.k, stages)
                except QueryTooLong as exc:
                    outcome, failure = "query_too_long", exc
                    self._log(role, request.k, 0, "failed", started, exc)
                    raise
                except SearchUnavailable as exc:
                    outcome, failure = "unavailable", exc
                    self._log(role, request.k, 0, "failed", started, exc)
                    raise

                hits = [
                    SearchHit(
                        text=row.text,
                        score=1.0 - row.distance,
                        ordinal=row.ordinal,
                        citation=Citation(
                            document_id=row.document_id,
                            title=row.title,
                            page=row.page,
                            section=row.section,
                        ),
                    )
                    for row in found.rows
                ]
                count = len(hits)
                outcome = "ok" if hits else "empty"
                abstain = not hits or hits[0].score < self._abstain_threshold
                self._log(role, request.k, count, "served", started, None, mode=found.mode)
                return SearchResponse(results=hits, abstain=abstain)
            except BaseException as exc:
                if failure is None:
                    failure = exc
                raise
            finally:
                stages["total"] = time.perf_counter() - total_started
                self._finish(span, role_label, outcome, failure, found, count, stages)

    async def _embed(self, query: str, stages: dict[str, float]) -> list[float]:
        started = time.perf_counter()
        with self._span("knowledge.search.embed") as span:
            try:
                return await self._embedder.embed_query(query)
            except TruncatedChunkError as exc:
                self._fail_span(span, exc)
                raise QueryTooLong from None
            except (EmbedderUnavailable, EmbedderContractError) as exc:
                self._fail_span(span, exc)
                raise SearchUnavailable("embedder") from None
            finally:
                stages["embed"] = time.perf_counter() - started

    async def _query(
        self, scope: SearchScope, vector: list[float], k: int, stages: dict[str, float]
    ) -> SearchRows:
        started = time.perf_counter()
        with self._span("knowledge.search.db") as span:
            span.set_attribute("search.k", k)
            span.set_attribute("search.mode", self._mode)
            try:
                async with self._session_factory() as session:
                    async with session.begin():
                        found = await scoped_search(
                            session, scope, vector, k, ef_search=self._ef_search, mode=self._mode
                        )
            except (SQLAlchemyError, OSError, TimeoutError) as exc:
                self._fail_span(span, exc)
                raise SearchUnavailable("database") from None
            finally:
                stages["db"] = time.perf_counter() - started
            span.set_attribute("search.result_count", len(found.rows))
            span.set_attribute("search.fallback", found.fallback_used)
            return found

    @staticmethod
    def _fail_span(span: Span, exc: BaseException) -> None:
        span.set_attribute("error.type", type(exc).__name__)
        span.set_status(Status(StatusCode.ERROR))

    def _finish(
        self,
        span: Span,
        role_label: str | None,
        outcome: str | None,
        failure: BaseException | None,
        found: SearchRows | None,
        count: int,
        stages: dict[str, float],
    ) -> None:
        """Metrics and the closing span attributes; the metric labels are constants and the role."""
        span.set_attribute("search.result_count", count)
        span.set_attribute("search.mode", found.mode if found is not None else self._mode)
        span.set_attribute("search.fallback", bool(found and found.fallback_used))
        if outcome is not None:
            span.set_attribute("search.outcome", outcome)
        if failure is not None:
            span.set_attribute("error.type", type(failure).__name__)
            span.set_status(Status(StatusCode.ERROR))
        if outcome is None:
            return  # an unexpected failure is not an outcome; the 500 is counted by the HTTP layer
        for stage, seconds in stages.items():
            metrics.observe_stage(stage, outcome, seconds)
        if role_label is not None:
            metrics.record_outcome(outcome, role_label)
        if found is not None:
            if found.fallback_used:
                metrics.SEARCH_FALLBACK.inc()
            if found.rows:
                metrics.SEARCH_TOP_SCORE.observe(1.0 - found.rows[0].distance)
        if outcome == "empty":
            metrics.SEARCH_EMPTY.inc()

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
