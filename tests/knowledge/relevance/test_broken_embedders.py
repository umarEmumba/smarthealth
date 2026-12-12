"""RET-04 on the clean eval store: the corpus copy, live-table immutability, golden scoring.

Integration tests against the live `knowledge_db` (read-only on `public`); no skips: a missing
corpus makes the `live_eval_store` fixture fail with the ingest instruction.
"""

from __future__ import annotations

import hashlib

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
