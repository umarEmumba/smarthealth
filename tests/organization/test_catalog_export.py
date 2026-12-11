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
from tests.knowledge_client_helpers import knowledge_token, signed_service_token

PASSWORD = "correct-horse-battery"
CLINIC_KEYS = {"id", "name", "timezone", "is_active"}
DEPARTMENT_KEYS = {"id", "clinic_id", "name", "is_active"}
CLINICS = "/internal/catalog/clinics"
DEPARTMENTS = "/internal/catalog/departments"
LAST_UUID = "ffffffff-ffff-ffff-ffff-ffffffffffff"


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


# --- helpers for the rest of the contract ------------------------------------


async def _create_department(client: AsyncClient, admin: dict, clinic_id: str, name: str) -> str:
    resp = await client.post(
        f"/api/clinics/{clinic_id}/departments", json={"name": name}, headers=_auth(admin)
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _account_tokens(
    client: AsyncClient, admin: dict, *, role: str, clinic_id: str | None = None
) -> dict:
    from tests.conftest import unique_email  # noqa: PLC0415

    email = unique_email(role)
    if role == "patient":
        created = await client.post("/api/auth/register", json={"email": email, "password": PASSWORD})
    else:
        payload: dict = {"email": email, "password": PASSWORD, "role": role}
        if clinic_id is not None:
            payload["clinic_id"] = clinic_id
        created = await client.post("/api/auth/admin/users", json=payload, headers=_auth(admin))
    assert created.status_code == 201, created.text
    login = await client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert login.status_code == 200, login.text
    return login.json()


async def _export(mesh: httpx.AsyncClient, path: str, token: str, **params: object) -> httpx.Response:
    return await mesh.get(_internal(path), params=params, headers=_bearer(token))


# --- caller matrix (T-04-12, T-04-13, roadmap success criterion 4) -----------

# (caller id, expected status). 401: no token, wrong audience. 403: every other
# service and every user role (no user may call the export, admin included).
CALLERS = [
    ("no_token", 401),
    ("knowledge_provider_audience", 401),
    ("scheduling_service", 403),
    ("visit_service", 403),
    ("identity_service", 403),
    ("admin_user", 403),
    ("front_desk_user", 403),
    ("provider_user", 403),
    ("patient_user", 403),
    ("knowledge_organization", 200),
]


async def _headers_for(
    caller: str, client: AsyncClient, mesh: httpx.AsyncClient, admin: dict, clinic_id: str
) -> dict:
    if caller == "no_token":
        return {}
    if caller == "knowledge_provider_audience":
        return _bearer(await knowledge_token(mesh, "provider"))
    if caller == "knowledge_organization":
        return _bearer(await knowledge_token(mesh, "organization"))
    if caller.endswith("_service"):
        return _bearer(signed_service_token(caller.removesuffix("_service"), "organization"))
    if caller == "admin_user":
        return _auth(admin)
    role = caller.removesuffix("_user")
    return _auth(
        await _account_tokens(
            client, admin, role=role, clinic_id=clinic_id if role == "front_desk" else None
        )
    )


@pytest.mark.integration
@pytest.mark.parametrize("path", [CLINICS, DEPARTMENTS])
@pytest.mark.parametrize(("caller", "expected"), CALLERS)
async def test_caller_matrix(
    client: AsyncClient, mesh: httpx.AsyncClient, path: str, caller: str, expected: int
) -> None:
    assert len(CALLERS) >= 9
    admin = await bootstrap_admin_and_login(client)
    clinic_id = await _create_clinic(client, admin, "Matrix Clinic")
    headers = await _headers_for(caller, client, mesh, admin, clinic_id)

    resp = await mesh.get(_internal(path), params={"limit": 1}, headers=headers)

    assert resp.status_code == expected, resp.text


# --- department export, allow-list -------------------------------------------


@pytest.mark.integration
async def test_department_items_carry_exactly_the_allow_listed_keys(
    client: AsyncClient, mesh: httpx.AsyncClient
) -> None:
    admin = await bootstrap_admin_and_login(client)
    clinic_id = await _create_clinic(client, admin, "Dept Export Clinic")
    department_id = await _create_department(client, admin, clinic_id, "Cardiology")
    token = await knowledge_token(mesh, "organization")

    resp = await _export(
        mesh, DEPARTMENTS, token, limit=1, after=_just_before(department_id)
    )

    assert resp.status_code == 200, resp.text
    (item,) = resp.json()["items"]
    assert set(item) == DEPARTMENT_KEYS
    assert item == {
        "id": department_id,
        "clinic_id": clinic_id,
        "name": "Cardiology",
        "is_active": True,
    }


@pytest.mark.integration
async def test_page_envelope_has_exactly_items_and_next_after(
    client: AsyncClient, mesh: httpx.AsyncClient
) -> None:
    token = await knowledge_token(mesh, "organization")

    for path in (CLINICS, DEPARTMENTS):
        resp = await _export(mesh, path, token, limit=1)
        assert resp.status_code == 200, resp.text
        assert set(resp.json()) == {"items", "next_after"}


# --- inactive rows (D-15) ----------------------------------------------------


@pytest.mark.integration
async def test_deactivated_clinic_is_reported_inactive_and_filterable(
    client: AsyncClient, mesh: httpx.AsyncClient
) -> None:
    admin = await bootstrap_admin_and_login(client)
    clinic_id = await _create_clinic(client, admin, "Export Inactive Clinic")
    done = await client.post(f"/api/clinics/{clinic_id}/deactivate", headers=_auth(admin))
    assert done.status_code == 200, done.text
    token = await knowledge_token(mesh, "organization")
    cursor = _just_before(clinic_id)

    default = await _export(mesh, CLINICS, token, limit=1, after=cursor)
    explicit = await _export(mesh, CLINICS, token, limit=1, after=cursor, include_inactive="true")
    hidden = await _export(mesh, CLINICS, token, limit=5, after=cursor, include_inactive="false")

    assert default.json()["items"][0]["id"] == clinic_id
    assert default.json()["items"][0]["is_active"] is False
    assert explicit.json()["items"] == default.json()["items"]
    assert clinic_id not in [item["id"] for item in hidden.json()["items"]]
    assert all(item["is_active"] for item in hidden.json()["items"])


@pytest.mark.integration
async def test_deactivated_department_is_reported_inactive_and_filterable(
    client: AsyncClient, mesh: httpx.AsyncClient
) -> None:
    admin = await bootstrap_admin_and_login(client)
    clinic_id = await _create_clinic(client, admin, "Export Inactive Dept Clinic")
    department_id = await _create_department(client, admin, clinic_id, "Retired")
    done = await client.post(
        f"/api/clinics/{clinic_id}/departments/{department_id}/deactivate", headers=_auth(admin)
    )
    assert done.status_code == 200, done.text
    token = await knowledge_token(mesh, "organization")
    cursor = _just_before(department_id)

    default = await _export(mesh, DEPARTMENTS, token, limit=1, after=cursor)
    hidden = await _export(
        mesh, DEPARTMENTS, token, limit=5, after=cursor, include_inactive="false"
    )

    assert default.json()["items"][0]["id"] == department_id
    assert default.json()["items"][0]["is_active"] is False
    assert department_id not in [item["id"] for item in hidden.json()["items"]]
    assert all(item["is_active"] for item in hidden.json()["items"])


# --- limit and cursor boundaries (edge: boundary) ----------------------------


@pytest.mark.integration
@pytest.mark.parametrize("path", [CLINICS, DEPARTMENTS])
async def test_limit_and_cursor_boundaries(mesh: httpx.AsyncClient, path: str) -> None:
    token = await knowledge_token(mesh, "organization")

    assert (await _export(mesh, path, token, limit=0)).status_code == 422
    assert (await _export(mesh, path, token, limit=501)).status_code == 422
    assert (await _export(mesh, path, token, limit="abc")).status_code == 422
    assert (await _export(mesh, path, token, after="not-a-uuid")).status_code == 422

    one = await _export(mesh, path, token, limit=1)
    assert one.status_code == 200 and len(one.json()["items"]) <= 1

    biggest = await _export(mesh, path, token, limit=500)
    assert biggest.status_code == 200 and len(biggest.json()["items"]) <= 500

    past_the_end = await _export(mesh, path, token, after=LAST_UUID)
    assert past_the_end.status_code == 200
    assert past_the_end.json() == {"items": [], "next_after": None}


# --- keyset ordering (edge: ordering) ----------------------------------------


@pytest.mark.integration
async def test_keyset_pages_are_ascending_and_the_cursor_is_the_last_id(
    client: AsyncClient, mesh: httpx.AsyncClient
) -> None:
    admin = await bootstrap_admin_and_login(client)
    created = [await _create_clinic(client, admin, f"Keyset Clinic {n}") for n in range(3)]
    smallest = min(created, key=lambda value: uuid.UUID(value).int)
    token = await knowledge_token(mesh, "organization")

    first = await _export(mesh, CLINICS, token, limit=1, after=_just_before(smallest))
    body = first.json()
    assert first.status_code == 200
    assert [item["id"] for item in body["items"]] == [smallest]
    # A further row exists (the other two created clinics), so a cursor is given.
    assert body["next_after"] == smallest

    second = await _export(mesh, CLINICS, token, limit=3, after=body["next_after"])
    ids = [item["id"] for item in second.json()["items"]]
    assert ids and all(uuid.UUID(value).int > uuid.UUID(smallest).int for value in ids)
    assert ids == sorted(ids, key=lambda value: uuid.UUID(value).int)
    assert len(set(ids)) == len(ids)


@pytest.mark.integration
async def test_last_page_has_a_null_cursor(client: AsyncClient, mesh: httpx.AsyncClient) -> None:
    token = await knowledge_token(mesh, "organization")

    # Walk from just below the largest possible id: one full page past the end.
    resp = await _export(mesh, CLINICS, token, limit=500, after=LAST_UUID)

    assert resp.json()["next_after"] is None


# --- exposure ----------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.parametrize("path", [CLINICS, DEPARTMENTS])
async def test_catalog_exports_are_not_reachable_through_the_gateway(
    client: AsyncClient, path: str
) -> None:
    admin = await bootstrap_admin_and_login(client)

    resp = await client.get(path, headers=_auth(admin))

    assert resp.status_code == 404


def test_catalog_exports_are_excluded_from_openapi() -> None:
    from services.organization.app import app  # noqa: PLC0415

    assert not [path for path in app.openapi()["paths"] if path.startswith("/internal")]


def test_module_docstring_records_the_owner_amendments() -> None:
    from services.organization.api import internal  # noqa: PLC0415

    doc = " ".join((internal.__doc__ or "").split())
    assert "description and type" in doc and "is_active" in doc  # D-14 amendment
    assert "wrong audience" in doc.lower() and "401" in doc  # D-16 amendment
