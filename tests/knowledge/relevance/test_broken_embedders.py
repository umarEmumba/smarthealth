"""RET-04 on the clean eval store: the corpus copy, live-table immutability, golden scoring.

Integration tests against the live `knowledge_db` (read-only on `public`); no skips: a missing
corpus makes the `live_eval_store` fixture fail with the ingest instruction.
"""

from __future__ import annotations

import hashlib
import json

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from services.knowledge.config import settings
from services.knowledge.corpus.manifest import load_manifest
from services.knowledge.evaluation.bar import BAR_PATH, load_relevance_bar
from services.knowledge.evaluation.runner import (
    ConstantEmbedder,
    GoldenPinMismatch,
    HashEmbedder,
    run_evaluation,
)
from services.knowledge.evaluation.store import CORPUS_CLINIC_SLUGS, EvalStore, eval_store, replace_embeddings

BAR = load_relevance_bar()
BAR_SHA = hashlib.sha256(BAR_PATH.read_bytes()).hexdigest()


async def _snapshot(table: str) -> tuple:
    engine = create_async_engine(settings.database_url, poolclass=NullPool, hide_parameters=True)
    try:
        async with engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        f"SELECT count(*), coalesce(sum(hashtext(id::text)::bigint), 0), "
                        f"coalesce(max(xmin::text::bigint), 0) FROM public.{table}"
                    )
                )
            ).one()
        return tuple(row)
    finally:
        await engine.dispose()


async def _schema_exists(schema: str) -> bool:
    engine = create_async_engine(settings.database_url, poolclass=NullPool, hide_parameters=True)
    try:
        async with engine.connect() as conn:
            return bool(
                (
                    await conn.execute(
                        text("SELECT count(*) FROM pg_namespace WHERE nspname = :n"), {"n": schema}
                    )
                ).scalar_one()
            )
    finally:
        await engine.dispose()


async def _run(store: EvalStore, golden, embedder, name: str, **kwargs):
    return await run_evaluation(
        store,
        golden,
        embedder,
        bar=BAR,
        bar_sha256=BAR_SHA,
        embedder_name=name,
        ef_search=settings.hnsw_ef_search,
        **kwargs,
    )


async def _control(store: EvalStore, golden, control, name: str) -> dict:
    await replace_embeddings(store, control.vector)
    return await _run(store, golden, control, name)


async def test_eval_store_copies_the_corpus_and_leaves_live_tables_untouched() -> None:
    before = {table: await _snapshot(table) for table in ("chunks", "generations", "documents")}
    manifest = load_manifest(settings.corpus_root)
    async with eval_store(
        settings.database_url, manifest=manifest, expected_model=settings.embedding_model
    ) as store:
        schema = store.schema
        assert schema.startswith("eval_")
        async with store.engine.connect() as conn:
            documents = {
                row.source_id
                for row in await conn.execute(
                    text(
                        f'SELECT DISTINCT g.source_id FROM "{schema}".generations g '
                        f'JOIN "{schema}".chunks c ON c.generation_id = g.id '
                        "WHERE g.source_kind = 'document'"
                    )
                )
            }
            catalog_clinics = {
                row.clinic_id
                for row in await conn.execute(
                    text(
                        f'SELECT DISTINCT c.clinic_id FROM "{schema}".chunks c '
                        f'JOIN "{schema}".generations g ON g.id = c.generation_id '
                        "WHERE g.source_kind = 'catalog'"
                    )
                )
            }
        assert documents == {d.document_id for d in manifest.documents}
        assert len(documents) == 13
        assert store.catalog_chunks > 0
        assert catalog_clinics == {store.clinic_ids[slug] for slug in CORPUS_CLINIC_SLUGS}
        assert await _schema_exists(schema)
    after = {table: await _snapshot(table) for table in ("chunks", "generations", "documents")}
    assert after == before
    assert not await _schema_exists(schema)


async def test_hash_embedder_scores_all_golden_queries(live_eval_store: EvalStore, golden_set) -> None:
    report = await _control(live_eval_store, golden_set, HashEmbedder(), "hash")
    assert len(report["queries"]) == 43
    assert report["metrics"]["dense"]["overall"]["n"] == 36


async def test_hash_embedder_fails_the_bar(live_eval_store: EvalStore, golden_set) -> None:
    report = await _control(live_eval_store, golden_set, HashEmbedder(), "hash")
    assert report["verdict"]["passed"] is False
    floors = [f for f in report["verdict"]["failures"] if "below the floor" in f]
    assert len(floors) >= 2


async def test_constant_embedder_fails_the_bar(live_eval_store: EvalStore, golden_set) -> None:
    report = await _control(live_eval_store, golden_set, ConstantEmbedder(), "constant")
    assert report["verdict"]["passed"] is False
    floors = [f for f in report["verdict"]["failures"] if "below the floor" in f]
    assert len(floors) >= 2


async def test_baselines_and_diagnostics_are_reported_over_the_same_queries(
    live_eval_store: EvalStore, golden_set
) -> None:
    report = await _control(live_eval_store, golden_set, HashEmbedder(), "hash")
    for name in ("dense", "bm25", "random", "rrf", "exact"):
        assert report["metrics"][name]["overall"]["n"] == 36, name
    overlap = report["ann_vs_exact"]
    assert 0.0 <= overlap["overlap_at_10_min"] <= overlap["overlap_at_10_mean"] <= 1.0
    assert overlap["ann_short_results"] >= 0
    abstain = report["abstain"]
    assert [row["id"] for row in abstain["oos_top1"]] == [
        q.id for q in golden_set.queries if q.bucket == "out_of_scope"
    ]
    assert abstain["proposed"] is not None
    assert [point["threshold"] for point in abstain["sweep"]] == [0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6]
    assert set(report["queries"][0]) == {"id", "bucket", "role", "clinic", "ranks", "top1", "abstain"}
    assert set(report["queries"][0]["ranks"]) == {"dense", "bm25", "random", "rrf", "exact"}
    assert "live_diagnostic" not in report
    assert report["store"] == {
        "document_chunks": live_eval_store.document_chunks,
        "catalog_chunks": live_eval_store.catalog_chunks,
    }


async def test_report_carries_no_query_text(live_eval_store: EvalStore, golden_set) -> None:
    report = await _control(live_eval_store, golden_set, HashEmbedder(), "hash")
    payload = json.dumps(report)
    for query in golden_set.queries:
        assert query.query not in payload


async def test_golden_pin_is_checked_before_scoring(live_eval_store: EvalStore, golden_set) -> None:
    tampered = golden_set.model_copy(update={"corpus_manifest_sha256": "0" * 64})
    embedder = HashEmbedder()
    with pytest.raises(GoldenPinMismatch):
        await _run(live_eval_store, tampered, embedder, "hash")
    assert embedder.calls == 0


async def test_random_baseline_is_deterministic(live_eval_store: EvalStore, golden_set) -> None:
    embedder = HashEmbedder()
    await replace_embeddings(live_eval_store, embedder.vector)
    first = await _run(live_eval_store, golden_set, embedder, "hash")
    second = await _run(live_eval_store, golden_set, embedder, "hash")
    assert first["metrics"]["random"] == second["metrics"]["random"]
    assert [q["ranks"]["random"] for q in first["queries"]] == [q["ranks"]["random"] for q in second["queries"]]
