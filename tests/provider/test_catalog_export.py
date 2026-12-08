"""Provider's catalog export for the knowledge service (KNW-04, D-14..D-16).

`GET /internal/catalog/providers` is called here DIRECTLY over the in-process mesh at
Provider's internal base URL; the gateway has no route to `/internal`. The live
database holds many rows from earlier runs, so rows are located with an
integer-minus-one cursor (Postgres orders uuid by bytes, the same order as the
integer value) instead of walking the whole table.

Knowledge tokens are signed directly with Identity's key (as the existing Provider
tests do for `_service`); 04-08 proves the minted-token path on the live stack.
"""

from __future__ import annotations

import uuid

import httpx
import pytest
from httpx import AsyncClient

from tests.conftest import bootstrap_admin_and_login, service_base_url, unique_email
from tests.provider.test_internal_providers import AVAILABILITY_KEYS, _templates

PASSWORD = "correct-horse-battery"
PROVIDER_KEYS = {"id", "department_id", "full_name", "specialties", "is_active"}
PROVIDERS = "/internal/catalog/providers"
LAST_UUID = "ffffffff-ffff-ffff-ffff-ffffffffffff"

pytestmark = pytest.mark.integration


def _auth(tokens: dict) -> dict:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _internal(path: str) -> str:
    return f"{service_base_url('provider')}{path}"


def knowledge(audience: str) -> dict:
    """Authorization header for a knowledge service token, signed with Identity's key."""
    from services.identity.security.signing import create_service_token  # noqa: PLC0415

    return _bearer(create_service_token("knowledge", audience=audience))


def _just_before(identifier: str) -> str:
    """The uuid whose integer value is one below `identifier`'s."""
    return str(uuid.UUID(int=uuid.UUID(identifier).int - 1))


async def _department(client: AsyncClient, admin: dict, label: str) -> tuple[str, str]:
    """(clinic id, department id) of a fresh clinic and department."""
    clinic = await client.post(
        "/api/clinics", json={"name": f"{label} Clinic", "timezone": "UTC"}, headers=_auth(admin)
    )
    assert clinic.status_code == 201, clinic.text
    clinic_id = clinic.json()["id"]
    department = await client.post(
        f"/api/clinics/{clinic_id}/departments", json={"name": label}, headers=_auth(admin)
    )
    assert department.status_code == 201, department.text
    return clinic_id, department.json()["id"]


async def _create_provider(
    client: AsyncClient,
    admin: dict,
    department_id: str,
    name: str,
    specialties: list[str],
    user_id: str | None = None,
) -> str:
    payload: dict = {"department_id": department_id, "full_name": name, "specialties": specialties}
    if user_id is not None:
        payload["user_id"] = user_id
    created = await client.post("/api/providers", json=payload, headers=_auth(admin))
    assert created.status_code == 201, created.text
    return created.json()["id"]


async def _export(mesh: httpx.AsyncClient, headers: dict, **params: object) -> httpx.Response:
    return await mesh.get(_internal(PROVIDERS), params=params, headers=headers)


# --- tracer ------------------------------------------------------------------


async def test_knowledge_token_reads_a_provider_with_its_specialty_names(
    client: AsyncClient, mesh: httpx.AsyncClient
) -> None:
    admin = await bootstrap_admin_and_login(client)
    _clinic_id, department_id = await _department(client, admin, "Export Tracer")
    provider_id = await _create_provider(
        client, admin, department_id, "Dr. Export Tracer", ["Cardiology", "Allergy"]
    )

    resp = await _export(
        mesh, knowledge("provider"), limit=1, after=_just_before(provider_id)
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert set(body) == {"items", "next_after"}
    (item,) = body["items"]
    assert set(item) == PROVIDER_KEYS
    assert "user_id" not in item
    assert item == {
        "id": provider_id,
        "department_id": department_id,
        "full_name": "Dr. Export Tracer",
        "specialties": ["Allergy", "Cardiology"],
        "is_active": True,
    }
    assert body["next_after"] is None or uuid.UUID(body["next_after"])


# --- caller matrix (T-04-18, roadmap success criterion 4) ---------------------

# (caller id, expected status). 401: no token, wrong audience. 403: every other
# service and every user role (no user may call the export, admin included).
CALLERS = [
    ("no_token", 401),
    ("knowledge_organization_audience", 401),
    ("scheduling_service", 403),
    ("visit_service", 403),
    ("admin_user", 403),
    ("front_desk_user", 403),
    ("provider_user", 403),
    ("patient_user", 403),
    ("knowledge_provider", 200),
]


async def _account_tokens(
    client: AsyncClient, admin: dict, *, role: str, clinic_id: str | None = None
) -> dict:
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


async def _headers_for(caller: str, client: AsyncClient, admin: dict, clinic_id: str) -> dict:
    from services.identity.security.signing import create_service_token  # noqa: PLC0415

    if caller == "no_token":
        return {}
    if caller == "knowledge_organization_audience":
        return knowledge("organization")
    if caller == "knowledge_provider":
        return knowledge("provider")
    if caller.endswith("_service"):
        return _bearer(create_service_token(caller.removesuffix("_service"), audience="provider"))
    if caller == "admin_user":
        return _auth(admin)
    role = caller.removesuffix("_user")
    return _auth(
        await _account_tokens(
            client, admin, role=role, clinic_id=clinic_id if role in {"front_desk", "provider"} else None
        )
    )


@pytest.mark.parametrize(("caller", "expected"), CALLERS)
async def test_caller_matrix(
    client: AsyncClient, mesh: httpx.AsyncClient, caller: str, expected: int
) -> None:
    assert len(CALLERS) >= 9
    admin = await bootstrap_admin_and_login(client)
    clinic_id, _department_id = await _department(client, admin, "Matrix")
    headers = await _headers_for(caller, client, admin, clinic_id)

    resp = await _export(mesh, headers, limit=1)

    assert resp.status_code == expected, resp.text


# --- allow-list and account link (T-04-19) -----------------------------------


async def test_linked_provider_never_exposes_the_account_link(
    client: AsyncClient, mesh: httpx.AsyncClient
) -> None:
    admin = await bootstrap_admin_and_login(client)
    clinic_id, department_id = await _department(client, admin, "Linked Export")
    account = await client.post(
        "/api/auth/admin/users",
        json={
            "email": unique_email("provider"),
            "password": PASSWORD,
            "role": "provider",
            "clinic_id": clinic_id,
        },
        headers=_auth(admin),
    )
    assert account.status_code == 201, account.text
    user_id = account.json()["id"]
    provider_id = await _create_provider(
        client, admin, department_id, "Dr. Linked Export", ["General"], user_id=user_id
    )

    resp = await _export(mesh, knowledge("provider"), limit=1, after=_just_before(provider_id))

    assert resp.status_code == 200, resp.text
    (item,) = resp.json()["items"]
    assert item["id"] == provider_id
    assert set(item) == PROVIDER_KEYS
    assert user_id not in resp.text


# --- availability widening (D-14) --------------------------------------------


async def test_availability_admits_exactly_admin_scheduling_and_knowledge(
    client: AsyncClient, mesh: httpx.AsyncClient
) -> None:
    from services.identity.security.signing import create_service_token  # noqa: PLC0415

    admin = await bootstrap_admin_and_login(client)
    _clinic_id, department_id = await _department(client, admin, "Availability Widening")
    provider_id = await _create_provider(client, admin, department_id, "Dr. Widened", ["General"])
    active_id, inactive_id = await _templates(client, admin, provider_id)
    path = _internal(f"/internal/providers/{provider_id}/availability")

    knowledge_resp = await mesh.get(path, headers=knowledge("provider"))
    scheduling_resp = await mesh.get(
        path, headers=_bearer(create_service_token("scheduling", audience="provider"))
    )
    visit_resp = await mesh.get(
        path, headers=_bearer(create_service_token("visit", audience="provider"))
    )
    admin_resp = await mesh.get(path, headers=_auth(admin))
    wrong_audience = await mesh.get(path, headers=knowledge("organization"))
    anonymous = await mesh.get(path)

    assert knowledge_resp.status_code == 200, knowledge_resp.text
    items = knowledge_resp.json()
    assert items and all(set(item) == AVAILABILITY_KEYS for item in items)
    assert {item["id"] for item in items} == {active_id, inactive_id}
    assert scheduling_resp.status_code == 200
    assert scheduling_resp.json() == items
    assert admin_resp.status_code == 200
    assert visit_resp.status_code == 403
    assert wrong_audience.status_code == 401
    assert anonymous.status_code == 401


# --- inactive providers (D-15) -----------------------------------------------


async def test_deactivated_provider_is_reported_inactive_and_filterable(
    client: AsyncClient, mesh: httpx.AsyncClient
) -> None:
    admin = await bootstrap_admin_and_login(client)
    _clinic_id, department_id = await _department(client, admin, "Export Inactive")
    provider_id = await _create_provider(client, admin, department_id, "Dr. Retired", ["General"])
    done = await client.post(f"/api/providers/{provider_id}/deactivate", headers=_auth(admin))
    assert done.status_code == 200, done.text
    cursor = _just_before(provider_id)

    default = await _export(mesh, knowledge("provider"), limit=1, after=cursor)
    explicit = await _export(
        mesh, knowledge("provider"), limit=1, after=cursor, include_inactive="true"
    )
    hidden = await _export(
        mesh, knowledge("provider"), limit=5, after=cursor, include_inactive="false"
    )

    assert default.json()["items"][0]["id"] == provider_id
    assert default.json()["items"][0]["is_active"] is False
    assert explicit.json()["items"] == default.json()["items"]
    assert provider_id not in [item["id"] for item in hidden.json()["items"]]
    assert all(item["is_active"] for item in hidden.json()["items"])


# --- limit and cursor boundaries (edge: boundary) ----------------------------


async def test_limit_and_cursor_boundaries(mesh: httpx.AsyncClient) -> None:
    headers = knowledge("provider")

    assert (await _export(mesh, headers, limit=0)).status_code == 422
    assert (await _export(mesh, headers, limit=501)).status_code == 422
    assert (await _export(mesh, headers, limit="abc")).status_code == 422
    assert (await _export(mesh, headers, after="not-a-uuid")).status_code == 422

    one = await _export(mesh, headers, limit=1)
    assert one.status_code == 200 and len(one.json()["items"]) <= 1

    biggest = await _export(mesh, headers, limit=500)
    assert biggest.status_code == 200 and len(biggest.json()["items"]) <= 500

    past_the_end = await _export(mesh, headers, after=LAST_UUID)
    assert past_the_end.status_code == 200
    assert past_the_end.json() == {"items": [], "next_after": None}


# --- keyset ordering (edge: ordering) ----------------------------------------


async def test_keyset_pages_are_ascending_and_the_cursor_is_the_last_id(
    client: AsyncClient, mesh: httpx.AsyncClient
) -> None:
    admin = await bootstrap_admin_and_login(client)
    _clinic_id, department_id = await _department(client, admin, "Keyset")
    created = [
        await _create_provider(client, admin, department_id, f"Dr. Keyset {n}", ["General"])
        for n in range(3)
    ]
    smallest = min(created, key=lambda value: uuid.UUID(value).int)
    headers = knowledge("provider")

    first = await _export(mesh, headers, limit=1, after=_just_before(smallest))
    body = first.json()
    assert first.status_code == 200
    assert [item["id"] for item in body["items"]] == [smallest]
    # A further row exists (the other two created providers), so a cursor is given.
    assert body["next_after"] == smallest

    second = await _export(mesh, headers, limit=3, after=body["next_after"])
    ids = [item["id"] for item in second.json()["items"]]
    assert ids and all(uuid.UUID(value).int > uuid.UUID(smallest).int for value in ids)
    assert ids == sorted(ids, key=lambda value: uuid.UUID(value).int)
    assert len(set(ids)) == len(ids)


async def test_last_page_has_a_null_cursor(mesh: httpx.AsyncClient) -> None:
    resp = await _export(mesh, knowledge("provider"), limit=500, after=LAST_UUID)

    assert resp.json()["next_after"] is None


# --- exposure ----------------------------------------------------------------


async def test_catalog_export_is_not_reachable_through_the_gateway(client: AsyncClient) -> None:
    admin = await bootstrap_admin_and_login(client)

    resp = await client.get(PROVIDERS, headers=_auth(admin))

    assert resp.status_code == 404


def test_catalog_export_is_excluded_from_openapi() -> None:
    from services.provider.app import app  # noqa: PLC0415

    assert not [path for path in app.openapi()["paths"] if path.startswith("/internal")]


def test_module_docstring_records_the_owner_amendments() -> None:
    from services.provider.api import internal  # noqa: PLC0415

    doc = " ".join((internal.__doc__ or "").split())
    assert "description and type" in doc and "is_active" in doc  # D-14 amendment
    assert "wrong audience" in doc.lower() or "another audience" in doc.lower()  # D-16
    assert "401" in doc
