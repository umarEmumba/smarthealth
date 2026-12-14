"""Graceful shutdown of the assistant process (Phase 10, plan 10-05; Phase 6 review WR-04).

The embedder client and the search service gain an `aclose`; the app lifespan awaits it and the
provider's on shutdown. A failing closer is contained and logged by class name only (C-2).
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from services.knowledge.assistant import app as assistant_app
from services.knowledge.embedder_client import EmbedderClient
from services.knowledge.search.service import SearchService
from tests.knowledge.assistant.conftest import build_test_app

PLANTED = "planted-secret-marker-7731"


def _embedder_client() -> tuple[EmbedderClient, httpx.AsyncClient]:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={}))
    http = httpx.AsyncClient(transport=transport)
    return EmbedderClient("http://embedder:8000", http, expected_model="m"), http


class _Recorder:
    def __init__(self, name: str, *, fail: BaseException | None = None) -> None:
        self.name = name
        self.fail = fail
        self.closed = 0

    async def aclose(self) -> None:
        self.closed += 1
        if self.fail is not None:
            raise self.fail


class _LogRecorder:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def warning(self, event: str, **fields: Any) -> None:
        self.events.append((event, fields))

    info = error = exception = warning


def _search_service(embedder: Any) -> SearchService:
    return SearchService(embedder, lambda: None, mode="ann", ef_search=40, abstain_threshold=0.5)  # type: ignore[arg-type]


# --- EmbedderClient.aclose ---------------------------------------------------------------


async def test_the_embedder_client_closes_its_http_client_and_closing_twice_is_harmless() -> None:
    client, http = _embedder_client()
    assert not http.is_closed
    await client.aclose()
    assert http.is_closed
    await client.aclose()
    assert http.is_closed


# --- SearchService.aclose ----------------------------------------------------------------


async def test_the_search_service_closes_the_embedder_that_has_an_aclose() -> None:
    embedder = _Recorder("embedder")
    await _search_service(embedder).aclose()
    assert embedder.closed == 1


async def test_the_search_service_does_nothing_for_an_embedder_without_aclose() -> None:
    class Fake:
        async def embed_query(self, query: str) -> list[float]:  # pragma: no cover - never called
            raise AssertionError

    await _search_service(Fake()).aclose()


async def test_the_search_service_never_touches_the_session_factory() -> None:
    def factory() -> Any:
        raise AssertionError("aclose must not open or close sessions")

    service = SearchService(_Recorder("e"), factory, mode="ann", ef_search=40, abstain_threshold=0.5)  # type: ignore[arg-type]
    await service.aclose()


# --- lifespan ----------------------------------------------------------------------------


def _app_with(search: Any, provider: Any) -> Any:
    app = build_test_app(provider)
    app.state.search_service = search
    return app


async def test_leaving_the_lifespan_awaits_both_closers() -> None:
    search, provider = _Recorder("search"), _Recorder("provider")
    app = _app_with(search, provider)
    async with app.router.lifespan_context(app):
        assert (search.closed, provider.closed) == (0, 0), "nothing closes while serving"
    assert (search.closed, provider.closed) == (1, 1)


async def test_a_failing_closer_does_not_stop_the_other_nor_escape_and_only_the_class_is_logged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _LogRecorder()
    monkeypatch.setattr(assistant_app, "log", recorder)
    search = _Recorder("search", fail=RuntimeError(PLANTED))
    provider = _Recorder("provider")
    app = _app_with(search, provider)
    async with app.router.lifespan_context(app):
        pass
    assert (search.closed, provider.closed) == (1, 1)
    assert [event for event, _ in recorder.events] == ["assistant.shutdown.close_failed"]
    fields = recorder.events[0][1]
    assert fields == {"resource": "search_service", "error": "RuntimeError"}
    assert PLANTED not in repr(recorder.events)


async def test_a_failing_provider_closer_is_contained_too(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _LogRecorder()
    monkeypatch.setattr(assistant_app, "log", recorder)
    search = _Recorder("search")
    provider = _Recorder("provider", fail=ValueError(PLANTED))
    app = _app_with(search, provider)
    async with app.router.lifespan_context(app):
        pass
    assert (search.closed, provider.closed) == (1, 1)
    assert recorder.events == [
        ("assistant.shutdown.close_failed", {"resource": "llm_provider", "error": "ValueError"})
    ]


async def test_shutdown_succeeds_when_no_search_service_was_ever_built() -> None:
    provider = _Recorder("provider")
    app = build_test_app(provider)
    assert getattr(app.state, "search_service", None) is None
    async with app.router.lifespan_context(app):
        pass
    assert provider.closed == 1

