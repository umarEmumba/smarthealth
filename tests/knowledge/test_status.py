"""Knowledge service status API through the in-process gateway (plan 04-06;
KNW-02, D-10, D-13).

The harness mounts no embedder, so the embedder state is expected to be
`unreachable` here; the three-state mapping itself is pinned with a mock transport
in the probe tests further down.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import contextmanager

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy.exc import SQLAlchemyError

from services.knowledge.db import get_db
from services.knowledge.embedder_probe import probe_embedder
from tests.conftest import bootstrap_admin_and_login, harness_apps, service_base_url, unique_email

PASSWORD = "correct-horse-battery"
STATUS_KEYS = {"service", "database", "vector_extension", "embedder"}


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.integration
async def test_status_requires_authentication(client: AsyncClient) -> None:
    resp = await client.get("/api/knowledge/status")

    assert resp.status_code == 401


@pytest.mark.integration
async def test_status_rejects_a_service_token(client: AsyncClient) -> None:
    from services.identity.security.signing import create_service_token  # noqa: PLC0415

    token = create_service_token("knowledge", audience="organization")

    resp = await client.get("/api/knowledge/status", headers=_bearer(token))

    assert resp.status_code == 401


@pytest.mark.integration
async def test_admin_reads_the_status_body(client: AsyncClient) -> None:
    admin = await bootstrap_admin_and_login(client)

    resp = await client.get("/api/knowledge/status", headers=_bearer(admin["access_token"]))

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert set(body) == STATUS_KEYS
    assert body["service"] == "knowledge"
    assert body["database"] == "ok"
    assert body["vector_extension"] == "0.8.7"
    assert body["embedder"] in {"ok", "not_ready", "unreachable"}


@pytest.mark.integration
async def test_patient_token_reads_the_status(client: AsyncClient) -> None:
    registered = await client.post(
        "/api/auth/register", json={"email": unique_email("knowledge-patient"), "password": PASSWORD}
    )
    assert registered.status_code == 201, registered.text
    login = await client.post(
        "/api/auth/login", json={"email": registered.json()["email"], "password": PASSWORD}
    )
    assert login.status_code == 200, login.text

    resp = await client.get(
        "/api/knowledge/status", headers=_bearer(login.json()["access_token"])
    )

    assert resp.status_code == 200, resp.text
    assert set(resp.json()) == STATUS_KEYS


# --- readiness: GET /ready (unauthenticated, never routed by the gateway) ---------


class _Result:
    def __init__(self, value: str | None) -> None:
        self._value = value

    def scalar_one_or_none(self) -> str | None:
        return self._value


class _FakeSession:
    """Stands in for an AsyncSession: returns `version`, or raises `error`."""

    def __init__(self, version: str | None = None, error: BaseException | None = None) -> None:
        self._version = version
        self._error = error

    async def execute(self, _statement: object) -> _Result:
        if self._error is not None:
            raise self._error
        return _Result(self._version)


@contextmanager
def _override_db(session: _FakeSession) -> Iterator[None]:
    app = harness_apps()["knowledge"]

    async def _fake_db() -> AsyncIterator[_FakeSession]:
        yield session

    app.dependency_overrides[get_db] = _fake_db
    try:
        yield
    finally:
        app.dependency_overrides.pop(get_db, None)


def _ready_url() -> str:
    return f"{service_base_url('knowledge')}/ready"


@pytest.mark.integration
async def test_ready_answers_200_against_the_live_database(mesh: httpx.AsyncClient) -> None:
    resp = await mesh.get(_ready_url())

    assert resp.status_code == 200, resp.text
    assert resp.json() == {"status": "ready", "service": "knowledge"}


async def test_ready_is_503_when_the_vector_extension_row_is_absent(mesh: httpx.AsyncClient) -> None:
    with _override_db(_FakeSession(version=None)):
        resp = await mesh.get(_ready_url())

    assert resp.status_code == 503
    assert resp.json() == {"status": "not_ready", "service": "knowledge", "reason": "vector_missing"}


@pytest.mark.parametrize("error", [SQLAlchemyError("boom postgresql://u:secret@h/db"), OSError("refused")])
async def test_ready_is_503_without_leaking_when_the_database_fails(
    mesh: httpx.AsyncClient, error: BaseException
) -> None:
    with _override_db(_FakeSession(error=error)):
        resp = await mesh.get(_ready_url())

    assert resp.status_code == 503
    assert resp.json() == {
        "status": "not_ready",
        "service": "knowledge",
        "reason": "database_unreachable",
    }
    for leaked in ("secret", "postgresql", "refused", "boom", "0.8"):
        assert leaked not in resp.text


async def test_ready_is_not_reachable_through_the_gateway(client: AsyncClient) -> None:
    assert (await client.get("/ready")).status_code == 404
    assert (await client.get("/api/knowledge/ready")).status_code in {401, 404}


async def test_status_reports_database_unreachable_without_failing(client: AsyncClient) -> None:
    admin = await bootstrap_admin_and_login(client)

    with _override_db(_FakeSession(error=OSError("refused"))):
        resp = await client.get("/api/knowledge/status", headers=_bearer(admin["access_token"]))

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["database"] == "unreachable"
    assert body["vector_extension"] is None


# --- embedder probe mapping --------------------------------------------------------


def _probe_client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.parametrize(
    ("status_code", "expected"),
    [(200, "ok"), (503, "not_ready"), (500, "unreachable"), (404, "unreachable")],
)
async def test_probe_maps_the_status_code(status_code: int, expected: str) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(status_code)

    async with _probe_client(handler) as http:
        assert await probe_embedder(http, "http://embedder:8000", 1.0) == expected

    assert seen == ["http://embedder:8000/health"]


@pytest.mark.parametrize(
    "error",
    [httpx.ConnectError("refused"), httpx.ReadTimeout("slow"), httpx.ConnectTimeout("slow")],
)
async def test_probe_never_raises_on_transport_errors(error: httpx.HTTPError) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    async with _probe_client(handler) as http:
        assert await probe_embedder(http, "http://embedder:8000", 1.0) == "unreachable"


async def test_probe_passes_its_timeout_to_the_request() -> None:
    captured: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request.extensions["timeout"])
        return httpx.Response(200)

    async with _probe_client(handler) as http:
        await probe_embedder(http, "http://embedder:8000", 0.25)

    assert captured[0]["read"] == 0.25
