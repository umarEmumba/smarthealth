"""Provider specialties: one stable order everywhere, and sorted get-or-create.

PPL-02/PPL-04 (gap 1 of the Phase 1 verification): POST, GET-by-id and PATCH return
a provider's specialties in the SAME order whatever order the request listed them in
(`Provider.specialties` is ordered by `Specialty.name`, and the re-select every write
returns reloads the collection from the database). WR-05: names are get-or-created in
one global sorted order so two transactions introducing the same new names in opposite
orders cannot deadlock on the unique index. All names are synthetic.
"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import configure_mappers

from services.provider.repository import provider_repo
from services.provider.repository.models import Provider, Specialty
from tests.provider.test_providers import (
    _auth_header,
    _create_clinic_and_department,
    _register_and_login,
    _specialty_rows,
)


async def test_specialties_for_inserts_deduplicated_names_in_sorted_order(monkeypatch) -> None:
    """Deterministic WR-05 gate: the order get_or_create_specialty is called in."""
    calls: list[str] = []

    async def recorder(db, name: str) -> Specialty:
        calls.append(name)
        return Specialty(name=name)

    monkeypatch.setattr(provider_repo, "get_or_create_specialty", recorder)

    result = await provider_repo._specialties_for(
        None, ["neurology", "cardiology", "neurology", "Zeta", "alpha"]
    )

    assert calls == ["Zeta", "alpha", "cardiology", "neurology"]
    assert [s.name for s in result] == ["Zeta", "alpha", "cardiology", "neurology"]


def test_provider_specialties_relationship_is_ordered_by_name() -> None:
    configure_mappers()
    order_by = Provider.specialties.property.order_by

    assert len(order_by) == 1
    assert order_by[0].key == "name"
    assert order_by[0].table.name == "specialties"


@pytest.mark.integration
async def test_post_get_and_patch_agree_on_specialty_order(client: AsyncClient) -> None:
    admin_tokens = await _register_and_login(client, role="admin")
    _clinic_id, department_id = await _create_clinic_and_department(
        client, admin_tokens, clinic_name="Specialty Order Clinic"
    )
    suffix = uuid.uuid4().hex[:10]
    # Reverse alphabetical and mixed case on purpose.
    requested = [f"zeta {suffix}", f"Mid {suffix}", f"alpha {suffix}"]

    created = await client.post(
        "/api/providers",
        json={"department_id": department_id, "full_name": "Dr. Order", "specialties": requested},
        headers=_auth_header(admin_tokens),
    )
    assert created.status_code == 201, created.text
    provider_id = created.json()["id"]

    fetched = await client.get(f"/api/providers/{provider_id}", headers=_auth_header(admin_tokens))
    assert fetched.status_code == 200, fetched.text
    assert created.json()["specialties"] == fetched.json()["specialties"]
    assert {s["name"] for s in fetched.json()["specialties"]} == set(requested)

    replacement = [f"yankee {suffix}", f"Bravo {suffix}", f"xray {suffix}", f"Charlie {suffix}"]
    patched = await client.patch(
        f"/api/providers/{provider_id}",
        json={"specialties": replacement},
        headers=_auth_header(admin_tokens),
    )
    assert patched.status_code == 200, patched.text
    refetched = await client.get(f"/api/providers/{provider_id}", headers=_auth_header(admin_tokens))
    assert refetched.status_code == 200, refetched.text
    assert patched.json()["specialties"] == refetched.json()["specialties"]
    assert {s["name"] for s in refetched.json()["specialties"]} == set(replacement)


@pytest.mark.integration
async def test_opposite_order_concurrent_creates_make_one_row_per_name(
    client: AsyncClient,
) -> None:
    admin_tokens = await _register_and_login(client, role="admin")
    _clinic_id, department_id = await _create_clinic_and_department(
        client, admin_tokens, clinic_name="Specialty Opposite Order Clinic"
    )
    suffix = uuid.uuid4().hex[:10]
    names = [f"Opp A {suffix}", f"Opp B {suffix}", f"Opp C {suffix}"]

    responses = await asyncio.gather(
        *[
            client.post(
                "/api/providers",
                json={
                    "department_id": department_id,
                    "full_name": f"Dr. Opposite {i}",
                    "specialties": names if i % 2 == 0 else list(reversed(names)),
                },
                headers=_auth_header(admin_tokens),
            )
            for i in range(8)
        ]
    )

    assert [r.status_code for r in responses] == [201] * 8, [r.text for r in responses]
    for name in names:
        assert await _specialty_rows(name) == 1
