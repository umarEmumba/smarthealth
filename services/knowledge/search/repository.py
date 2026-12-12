"""The one scoped search statement (Phase 6, RET-02, T-6-02, T-6-03, T-6-07).

Scope is enforced IN the statement that orders by vector distance: the audience predicate, the
clinic predicate and the `generations.status = 'active'` join sit in the same SELECT as
`ORDER BY embedding <=> query LIMIT k`. HNSW also indexes building and retired rows, so the
active-generation join is not optional, and a filter applied after the LIMIT would shrink or
empty the result.

Rules kept here: bound parameters only (nothing from a request enters the SQL text; the query
vector travels as a text parameter cast to `vector` in SQL, so no pgvector import is needed);
the HNSW settings are applied with `set_config(name, value, true)` inside the search
transaction, never a session-level SET, so a pooled connection never carries them forward; the
ORDER BY keeps the bare `c.embedding <=> ...` expression so the planner may use the index.

The caller opens the transaction (`async with session.begin()`) after the query is embedded.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import Boolean, Integer, Text, bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import TextClause

from services.knowledge.scope import SearchScope

ACTIVE_JOIN = "JOIN generations g ON g.id = c.generation_id AND g.status = 'active'"
"""Only chunks of an active generation are retrievable."""

SCOPE_PREDICATE = (
    "c.audience = ANY(:audiences) AND (:clinic_all OR c.clinic_id IS NULL OR c.clinic_id = :clinic_id)"
)
"""Role audiences, and either every clinic or network-wide rows plus one clinic."""

ITERATIVE_SCAN_MODE = "relaxed_order"
"""`hnsw.iterative_scan` for the ANN statement (A3). Tests set it to "off" to force a short result."""

EXACT_SETTINGS: tuple[tuple[str, str], ...] = (
    ("enable_indexscan", "off"),
    ("enable_bitmapscan", "off"),
)
"""Planner settings that turn the same statement into an exact scan (A4); transaction-local only."""

# `relaxed_order` may return rows slightly out of order, so the inner top-k is materialized
# (an optimization fence) and re-sorted outside. The inner ORDER BY stays the bare
# `c.embedding <=> CAST(:q AS vector)` expression so the planner can use the HNSW index
# (research Pitfall 7); the outer sort is by distance, then a stable (document_id, ordinal).
_SEARCH_SQL = (
    "WITH hits AS MATERIALIZED ("
    "SELECT c.id, c.document_id, c.ordinal, c.page, c.section, c.text, d.title, "
    "(c.embedding <=> CAST(:q AS vector)) AS distance "
    f"FROM chunks c {ACTIVE_JOIN} "
    "LEFT JOIN documents d ON d.source_kind = g.source_kind AND d.source_id = g.source_id "
    f"WHERE {SCOPE_PREDICATE} "
    "ORDER BY c.embedding <=> CAST(:q AS vector) "
    "LIMIT :k"
    ") SELECT * FROM hits ORDER BY distance, document_id, ordinal"
)

_SEARCH = text(_SEARCH_SQL).bindparams(
    bindparam("q", type_=Text),
    bindparam("audiences", type_=ARRAY(Text)),
    bindparam("clinic_all", type_=Boolean),
    bindparam("clinic_id", type_=PG_UUID(as_uuid=True)),
    bindparam("k", type_=Integer),
)

_SET_LOCAL = text("SELECT set_config(:name, :value, true)")


def search_statement() -> TextClause:
    """The production search statement (also what the EXPLAIN test runs)."""
    return _SEARCH


@dataclass(frozen=True, slots=True)
class ChunkRow:
    id: object
    document_id: str
    ordinal: str
    page: int | None
    section: str | None
    text: str
    title: str | None
    distance: float


@dataclass(frozen=True, slots=True)
class SearchRows:
    rows: list[ChunkRow]
    mode: str
    fallback_used: bool


def scope_params(scope: SearchScope) -> dict[str, object]:
    """The bound parameters `SCOPE_PREDICATE` expects."""
    return {
        "audiences": sorted(scope.audiences),
        "clinic_all": scope.clinic_all,
        "clinic_id": scope.clinic_id,
    }


def vector_literal(vector: Sequence[float]) -> str:
    """pgvector's text form: `[0.1,0.2,...]`, built from floats only."""
    return "[" + ",".join(repr(float(value)) for value in vector) + "]"


def search_params(scope: SearchScope, vector: Sequence[float], k: int) -> dict[str, object]:
    """The bound parameters `search_statement()` expects."""
    return {"q": vector_literal(vector), "k": int(k), **scope_params(scope)}


async def _set_local(session: AsyncSession, name: str, value: str) -> None:
    await session.execute(_SET_LOCAL, {"name": name, "value": value})


async def _run(session: AsyncSession, params: dict[str, object]) -> list[ChunkRow]:
    result = await session.execute(_SEARCH, params)
    return [
        ChunkRow(
            id=row.id,
            document_id=row.document_id,
            ordinal=row.ordinal,
            page=row.page,
            section=row.section,
            text=row.text,
            title=row.title,
            distance=float(row.distance),
        )
        for row in result
    ]


async def scoped_search(
    session: AsyncSession,
    scope: SearchScope,
    vector: Sequence[float],
    k: int,
    *,
    ef_search: int,
    mode: Literal["ann", "exact"],
    allow_fallback: bool = True,
) -> SearchRows:
    """Top-k chunks of active generations inside `scope`, nearest first.

    Must run inside a transaction: `set_config(..., true)` is transaction-local, so no setting
    outlives it on a pooled connection (T-6-17). `mode="exact"` disables index scans for the
    statement and runs it once. `mode="ann"` uses the HNSW index with iterative scans; when it
    returns fewer than `k` rows and `allow_fallback` is true, the identical statement re-runs
    in the same transaction as an exact scan (OD-1). If the exact scan is also short, fewer
    than `k` rows match and that answer is correct (A17).
    """
    params = search_params(scope, vector, k)
    if mode == "exact":
        for name, value in EXACT_SETTINGS:
            await _set_local(session, name, value)
        return SearchRows(rows=await _run(session, params), mode=mode, fallback_used=False)

    await _set_local(session, "hnsw.iterative_scan", ITERATIVE_SCAN_MODE)
    await _set_local(session, "hnsw.ef_search", str(int(ef_search)))
    rows = await _run(session, params)
    if allow_fallback and len(rows) < k:
        for name, value in EXACT_SETTINGS:
            await _set_local(session, name, value)
        return SearchRows(rows=await _run(session, params), mode=mode, fallback_used=True)
    return SearchRows(rows=rows, mode=mode, fallback_used=False)


__all__ = [
    "ACTIVE_JOIN",
    "EXACT_SETTINGS",
    "ITERATIVE_SCAN_MODE",
    "SCOPE_PREDICATE",
    "ChunkRow",
    "SearchRows",
    "scope_params",
    "scoped_search",
    "search_params",
    "search_statement",
]
