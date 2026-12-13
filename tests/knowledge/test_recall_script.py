"""scripts/hnsw_retired_recall.py: the research Q4 recall measurement is read only (07-03).

The script copies vectors into TEMP tables inside one transaction and rolls back. These tests
drive `measure` on a per-test schema and prove it leaves no permanent relation behind.
"""

from __future__ import annotations

import hashlib
import importlib.util
import math
import random
import re
import uuid
from pathlib import Path
from types import ModuleType

import pytest
from sqlalchemy import text

from tests.knowledge.conftest import KnowledgeTestDB

pytestmark = pytest.mark.integration

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "hnsw_retired_recall.py"
MODEL = "sentence-transformers/all-MiniLM-L6-v2"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("hnsw_retired_recall", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _unit(rng: random.Random) -> str:
    values = [rng.gauss(0, 1) for _ in range(384)]
    norm = math.sqrt(sum(v * v for v in values))
    return "[" + ",".join(f"{v / norm:.6f}" for v in values) + "]"


async def _seed(db: KnowledgeTestDB, kind: str, source: str, status: str, count: int, rng: random.Random) -> None:
    async with db.session_factory() as session, session.begin():
        generation = (
            await session.execute(
                text(
                    "INSERT INTO generations (source_kind, source_id, status, activated_at) "
                    "VALUES (:k, :s, :st, now()) RETURNING id"
                ),
                {"k": kind, "s": source, "st": status},
            )
        ).scalar_one()
        params = []
        for i in range(count):
            body = f"{source}-{status}-{i}"
            catalog = kind == "catalog"
            params.append(
                {
                    "g": generation,
                    "d": f"e-{uuid.uuid4().hex[:8]}",
                    "o": "record" if catalog else f"p1/{i}",
                    "p": None if catalog else 1,
                    "h": hashlib.sha256(body.encode()).hexdigest(),
                    "t": body,
                    "e": _unit(rng),
                    "m": MODEL,
                }
            )
        await session.execute(
            text(
                "INSERT INTO chunks (generation_id, document_id, ordinal, page, section, clinic_id, audience, model, "
                "dimension, chunker_version, content_hash, text, token_count, embedding) VALUES "
                "(:g, :d, :o, :p, 'S', NULL, 'public', :m, 384, 'c1', :h, :t, 2, CAST(:e AS vector))"
            ),
            params,
        )


async def _permanent_relations(db: KnowledgeTestDB) -> list[tuple]:
    async with db.engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT n.nspname, c.relname, c.relkind FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE c.relpersistence <> 't' AND n.nspname IN (:s, 'public') ORDER BY 1, 2"
            ),
            {"s": db.schema},
        )
        return [tuple(row) for row in rows]


async def test_recall_script_measures_on_temp_tables_only(knowledge_schema: KnowledgeTestDB) -> None:
    db = knowledge_schema
    rng = random.Random(7)
    for kind in ("catalog", "document"):
        await _seed(db, kind, f"{kind}-src", "active", 75, rng)
        await _seed(db, kind, f"{kind}-src", "retired", 75, rng)
    before = await _permanent_relations(db)
    rows_before = (await _count(db, "chunks"), await _count(db, "generations"))

    script = _load()
    async with db.engine.connect() as conn:
        result = await script.measure(conn, queries=20, k=10, seed=20261213, ef_search=40)

    assert (result["rows_all"], result["rows_active"]) == (300, 150)
    assert result["k"] == 10 and result["queries"] == 20
    for key in ("recall_all_rows", "recall_active_only"):
        assert 0.0 <= result[key] <= 1.0
    assert set(result["by_kind"]) == {"catalog", "document"}
    assert all(0.0 <= entry["recall_all_rows"] <= 1.0 for entry in result["by_kind"].values())
    assert await _permanent_relations(db) == before
    assert (await _count(db, "chunks"), await _count(db, "generations")) == rows_before


async def _count(db: KnowledgeTestDB, table: str) -> int:
    async with db.engine.connect() as conn:
        return (await conn.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one()


def test_the_script_source_has_no_write_statement_and_creates_two_temp_tables() -> None:
    source = SCRIPT.read_text()
    assert not re.findall(r"\b(INSERT|UPDATE|DELETE|DROP|TRUNCATE|ALTER)\b", source)
    assert source.count("CREATE TEMP TABLE") == 2
    assert "CREATE TABLE" not in source.replace("CREATE TEMP TABLE", "")
