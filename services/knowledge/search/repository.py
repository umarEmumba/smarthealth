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

from services.knowledge.scope import SearchScope

ACTIVE_JOIN = "JOIN generations g ON g.id = c.generation_id AND g.status = 'active'"
"""Only chunks of an active generation are retrievable."""

SCOPE_PREDICATE = (
    "c.audience = ANY(:audiences) AND (:clinic_all OR c.clinic_id IS NULL OR c.clinic_id = :clinic_id)"
)
"""Role audiences, and either every clinic or network-wide rows plus one clinic."""

_SEARCH_SQL = (
    "SELECT c.id, c.document_id, c.ordinal, c.page, c.section, c.text, d.title, "
    "(c.embedding <=> CAST(:q AS vector)) AS distance "
    f"FROM chunks c {ACTIVE_JOIN} "
    "LEFT JOIN documents d ON d.source_kind = g.source_kind AND d.source_id = g.source_id "
    f"WHERE {SCOPE_PREDICATE} "
    "ORDER BY c.embedding <=> CAST(:q AS vector) "
    "LIMIT :k"
)

_SEARCH = text(_SEARCH_SQL).bindparams(
    bindparam("q", type_=Text),
    bindparam("audiences", type_=ARRAY(Text)),
    bindparam("clinic_all", type_=Boolean),
    bindparam("clinic_id", type_=PG_UUID(as_uuid=True)),
    bindparam("k", type_=Integer),
)

_SET_ITERATIVE_SCAN = text("SELECT set_config('hnsw.iterative_scan', 'relaxed_order', true)")
_SET_EF_SEARCH = text("SELECT set_config('hnsw.ef_search', :ef, true)")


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


async def scoped_search(
    session: AsyncSession,
    scope: SearchScope,
    vector: Sequence[float],
    k: int,
    *,
    ef_search: int,
    mode: Literal["ann", "exact"],
) -> SearchRows:
    """Top-k chunks of active generations inside `scope`, nearest first.

    Must run inside a transaction: `set_config(..., true)` is transaction-local. `mode` is
    recorded; the exact-scan path and the short-result fallback arrive in 06-05.
    """
    await session.execute(_SET_ITERATIVE_SCAN)
    await session.execute(_SET_EF_SEARCH, {"ef": str(int(ef_search))})
    result = await session.execute(
        _SEARCH, {"q": vector_literal(vector), "k": int(k), **scope_params(scope)}
    )
    rows = [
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
    return SearchRows(rows=rows, mode=mode, fallback_used=False)


__all__ = [
    "ACTIVE_JOIN",
    "SCOPE_PREDICATE",
    "ChunkRow",
    "SearchRows",
    "scope_params",
    "scoped_search",
]
