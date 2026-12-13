"""A deactivated catalog entity stops being searchable after one sync round (07-02, FRESH-01).

Absence is proven through the production scoped search statement (exact mode, admin scope, k equal
to the active chunk count), not at the chunk table: the Phase 5 test stops there, and what matters
is what a caller can retrieve.
"""

from __future__ import annotations

from typing import Any

import pytest

from services.knowledge.workflows.contracts import SyncInput
from tests.knowledge.ingest.conftest import FakeCatalog
from tests.knowledge.sync.conftest import SyncEnv, run_sync, search_all

pytestmark = pytest.mark.integration

CLINIC_NAME = "Cedar Ridge Clinic"
DEPARTMENT_NAME = "Audiology Studio"
PROVIDER_NAME = "Dr. Tamsin Reyes"


def add_family(catalog: FakeCatalog) -> tuple[str, str, str]:
    """A clinic with one department and one provider (plain names, one weekly window)."""
    clinic_id = catalog.add_clinic(CLINIC_NAME, "UTC", key="deactivation-clinic")
    department_id = catalog.add_department(clinic_id, DEPARTMENT_NAME, key="deactivation-department")
    provider_id = catalog.add_provider(department_id, PROVIDER_NAME, ["Audiology"], [(2, "09:00", "12:00")])
    return clinic_id, department_id, provider_id


def rows_of(rows: list[Any], *ids: str) -> list[Any]:
    return [row for row in rows if row.document_id in ids]


def row_for(rows: list[Any], document_id: str) -> Any:
    return next(row for row in rows if row.document_id == document_id)


async def test_deactivated_clinic_and_its_children_leave_search(sync_env: SyncEnv) -> None:
    catalog = sync_env.a.catalog
    clinic_id, department_id, provider_id = add_family(catalog)
    await run_sync(sync_env, SyncInput("full"))
    assert {row.document_id for row in rows_of(await search_all(sync_env), clinic_id, department_id, provider_id)} == {
        clinic_id,
        department_id,
        provider_id,
    }

    next(row for row in catalog.clinics if row["id"] == clinic_id)["is_active"] = False
    result = await run_sync(sync_env, SyncInput("full"))

    assert result.outcome == "ok"
    rows = await search_all(sync_env)
    assert rows_of(rows, clinic_id, department_id, provider_id) == []
    assert rows, "other clinics are still searchable"


async def test_deactivated_department_hides_its_providers(sync_env: SyncEnv) -> None:
    catalog = sync_env.a.catalog
    clinic_id, department_id, provider_id = add_family(catalog)
    await run_sync(sync_env, SyncInput("full"))
    before = await search_all(sync_env)
    assert {row.document_id for row in rows_of(before, clinic_id, department_id, provider_id)} == {
        clinic_id,
        department_id,
        provider_id,
    }
    assert DEPARTMENT_NAME in row_for(before, clinic_id).text

    next(row for row in catalog.departments if row["id"] == department_id)["is_active"] = False
    await run_sync(sync_env, SyncInput("full"))

    rows = await search_all(sync_env)
    assert rows_of(rows, department_id, provider_id) == []
    clinic_row = row_for(rows, clinic_id)  # the clinic itself stays searchable
    assert DEPARTMENT_NAME not in clinic_row.text and PROVIDER_NAME not in clinic_row.text


async def test_deactivated_provider_is_removed_from_its_department_and_clinic_records(sync_env: SyncEnv) -> None:
    catalog = sync_env.a.catalog
    clinic_id, department_id, provider_id = add_family(catalog)
    await run_sync(sync_env, SyncInput("full"))
    before = await search_all(sync_env)
    assert PROVIDER_NAME in row_for(before, department_id).text
    assert PROVIDER_NAME in row_for(before, clinic_id).text
    assert rows_of(before, provider_id)

    catalog.provider(provider_id)["is_active"] = False
    await run_sync(sync_env, SyncInput("full"))

    rows = await search_all(sync_env)
    assert rows_of(rows, provider_id) == []
    assert [row.document_id for row in rows if PROVIDER_NAME in row.text] == []
    assert {department_id, clinic_id} <= {row.document_id for row in rows}
