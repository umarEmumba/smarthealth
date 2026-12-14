"""Shared helpers for the assistant tests (Phase 10, 10-01).

Plain functions and classes imported by name (`from tests.knowledge.assistant.conftest import ...`),
the repo's existing pattern in tests/knowledge/search. Imports of `services.knowledge.assistant.*`
happen inside the helper bodies so this module imports before the package exists.
"""

from __future__ import annotations

import uuid
from typing import Any

from libs.auth.current_user import AuthenticatedUser
from libs.auth.roles import Role
from services.knowledge.search.models import Citation, SearchHit, SearchRequest, SearchResponse
from services.knowledge.search.service import SearchService
from services.knowledge.scope import Principal


class _NoEmbedder:
    async def embed_query(self, query: str) -> list[float]:  # pragma: no cover - never called
        raise AssertionError("the stub search service never embeds")


def _no_session() -> Any:  # pragma: no cover - never called
    raise AssertionError("the stub search service never opens a session")


class StubSearchService(SearchService):
    """A SearchService that records `(principal, request)` and returns canned hits or raises."""

    def __init__(
        self,
        hits: list[SearchHit] | None = None,
        *,
        abstain: bool = False,
        raise_exc: BaseException | None = None,
    ) -> None:
        super().__init__(
            _NoEmbedder(),
            _no_session,
            mode="ann",
            ef_search=40,
            abstain_threshold=0.55,
        )
        self.hits = list(hits or [])
        self.abstain = abstain
        self.raise_exc = raise_exc
        self.calls: list[tuple[Principal, SearchRequest]] = []

    async def search(self, principal: Principal, request: SearchRequest) -> SearchResponse:
        self.calls.append((principal, request))
        if self.raise_exc is not None:
            raise self.raise_exc
        return SearchResponse(results=list(self.hits), abstain=self.abstain)


def make_user(role: Role | str = Role.PATIENT, clinic_id: str | None = None) -> AuthenticatedUser:
    return AuthenticatedUser(
        sub=str(uuid.uuid4()),
        role=Role(role),
        clinic_id=clinic_id,
        jti=str(uuid.uuid4()),
        raw_token="test-token-not-a-real-jwt",
    )


def make_hit(
    text: str = "Visiting hours are 9am to 5pm.",
    document_id: str = "doc-visiting-policy",
    ordinal: str = "clause-001",
    title: str | None = "Visiting Policy",
    page: int | None = 1,
    section: str | None = "Hours",
    score: float = 0.9,
) -> SearchHit:
    return SearchHit(
        text=text,
        score=score,
        ordinal=ordinal,
        citation=Citation(document_id=document_id, title=title, page=page, section=section),
    )


def build_test_app(
    provider: Any,
    *,
    user: AuthenticatedUser | None = None,
    search_service: SearchService | None = None,
    settings: Any = None,
) -> Any:
    """`create_app()` with auth and search overridden and the graph rebuilt over `provider`.

    `user=None` leaves `get_current_user` alone so the real 401 path runs.
    """
    from libs.auth.current_user import get_current_user
    from services.knowledge.assistant.app import create_app, get_search_service
    from services.knowledge.assistant.config import settings as default_settings
    from services.knowledge.assistant.graph import GraphDeps, build_graph

    cfg = settings or default_settings
    app = create_app()
    if user is not None:
        app.dependency_overrides[get_current_user] = lambda: user
    if search_service is not None:
        app.dependency_overrides[get_search_service] = lambda: search_service
        app.state.search_service = search_service
    app.state.llm_provider = provider
    app.state.assistant_graph = build_graph(GraphDeps(provider=provider, max_output_tokens=cfg.max_output_tokens))
    return app
