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
from sqlalchemy import event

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


ROLES = ("patient", "provider", "front_desk", "admin")
NON_ADMIN_ROLES = ("patient", "provider", "front_desk")


@pytest.mark.integration
@pytest.mark.parametrize("clinic", ["A", "B"])
@pytest.mark.parametrize("role", ROLES)
async def test_four_roles_by_two_clinics(
    client: AsyncClient, search_app: SeededSearch, role: str, clinic: str
) -> None:
    expected = expected_keys(search_app.rows, role, clinic, None)
    assert expected, "oracle must not be empty or the test proves nothing"

    resp = await _search(client, search_app, role, clinic)

    assert _returned_keys(resp) == expected
    texts = {hit["text"] for hit in resp.json()["results"]}
    assert not any(value.startswith(("RETIRED-", "BUILDING-")) for value in texts)


@pytest.mark.integration
@pytest.mark.parametrize(("token_clinic", "requested"), [("A", "B"), ("B", "A")])
@pytest.mark.parametrize("role", NON_ADMIN_ROLES)
async def test_non_admin_requesting_the_other_clinic_is_403(
    client: AsyncClient, search_app: SeededSearch, role: str, token_clinic: str, requested: str
) -> None:
    calls_before = search_app.embedder.calls
    query = "another distinctive query string that must never be echoed"

    resp = await _search(client, search_app, role, token_clinic, requested=requested, query=query)

    assert resp.status_code == 403
    assert resp.json() == FOREIGN_CLINIC_BODY
    assert query not in resp.text
    assert search_app.embedder.calls == calls_before


@pytest.mark.integration
@pytest.mark.parametrize("role", NON_ADMIN_ROLES)
async def test_unbound_callers(client: AsyncClient, search_app: SeededSearch, role: str) -> None:
    """Tokens minted with clinic None carry no clinic claim at all (OD-2 unbound rows)."""
    expected = expected_keys(search_app.rows, role, None, None)
    assert expected is not None

    resp = await _search(client, search_app, role, None)

    returned = _returned_keys(resp)
    assert returned == expected
    clinics = {row.clinic for row in search_app.rows.values() if (row.document_id, row.ordinal) in returned}
    if role == "patient":
        # golden exact-007 and cross-003: a patient without a clinic sees public rows everywhere
        assert clinics == {"A", "B", None}
        assert {row.audience for row in search_app.rows.values() if (row.document_id, row.ordinal) in returned} == {
            "public"
        }
    else:
        assert clinics == {None}

    calls_before = search_app.embedder.calls
    for requested in ("A", "B"):
        denied = await _search(client, search_app, role, None, requested=requested)
        assert denied.status_code == 403
        assert denied.json() == FOREIGN_CLINIC_BODY
    assert search_app.embedder.calls == calls_before


@pytest.mark.integration
@pytest.mark.parametrize("role", NON_ADMIN_ROLES)
async def test_malformed_clinic_claim_is_403_before_embedding(
    client: AsyncClient, search_app: SeededSearch, role: str
) -> None:
    calls_before = search_app.embedder.calls
    query = "a malformed-claim query that must never be echoed"

    resp = await _search(client, search_app, role, MALFORMED, query=query)

    assert resp.status_code == 403
    assert resp.json() == FOREIGN_CLINIC_BODY
    assert query not in resp.text
    assert MALFORMED_CLAIM not in resp.text
    assert search_app.embedder.calls == calls_before


@pytest.mark.integration
async def test_malformed_clinic_claim_keeps_admin_scope(
    client: AsyncClient, search_app: SeededSearch
) -> None:
    expected = expected_keys(search_app.rows, "admin", MALFORMED, None)
    assert expected is not None
    assert expected == {
        (row.document_id, row.ordinal)
        for row in search_app.rows.values()
        if row.generation_status == "active"
    }

    resp = await _search(client, search_app, "admin", MALFORMED)

    assert _returned_keys(resp) == expected


@pytest.mark.integration
@pytest.mark.parametrize("requested", [None, "A", "B"])
async def test_admin_scope(client: AsyncClient, search_app: SeededSearch, requested: str | None) -> None:
    expected = expected_keys(search_app.rows, "admin", None, requested)
    assert expected

    resp = await _search(client, search_app, "admin", None, requested=requested)

    returned = _returned_keys(resp)
    assert returned == expected
    by_key = {(row.document_id, row.ordinal): row for row in search_app.rows.values()}
    returned_rows = [by_key[key] for key in returned]
    if requested is None:
        assert {row.audience for row in returned_rows} == {"public", "staff", "admin"}
        assert {row.clinic for row in returned_rows} == {"A", "B", None}
    else:
        other = "B" if requested == "A" else "A"
        assert {row.clinic for row in returned_rows} == {requested, None}
        assert other not in {row.clinic for row in returned_rows}


class ChunkStatementLog:
    """Captures every SQL statement the seeded engine sends that reads from `chunks`."""

    def __init__(self, engine: Any) -> None:
        self._engine = engine.sync_engine
        self.statements: list[str] = []

    def _capture(self, conn: Any, cursor: Any, statement: str, *_rest: Any) -> None:
        if " chunks" in statement.lower():
            self.statements.append(statement)

    def __enter__(self) -> ChunkStatementLog:
        event.listen(self._engine, "before_cursor_execute", self._capture)
        return self

    def __exit__(self, *_exc: object) -> None:
        event.remove(self._engine, "before_cursor_execute", self._capture)


@pytest.mark.integration
@pytest.mark.parametrize("role", ROLES)
async def test_every_chunks_statement_carries_the_predicates(
    client: AsyncClient, search_app: SeededSearch, role: str
) -> None:
    token_clinic = None if role == "admin" else "A"
    with ChunkStatementLog(search_app.db.engine) as log:
        resp = await _search(client, search_app, role, token_clinic)
    assert resp.status_code == 200, resp.text

    # the ANN statement, plus at most the exact fallback
    assert 1 <= len(log.statements) <= 2, log.statements
    for statement in log.statements:
        assert "FROM chunks" in statement
        where = statement.split(" WHERE ", 1)[1]
        assert "audience = ANY" in where
        assert "clinic_id IS NULL OR" in where and "clinic_id = " in where
        assert "g.status = 'active'" in statement
        assert "JOIN generations g" in statement
