"""Chunk store repository: diff, stage, embed, activate and retire generations (D-23 to D-26).

A source (one corpus document, or one catalog entity type) is stored as a sequence of
generations. Only one is `active` (what retrieval sees) and at most one is `building`
(being staged). A run:

1. reads the active chunk hashes and diffs them against the candidate chunks
   (`active_chunk_hashes`, `diff_chunks`); an empty diff writes nothing (D-24, A7);
2. stages ONLY the new or changed chunks into a fresh building generation, with
   `embedding` NULL, and stores the full candidate key set on that generation
   (`stage_generation`, A6, A26c);
3. fills the embeddings in resumable batches (`pending_embeddings`, `store_embeddings`);
4. activates in ONE transaction (`activate_generation`): assert zero NULL embeddings,
   carry the unchanged rows over from the old active generation, retire it, activate
   the new one, upsert the document row and prune retired generations (D-24, D-25).

Nothing here imports Temporal or the embedder client (A8, A21): the activities that
call this module exchange ids, hashes and counts only. Chunk text and vectors never
appear in an error message; errors carry ids and counts (T-05-21). Writes go through
asyncpg in batches of `WRITE_BATCH` rows (D-26).

Carry-over note (for Phase 8): carrying a row is an `UPDATE generation_id`, which
changes the row's `xmin` and, because the HNSW index is on the same row, adds one
index entry per carried row (not a HOT update). Write counts on a partial change are
therefore carried rows plus staged rows, never zero.

Retention (D-25, amended for catalog sources by owner decision OD-7-1, b-and-c, taken by
the project owner on 2026-12-13): a document source keeps its active generation and its
most recent retired one (`RETIRED_KEEP["document"] = 1`); a catalog source keeps its
active generation only (`RETIRED_KEEP["catalog"] = 0`). HNSW indexes retired rows although
search never returns them, and retired catalog twins roughly halved recall on the live
store (0.49 with them, 0.79 active-only, research Q4), so catalog twins are not kept.

Recovery after the keep-0 rule, stated exactly:
- Active catalog content is always recoverable by a catalog-only re-sync
  (`python -m services.knowledge.ingest_cli --catalog-only`, or a run of the
  `knowledge-catalog-sync-full` Schedule), because the catalog is derived from the
  owners' exports; a re-ingest of the right content restores the same hashes and texts
  without any retired generation.
- Retired catalog generations that existed before the rollout are recoverable from the
  07-07 pre-roll archive with `python -m services.knowledge.maintenance
  restore-purged-catalog --archive PATH --apply`, which skips any generation still present.
- A catalog generation superseded after the rollout is deleted in the transaction that
  activates its successor and is not recoverable: its content was the owners' data at the
  previous round and no export still serves it.
- The rule is not reversible by configuration, on purpose (a knob would let the recall
  regression return silently). Reverse it by setting `RETIRED_KEEP["catalog"]` back to 1
  in this module and rebuilding the worker image; that affects later activations only.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from services.knowledge.repository.models import Chunk, Document, Generation

SessionFactory = async_sessionmaker[AsyncSession]

WRITE_BATCH = 64
"""Chunks per INSERT statement (D-26)."""

EMBEDDING_DIMENSION = 384

ChunkKey = tuple[str, str]
"""(document_id, ordinal): the unit of identity inside one source."""

RETIRED_KEEP: dict[str, int] = {"document": 1, "catalog": 0}
"""Retired generations kept per source kind after an activation or a retirement (OD-7-1)."""

ACTIVE_CHUNKS_SQL = (
    "SELECT count(*) FROM chunks c JOIN generations g ON g.id = c.generation_id "
    "WHERE g.status = 'active'"
)
"""The visibility query: only chunks of an active generation are retrievable."""


# --------------------------------------------------------------------------- types


@dataclass(frozen=True, slots=True)
class SourceRef:
    """One source: a corpus document (`document`) or a catalog entity type (`catalog`)."""

    kind: str
    source_id: str


@dataclass(frozen=True, slots=True)
class StagedChunk:
    """A chunk ready to be written: the 12 chunk columns other than id, generation and vector."""

    document_id: str
    ordinal: str
    page: int | None
    section: str | None
    clinic_id: uuid.UUID | None
    audience: str
    model: str
    dimension: int
    chunker_version: str
    content_hash: str
    text: str
    token_count: int

    @property
    def key(self) -> ChunkKey:
        return (self.document_id, self.ordinal)


@dataclass(frozen=True, slots=True)
class ChunkDiff:
    """Result of comparing active hashes with candidate chunks. Activity-internal only."""

    new_or_changed: list[StagedChunk] = field(default_factory=list)
    unchanged_count: int = 0
    removed_keys: list[ChunkKey] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not self.new_or_changed and not self.removed_keys

    @property
    def removed_count(self) -> int:
        return len(self.removed_keys)


@dataclass(frozen=True, slots=True)
class DocumentMeta:
    title: str
    audience: str
    clinic_id: uuid.UUID | None
    content_hash: str | None


@dataclass(frozen=True, slots=True)
class ActivationResult:
    generation_id: uuid.UUID
    carried: int = 0
    removed: int = 0
    retired_generation_id: uuid.UUID | None = None
    pruned: int = 0
    already_active: bool = False


class IncompleteGenerationError(Exception):
    """Activation refused: embeddings or rows are missing. Carries the id and a count only."""

    def __init__(self, generation_id: uuid.UUID, missing: int) -> None:
        super().__init__(f"generation {generation_id} is incomplete: {missing} missing")
        self.generation_id = generation_id
        self.missing = missing


class GenerationStateError(Exception):
    """Activation refused: the generation is absent or neither building nor active."""

    def __init__(self, generation_id: uuid.UUID) -> None:
        super().__init__(f"generation {generation_id} is not in a state that can be activated")
        self.generation_id = generation_id


# ------------------------------------------------------------------------ reading


async def active_chunk_hashes(session_factory: SessionFactory, source: SourceRef) -> dict[ChunkKey, str]:
    """(document_id, ordinal) -> content_hash for the source's active generation."""
    statement = text(
        "SELECT c.document_id, c.ordinal, c.content_hash FROM chunks c "
        "JOIN generations g ON g.id = c.generation_id "
        "WHERE g.source_kind = :kind AND g.source_id = :sid AND g.status = 'active'"
    )
    async with session_factory() as session:
        rows = await session.execute(statement, {"kind": source.kind, "sid": source.source_id})
        return {(row.document_id, row.ordinal): row.content_hash for row in rows}


def diff_chunks(
    active: Mapping[ChunkKey, str],
    candidate: Sequence[StagedChunk],
    *,
    by_unit: bool = False,
) -> ChunkDiff:
    """Compare the active hashes with the candidate chunks. Pure; no I/O.

    Per key (documents): a key is new or changed when absent or its hash differs; an
    active key absent from the candidate is removed.

    By unit (catalog entities, A23): every chunk sharing a `document_id` is one unit
    (the parts `record`, `record-2`, ... of one entity). A unit whose key set and every
    hash match is unchanged as a whole. Any other unit has ALL its candidate keys in
    `new_or_changed` and every active key missing from the candidate in `removed_keys`,
    so a changed or resized entity is restaged whole and never left half old.
    """
    candidate_by_key = {chunk.key: chunk for chunk in candidate}
    if not by_unit:
        changed = [chunk for chunk in candidate if active.get(chunk.key) != chunk.content_hash]
        removed = sorted(key for key in active if key not in candidate_by_key)
        return ChunkDiff(changed, len(candidate) - len(changed), removed)

    active_units: dict[str, dict[str, str]] = defaultdict(dict)
    for (document_id, ordinal), content_hash in active.items():
        active_units[document_id][ordinal] = content_hash
    candidate_units: dict[str, dict[str, str]] = defaultdict(dict)
    for chunk in candidate:
        candidate_units[chunk.document_id][chunk.ordinal] = chunk.content_hash

    changed_units = {unit for unit, parts in candidate_units.items() if active_units.get(unit) != parts}
    changed = [chunk for chunk in candidate if chunk.document_id in changed_units]
    removed = sorted(
        (unit, ordinal)
        for unit, parts in active_units.items()
        for ordinal in parts
        if ordinal not in candidate_units.get(unit, {})
    )
    return ChunkDiff(changed, len(candidate) - len(changed), removed)


# ------------------------------------------------------------------------ staging


async def stage_generation(
    session_factory: SessionFactory,
    source: SourceRef,
    chunks: Sequence[StagedChunk],
    *,
    candidate_keys: Collection[ChunkKey],
    on_batch: Callable[[int], None] | None = None,
) -> uuid.UUID:
    """Create the source's building generation holding only `chunks`, in one transaction.

    Any building generation left by a killed run is deleted first (its chunks cascade).
    `candidate_keys` is the full key set of the run (staged plus unchanged) and is stored
    on the generation for activation to recompute carried and removed rows (A26c). Every
    staged chunk's key must be in it. `on_batch` receives the cumulative number of rows
    written after each `WRITE_BATCH` insert (A21).
    """
    keys = {(document_id, ordinal) for document_id, ordinal in candidate_keys}
    seen: set[ChunkKey] = set()
    for chunk in chunks:
        if chunk.key not in keys:
            raise ValueError(f"staged chunk {chunk.document_id}/{chunk.ordinal} is not in candidate_keys")
        if chunk.key in seen:
            raise ValueError(f"staged chunk {chunk.document_id}/{chunk.ordinal} appears twice")
        if len(chunk.content_hash) != 64:
            raise ValueError(f"staged chunk {chunk.document_id}/{chunk.ordinal} has a malformed content_hash")
        seen.add(chunk.key)

    generation_id = uuid.uuid4()
    async with session_factory() as session, session.begin():
        await session.execute(
            delete(Generation).where(
                Generation.source_kind == source.kind,
                Generation.source_id == source.source_id,
                Generation.status == "building",
            )
        )
        await session.execute(
            insert(Generation).values(
                id=generation_id,
                source_kind=source.kind,
                source_id=source.source_id,
                status="building",
                candidate_keys=[[document_id, ordinal] for document_id, ordinal in sorted(keys)],
            )
        )
        written = 0
        for start in range(0, len(chunks), WRITE_BATCH):
            batch = chunks[start : start + WRITE_BATCH]
            statement = insert(Chunk).values(
                [
                    {
                        "generation_id": generation_id,
                        "document_id": chunk.document_id,
                        "ordinal": chunk.ordinal,
                        "page": chunk.page,
                        "section": chunk.section,
                        "clinic_id": chunk.clinic_id,
                        "audience": chunk.audience,
                        "model": chunk.model,
                        "dimension": chunk.dimension,
                        "chunker_version": chunk.chunker_version,
                        "content_hash": chunk.content_hash,
                        "text": chunk.text,
                        "token_count": chunk.token_count,
                    }
                    for chunk in batch
                ]
            )
            # Retry safety net only: the diff already limited the rows to what changed.
            statement = statement.on_conflict_do_update(
                index_elements=[Chunk.generation_id, Chunk.document_id, Chunk.ordinal],
                set_={
                    "text": statement.excluded.text,
                    "content_hash": statement.excluded.content_hash,
                    "token_count": statement.excluded.token_count,
                },
                where=Chunk.content_hash != statement.excluded.content_hash,
            )
            await session.execute(statement)
            written += len(batch)
            if on_batch is not None:
                on_batch(written)
    return generation_id


async def pending_embeddings(
    session_factory: SessionFactory, generation_id: uuid.UUID, limit: int
) -> list[tuple[uuid.UUID, str, str, int]]:
    """Up to `limit` staged rows still without a vector: (chunk id, text, model, token_count)."""
    statement = (
        select(Chunk.id, Chunk.text, Chunk.model, Chunk.token_count)
        .where(Chunk.generation_id == generation_id, Chunk.embedding.is_(None))
        .order_by(Chunk.document_id, Chunk.ordinal)
        .limit(limit)
    )
    async with session_factory() as session:
        rows = await session.execute(statement)
        return [(row.id, row.text, row.model, row.token_count) for row in rows]


async def store_embeddings(
    session_factory: SessionFactory,
    generation_id: uuid.UUID,
    vectors: Mapping[uuid.UUID, Sequence[float]],
) -> int:
    """Write vectors for staged rows that still have none; returns the rows updated.

    Idempotent: a row that already has a vector is not touched, so a retried batch is safe.
    """
    for chunk_id, vector in vectors.items():
        if len(vector) != EMBEDDING_DIMENSION:
            raise ValueError(f"vector for chunk {chunk_id} has {len(vector)} dimensions")
    updated = 0
    async with session_factory() as session, session.begin():
        for chunk_id, vector in vectors.items():
            result = await session.execute(
                update(Chunk)
                .where(
                    Chunk.id == chunk_id,
                    Chunk.generation_id == generation_id,
                    Chunk.embedding.is_(None),
                )
                .values(embedding=list(vector))
            )
            updated += result.rowcount or 0
    return updated


# ---------------------------------------------------------------------- activation

# Both statements read the generation's stored candidate key set (A26c) through a CTE. Each
# is one literal string with bound parameters only (:new, :old); nothing is interpolated.
_CARRY_SQL = text(
    "WITH keys AS (SELECT e->>0 AS document_id, e->>1 AS ordinal "
    "FROM generations g, jsonb_array_elements(g.candidate_keys) AS e WHERE g.id = :new) "
    "UPDATE chunks c SET generation_id = :new "
    "WHERE c.generation_id = :old "
    "AND EXISTS (SELECT 1 FROM keys k WHERE k.document_id = c.document_id AND k.ordinal = c.ordinal) "
    "AND NOT EXISTS (SELECT 1 FROM chunks n WHERE n.generation_id = :new "
    "AND n.document_id = c.document_id AND n.ordinal = c.ordinal)"
)

_REMOVED_SQL = text(
    "WITH keys AS (SELECT e->>0 AS document_id, e->>1 AS ordinal "
    "FROM generations g, jsonb_array_elements(g.candidate_keys) AS e WHERE g.id = :new) "
    "SELECT count(*) FROM chunks c WHERE c.generation_id = :old "
    "AND NOT EXISTS (SELECT 1 FROM keys k WHERE k.document_id = c.document_id AND k.ordinal = c.ordinal)"
)


async def activate_generation(
    session_factory: SessionFactory,
    generation_id: uuid.UUID,
    *,
    source: SourceRef,
    document: DocumentMeta,
    status: str,
) -> ActivationResult:
    """Flip a fully embedded building generation to active in ONE transaction.

    Inside the transaction, against the locked active generation: assert zero NULL
    embeddings, recompute removed and carried rows from the generation's stored
    candidate_keys (A26c), carry unchanged rows over, retire the old active generation,
    activate the new one, upsert the document row and prune. A rollback leaves the
    previous generation exactly as it was. An already-active generation (an activity
    retried after its commit) returns `already_active=True` and changes nothing.
    """
    async with session_factory() as session, session.begin():
        row = (
            await session.execute(
                select(Generation.status, Generation.source_kind, Generation.source_id)
                .where(Generation.id == generation_id)
                .with_for_update()
            )
        ).one_or_none()
        if row is None or (row.source_kind, row.source_id) != (source.kind, source.source_id):
            raise GenerationStateError(generation_id)
        if row.status == "active":
            return ActivationResult(generation_id=generation_id, already_active=True)
        if row.status != "building":
            raise GenerationStateError(generation_id)

        missing = (
            await session.execute(
                text("SELECT count(*) FROM chunks WHERE generation_id = :g AND embedding IS NULL"),
                {"g": generation_id},
            )
        ).scalar_one()
        if missing:
            raise IncompleteGenerationError(generation_id, missing)

        old_id = (
            await session.execute(
                select(Generation.id)
                .where(
                    Generation.source_kind == source.kind,
                    Generation.source_id == source.source_id,
                    Generation.status == "active",
                )
                .with_for_update()
            )
        ).scalar_one_or_none()

        carried = removed = 0
        if old_id is not None:
            removed = (await session.execute(_REMOVED_SQL, {"new": generation_id, "old": old_id})).scalar_one()
            carried = (await session.execute(_CARRY_SQL, {"new": generation_id, "old": old_id})).rowcount or 0
            await session.execute(
                update(Generation).where(Generation.id == old_id).values(status="retired")
            )

        # Every candidate key must now be present in the new generation (staged or carried).
        expected = (
            await session.execute(
                text("SELECT jsonb_array_length(candidate_keys) FROM generations WHERE id = :g"),
                {"g": generation_id},
            )
        ).scalar_one()
        present = (
            await session.execute(
                text("SELECT count(*) FROM chunks WHERE generation_id = :g"), {"g": generation_id}
            )
        ).scalar_one()
        if present != expected:
            raise IncompleteGenerationError(generation_id, abs(expected - present))

        await session.execute(
            update(Generation)
            .where(Generation.id == generation_id)
            .values(status="active", activated_at=func.now())
        )
        await _upsert_document(session, source, document, status)
        pruned = await prune_retired(session, source)
        return ActivationResult(
            generation_id=generation_id,
            carried=carried,
            removed=removed,
            retired_generation_id=old_id,
            pruned=pruned,
        )


async def _upsert_document(
    session: AsyncSession, source: SourceRef, document: DocumentMeta, status: str
) -> None:
    """Insert or update the document row; an identical row is not rewritten (A7)."""
    statement = insert(Document).values(
        source_kind=source.kind,
        source_id=source.source_id,
        title=document.title,
        audience=document.audience,
        clinic_id=document.clinic_id,
        content_hash=document.content_hash,
        last_status=status,
    )
    excluded = statement.excluded
    statement = statement.on_conflict_do_update(
        constraint="uq_documents_source",
        set_={
            "title": excluded.title,
            "audience": excluded.audience,
            "clinic_id": excluded.clinic_id,
            "content_hash": excluded.content_hash,
            "last_status": excluded.last_status,
        },
        where=(
            Document.title.is_distinct_from(excluded.title)
            | Document.audience.is_distinct_from(excluded.audience)
            | Document.clinic_id.is_distinct_from(excluded.clinic_id)
            | Document.content_hash.is_distinct_from(excluded.content_hash)
            | Document.last_status.is_distinct_from(excluded.last_status)
        ),
    )
    await session.execute(statement)


# ------------------------------------------------------------- status and retention


async def record_document_status(
    session_factory: SessionFactory,
    source: SourceRef,
    status: str,
    *,
    document: DocumentMeta | None = None,
) -> bool:
    """Write `documents.last_status` only when it differs; True when a row was written (A7).

    A missing row is inserted. With no `document` metadata the insert uses the source id
    as title and the most restrictive audience (`admin`), so a status row never widens
    access; a later activation overwrites it with the real metadata.
    """
    async with session_factory() as session, session.begin():
        result = await session.execute(
            update(Document)
            .where(
                Document.source_kind == source.kind,
                Document.source_id == source.source_id,
                Document.last_status.is_distinct_from(status),
            )
            .values(last_status=status)
        )
        if (result.rowcount or 0) > 0:
            return True
        exists = (
            await session.execute(
                select(Document.id).where(
                    Document.source_kind == source.kind, Document.source_id == source.source_id
                )
            )
        ).scalar_one_or_none()
        if exists is not None:
            return False
        meta = document or DocumentMeta(title=source.source_id, audience="admin", clinic_id=None, content_hash=None)
        await session.execute(
            insert(Document)
            .values(
                source_kind=source.kind,
                source_id=source.source_id,
                title=meta.title,
                audience=meta.audience,
                clinic_id=meta.clinic_id,
                content_hash=meta.content_hash,
                last_status=status,
            )
            .on_conflict_do_nothing(constraint="uq_documents_source")
        )
        return True


async def retire_source(session_factory: SessionFactory, source: SourceRef) -> bool:
    """Retire the source's active generation and mark it deleted; True when anything changed.

    A leftover building generation is removed too. Retired rows stay per `RETIRED_KEEP` (D-25, OD-7-1).
    """
    async with session_factory() as session, session.begin():
        retired = await session.execute(
            update(Generation)
            .where(
                Generation.source_kind == source.kind,
                Generation.source_id == source.source_id,
                Generation.status == "active",
            )
            .values(status="retired")
            .returning(Generation.id)
        )
        flipped = retired.first() is not None
        await session.execute(
            delete(Generation).where(
                Generation.source_kind == source.kind,
                Generation.source_id == source.source_id,
                Generation.status == "building",
            )
        )
        status_result = await session.execute(
            update(Document)
            .where(
                Document.source_kind == source.kind,
                Document.source_id == source.source_id,
                Document.last_status.is_distinct_from("deleted"),
            )
            .values(last_status="deleted")
        )
        await prune_retired(session, source)
        return flipped or (status_result.rowcount or 0) > 0


async def prune_retired(session: AsyncSession, source: SourceRef, *, keep: int | None = None) -> int:
    """Delete retired generations beyond the `keep` most recent; returns the count.

    `keep=None` applies `RETIRED_KEEP[source.kind]` (documents 1, catalog 0). Keep 0
    deletes every retired generation of the source; keep 1 keeps the one with the latest
    `activated_at` (then `created_at`), the D-25 ordering. Idempotent: a second call
    deletes nothing. Chunks cascade. Only retired rows of this one source are touched.
    """
    if keep is None:
        keep = RETIRED_KEEP[source.kind]
    if keep < 0 or keep > 1:
        raise ValueError("keep must be 0 or 1")
    condition = [
        Generation.source_kind == source.kind,
        Generation.source_id == source.source_id,
        Generation.status == "retired",
    ]
    if keep == 1:
        newest = (
            select(Generation.id)
            .where(*condition)
            .order_by(Generation.activated_at.desc().nulls_last(), Generation.created_at.desc())
            .limit(1)
            .scalar_subquery()
        )
        condition.append(Generation.id != newest)
    result = await session.execute(delete(Generation).where(*condition))
    return result.rowcount or 0


async def document_state(session_factory: SessionFactory, source: SourceRef) -> tuple[str | None, bool]:
    """(stored content_hash, has an active generation) for one source."""
    async with session_factory() as session:
        content_hash = (
            await session.execute(
                select(Document.content_hash).where(
                    Document.source_kind == source.kind, Document.source_id == source.source_id
                )
            )
        ).scalar_one_or_none()
        has_active = (
            await session.execute(
                select(Generation.id).where(
                    Generation.source_kind == source.kind,
                    Generation.source_id == source.source_id,
                    Generation.status == "active",
                )
            )
        ).first() is not None
        return (content_hash.strip() if content_hash is not None else None), has_active


async def vanished_sources(
    session_factory: SessionFactory, kind: str, present_ids: Collection[str]
) -> list[str]:
    """Source ids of `kind` that still have an active generation but are no longer present."""
    present = set(present_ids)
    return sorted(source_id for source_id in await active_source_ids(session_factory, kind) if source_id not in present)


async def active_source_ids(session_factory: SessionFactory, kind: str) -> list[str]:
    """Source ids of `kind` that currently have an active generation."""
    async with session_factory() as session:
        rows = await session.execute(
            select(Generation.source_id).where(Generation.source_kind == kind, Generation.status == "active")
        )
        return sorted(source_id for (source_id,) in rows)


async def active_chunk_count(session_factory: SessionFactory, source: SourceRef | None = None) -> int:
    """Chunks visible to retrieval, overall or for one source."""
    sql = ACTIVE_CHUNKS_SQL
    params: dict[str, Any] = {}
    if source is not None:
        sql += " AND g.source_kind = :kind AND g.source_id = :sid"
        params = {"kind": source.kind, "sid": source.source_id}
    async with session_factory() as session:
        return (await session.execute(text(sql), params)).scalar_one()
