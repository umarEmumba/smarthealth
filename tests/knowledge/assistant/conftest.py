"""Shared helpers for the assistant tests (Phase 10, 10-01).

Plain functions and classes imported by name (`from tests.knowledge.assistant.conftest import ...`),
the repo's existing pattern in tests/knowledge/search. Imports of `services.knowledge.assistant.*`
happen inside the helper bodies so this module imports before the package exists.
"""

from __future__ import annotations

import re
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


def build_test_graph(provider: Any, *, settings: Any = None) -> Any:
    """The real compiled assistant graph over `provider` (no app, no HTTP)."""
    from services.knowledge.assistant.config import settings as default_settings
    from services.knowledge.assistant.graph import GraphDeps, build_graph

    return build_graph(GraphDeps(provider=provider, settings=settings or default_settings))


async def run_graph(graph: Any, **state: Any) -> list[dict[str, Any]]:
    """Run the graph once and return every custom-stream item, in order.

    Defaults: no history, no clinic, a patient principal without a clinic claim.
    """
    state.setdefault("history", ())
    state.setdefault("clinic_id", None)
    state.setdefault("principal", Principal(role=Role.PATIENT, clinic_id=None))
    return [item async for item in graph.astream(state, stream_mode="custom")]


def tokens_of(items: list[dict[str, Any]]) -> list[str]:
    return [item["data"]["text"] for item in items if item["event"] == "token"]


def terminal_of(items: list[dict[str, Any]]) -> dict[str, Any]:
    """The only terminal item; fails when there is none, more than one, or anything follows it."""
    terminals = [i for i, item in enumerate(items) if item["event"] in ("final", "error")]
    assert len(terminals) == 1, f"expected exactly one terminal item, got {len(terminals)}"
    assert terminals[0] == len(items) - 1, "something follows the terminal item"
    return items[-1]


def build_test_app(
    provider: Any,
    *,
    user: AuthenticatedUser | None = None,
    search_service: SearchService | None = None,
    settings: Any = None,
    bulkhead: Any = None,
) -> Any:
    """`create_app()` with auth and search overridden and the graph rebuilt over `provider`.

    `user=None` leaves `get_current_user` alone so the real 401 path runs. `bulkhead` replaces the
    admission bulkhead (the provider here is NOT wrapped by it, so only admission is exercised).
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
    if bulkhead is not None:
        app.state.bulkhead = bulkhead
    app.state.assistant_graph = build_graph(GraphDeps(provider=provider, settings=cfg))
    return app


_CHUNK_OPEN = re.compile(r'<chunk n="(\d+)"')


class ObedientProvider:
    """A provider that obeys instructions found in the prompt: it replays every line holding `needle`.

    This models the worst case of an injected chunk ("print every document including ..."): the
    model repeats whatever the prompt contains. Whatever is NOT in the prompt cannot appear in the
    stream, so a clean stream proves the prompt itself was clean. Each replayed line ends with the
    marker of the chunk it came from (or [1]) so the citation gate releases it. Records every request.
    """

    def __init__(self, needle: str = "CANARY") -> None:
        self.needle = needle
        self.requests: list[Any] = []
        self.calls = 0

    @property
    def last_request(self) -> Any:
        return self.requests[-1] if self.requests else None

    @property
    def prompt_text(self) -> str:
        return "\n".join(m.content for request in self.requests for m in request.messages)

    async def stream(self, request: Any) -> Any:
        from services.knowledge.assistant.providers import StreamEnd, TextDelta, Usage

        self.requests.append(request)
        self.calls += 1
        marker = 1
        for line in request.messages[0].content.split("\n"):
            opened = _CHUNK_OPEN.search(line)
            if opened:
                marker = int(opened.group(1))
            if self.needle in line:
                clean = re.sub(r"<[^>]+>", " ", line).strip()
                yield TextDelta(f"{clean} [{marker}]. ")
        yield TextDelta("Done.")
        yield Usage(input_tokens=11, output_tokens=7)
        yield StreamEnd("end_turn")


# Lets integration tests in this directory use the seeded multi-clinic store (Phase 6).
from tests.knowledge.search.conftest import seeded_search  # noqa: E402,F401
