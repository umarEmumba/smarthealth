"""Measure what retired chunk rows do to HNSW recall (Phase 7, plan 07-03, research Q4).

    python scripts/hnsw_retired_recall.py [--queries 80] [--k 10] [--seed 20261213] [--ef-search 40]

The method is research "Measurement 1": copy the chunk vectors into TEMP tables, build an HNSW
index with the production parameters (m 16, ef_construction 64, cosine) once over ALL rows
(the production shape, retired rows included) and once over ACTIVE rows only, run seeded
query-by-example vectors (half catalog, half document chunks) with hnsw.iterative_scan
relaxed_order and the index path forced, and score recall as the overlap with the exact
active-only top k.

Read only by construction: everything is written to TEMP tables inside one transaction that is
rolled back, the live tables are only selected from, and the script contains no write
statement against a table it did not create. Output is one JSON object on stdout with
numbers only (never a chunk text or id); logs go to stderr.

Exit codes: 0 measured, 1 the database was unreachable or the store holds no embedded rows.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import random
import sys
from collections.abc import Sequence
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

logger = logging.getLogger("hnsw_retired_recall")

DEFAULT_SEED = 20261213
KINDS = ("catalog", "document")

# Both copies carry only the id, the source kind and the vector: no chunk text is read.
_COPY_ALL = (
    "CREATE TEMP TABLE recall_all AS "
    "SELECT c.id, g.source_kind, (g.status = 'active') AS is_active, c.embedding "
    "FROM chunks c JOIN generations g ON g.id = c.generation_id WHERE c.embedding IS NOT NULL"
)
_COPY_ACTIVE = (
    "CREATE TEMP TABLE recall_active AS "
    "SELECT c.id, g.source_kind, c.embedding "
    "FROM chunks c JOIN generations g ON g.id = c.generation_id "
    "WHERE g.status = 'active' AND c.embedding IS NOT NULL"
)
_INDEX_ALL = (
    "CREATE INDEX recall_all_hnsw ON recall_all USING hnsw (embedding vector_cosine_ops) "
    "WITH (m = 16, ef_construction = 64)"
)
_INDEX_ACTIVE = (
    "CREATE INDEX recall_active_hnsw ON recall_active USING hnsw (embedding vector_cosine_ops) "
    "WITH (m = 16, ef_construction = 64)"
)

_EXACT = text(
    "SELECT id FROM recall_active ORDER BY embedding <=> CAST(:q AS vector) LIMIT :k"
)
_ANN_ALL = text(
    "SELECT id FROM recall_all WHERE is_active ORDER BY embedding <=> CAST(:q AS vector) LIMIT :k"
)
_ANN_ACTIVE = text("SELECT id FROM recall_active ORDER BY embedding <=> CAST(:q AS vector) LIMIT :k")


async def _setting(conn: AsyncConnection, name: str, value: str) -> None:
    await conn.execute(text("SELECT set_config(:n, :v, true)"), {"n": name, "v": value})


async def _ids(conn: AsyncConnection, statement: Any, query: str, k: int) -> set[Any]:
    return {row[0] for row in await conn.execute(statement, {"q": query, "k": k})}


def _mean(values: list[float]) -> float:
    return round(sum(values) / len(values), 4) if values else 0.0


async def measure(conn: AsyncConnection, *, queries: int, k: int, seed: int, ef_search: int) -> dict[str, Any]:
    """Run the measurement on `conn` (not in a transaction) and roll everything back."""
    transaction = await conn.begin()
    try:
        await conn.execute(text(_COPY_ALL))
        await conn.execute(text(_COPY_ACTIVE))
        rows_all = (await conn.execute(text("SELECT count(*) FROM recall_all"))).scalar_one()
        rows_active = (await conn.execute(text("SELECT count(*) FROM recall_active"))).scalar_one()
        if rows_active == 0:
            raise RuntimeError("the store has no active embedded rows to measure")
        await conn.execute(text(_INDEX_ALL))
        await conn.execute(text(_INDEX_ACTIVE))
        await conn.execute(text("ANALYZE recall_all"))
        await conn.execute(text("ANALYZE recall_active"))

        rng = random.Random(seed)
        sample: list[tuple[str, str]] = []
        for index, kind in enumerate(KINDS):
            want = queries // 2 + (queries % 2 if index == 0 else 0)
            candidates = [
                row[0]
                for row in await conn.execute(
                    text("SELECT embedding::text FROM recall_active WHERE source_kind = :kind ORDER BY id"),
                    {"kind": kind},
                )
            ]
            sample.extend((kind, vector) for vector in rng.sample(candidates, min(want, len(candidates))))

        exact: list[set[Any]] = []
        await _setting(conn, "enable_indexscan", "off")
        await _setting(conn, "enable_bitmapscan", "off")
        for _, vector in sample:
            exact.append(await _ids(conn, _EXACT, vector, k))

        await _setting(conn, "enable_indexscan", "on")
        await _setting(conn, "enable_bitmapscan", "on")
        await _setting(conn, "enable_seqscan", "off")
        await _setting(conn, "hnsw.iterative_scan", "relaxed_order")
        await _setting(conn, "hnsw.ef_search", str(ef_search))
        recalls: dict[str, dict[str, list[float]]] = {
            kind: {"all": [], "active": []} for kind in KINDS
        }
        for (kind, vector), truth in zip(sample, exact, strict=True):
            if not truth:
                continue
            got_all = await _ids(conn, _ANN_ALL, vector, k)
            got_active = await _ids(conn, _ANN_ACTIVE, vector, k)
            recalls[kind]["all"].append(len(got_all & truth) / len(truth))
            recalls[kind]["active"].append(len(got_active & truth) / len(truth))
    finally:
        await transaction.rollback()

    every_all = [value for kind in KINDS for value in recalls[kind]["all"]]
    every_active = [value for kind in KINDS for value in recalls[kind]["active"]]
    return {
        "rows_all": rows_all,
        "rows_active": rows_active,
        "queries": len(every_all),
        "k": k,
        "recall_all_rows": _mean(every_all),
        "recall_active_only": _mean(every_active),
        "by_kind": {
            kind: {
                "queries": len(recalls[kind]["all"]),
                "recall_all_rows": _mean(recalls[kind]["all"]),
                "recall_active_only": _mean(recalls[kind]["active"]),
            }
            for kind in KINDS
        },
    }


async def _run(args: argparse.Namespace) -> dict[str, Any]:
    from services.knowledge.config import settings  # noqa: PLC0415

    engine = create_async_engine(settings.database_url, poolclass=NullPool, hide_parameters=True)
    try:
        async with engine.connect() as conn:
            return await measure(
                conn, queries=args.queries, k=args.k, seed=args.seed, ef_search=args.ef_search
            )
    finally:
        await engine.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="HNSW recall with and without retired rows (TEMP tables only).")
    parser.add_argument("--queries", type=int, default=80)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--ef-search", type=int, default=40)
    args = parser.parse_args(argv)
    logging.basicConfig(stream=sys.stderr, level=logging.INFO)
    try:
        result = asyncio.run(_run(args))
    except Exception as exc:  # never echo row data
        logger.error("measurement failed: %s", type(exc).__name__)
        print(json.dumps({"status": "error", "error_type": type(exc).__name__}))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
