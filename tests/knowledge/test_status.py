"""Knowledge service status API through the in-process gateway (plan 04-06;
KNW-02, D-10, D-13).

The harness mounts no embedder, so the embedder state is expected to be
`unreachable` here; the three-state mapping itself is pinned with a mock transport
in the probe tests further down.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from tests.conftest import bootstrap_admin_and_login, unique_email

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
