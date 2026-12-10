"""Provider's availability-template export for the knowledge service (Phase 5, ING-04, D-20).

`GET /internal/catalog/availability-templates` is called DIRECTLY over the in-process mesh at
Provider's internal base URL; the gateway has no route to `/internal`. The live database holds
many rows from earlier runs, so rows are located with an integer-minus-one cursor (Postgres
orders uuid by bytes, the same order as the integer value) and a bounded walk instead of
reading the whole table.

Knowledge tokens are signed directly with Identity's key (as `test_catalog_export.py` does);
05-08 proves the minted-token path on the live stack.
"""

from __future__ import annotations

import re
import uuid
from datetime import date

import httpx
import pytest
from httpx import AsyncClient

from services.knowledge.records.renderers import render_catalog
from tests.conftest import bootstrap_admin_and_login, service_base_url
from tests.provider.test_catalog_export import (
    CALLERS,
    LAST_UUID,
    _auth,
    _create_provider,
    _department,
    _headers_for,
    _just_before,
    knowledge,
)
from tests.provider.test_internal_providers import _templates

TEMPLATES = "/internal/catalog/availability-templates"
TEMPLATE_KEYS = {
    "id",
    "provider_id",
    "day_of_week",
    "start_time",
    "end_time",
    "effective_from",
    "effective_to",
    "is_active",
}

pytestmark = pytest.mark.integration


def _provider_url(path: str) -> str:
    return f"{service_base_url('provider')}{path}"


async def _export(mesh: httpx.AsyncClient, headers: dict, **params: object) -> httpx.Response:
    return await mesh.get(_provider_url(TEMPLATES), params=params, headers=headers)


async def _add_template(
    client: AsyncClient, admin: dict, provider_id: str, day: int, start: str, end: str
) -> str:
    created = await client.post(
        f"/api/providers/{provider_id}/availability",
        json={
            "day_of_week": day,
            "start_time": start,
            "end_time": end,
            "slot_duration_minutes": 20,
            "effective_from": "2020-01-01",
        },
        headers=_auth(admin),
    )
    assert created.status_code == 201, created.text
    return created.json()["id"]


async def _walk_until(
    mesh: httpx.AsyncClient, url: str, headers: dict, wanted: set[str], **params: object
) -> list[dict]:
    """Items from `url`, walked from just below the smallest wanted id until every wanted id
    has been seen (or the export ends). Bounded by the rows above the smallest created id."""
    cursor: str | None = _just_before(min(wanted, key=lambda value: uuid.UUID(value).int))
    found: list[dict] = []
    while True:
        query: dict[str, object] = {"limit": 500, "after": cursor, **params}
        resp = await mesh.get(url, params=query, headers=headers)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        found.extend(body["items"])
        if wanted <= {item["id"] for item in found} or body["next_after"] is None:
            return found
        cursor = body["next_after"]


# --- tracer ------------------------------------------------------------------


async def test_knowledge_token_reads_templates_with_exactly_eight_keys(
    client: AsyncClient, mesh: httpx.AsyncClient
) -> None:
    admin = await bootstrap_admin_and_login(client)
    _clinic_id, department_id = await _department(client, admin, "Availability Tracer")
    provider_id = await _create_provider(client, admin, department_id, "Dr. Template Tracer", ["General"])
    template_id = await _add_template(client, admin, provider_id, 1, "08:30:00", "12:00:00")

    resp = await _export(mesh, knowledge("provider"), limit=1, after=_just_before(template_id))

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert set(body) == {"items", "next_after"}
    (item,) = body["items"]
    assert set(item) == TEMPLATE_KEYS
    assert "slot_duration_minutes" not in item and "department_id" not in item
    assert item == {
        "id": template_id,
        "provider_id": provider_id,
        "day_of_week": 1,
        "start_time": "08:30:00",
        "end_time": "12:00:00",
        "effective_from": "2020-01-01",
        "effective_to": None,
        "is_active": True,
    }


async def test_provider_record_renders_from_exported_rows(
    client: AsyncClient, mesh: httpx.AsyncClient
) -> None:
    admin = await bootstrap_admin_and_login(client)
    clinic = await client.post(
        "/api/clinics", json={"name": "Karachi Slice Clinic", "timezone": "Asia/Karachi"}, headers=_auth(admin)
    )
    assert clinic.status_code == 201, clinic.text
    clinic_id = clinic.json()["id"]
    department = await client.post(
        f"/api/clinics/{clinic_id}/departments", json={"name": "Slice Cardiology"}, headers=_auth(admin)
    )
    assert department.status_code == 201, department.text
    department_id = department.json()["id"]
    provider_id = await _create_provider(client, admin, department_id, "Dr. Slice Provider", ["Cardiology"])
    template_ids = {
        await _add_template(client, admin, provider_id, 0, "09:00:00", "13:00:00"),
        await _add_template(client, admin, provider_id, 0, "14:00:00", "17:00:00"),
        await _add_template(client, admin, provider_id, 3, "10:00:00", "12:00:00"),
    }

    organization = service_base_url("organization")
    clinics = await _walk_until(
        mesh, f"{organization}/internal/catalog/clinics", knowledge("organization"), {clinic_id}
    )
    departments = await _walk_until(
        mesh, f"{organization}/internal/catalog/departments", knowledge("organization"), {department_id}
    )
    providers = await _walk_until(
        mesh, _provider_url("/internal/catalog/providers"), knowledge("provider"), {provider_id}
    )
    templates = await _walk_until(mesh, _provider_url(TEMPLATES), knowledge("provider"), template_ids)

    def words(text: str) -> int:
        return len(text.split())

    render = render_catalog(
        [row for row in clinics if row["id"] == clinic_id],
        [row for row in departments if row["id"] == department_id],
        [row for row in providers if row["id"] == provider_id],
        [row for row in templates if row["id"] in template_ids],
        as_of=date.today(),
        fits=lambda _entity_type, part: words(part) <= 200,
        count_tokens=words,
    )

    assert render.failures == ()
    provider_records = [record for record in render.records if record.entity_type == "provider"]
    assert len(provider_records) == 1
    (record,) = provider_records
    assert record.entity_id == provider_id
    assert len(record.parts) == 1
    (part,) = record.parts
    for expected in (
        "Dr. Slice Provider",
        "Slice Cardiology",
        "Karachi Slice Clinic",
        "Cardiology",
        "Mondays 09:00 to 13:00 and 14:00 to 17:00",
        "Thursdays",
        "Asia/Karachi",
    ):
        assert expected in part
    assert "slot" not in part.lower()
    assert "booked" not in part.lower()
    assert not re.search(r"\d{4}-\d{2}-\d{2}", part)


# --- caller matrix (T-05-12, D-20) --------------------------------------------


@pytest.mark.parametrize(("caller", "expected"), CALLERS)
async def test_caller_matrix(
    client: AsyncClient, mesh: httpx.AsyncClient, caller: str, expected: int
) -> None:
    assert len(CALLERS) >= 9
    admin = await bootstrap_admin_and_login(client)
    clinic_id, _department_id = await _department(client, admin, "Availability Matrix")
    headers = await _headers_for(caller, client, admin, clinic_id)

    resp = await _export(mesh, headers, limit=1)

    assert resp.status_code == expected, resp.text


# --- limit and cursor boundaries (edge: boundary) ------------------------------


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


# --- keyset ordering (edge: ordering) ------------------------------------------


async def test_keyset_pages_are_ascending_and_the_cursor_is_the_last_id(
    client: AsyncClient, mesh: httpx.AsyncClient
) -> None:
    admin = await bootstrap_admin_and_login(client)
    _clinic_id, department_id = await _department(client, admin, "Availability Keyset")
    provider_id = await _create_provider(client, admin, department_id, "Dr. Template Keyset", ["General"])
    created = [
        await _add_template(client, admin, provider_id, day, "09:00:00", "12:00:00") for day in range(3)
    ]
    smallest = min(created, key=lambda value: uuid.UUID(value).int)
    headers = knowledge("provider")

    first = await _export(mesh, headers, limit=1, after=_just_before(smallest))
    body = first.json()
    assert first.status_code == 200
    assert [item["id"] for item in body["items"]] == [smallest]
    # A further row exists (the other two created templates), so a cursor is given.
    assert body["next_after"] == smallest

    second = await _export(mesh, headers, limit=3, after=body["next_after"])
    ids = [item["id"] for item in second.json()["items"]]
    assert ids and all(uuid.UUID(value).int > uuid.UUID(smallest).int for value in ids)
    assert ids == sorted(ids, key=lambda value: uuid.UUID(value).int)
    assert len(set(ids)) == len(ids)


async def test_last_page_has_a_null_cursor(mesh: httpx.AsyncClient) -> None:
    resp = await _export(mesh, knowledge("provider"), limit=500, after=LAST_UUID)

    assert resp.json()["next_after"] is None


# --- inactive templates (D-15 pattern) -------------------------------------------


async def test_inactive_template_is_filterable(
    client: AsyncClient, mesh: httpx.AsyncClient
) -> None:
    admin = await bootstrap_admin_and_login(client)
    _clinic_id, department_id = await _department(client, admin, "Availability Inactive")
    provider_id = await _create_provider(client, admin, department_id, "Dr. Template Retired", ["General"])
    active_id, inactive_id = await _templates(client, admin, provider_id)
    url = _provider_url(TEMPLATES)
    headers = knowledge("provider")
    wanted = {active_id, inactive_id}

    default = await _walk_until(mesh, url, headers, wanted)
    explicit = await _walk_until(mesh, url, headers, wanted, include_inactive="true")
    hidden = await _walk_until(mesh, url, headers, {active_id}, include_inactive="false")

    by_id = {item["id"]: item for item in default}
    assert by_id[active_id]["is_active"] is True
    assert by_id[inactive_id]["is_active"] is False
    assert {item["id"]: item for item in explicit}[inactive_id]["is_active"] is False
    assert inactive_id not in {item["id"] for item in hidden}
    assert active_id in {item["id"] for item in hidden}
    assert all(item["is_active"] for item in hidden)


# --- exposure --------------------------------------------------------------------


async def test_not_reachable_through_the_gateway(client: AsyncClient) -> None:
    admin = await bootstrap_admin_and_login(client)

    resp = await client.get(f"/api{TEMPLATES}", headers=_auth(admin))

    assert resp.status_code == 404


def test_excluded_from_openapi() -> None:
    from services.provider.app import app  # noqa: PLC0415

    assert not [path for path in app.openapi()["paths"] if path.startswith("/internal")]


def test_module_docstring_lists_the_route() -> None:
    from services.provider.api import internal  # noqa: PLC0415

    assert "/internal/catalog/availability-templates" in (internal.__doc__ or "")
    assert set(internal.AvailabilityTemplateExport.model_fields) == TEMPLATE_KEYS
