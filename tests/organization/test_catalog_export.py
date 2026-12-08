"""Organization's catalog exports for the knowledge service (KNW-04, D-14..D-16).

`GET /internal/catalog/clinics` and `/departments` are called here DIRECTLY over
the in-process mesh at Organization's internal base URL; the gateway has no route
to `/internal`. The live database holds many rows from earlier runs, so rows are
located with an integer-minus-one cursor (Postgres orders uuid by bytes, the same
order as the integer value) instead of walking the whole table.
"""

from __future__ import annotations

import uuid

import httpx
import pytest
from httpx import AsyncClient

from tests.conftest import bootstrap_admin_and_login, service_base_url
from tests.knowledge_client_helpers import knowledge_token

CLINIC_KEYS = {"id", "name", "timezone", "is_active"}


def _auth(tokens: dict) -> dict:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _internal(path: str) -> str:
    return f"{service_base_url('organization')}{path}"


def _just_before(identifier: str) -> str:
    """The uuid whose integer value is one below `identifier`'s."""
    return str(uuid.UUID(int=uuid.UUID(identifier).int - 1))


async def _create_clinic(client: AsyncClient, admin: dict, name: str, tz: str = "UTC") -> str:
    resp = await client.post(
        "/api/clinics", json={"name": name, "timezone": tz}, headers=_auth(admin)
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


@pytest.mark.integration
async def test_knowledge_token_reads_a_created_clinic(
    client: AsyncClient, mesh: httpx.AsyncClient
) -> None:
    admin = await bootstrap_admin_and_login(client)
    clinic_id = await _create_clinic(client, admin, "Export Tracer Clinic", "Asia/Karachi")
    token = await knowledge_token(mesh, "organization")

    resp = await mesh.get(
        _internal("/internal/catalog/clinics"),
        params={"limit": 1, "after": _just_before(clinic_id)},
        headers=_bearer(token),
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["items"]) == 1
    item = body["items"][0]
    assert set(item) == CLINIC_KEYS
    assert item == {
        "id": clinic_id,
        "name": "Export Tracer Clinic",
        "timezone": "Asia/Karachi",
        "is_active": True,
    }
    assert body["next_after"] is None or uuid.UUID(body["next_after"])
