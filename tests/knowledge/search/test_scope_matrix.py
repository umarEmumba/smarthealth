"""RET-02 negative matrix through the in-process gateway (Phase 6, 06-04).

Every test here crosses the real stack: gateway, route, token verification, the pure scope
resolver, the injected query embedder, and the one scoped SQL statement against Postgres with
pgvector. The expected set comes from `expected_keys`, an oracle written from the amended OD-2
table with its own literal audience sets, so it never calls `resolve_scope` or imports the
production `ROLE_AUDIENCES` (a defect in either would otherwise be invisible).

The seed (see `conftest.py`) holds public, staff and admin rows against network-wide, clinic A
and clinic B, one catalog record, and a retired and a building generation. k=20 is used
throughout so every in-scope seeded row fits in one page.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from httpx import AsyncClient

from tests.knowledge.search.conftest import SeededSearch, SeedRow, token_for

FOREIGN_CLINIC_BODY = {"detail": "clinic not in scope"}

# Independent of services.knowledge.scope: written from the OD-2 table in the plan.
ORACLE_AUDIENCES: dict[str, frozenset[str]] = {
    "patient": frozenset({"public"}),
    "provider": frozenset({"public", "staff"}),
    "front_desk": frozenset({"public", "staff"}),
    "admin": frozenset({"public", "staff", "admin"}),
}

MALFORMED = "malformed"  # token_clinic marker: a clinic claim that is present but not a UUID
MALFORMED_CLAIM = "not-a-uuid"

Key = tuple[str, str]


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def expected_keys(
    rows: dict[str, SeedRow], role: str, token_clinic: str | None, requested: str | None
) -> set[Key] | None:
    """(document_id, ordinal) of every row the caller may see, or None when the call is denied.

    `token_clinic` is "A", "B", None (claim absent) or MALFORMED; `requested` is "A", "B" or None.
    """
    audiences = ORACLE_AUDIENCES[role]
    allowed_clinics: set[str | None] | None  # None means every clinic
    if role == "admin":
        # Admin ignores its own claim, even a malformed one.
        allowed_clinics = None if requested is None else {requested, None}
    elif token_clinic == MALFORMED:
        return None
    elif token_clinic is not None:
        if requested not in (None, token_clinic):
            return None
        allowed_clinics = {token_clinic, None}
    else:
        if requested is not None:
            return None
        allowed_clinics = None if role == "patient" else {None}

    return {
        (row.document_id, row.ordinal)
        for row in rows.values()
        if row.generation_status == "active"
        and row.audience in audiences
        and (allowed_clinics is None or row.clinic in allowed_clinics)
    }


def _clinic_uuid(search: SeededSearch, label: str | None) -> uuid.UUID | None:
    return {"A": search.clinic_a, "B": search.clinic_b, None: None}[label]


async def _search(
    client: AsyncClient,
    search: SeededSearch,
    role: str,
    token_clinic: str | None,
    requested: str | None = None,
    query: str | None = None,
) -> Any:
    claim: uuid.UUID | str | None
    claim = MALFORMED_CLAIM if token_clinic == MALFORMED else _clinic_uuid(search, token_clinic)
    body: dict[str, Any] = {"query": query or search.rows["public_a"].text, "k": 20}
    requested_id = _clinic_uuid(search, requested)
    if requested_id is not None:
        body["clinic_id"] = str(requested_id)
    return await client.post(
        "/api/knowledge/search", json=body, headers=_bearer(token_for(role, claim))
    )


def _returned_keys(resp: Any) -> set[Key]:
    assert resp.status_code == 200, resp.text
    results = resp.json()["results"]
    keys = {(hit["citation"]["document_id"], hit["ordinal"]) for hit in results}
    assert len(keys) == len(results), "a chunk was returned twice"
    return keys


@pytest.mark.integration
async def test_front_desk_at_clinic_a_sees_exactly_its_scope(
    client: AsyncClient, search_app: SeededSearch
) -> None:
    expected = expected_keys(search_app.rows, "front_desk", "A", None)
    assert expected, "oracle must not be empty or the test proves nothing"

    resp = await _search(client, search_app, "front_desk", "A")

    assert _returned_keys(resp) == expected
    texts = {hit["text"] for hit in resp.json()["results"]}
    assert not any(value.startswith(("RETIRED-", "BUILDING-")) for value in texts)


@pytest.mark.integration
async def test_front_desk_requesting_clinic_b_is_403_before_embedding(
    client: AsyncClient, search_app: SeededSearch
) -> None:
    calls_before = search_app.embedder.calls
    query = "a distinctive query string that must never be echoed"

    resp = await _search(client, search_app, "front_desk", "A", requested="B", query=query)

    assert resp.status_code == 403
    assert resp.json() == FOREIGN_CLINIC_BODY
    assert query not in resp.text
    assert search_app.embedder.calls == calls_before
