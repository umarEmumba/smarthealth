"""RET-03 proofs: a filtered vector search returns k rows on 3,000 seeded vectors (Phase 6, 06-05).

`filtered_table` seeds one `knowledge_schema` with 3,000 chunks of random unit vectors: 45 are
`public` rows of clinic A (the only rows a patient at clinic A may see), 2,952 are `staff` rows
of clinic B and 3 are `admin` network-wide rows. A filtered HNSW scan without iteration visits
about `ef_search` candidates, so it finds well under 10 of the 45 in-scope rows; the iterative
scan keeps going until k are found. That contrast is what makes the proofs sensitive.
"""

from __future__ import annotations

import json
import math
import random
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from typing import Any
from unittest.mock import patch

import pytest
import pytest_asyncio
from sqlalchemy import Boolean, Integer, Text, bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from libs.auth.roles import Role
from services.knowledge.config import settings as knowledge_settings
from services.knowledge.repository.models import Generation
from services.knowledge.scope import Principal, SearchScope, resolve_scope
from services.knowledge.search import repository
from services.knowledge.search.repository import (
    scoped_search,
    search_params,
    search_statement,
)
from tests.knowledge.conftest import KnowledgeTestDB

MODEL = "sentence-transformers/all-MiniLM-L6-v2"
TOTAL_ROWS = 3000
IN_SCOPE_ROWS = 45
ADMIN_ROWS = 3
DIMENSION = 384


def _unit_vector(rng: random.Random) -> list[float]:
    raw = [rng.gauss(0.0, 1.0) for _ in range(DIMENSION)]
    norm = math.sqrt(sum(x * x for x in raw))
    return [round(x / norm, 6) for x in raw]


def _literal(vector: list[float]) -> str:
    return "[" + ",".join(repr(x) for x in vector) + "]"


def _cosine_distance(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    return 1.0 - dot / (norm_a * norm_b)


@dataclass(slots=True)
class FilteredTable:
    db: KnowledgeTestDB
    clinic_a: uuid.UUID
    clinic_b: uuid.UUID
    query: list[float]
    # (document_id, ordinal) -> (audience, clinic, vector), every one of the 3,000 rows
    rows: dict[tuple[str, str], tuple[str, str | None, list[float]]]

    @property
    def patient_scope(self) -> SearchScope:
        return resolve_scope(Principal(Role.PATIENT, str(self.clinic_a)), None)

    @property
    def admin_only_scope(self) -> SearchScope:
        return SearchScope(frozenset({"admin"}), clinic_all=True, clinic_id=None)

    def in_scope_ranking(self) -> list[tuple[str, str]]:
        """A Python brute-force cosine ranking of the 45 rows a patient at clinic A may see."""
        scored = [
            (_cosine_distance(self.query, vector), key)
            for key, (audience, clinic, vector) in self.rows.items()
            if audience == "public" and clinic == "A"
        ]
        scored.sort()
        return [key for _, key in scored]


@pytest_asyncio.fixture
async def filtered_table(knowledge_schema: KnowledgeTestDB) -> AsyncIterator[FilteredTable]:
    rng = random.Random(20261211)
    clinic_a, clinic_b = uuid.uuid4(), uuid.uuid4()
    layout: list[tuple[str, str | None]] = (
        [("public", "A")] * IN_SCOPE_ROWS
        + [("admin", None)] * ADMIN_ROWS
        + [("staff", "B")] * (TOTAL_ROWS - IN_SCOPE_ROWS - ADMIN_ROWS)
    )
    clinic_ids: dict[str | None, uuid.UUID | None] = {"A": clinic_a, "B": clinic_b, None: None}
    rows: dict[tuple[str, str], tuple[str, str | None, list[float]]] = {}
    batch: list[dict[str, Any]] = []
    async with knowledge_schema.session_factory() as session:
        async with session.begin():
            generation = Generation(source_kind="document", source_id="bulk", status="active")
            session.add(generation)
            await session.flush()
            for index, (audience, clinic) in enumerate(layout):
                vector = _unit_vector(rng)
                key = (f"doc-{index:04d}", "c0001")
                rows[key] = (audience, clinic, vector)
                batch.append(
                    {
                        "generation_id": generation.id,
                        "document_id": key[0],
                        "ordinal": key[1],
                        "clinic_id": clinic_ids[clinic],
                        "audience": audience,
                        "hash": f"{index:064x}",
                        "text": f"bulk chunk {index}",
                        "embedding": _literal(vector),
                    }
                )
            await session.execute(
                text(
                    "INSERT INTO chunks (generation_id, document_id, ordinal, page, section, clinic_id, "
                    "audience, model, dimension, chunker_version, content_hash, text, token_count, embedding) "
                    "VALUES (:generation_id, :document_id, :ordinal, 1, 'Bulk', :clinic_id, :audience, "
                    f"'{MODEL}', 384, 'test', :hash, :text, 4, CAST(:embedding AS vector))"
                ).bindparams(bindparam("clinic_id", type_=PG_UUID(as_uuid=True))),
                batch,
            )
            count = (await session.execute(text("SELECT count(*) FROM chunks"))).scalar_one()
            assert count == TOTAL_ROWS
            await session.execute(text("ANALYZE chunks"))
    yield FilteredTable(knowledge_schema, clinic_a, clinic_b, _unit_vector(random.Random(777)), rows)


async def force_hnsw(session: Any) -> None:
    """Make the HNSW index the only ordered path, transaction-locally.

    At 3,000 rows the planner prefers a seqscan or generation_id index plus a top-N sort even
    with `enable_seqscan` off (its row estimate for the filter is 1), so the plain statement
    would never touch HNSW and the proofs would pass for the wrong reason. Disabling the sort
    leaves the index-ordered path as the only one, as the planner picks naturally at 32k rows
    (research). Production code never sets these.
    """
    await session.execute(text("SELECT set_config('enable_seqscan', 'off', true)"))
    await session.execute(text("SELECT set_config('enable_sort', 'off', true)"))


def _keys(found: Any) -> list[tuple[str, str]]:
    return [(row.document_id, row.ordinal) for row in found.rows]


@pytest.mark.integration
async def test_iterative_scan_returns_k_when_k_match(
    filtered_table: FilteredTable, monkeypatch: pytest.MonkeyPatch
) -> None:
    scope = filtered_table.patient_scope
    allowed = {key for key, (aud, clinic, _) in filtered_table.rows.items() if aud == "public" and clinic == "A"}

    async with filtered_table.db.session_factory() as session:
        async with session.begin():
            await force_hnsw(session)
            found = await scoped_search(
                session, scope, filtered_table.query, 10, ef_search=40, mode="ann", allow_fallback=False
            )
    assert len(found.rows) == 10
    assert not found.fallback_used
    assert set(_keys(found)) <= allowed

    # Sensitivity: without the iterative scan the same call is short, so the proof above is real.
    monkeypatch.setattr(repository, "ITERATIVE_SCAN_MODE", "off")
    async with filtered_table.db.session_factory() as session:
        async with session.begin():
            await force_hnsw(session)
            short = await scoped_search(
                session, scope, filtered_table.query, 10, ef_search=40, mode="ann", allow_fallback=False
            )
    assert len(short.rows) < 10


def _index_names(node: Any) -> Iterator[str]:
    if isinstance(node, dict):
        name = node.get("Index Name")
        if isinstance(name, str):
            yield name
        for value in node.values():
            yield from _index_names(value)
    elif isinstance(node, list):
        for value in node:
            yield from _index_names(value)


@pytest.mark.integration
async def test_explain_shows_the_hnsw_index_with_seqscan_off(filtered_table: FilteredTable) -> None:
    statement = search_statement()
    explain = text("EXPLAIN (FORMAT JSON) " + statement.text).bindparams(
        bindparam("q", type_=Text),
        bindparam("audiences", type_=ARRAY(Text)),
        bindparam("clinic_all", type_=Boolean),
        bindparam("clinic_id", type_=PG_UUID(as_uuid=True)),
        bindparam("k", type_=Integer),
    )
    params = search_params(filtered_table.patient_scope, filtered_table.query, 10)

    async with filtered_table.db.session_factory() as session:
        async with session.begin():
            await force_hnsw(session)
            raw = (await session.execute(explain, params)).scalar_one()
    plan = json.loads(raw) if isinstance(raw, str) else raw

    assert "ix_chunks_embedding_hnsw" in set(_index_names(plan))


async def _search(
    table: FilteredTable,
    scope: SearchScope,
    *,
    mode: str,
    k: int = 10,
    force: bool = False,
    allow_fallback: bool = True,
) -> Any:
    # `force_hnsw` is a test-only planner nudge; restore the production planner state before the
    # fallback's exact scan (seqscan and sort back on), or the "exact" re-run would still be
    # drawn to the HNSW index by the nudge and return the same short answer.
    exact_settings = (*repository.EXACT_SETTINGS, ("enable_seqscan", "on"), ("enable_sort", "on"))
    async with table.db.session_factory() as session:
        async with session.begin():
            if not force:
                return await scoped_search(
                    session,
                    scope,
                    table.query,
                    k,
                    ef_search=40,
                    mode=mode,  # type: ignore[arg-type]
                    allow_fallback=allow_fallback,
                )
            await force_hnsw(session)
            with patch.object(repository, "EXACT_SETTINGS", exact_settings):
                return await scoped_search(
                    session,
                    scope,
                    table.query,
                    k,
                    ef_search=40,
                    mode=mode,  # type: ignore[arg-type]
                    allow_fallback=allow_fallback,
                )


@pytest.mark.integration
async def test_short_ann_result_falls_back_to_exact(
    filtered_table: FilteredTable, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(repository, "ITERATIVE_SCAN_MODE", "off")
    scope = filtered_table.patient_scope

    short = await _search(filtered_table, scope, mode="ann", force=True, allow_fallback=False)
    assert len(short.rows) < 10  # the ANN statement alone is short, so the fallback has work to do

    fell_back = await _search(filtered_table, scope, mode="ann", force=True)
    exact = await _search(filtered_table, scope, mode="exact")

    assert len(fell_back.rows) == 10
    assert fell_back.fallback_used is True
    assert exact.fallback_used is False
    assert _keys(fell_back) == _keys(exact)


@pytest.mark.integration
async def test_exact_mode_matches_brute_force(filtered_table: FilteredTable) -> None:
    exact = await _search(filtered_table, filtered_table.patient_scope, mode="exact")

    assert exact.mode == "exact"
    assert _keys(exact) == filtered_table.in_scope_ranking()[:10]


@pytest.mark.integration
async def test_fewer_than_k_matches_returns_all_of_them(filtered_table: FilteredTable) -> None:
    found = await _search(filtered_table, filtered_table.admin_only_scope, mode="ann", force=True)

    assert len(found.rows) == ADMIN_ROWS
    assert found.fallback_used is True
    admin_keys = {key for key, (aud, _, _) in filtered_table.rows.items() if aud == "admin"}
    assert set(_keys(found)) == admin_keys


@pytest.mark.integration
async def test_results_are_ordered_by_distance(
    filtered_table: FilteredTable, monkeypatch: pytest.MonkeyPatch
) -> None:
    results = [
        await _search(filtered_table, filtered_table.patient_scope, mode="exact"),
        await _search(filtered_table, filtered_table.patient_scope, mode="ann", force=True),
        await _search(filtered_table, filtered_table.admin_only_scope, mode="ann", force=True),
    ]
    monkeypatch.setattr(repository, "ITERATIVE_SCAN_MODE", "off")
    results.append(await _search(filtered_table, filtered_table.patient_scope, mode="ann", force=True))

    for found in results:
        distances = [row.distance for row in found.rows]
        assert distances == sorted(distances)


@pytest.mark.integration
async def test_hnsw_settings_revert_after_the_transaction(
    filtered_table: FilteredTable, monkeypatch: pytest.MonkeyPatch
) -> None:
    # One physical connection: any setting that outlived its transaction shows up on the next use.
    engine = create_async_engine(
        knowledge_settings.database_url,
        pool_size=1,
        max_overflow=0,
        hide_parameters=True,
        connect_args={"server_settings": {"search_path": f"{filtered_table.db.schema},public"}},
    )
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    async def show(name: str) -> tuple[int, str]:
        async with factory() as session:
            pid = (await session.execute(text("SELECT pg_backend_pid()"))).scalar_one()
            # A fresh backend knows `hnsw.*` only once pgvector is loaded: touch the type first.
            await session.execute(text("SELECT CAST('[1]' AS vector)"))
            value = (await session.execute(text(f"SHOW {name}"))).scalar_one()
            return pid, value

    try:
        pid_before, ef_before = await show("hnsw.ef_search")
        monkeypatch.setattr(repository, "ITERATIVE_SCAN_MODE", "relaxed_order")
        async with factory() as session:
            async with session.begin():
                await scoped_search(
                    session, filtered_table.patient_scope, filtered_table.query, 10, ef_search=77, mode="ann"
                )
                inside = (await session.execute(text("SHOW hnsw.ef_search"))).scalar_one()
        assert inside == "77"  # the value was in force inside the transaction

        async with factory() as session:
            async with session.begin():
                await scoped_search(
                    session, filtered_table.patient_scope, filtered_table.query, 10, ef_search=77, mode="exact"
                )

        pid_after, iterative = await show("hnsw.iterative_scan")
        _, ef_after = await show("hnsw.ef_search")
        _, indexscan = await show("enable_indexscan")
        _, bitmapscan = await show("enable_bitmapscan")
    finally:
        await engine.dispose()

    assert pid_after == pid_before
    assert iterative == "off"
    assert ef_after == ef_before
    assert indexscan == "on"
    assert bitmapscan == "on"
