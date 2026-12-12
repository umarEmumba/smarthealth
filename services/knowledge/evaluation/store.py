"""The isolated clean evaluation store (Phase 6, RET-04, OD-1, A11, A23).

The live `knowledge_db` also holds a large rendered catalog and retired generations, so a
quality gate scored on it would measure the catalog, not the corpus the golden set was written
for. `eval_store` copies, with their stored embeddings, only what the golden set needs into a
throwaway schema `eval_<12 hex>`: the active chunks of the manifest documents plus the active
catalog chunks of the two corpus clinics.

Rules kept here (OD-1, T-6-30, T-6-33):

* the live `public` tables are only ever SELECTed from, always by an explicit `public.` prefix;
  every INSERT and UPDATE names the generated schema explicitly;
* the schema name is `eval_` plus hex produced by this module and is the one identifier that
  is interpolated into SQL; `replace_embeddings` refuses any other prefix; every value is a
  bound parameter;
* the schema is dropped with CASCADE in a `finally` block, on success and on failure;
* a precondition failure carries a fixed reason and the ingest CLI instruction, never row data.

The engine's `search_path` is `<schema>,public`: the unqualified table names the production
search statement uses resolve to the eval schema, and the `vector` type and operator classes
(installed in `public` by the db-init job) stay resolvable.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass

from sqlalchemy import Integer, Text, bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from services.knowledge.corpus.manifest import CorpusManifest
from services.knowledge.repository.models import Chunk, Generation, KnowledgeBase
from services.knowledge.repository.models import Document as DocumentRow
from services.knowledge.search.repository import vector_literal

CORPUS_CLINIC_SLUGS: tuple[str, str] = ("clinic-a", "clinic-b")
"""The two clinics of the Phase 5 corpus; their catalog rows are part of the eval store."""

SCHEMA_PREFIX = "eval_"
INGEST_INSTRUCTION = (
    "Run the ingest CLI first: docker compose -f infra/docker-compose.yml exec knowledge-worker "
    "python -m services.knowledge.ingest_cli"
)


class EvalStoreUnavailable(Exception):
    """The live store lacks the Phase 5 corpus. The message is fixed text plus the instruction."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(f"eval store unavailable: {reason}. {INGEST_INSTRUCTION}")


@dataclass(slots=True)
class EvalStore:
    schema: str
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    clinic_ids: dict[str, uuid.UUID]
    document_chunks: int
    catalog_chunks: int
    model: str


def _columns(model: type) -> str:
    return ", ".join(f'"{column.name}"' for column in model.__table__.columns)  # type: ignore[attr-defined]


_GENERATION_COLUMNS = _columns(Generation)
_DOCUMENT_COLUMNS = _columns(DocumentRow)
_CHUNK_COLUMNS = _columns(Chunk)
_CHUNK_COLUMNS_C = ", ".join(f'c."{column.name}"' for column in Chunk.__table__.columns)


async def _check_preconditions(
    engine: AsyncEngine, manifest: CorpusManifest, expected_model: str
) -> dict[str, uuid.UUID]:
    """Read-only checks on the public tables; returns slug -> clinic UUID or raises."""
    document_ids = [document.document_id for document in manifest.documents]
    stats = text(
        "SELECT d.source_id AS source_id, count(c.id) AS chunks, "
        "count(*) FILTER (WHERE c.id IS NOT NULL AND c.embedding IS NULL) AS missing, "
        "count(*) FILTER (WHERE c.id IS NOT NULL AND c.model <> :model) AS foreign_model "
        "FROM public.generations d LEFT JOIN public.chunks c ON c.generation_id = d.id "
        "WHERE d.status = 'active' AND d.source_kind = 'document' AND d.source_id = ANY(:ids) "
        "GROUP BY d.source_id"
    ).bindparams(bindparam("ids", type_=ARRAY(Text)), bindparam("model", type_=Text))
    clinics = text(
        "SELECT DISTINCT c.clinic_id AS clinic_id FROM public.chunks c "
        "JOIN public.generations g ON g.id = c.generation_id AND g.status = 'active' "
        "AND g.source_kind = 'document' "
        "WHERE g.source_id = ANY(:ids) AND c.clinic_id IS NOT NULL"
    ).bindparams(bindparam("ids", type_=ARRAY(Text)))

    async with engine.connect() as conn:
        found = {
            row.source_id: row
            for row in await conn.execute(stats, {"ids": document_ids, "model": expected_model})
        }
        if any(found.get(document_id) is None or found[document_id].chunks == 0 for document_id in document_ids):
            raise EvalStoreUnavailable("a manifest document has no active generation with chunks")
        if any(row.missing for row in found.values()):
            raise EvalStoreUnavailable("an active chunk has no embedding")
        if any(row.foreign_model for row in found.values()):
            raise EvalStoreUnavailable("an active chunk was embedded with another model")

        ids: dict[str, uuid.UUID] = {}
        for slug in CORPUS_CLINIC_SLUGS:
            slug_documents = [
                document.document_id for document in manifest.documents if document.clinic_slug == slug
            ]
            if not slug_documents:
                raise EvalStoreUnavailable("a corpus clinic has no manifest document")
            rows = (
                await conn.execute(clinics, {"ids": slug_documents})
            ).all()
            if len(rows) != 1:
                raise EvalStoreUnavailable("a corpus clinic does not resolve to exactly one UUID")
            ids[slug] = rows[0].clinic_id
    if len(set(ids.values())) != len(ids):
        raise EvalStoreUnavailable("the corpus clinics resolve to the same UUID")
    return ids


async def _copy(
    engine: AsyncEngine, schema: str, document_ids: Sequence[str], clinic_uuids: Sequence[uuid.UUID]
) -> None:
    """Copy the corpus rows in one transaction. Reads `public.*`, writes `"<schema>".*` only."""
    generations = text(
        f'INSERT INTO "{schema}".generations ({_GENERATION_COLUMNS}) '
        f"SELECT {_GENERATION_COLUMNS} FROM public.generations "
        "WHERE status = 'active' AND (source_kind = 'catalog' "
        "OR (source_kind = 'document' AND source_id = ANY(:ids)))"
    ).bindparams(bindparam("ids", type_=ARRAY(Text)))
    documents = text(
        f'INSERT INTO "{schema}".documents ({_DOCUMENT_COLUMNS}) '
        f"SELECT {_DOCUMENT_COLUMNS} FROM public.documents d WHERE EXISTS ("
        f'SELECT 1 FROM "{schema}".generations g '
        "WHERE g.source_kind = d.source_kind AND g.source_id = d.source_id)"
    )
    chunks = text(
        f'INSERT INTO "{schema}".chunks ({_CHUNK_COLUMNS}) '
        f"SELECT {_CHUNK_COLUMNS_C} FROM public.chunks c "
        f'JOIN "{schema}".generations g ON g.id = c.generation_id '
        "WHERE g.status = 'active' AND ("
        "g.source_kind = 'document' "
        "OR (g.source_kind = 'catalog' AND c.clinic_id = ANY(:clinics)))"
    ).bindparams(bindparam("clinics", type_=ARRAY(PG_UUID(as_uuid=True))))

    async with engine.begin() as conn:
        # Research Pitfall 10: a parallel HNSW build is nondeterministic and pointless at this size.
        await conn.execute(text("SELECT set_config('max_parallel_maintenance_workers', '0', true)"))
        await conn.execute(generations, {"ids": list(document_ids)})
        await conn.execute(documents)
        await conn.execute(chunks, {"clinics": list(clinic_uuids)})
        await conn.execute(text(f'ANALYZE "{schema}".chunks'))


async def _count(engine: AsyncEngine, schema: str, source_kind: str) -> int:
    statement = text(
        f'SELECT count(*) FROM "{schema}".chunks c JOIN "{schema}".generations g ON g.id = c.generation_id '
        "WHERE g.source_kind = :kind"
    ).bindparams(bindparam("kind", type_=Text))
    async with engine.connect() as conn:
        return int((await conn.execute(statement, {"kind": source_kind})).scalar_one())


@asynccontextmanager
async def eval_store(
    database_url: str, *, manifest: CorpusManifest, expected_model: str
) -> AsyncIterator[EvalStore]:
    """Build the clean eval store from the live store and drop it on exit (OD-1)."""
    schema = f"{SCHEMA_PREFIX}{uuid.uuid4().hex[:12]}"
    admin = create_async_engine(database_url, poolclass=NullPool, hide_parameters=True)
    engine: AsyncEngine | None = None
    created = False
    try:
        clinic_ids = await _check_preconditions(admin, manifest, expected_model)
        async with admin.begin() as conn:
            await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        created = True
        engine = create_async_engine(
            database_url,
            poolclass=NullPool,
            hide_parameters=True,
            connect_args={"server_settings": {"search_path": f"{schema},public"}},
        )
        async with engine.begin() as conn:
            await conn.run_sync(KnowledgeBase.metadata.create_all, checkfirst=False)
        await _copy(
            engine,
            schema,
            [document.document_id for document in manifest.documents],
            list(clinic_ids.values()),
        )
        yield EvalStore(
            schema=schema,
            engine=engine,
            session_factory=async_sessionmaker(bind=engine, expire_on_commit=False),
            clinic_ids=clinic_ids,
            document_chunks=await _count(engine, schema, "document"),
            catalog_chunks=await _count(engine, schema, "catalog"),
            model=expected_model,
        )
    finally:
        if engine is not None:
            await engine.dispose()
        if created:
            async with admin.begin() as conn:
                await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await admin.dispose()


async def replace_embeddings(store: EvalStore, vector_for: Callable[[str], list[float]]) -> int:
    """Overwrite every chunk vector inside the eval schema with `vector_for(chunk text)`.

    Used by the broken-embedder controls (the stored vectors and the query vectors must come from
    the same broken function). Refuses any schema that does not start with `eval_` (T-6-30).
    """
    if not store.schema.startswith(SCHEMA_PREFIX):
        raise ValueError("replace_embeddings only operates on an eval_ schema")
    schema = store.schema
    select = text(f'SELECT id, text FROM "{schema}".chunks ORDER BY id')
    update = text(f'UPDATE "{schema}".chunks SET embedding = CAST(:v AS vector) WHERE id = :id').bindparams(
        bindparam("v", type_=Text), bindparam("id", type_=PG_UUID(as_uuid=True))
    )
    async with store.engine.begin() as conn:
        rows = (await conn.execute(select)).all()
        await conn.execute(
            update, [{"v": vector_literal(vector_for(row.text)), "id": row.id} for row in rows]
        )
        await conn.execute(text(f'ANALYZE "{schema}".chunks'))
    return len(rows)


__all__ = [
    "CORPUS_CLINIC_SLUGS",
    "INGEST_INSTRUCTION",
    "EvalStore",
    "EvalStoreUnavailable",
    "eval_store",
    "replace_embeddings",
]
