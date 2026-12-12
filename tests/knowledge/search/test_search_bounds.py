"""Search request bounds and failure mapping (Phase 6, 06-06; RET-05, RET-01 error-body half).

The gateway buffers whole bodies and has no cap of its own (v1.0 WR-11), so the knowledge
service refuses an oversized body itself, through the same middleware the embedder uses. Every
error body is fixed or limited to loc, msg and type: the query (a CANARY here) never comes back.
"""

from __future__ import annotations

import json
import uuid
from urllib.parse import urlsplit

import pytest
from httpx import AsyncClient
from sqlalchemy.exc import OperationalError

from services.knowledge.api.search import get_search_service
from services.knowledge.config import settings
from services.knowledge.embedder_client import (
    EmbedderContractError,
    EmbedderUnavailable,
    TruncatedChunkError,
)
from services.knowledge.search.service import SearchService
from tests.conftest import harness_apps
from tests.knowledge.search.conftest import SeededSearch, token_for


def _canary() -> str:
    return "CANARY-QUERY-" + uuid.uuid4().hex


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.integration
async def test_declared_oversize_body_is_413_through_the_gateway(
    client: AsyncClient, search_app: SeededSearch
) -> None:
    canary = _canary()
    prefix = json.dumps({"query": canary, "k": 3})[:-1]  # drop the closing brace
    padding = settings.search_max_body_bytes + 1 - len(prefix.encode()) - len(b', "pad": ""}')
    body = prefix + ', "pad": "' + "a" * padding + '"}'
    assert len(body.encode()) == settings.search_max_body_bytes + 1
    calls_before = search_app.embedder.calls

    resp = await client.post(
        "/api/knowledge/search",
        content=body.encode(),
        headers={**_bearer(token_for("patient", search_app.clinic_a)), "Content-Type": "application/json"},
    )

    assert resp.status_code == 413, resp.text
    assert resp.json() == {"detail": "request body too large"}
    assert canary not in resp.text
    assert search_app.embedder.calls == calls_before


def _search_url() -> str:
    return "/api/knowledge/search"


def _assert_error_shape(resp: object, canary: str) -> None:
    assert resp.status_code == 422, resp.text  # type: ignore[attr-defined]
    errors = resp.json()["detail"]  # type: ignore[attr-defined]
    assert errors
    for error in errors:
        assert set(error) == {"loc", "msg", "type"}, error
    assert canary not in resp.text  # type: ignore[attr-defined]


def test_chunked_body_past_the_cap_is_413() -> None:
    from fastapi.testclient import TestClient

    def chunks():
        yield b'{"query": "'
        for _ in range(settings.search_max_body_bytes // 65536 + 2):
            yield b"a" * 65536
        yield b'"}'

    client = TestClient(harness_apps()["knowledge"])
    resp = client.post(_search_url(), content=chunks(), headers={"Content-Type": "application/json"})

    assert resp.status_code == 413
    assert resp.json() == {"detail": "request body too large"}


@pytest.mark.integration
async def test_body_at_the_cap_is_not_413(client: AsyncClient, search_app: SeededSearch) -> None:
    target = search_app.rows["public_network"]
    resp = await client.post(
        _search_url(),
        json={"query": target.text, "k": 3},
        headers=_bearer(token_for("patient", search_app.clinic_a)),
    )

    assert resp.status_code == 200, resp.text


@pytest.mark.integration
async def test_overlong_query_is_422_without_echo(client: AsyncClient, search_app: SeededSearch) -> None:
    canary = _canary()
    query = (canary * (settings.search_query_max_chars // len(canary) + 2))[: settings.search_query_max_chars + 1]
    calls_before = search_app.embedder.calls

    resp = await client.post(
        _search_url(),
        json={"query": query, "k": 3},
        headers=_bearer(token_for("patient", search_app.clinic_a)),
    )

    _assert_error_shape(resp, canary)
    assert query[:40] not in resp.text
    assert search_app.embedder.calls == calls_before


@pytest.mark.integration
@pytest.mark.parametrize(
    "payload",
    [
        {"query": "   ", "k": 3},
        {"query": "{canary}", "k": 0},
        {"query": "{canary}", "k": "K_MAX_PLUS_ONE"},
        {"query": "{canary}", "k": 3, "unknown_field": "{canary}"},
        {"query": "{canary}", "k": 3, "clinic_id": "not-a-uuid-{canary}"},
    ],
    ids=["blank_query", "k_zero", "k_above_max", "extra_field", "bad_clinic_id"],
)
async def test_blank_query_k_bounds_extra_field_and_bad_clinic_are_422(
    client: AsyncClient, search_app: SeededSearch, payload: dict[str, object]
) -> None:
    canary = _canary()
    body = {
        key: (
            settings.search_k_max + 1
            if value == "K_MAX_PLUS_ONE"
            else value.replace("{canary}", canary)
            if isinstance(value, str)
            else value
        )
        for key, value in payload.items()
    }
    calls_before = search_app.embedder.calls

    resp = await client.post(
        _search_url(), json=body, headers=_bearer(token_for("patient", search_app.clinic_a))
    )

    _assert_error_shape(resp, canary)
    assert search_app.embedder.calls == calls_before


@pytest.mark.integration
@pytest.mark.parametrize(
    "failure",
    [
        EmbedderUnavailable("ConnectError"),
        EmbedderUnavailable("TimeoutException"),
        EmbedderUnavailable("server error", 503),
        EmbedderContractError("model mismatch"),
    ],
    ids=["unreachable", "timeout", "server_5xx", "contract_break"],
)
async def test_embedder_down_is_503_never_empty(
    client: AsyncClient, search_app: SeededSearch, failure: BaseException
) -> None:
    canary = _canary()
    search_app.embedder.fail_with = failure

    resp = await client.post(
        _search_url(),
        json={"query": canary, "k": 3},
        headers=_bearer(token_for("patient", search_app.clinic_a)),
    )

    assert resp.status_code == 503, resp.text
    assert resp.json() == {"detail": "search unavailable"}
    assert "retry-after" in resp.headers
    assert canary not in resp.text


@pytest.mark.integration
async def test_truncated_query_is_422_query_too_long(client: AsyncClient, search_app: SeededSearch) -> None:
    canary = _canary()
    search_app.embedder.fail_with = TruncatedChunkError(1)

    resp = await client.post(
        _search_url(),
        json={"query": canary, "k": 3},
        headers=_bearer(token_for("patient", search_app.clinic_a)),
    )

    _assert_error_shape(resp, canary)
    assert [error["type"] for error in resp.json()["detail"]] == ["query_too_long"]


@pytest.mark.integration
async def test_database_failure_is_503(client: AsyncClient, search_app: SeededSearch) -> None:
    canary = _canary()
    dsn_secret = urlsplit(settings.database_url)
    secrets = [part for part in (dsn_secret.hostname, dsn_secret.password) if part]

    class _BrokenSession:
        async def __aenter__(self) -> "_BrokenSession":
            raise OperationalError(
                "SELECT 1", {}, Exception(f"connection to {settings.database_url} failed")
            )

        async def __aexit__(self, *exc: object) -> None:
            return None

    broken = SearchService(
        search_app.embedder,
        lambda: _BrokenSession(),  # type: ignore[arg-type,return-value]
        mode=settings.search_mode,
        ef_search=settings.hnsw_ef_search,
        abstain_threshold=settings.abstain_threshold,
    )
    app = harness_apps()["knowledge"]
    app.dependency_overrides[get_search_service] = lambda: broken
    try:
        resp = await client.post(
            _search_url(),
            json={"query": canary, "k": 3},
            headers=_bearer(token_for("patient", search_app.clinic_a)),
        )
    finally:
        app.dependency_overrides[get_search_service] = lambda: search_app.service

    assert resp.status_code == 503, resp.text
    assert resp.json() == {"detail": "search unavailable"}
    assert "retry-after" in resp.headers
    assert canary not in resp.text
    for secret in secrets:
        assert secret not in resp.text
