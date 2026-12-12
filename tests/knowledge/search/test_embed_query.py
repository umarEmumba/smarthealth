"""Query embedding contract and the production composition root (Phase 6, 06-01 Task 3).

Pure unit tests: `httpx.MockTransport`, no database. They pin `EmbedderClient.embed_query`
(one POST, mode `query`, validated reply, fixed-reason errors that never carry the query),
`build_search_embedder_client` (the search timeout), `build_search_service` (both factories
called) and `get_search_service` (built once, an existing service reused).
"""

from __future__ import annotations

import json
import types
import uuid
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from services.knowledge.api import search as search_api
from services.knowledge.embedder_client import (
    MAX_TEXT_CHARS,
    EmbedderClient,
    EmbedderContractError,
    EmbedderUnavailable,
    TruncatedChunkError,
    build_search_embedder_client,
)
from services.knowledge.search import service as service_module
from services.knowledge.search.service import SearchService, build_search_service

MODEL = "sentence-transformers/all-MiniLM-L6-v2"
CANARY = f"CANARY-QUERY-{uuid.uuid4().hex}"


def _reply(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": MODEL,
        "revision": "test",
        "dim": 384,
        "mode": "query",
        "vectors": [[0.5] * 384],
        "truncated": [False],
    }
    body.update(overrides)
    return body


class Recorder:
    def __init__(self, respond: Callable[[httpx.Request], httpx.Response]) -> None:
        self.requests: list[httpx.Request] = []
        self._respond = respond

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self._respond(request)

    def client(self) -> EmbedderClient:
        http = httpx.AsyncClient(transport=httpx.MockTransport(self))
        return EmbedderClient("http://embedder.test", http, expected_model=MODEL, timeout=2.0)


def _ok(body: dict[str, Any] | None = None) -> Recorder:
    return Recorder(lambda request: httpx.Response(200, json=body if body is not None else _reply()))


async def test_embed_query_sends_one_query_mode_post_and_returns_the_vector() -> None:
    recorder = _ok()

    vector = await recorder.client().embed_query(CANARY)

    assert len(recorder.requests) == 1
    request = recorder.requests[0]
    assert request.method == "POST"
    assert str(request.url) == "http://embedder.test/embed"
    assert json.loads(request.content) == {"mode": "query", "texts": [CANARY]}
    assert len(vector) == 384
    assert all(isinstance(value, float) for value in vector)


async def test_a_reply_echoing_document_mode_is_a_contract_error() -> None:
    with pytest.raises(EmbedderContractError):
        await _ok(_reply(mode="document")).client().embed_query(CANARY)


async def test_a_truncated_query_raises_truncated_chunk_error() -> None:
    with pytest.raises(TruncatedChunkError):
        await _ok(_reply(truncated=[True])).client().embed_query(CANARY)


@pytest.mark.parametrize("status", [500, 503, 429, 408])
async def test_a_server_error_status_is_unavailable(status: int) -> None:
    recorder = Recorder(lambda request: httpx.Response(status, json={"detail": CANARY}))

    with pytest.raises(EmbedderUnavailable):
        await recorder.client().embed_query(CANARY)


@pytest.mark.parametrize("error", [httpx.ConnectError("refused"), httpx.ReadTimeout("slow")])
async def test_a_transport_error_is_unavailable(error: httpx.HTTPError) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        raise error

    with pytest.raises(EmbedderUnavailable):
        await Recorder(respond).client().embed_query(CANARY)


@pytest.mark.parametrize("status", [413, 422, 404])
async def test_a_refused_request_is_a_contract_error(status: int) -> None:
    recorder = Recorder(lambda request: httpx.Response(status, json={"detail": CANARY}))

    with pytest.raises(EmbedderContractError):
        await recorder.client().embed_query(CANARY)


@pytest.mark.parametrize(
    "body",
    [_reply(dim=128), _reply(model="some/other-model"), _reply(vectors=[[0.5] * 10]), _reply(vectors=[])],
)
async def test_a_reply_with_the_wrong_shape_is_a_contract_error(body: dict[str, Any]) -> None:
    with pytest.raises(EmbedderContractError):
        await _ok(body).client().embed_query(CANARY)


@pytest.mark.parametrize("query", ["", "x" * (MAX_TEXT_CHARS + 1)])
async def test_an_empty_or_oversized_query_is_refused_before_sending(query: str) -> None:
    recorder = _ok()

    with pytest.raises(EmbedderContractError):
        await recorder.client().embed_query(query)

    assert recorder.requests == []


async def test_a_non_string_query_is_refused_before_sending() -> None:
    recorder = _ok()

    with pytest.raises(EmbedderContractError):
        await recorder.client().embed_query(None)  # type: ignore[arg-type]

    assert recorder.requests == []


async def test_no_exception_message_contains_the_query() -> None:
    cases: list[tuple[Recorder, type[Exception]]] = [
        (_ok(_reply(mode="document")), EmbedderContractError),
        (_ok(_reply(truncated=[True])), TruncatedChunkError),
        (Recorder(lambda r: httpx.Response(503, json={"detail": CANARY})), EmbedderUnavailable),
        (Recorder(lambda r: httpx.Response(422, json={"detail": CANARY})), EmbedderContractError),
        (_ok(_reply(dim=1)), EmbedderContractError),
    ]
    for recorder, expected in cases:
        with pytest.raises(expected) as caught:
            await recorder.client().embed_query(CANARY)
        assert CANARY not in str(caught.value)
        assert CANARY not in repr(caught.value)

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {CANARY}")

    with pytest.raises(EmbedderUnavailable) as caught:
        await Recorder(refuse).client().embed_query(CANARY)
    assert CANARY not in str(caught.value)


async def test_the_document_path_still_accepts_a_reply_that_does_not_echo_mode() -> None:
    body = _reply()
    del body["mode"]
    recorder = _ok(body)

    vectors = await recorder.client().embed_documents(["alpha"])

    assert len(vectors) == 1


def test_build_search_embedder_client_applies_the_search_timeout() -> None:
    config = types.SimpleNamespace(
        embedder_url="http://embedder.test",
        embedding_model=MODEL,
        search_embed_timeout_seconds=1.25,
    )

    client = build_search_embedder_client(config)

    assert client._timeout == httpx.Timeout(1.25)
    assert client._http.timeout == httpx.Timeout(1.25)


def test_build_search_service_composes_the_embedder_and_the_session_factory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = types.SimpleNamespace(
        database_url="postgresql+asyncpg://u:p@h/db",
        search_mode="exact",
        hnsw_ef_search=77,
        abstain_threshold=0.4,
    )
    factory_calls: list[str] = []
    embedder_calls: list[object] = []
    sentinel_factory = object()
    sentinel_embedder = object()

    def fake_factory(url: str) -> object:
        factory_calls.append(url)
        return sentinel_factory

    def fake_embedder(settings: object) -> object:
        embedder_calls.append(settings)
        return sentinel_embedder

    monkeypatch.setattr(service_module, "get_session_factory", fake_factory)
    monkeypatch.setattr(service_module, "build_search_embedder_client", fake_embedder)

    built = build_search_service(config)

    assert isinstance(built, SearchService)
    assert factory_calls == [config.database_url]
    assert embedder_calls == [config]


async def test_get_search_service_builds_once_and_reuses_it(monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[object] = []
    sentinel = object()

    def fake_build(settings: object) -> object:
        built.append(settings)
        return sentinel

    monkeypatch.setattr(search_api, "build_search_service", fake_build)
    request = types.SimpleNamespace(app=types.SimpleNamespace(state=types.SimpleNamespace()))

    first = await search_api.get_search_service(request)  # type: ignore[arg-type]
    second = await search_api.get_search_service(request)  # type: ignore[arg-type]

    assert first is sentinel and second is sentinel
    assert built == [search_api.settings]
    assert request.app.state.search_service is sentinel


async def test_get_search_service_returns_an_existing_service_without_building(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_build(settings: object) -> object:
        raise AssertionError("must not build when a service is already composed")

    monkeypatch.setattr(search_api, "build_search_service", fail_build)
    existing = object()
    request = types.SimpleNamespace(
        app=types.SimpleNamespace(state=types.SimpleNamespace(search_service=existing))
    )

    assert await search_api.get_search_service(request) is existing  # type: ignore[arg-type]
