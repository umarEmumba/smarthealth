"""Shared helpers for the assistant tests (Phase 10, 10-01).

Plain functions and classes imported by name (`from tests.knowledge.assistant.conftest import ...`),
the repo's existing pattern in tests/knowledge/search. Imports of `services.knowledge.assistant.*`
happen inside the helper bodies so this module imports before the package exists.
"""

from __future__ import annotations

import asyncio
import re
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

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


def make_user(
    role: Role | str = Role.PATIENT,
    clinic_id: str | None = None,
    raw_token: str = "test-token-not-a-real-jwt",
) -> AuthenticatedUser:
    return AuthenticatedUser(
        sub=str(uuid.uuid4()),
        role=Role(role),
        clinic_id=clinic_id,
        jti=str(uuid.uuid4()),
        raw_token=raw_token,
    )


# --- live reads (Phase 11, 11-01): a recording stand-in for Part A's read routes -----------------------------

CANNED_SUMMARY: dict[str, Any] = {
    "clinic_id": None,
    "from": "2026-12-08",
    "to": "2026-12-14",
    "total_patients": 120,
    "appointments_booked": 48,
    "completed_visits": 40,
    "cancellation_rate": 0.125,
    "average_wait_seconds": 540.0,
}


def make_slot(provider_id: str, start: datetime, minutes: int = 30, status: str = "available") -> dict[str, Any]:
    """A `SlotOut`-shaped dict with ISO UTC instants."""
    start_utc = start if start.tzinfo else start.replace(tzinfo=UTC)
    end_utc = start_utc + timedelta(minutes=minutes)
    return {
        "id": str(uuid.uuid4()),
        "provider_id": provider_id,
        "clinic_id": str(uuid.uuid4()),
        "department_id": str(uuid.uuid4()),
        "start_time": start_utc.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        "end_time": end_utc.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        "status": status,
    }


def make_provider_hit(
    provider_id: str,
    name: str,
    clinic: str = "Clinic A",
    score: float = 0.8,
) -> SearchHit:
    """A catalog provider chunk as retrieval returns it (section "provider", title the name)."""
    return make_hit(
        text=f"Provider: {name}, Cardiology department, {clinic}.",
        document_id=provider_id,
        ordinal="provider-001",
        title=name,
        page=None,
        section="provider",
        score=score,
    )


class RecordingTransport:
    """A stand-in for Part A's read routes that records every request it receives.

    `/api/slots` is answered from `slots` (provider-id keyed, filtered by the `provider_id` query value),
    `/api/analytics/summary` from `summary`, `/api/analytics/timeseries` from `series` (metric keyed).
    Any other path answers 404 and is recorded too. `status`, `raises` and `delay` are per-path knobs;
    `body` replaces a path's response content with raw bytes.
    """

    def __init__(
        self,
        *,
        slots: Mapping[str, list[dict[str, Any]]] | None = None,
        summary: dict[str, Any] | None = None,
        series: Mapping[str, list[dict[str, Any]]] | None = None,
    ) -> None:
        self.slots = dict(slots or {})
        self.summary = dict(summary if summary is not None else CANNED_SUMMARY)
        self.series = dict(series or {})
        self.requests: list[httpx.Request] = []
        self.status: dict[str, int] = {}
        self.raises: dict[str, BaseException] = {}
        self.delay: dict[str, float] = {}
        self.body: dict[str, bytes] = {}
        self.headers: dict[str, dict[str, str]] = {}
        self.timeouts: list[dict[str, Any]] = []

    async def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        self.timeouts.append(dict(request.extensions.get("timeout") or {}))
        path = request.url.path
        if path in self.delay:
            await asyncio.sleep(self.delay[path])
        if path in self.raises:
            raise self.raises[path]
        if path == "/api/slots":
            provider = request.url.params.get("provider_id", "")
            content: Any = self.slots.get(provider, [])
        elif path == "/api/analytics/summary":
            content = self.summary
        elif path == "/api/analytics/timeseries":
            content = self.series.get(request.url.params.get("metric", ""), [])
        else:
            return httpx.Response(404, json={"detail": "not found"})
        status = self.status.get(path, 200)
        headers = self.headers.get(path, {})
        if path in self.body:
            return httpx.Response(status, content=self.body[path], headers=headers)
        return httpx.Response(status, json=content, headers=headers)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self._handle))

    def paths(self) -> list[str]:
        return [request.url.path for request in self.requests]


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
    http_client: Any = None,
) -> Any:
    """`create_app()` with auth and search overridden and the graph rebuilt over `provider`.

    `http_client` is installed as `app.state.internal_http_client`, the seam the live reader uses.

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
    if http_client is not None:
        app.state.internal_http_client = http_client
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
