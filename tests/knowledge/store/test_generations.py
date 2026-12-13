"""Chunk store: generations, staging, embedding and activation (ING-05, D-23 to D-26).

Every test runs on the `knowledge_schema` fixture: a private schema inside knowledge_db,
so the live `public` tables the running service owns are never touched.

"Writes nothing" is proven with row snapshots (id, xmin, generation_id), never with
pg_stat_user_tables, whose counters are flushed asynchronously.
"""

from __future__ import annotations

import hashlib
import inspect
import uuid
from dataclasses import dataclass

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from services.knowledge.repository import generations as repo
from services.knowledge.repository.generations import (
    ACTIVE_CHUNKS_SQL,
    WRITE_BATCH,
    ActivationResult,
    ChunkDiff,
    DocumentMeta,
    IncompleteGenerationError,
    SourceRef,
    StagedChunk,
    active_chunk_count,
    active_chunk_hashes,
    activate_generation,
    diff_chunks,
    document_state,
    pending_embeddings,
    prune_retired,
    record_document_status,
    retire_source,
    stage_generation,
    store_embeddings,
    vanished_sources,
)
from tests.knowledge.conftest import KnowledgeTestDB

pytestmark = pytest.mark.integration

MODEL = "sentence-transformers/all-MiniLM-L6-v2"


# ---------------------------------------------------------------------- factories


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _unit_vector(index: int) -> list[float]:
    vector = [0.0] * 384
    vector[index % 384] = 1.0
    return vector


def _chunk(document_id: str, ordinal: str, page: int | None, body: str) -> StagedChunk:
    return StagedChunk(
        document_id=document_id,
        ordinal=ordinal,
        page=page,
        section="Intro",
        clinic_id=None,
        audience="public",
        model=MODEL,
        dimension=384,
        chunker_version="chunker-1",
        content_hash=_hash(f"{document_id}|{ordinal}|{body}"),
        text=body,
        token_count=max(1, len(body.split())),
    )


def doc_chunk(document_id: str, n: int, body: str, *, page: int = 1) -> StagedChunk:
    """A document-source chunk: the ordinal contains '/' and the page is >= 1 (A19)."""
    return _chunk(document_id, f"p{page}/{n}", page, body)


def rec_chunk(entity_id: str, part: int, body: str) -> StagedChunk:
    """A catalog-record chunk: ordinal 'record' or 'record-N' (N >= 2), page None (A19, A23)."""
    ordinal = "record" if part == 1 else f"record-{part}"
    return _chunk(entity_id, ordinal, None, body)


def meta(title: str = "Doc", seed: str = "x") -> DocumentMeta:
    return DocumentMeta(title=title, audience="public", clinic_id=None, content_hash=_hash(seed))


async def embed_all(db: KnowledgeTestDB, generation_id: uuid.UUID) -> int:
    """Fill every pending embedding with a unit vector; returns the rows filled."""
    filled = 0
    while True:
        pending = await pending_embeddings(db.session_factory, generation_id, 32)
        if not pending:
            return filled
        vectors = {row[0]: _unit_vector(filled + i) for i, row in enumerate(pending)}
        filled += await store_embeddings(db.session_factory, generation_id, vectors)


@dataclass
class Ingested:
    diff: ChunkDiff
    pending: int
    result: ActivationResult | None


async def ingest_once(
    db: KnowledgeTestDB,
    source: SourceRef,
    chunks: list[StagedChunk],
    document: DocumentMeta,
    *,
    by_unit: bool = False,
) -> Ingested:
    """What 05-07's activities do, in order: diff, stage the delta, embed, activate."""
    factory = db.session_factory
    active = await active_chunk_hashes(factory, source)
    diff = diff_chunks(active, chunks, by_unit=by_unit)
    if diff.is_empty:
        await record_document_status(factory, source, "unchanged", document=document)
        return Ingested(diff, 0, None)
    generation_id = await stage_generation(
        factory, source, diff.new_or_changed, candidate_keys=[c.key for c in chunks]
    )
    pending = len(await pending_embeddings(factory, generation_id, 100_000))
    await embed_all(db, generation_id)
    status = "replaced" if active else "created"
    result = await activate_generation(factory, generation_id, source=source, document=document, status=status)
    return Ingested(diff, pending, result)


async def rows(db: KnowledgeTestDB, sql: str, **params: object) -> list[tuple]:
    async with db.session_factory() as session:
        return [tuple(row) for row in (await session.execute(text(sql), params)).all()]


async def snapshot(db: KnowledgeTestDB, table: str) -> list[tuple]:
    extra = ", generation_id::text" if table == "chunks" else ""
    return await rows(db, f"SELECT id::text, xmin::text{extra} FROM {table} ORDER BY id")


async def active_keys(db: KnowledgeTestDB, source: SourceRef) -> set[tuple[str, str]]:
    return {
        (r[0], r[1])
        for r in await rows(
            db,
            "SELECT c.document_id, c.ordinal FROM chunks c JOIN generations g ON g.id = c.generation_id "
            "WHERE g.status = 'active' AND g.source_kind = :k AND g.source_id = :s",
            k=source.kind,
            s=source.source_id,
        )
    }


async def chunk_row(db: KnowledgeTestDB, source: SourceRef, document_id: str, ordinal: str) -> tuple:
    found = await rows(
        db,
        "SELECT c.id::text, c.xmin::text, c.embedding::text FROM chunks c JOIN generations g ON g.id = c.generation_id "
        "WHERE g.status = 'active' AND g.source_kind = :k AND g.source_id = :s "
        "AND c.document_id = :d AND c.ordinal = :o",
        k=source.kind,
        s=source.source_id,
        d=document_id,
        o=ordinal,
    )
    assert len(found) == 1
    return found[0]


# ------------------------------------------------------------------------- tracer


async def test_tracer_stage_embed_activate_one_source(knowledge_schema: KnowledgeTestDB) -> None:
    db = knowledge_schema
    source = SourceRef("document", "tracer-doc")
    chunks = [
        doc_chunk("tracer-doc", 0, "alpha text", page=1),
        doc_chunk("tracer-doc", 1, "beta text", page=1),
        doc_chunk("tracer-doc", 2, "gamma text", page=2),
    ]
    keys = [c.key for c in chunks]

    generation_id = await stage_generation(db.session_factory, source, chunks, candidate_keys=keys)
    assert await active_chunk_count(db.session_factory, source) == 0  # building is invisible
    assert await embed_all(db, generation_id) == 3

    meta_row = DocumentMeta(title="Tracer", audience="public", clinic_id=None, content_hash=_hash("tracer"))
    result = await activate_generation(
        db.session_factory, generation_id, source=source, document=meta_row, status="created"
    )

    assert await active_chunk_count(db.session_factory, source) == 3
    assert (result.carried, result.removed, result.already_active) == (0, 0, False)
    status = await rows(
        db, "SELECT last_status FROM documents WHERE source_kind = 'document' AND source_id = 'tracer-doc'"
    )
    assert status == [("created",)]
    vector = (await rows(db, "SELECT embedding::text FROM chunks WHERE ordinal = 'p1/0'"))[0][0]
    assert len([float(x) for x in vector.strip("[]").split(",")]) == 384


# ---------------------------------------------------------------- swap invariants


async def test_unchanged_run_writes_nothing(knowledge_schema: KnowledgeTestDB) -> None:
    db = knowledge_schema
    source = SourceRef("document", "doc-a")
    chunks = [doc_chunk("doc-a", i, f"body {i}") for i in range(4)]

    first = await ingest_once(db, source, chunks, meta())
    assert first.result is not None and first.result.carried == 0
    chunks_1, gens_1 = await snapshot(db, "chunks"), await snapshot(db, "generations")

    second = await ingest_once(db, source, chunks, meta())
    assert second.diff.is_empty and second.result is None
    chunks_2, gens_2 = await snapshot(db, "chunks"), await snapshot(db, "generations")
    docs_2 = await snapshot(db, "documents")
    assert chunks_2 == chunks_1  # A7: run 1 -> run 2, chunks and generations
    assert gens_2 == gens_1

    third = await ingest_once(db, source, chunks, meta())
    assert third.diff.is_empty
    assert await snapshot(db, "chunks") == chunks_2  # A7: run 2 -> run 3, all three tables
    assert await snapshot(db, "generations") == gens_2
    assert await snapshot(db, "documents") == docs_2
    assert len(gens_2) == 1  # D-24: no new generation after run 1


async def test_one_changed_chunk_replaces_only_that_chunk(knowledge_schema: KnowledgeTestDB) -> None:
    db = knowledge_schema
    a, b = SourceRef("document", "doc-a"), SourceRef("document", "doc-b")
    a_chunks = [doc_chunk("doc-a", i, f"a body {i}") for i in range(4)]
    b_chunks = [doc_chunk("doc-b", i, f"b body {i}") for i in range(3)]
    await ingest_once(db, a, a_chunks, meta("A"))
    await ingest_once(db, b, b_chunks, meta("B"))

    before = {c.key: await chunk_row(db, a, *c.key) for c in a_chunks}
    b_before = [await chunk_row(db, b, *c.key) for c in b_chunks]

    edited = list(a_chunks)
    edited[2] = doc_chunk("doc-a", 2, "a body 2 EDITED")
    run = await ingest_once(db, a, edited, meta("A", "v2"))

    assert run.pending == 1  # carried, not re-embedded
    assert run.result is not None and run.result.carried == 3 and run.result.removed == 0
    assert await active_chunk_count(db.session_factory, a) == 4
    for chunk in a_chunks:
        after = await chunk_row(db, a, *chunk.key)
        if chunk.key == edited[2].key:
            assert after[0] != before[chunk.key][0]  # new row
        else:
            assert after[0] == before[chunk.key][0]  # same row id
            assert after[2] == before[chunk.key][2]  # same embedding
    assert [await chunk_row(db, b, *c.key) for c in b_chunks] == b_before  # ING-05: B untouched, xmin included


async def test_removed_keys_are_recomputed_at_activation(knowledge_schema: KnowledgeTestDB) -> None:
    db = knowledge_schema
    source = SourceRef("document", "doc-a")
    chunks = [doc_chunk("doc-a", i, f"body {i}") for i in range(4)]
    await ingest_once(db, source, chunks, meta())

    assert "removed_keys" not in inspect.signature(activate_generation).parameters  # A26c

    kept = chunks[:3]
    diff = diff_chunks(await active_chunk_hashes(db.session_factory, source), kept)
    assert diff.removed_count == 1 and diff.new_or_changed == []

    generation_id = await stage_generation(
        db.session_factory, source, [], candidate_keys=[c.key for c in kept]
    )
    stored = await rows(db, "SELECT candidate_keys FROM generations WHERE id = :g", g=generation_id)
    assert stored[0][0] == [list(k) for k in sorted(c.key for c in kept)]

    result = await activate_generation(
        db.session_factory, generation_id, source=source, document=meta(), status="replaced"
    )
    assert result.removed == diff.removed_count == 1
    assert result.carried == 3
    assert await active_keys(db, source) == {c.key for c in kept}  # the dropped key is not carried

    # A staged chunk whose key is not in candidate_keys is refused with ids only.
    stray = doc_chunk("doc-a", 9, "secret chunk body text")
    with pytest.raises(ValueError) as excinfo:
        await stage_generation(db.session_factory, source, [stray], candidate_keys=[kept[0].key])
    assert "secret chunk body text" not in str(excinfo.value)
    assert "doc-a" in str(excinfo.value)
    assert not await rows(db, "SELECT 1 FROM generations WHERE status = 'building'")


async def test_record_parts_are_diffed_as_one_unit(knowledge_schema: KnowledgeTestDB) -> None:
    db = knowledge_schema
    source = SourceRef("catalog", "providers")

    def entities(e1_parts: list[str]) -> list[StagedChunk]:
        built = [rec_chunk("E1", n, body) for n, body in enumerate(e1_parts, start=1)]
        return built + [rec_chunk("E2", 1, "e2 record")]

    parts = ["e1 part one", "e1 part two", "e1 part three"]
    await ingest_once(db, source, entities(parts), meta("providers"), by_unit=True)
    # Carry-over is an UPDATE of generation_id, so a carried row keeps its id and embedding
    # but gets a new xmin; xmin is only stable for rows of OTHER sources (see the A7 test).
    e2_before = await chunk_row(db, source, "E2", "record")
    e2_identity = (e2_before[0], e2_before[2])

    # Change only part 2: all three parts of E1 are restaged, E2 is carried whole.
    changed = await ingest_once(
        db, source, entities([parts[0], "e1 part two CHANGED", parts[2]]), meta("providers", "v2"), by_unit=True
    )
    assert changed.pending == 3
    e2_now = await chunk_row(db, source, "E2", "record")
    assert (e2_now[0], e2_now[2]) == e2_identity
    assert {k for k in await active_keys(db, source) if k[0] == "E1"} == {
        ("E1", "record"),
        ("E1", "record-2"),
        ("E1", "record-3"),
    }

    # Shrink E1 to two parts: record-3 is removed, record and record-2 stay.
    shrunk = await ingest_once(
        db, source, entities([parts[0], "e1 part two CHANGED"]), meta("providers", "v3"), by_unit=True
    )
    assert shrunk.result is not None and shrunk.result.removed == 1
    assert {k for k in await active_keys(db, source) if k[0] == "E1"} == {("E1", "record"), ("E1", "record-2")}
    e2_now = await chunk_row(db, source, "E2", "record")
    assert (e2_now[0], e2_now[2]) == e2_identity

    # Drop E1 entirely: every part goes; E2 survives.
    dropped = await ingest_once(
        db, source, [rec_chunk("E2", 1, "e2 record")], meta("providers", "v4"), by_unit=True
    )
    assert dropped.result is not None and dropped.result.removed == 2
    assert await active_keys(db, source) == {("E2", "record")}

    # Per key (documents): the same single-part edit restages only that part.
    other = SourceRef("catalog", "departments")
    await ingest_once(db, other, entities(parts), meta("departments"))
    per_key = await ingest_once(
        db, other, entities([parts[0], "e1 part two CHANGED", parts[2]]), meta("departments", "v2")
    )
    assert per_key.pending == 1


async def test_killed_run_keeps_previous_generation_visible(knowledge_schema: KnowledgeTestDB) -> None:
    db = knowledge_schema
    source = SourceRef("document", "doc-a")
    chunks = [doc_chunk("doc-a", i, f"body {i}") for i in range(4)]
    await ingest_once(db, source, chunks, meta())
    visible = (await rows(db, ACTIVE_CHUNKS_SQL))[0][0]
    assert visible == 4

    edited = list(chunks)
    edited[1] = doc_chunk("doc-a", 1, "body 1 EDITED")
    # The run is killed after the building generation committed and before anything else.
    await stage_generation(db.session_factory, source, [edited[1]], candidate_keys=[c.key for c in edited])
    assert (await rows(db, ACTIVE_CHUNKS_SQL))[0][0] == visible
    assert await rows(db, "SELECT count(*) FROM generations WHERE status = 'building'") == [(1,)]

    # The next run deletes the leftover and converges.
    run = await ingest_once(db, source, edited, meta("Doc", "v2"))
    assert run.result is not None
    assert await rows(db, "SELECT count(*) FROM generations WHERE status = 'building'") == [(0,)]
    duplicates = await rows(
        db,
        "SELECT document_id, ordinal FROM chunks c JOIN generations g ON g.id = c.generation_id "
        "WHERE g.status = 'active' GROUP BY document_id, ordinal HAVING count(*) > 1",
    )
    assert duplicates == []
    assert (await rows(db, ACTIVE_CHUNKS_SQL))[0][0] == 4


async def test_second_building_generation_is_rejected(knowledge_schema: KnowledgeTestDB) -> None:
    db = knowledge_schema
    async with db.session_factory() as session, session.begin():
        await session.execute(
            text("INSERT INTO generations (source_kind, source_id, status) VALUES ('document', 's', 'building')")
        )
    with pytest.raises(IntegrityError):
        async with db.session_factory() as session, session.begin():
            await session.execute(
                text("INSERT INTO generations (source_kind, source_id, status) VALUES ('document', 's', 'building')")
            )
    # A different source may build at the same time, and one active per source is also enforced.
    async with db.session_factory() as session, session.begin():
        await session.execute(
            text("INSERT INTO generations (source_kind, source_id, status) VALUES ('document', 't', 'building')")
        )
        await session.execute(
            text("INSERT INTO generations (source_kind, source_id, status) VALUES ('document', 's', 'active')")
        )
    with pytest.raises(IntegrityError):
        async with db.session_factory() as session, session.begin():
            await session.execute(
                text("INSERT INTO generations (source_kind, source_id, status) VALUES ('document', 's', 'active')")
            )


async def test_activation_refuses_a_null_embedding_and_keeps_the_previous_generation(
    knowledge_schema: KnowledgeTestDB,
) -> None:
    db = knowledge_schema
    source = SourceRef("document", "doc-a")
    chunks = [doc_chunk("doc-a", i, f"body {i}") for i in range(3)]
    await ingest_once(db, source, chunks, meta())

    edited = [doc_chunk("doc-a", i, f"body {i} v2") for i in range(3)]
    generation_id = await stage_generation(
        db.session_factory, source, edited, candidate_keys=[c.key for c in edited]
    )
    pending = await pending_embeddings(db.session_factory, generation_id, 10)
    await store_embeddings(db.session_factory, generation_id, {row[0]: _unit_vector(i) for i, row in enumerate(pending[:2])})

    with pytest.raises(IncompleteGenerationError) as excinfo:
        await activate_generation(
            db.session_factory, generation_id, source=source, document=meta(), status="replaced"
        )
    assert excinfo.value.missing == 1
    assert str(generation_id) in str(excinfo.value)
    assert await active_keys(db, source) == {c.key for c in chunks}
    old_texts = await rows(
        db,
        "SELECT c.text FROM chunks c JOIN generations g ON g.id = c.generation_id WHERE g.status = 'active' ORDER BY c.text",
    )
    assert [r[0] for r in old_texts] == ["body 0", "body 1", "body 2"]


async def test_activation_is_idempotent_after_commit(knowledge_schema: KnowledgeTestDB) -> None:
    db = knowledge_schema
    source = SourceRef("document", "doc-a")
    chunks = [doc_chunk("doc-a", i, f"body {i}") for i in range(2)]
    generation_id = await stage_generation(
        db.session_factory, source, chunks, candidate_keys=[c.key for c in chunks]
    )
    await embed_all(db, generation_id)
    first = await activate_generation(
        db.session_factory, generation_id, source=source, document=meta(), status="created"
    )
    assert first.already_active is False
    before = [await snapshot(db, t) for t in ("chunks", "generations", "documents")]
    again = await activate_generation(
        db.session_factory, generation_id, source=source, document=meta(), status="created"
    )
    assert again.already_active is True
    assert [await snapshot(db, t) for t in ("chunks", "generations", "documents")] == before


async def test_retention_keeps_active_and_latest_retired(knowledge_schema: KnowledgeTestDB) -> None:
    db = knowledge_schema
    source = SourceRef("document", "doc-a")
    for version in range(4):
        chunks = [doc_chunk("doc-a", i, f"body {i} v{version}") for i in range(2)]
        await ingest_once(db, source, chunks, meta("Doc", f"v{version}"))
    status_counts = dict(await rows(db, "SELECT status, count(*) FROM generations GROUP BY status"))
    assert status_counts == {"active": 1, "retired": 1}

    async with db.session_factory() as session, session.begin():
        assert await prune_retired(session, source) == 0  # idempotent (D-25)


async def _catalog_versions(db: KnowledgeTestDB, source: SourceRef, count: int) -> None:
    for version in range(count):
        chunks = [rec_chunk(f"prov-{i}", 1, f"provider {i} v{version}") for i in range(2)]
        await ingest_once(db, source, chunks, meta("Providers", f"v{version}"), by_unit=True)


async def test_catalog_activation_keeps_no_retired_generation(knowledge_schema: KnowledgeTestDB) -> None:
    db = knowledge_schema
    source = SourceRef("catalog", "providers")
    await _catalog_versions(db, source, 4)
    counts = await rows(
        db,
        "SELECT status, count(*) FROM generations WHERE source_kind = 'catalog' AND source_id = 'providers' "
        "GROUP BY status",
    )
    assert dict(counts) == {"active": 1}
    assert await rows(
        db,
        "SELECT count(*) FROM chunks c JOIN generations g ON g.id = c.generation_id WHERE g.status <> 'active'",
    ) == [(0,)]
    assert repo.RETIRED_KEEP == {"document": 1, "catalog": 0}


async def test_document_retention_is_unchanged(knowledge_schema: KnowledgeTestDB) -> None:
    db = knowledge_schema
    doc = SourceRef("document", "doc-a")
    catalog = SourceRef("catalog", "providers")
    for version in range(3):
        await ingest_once(db, doc, [doc_chunk("doc-a", 0, f"body v{version}")], meta("Doc", f"v{version}"))
    await _catalog_versions(db, catalog, 3)
    by_kind = await rows(
        db, "SELECT source_kind, status, count(*) FROM generations GROUP BY source_kind, status ORDER BY 1, 2"
    )
    assert by_kind == [("catalog", "active", 1), ("document", "active", 1), ("document", "retired", 1)]


async def test_prune_keep_zero_is_idempotent(knowledge_schema: KnowledgeTestDB) -> None:
    db = knowledge_schema
    source = SourceRef("catalog", "providers")
    await _catalog_versions(db, source, 3)
    async with db.session_factory() as session, session.begin():
        assert await prune_retired(session, source) == 0
        assert await prune_retired(session, source) == 0


async def test_explicit_keep_overrides_the_rule(knowledge_schema: KnowledgeTestDB) -> None:
    db = knowledge_schema
    source = SourceRef("catalog", "providers")
    await _catalog_versions(db, source, 2)
    # Put the active generation back to retired by hand so a retired row exists, then add a second.
    async with db.session_factory() as session, session.begin():
        await session.execute(text("UPDATE generations SET status = 'retired'"))
        await session.execute(
            text(
                "INSERT INTO generations (source_kind, source_id, status, activated_at) VALUES "
                "('catalog', 'providers', 'retired', now() - interval '1 hour')"
            )
        )
    async with db.session_factory() as session, session.begin():
        assert await prune_retired(session, source, keep=1) == 1
    assert await rows(db, "SELECT count(*) FROM generations WHERE status = 'retired'") == [(1,)]
    async with db.session_factory() as session, session.begin():
        assert await prune_retired(session, source, keep=1) == 0
        assert await prune_retired(session, source) == 1  # the rule (keep 0) removes the last one
    assert await rows(db, "SELECT count(*) FROM generations") == [(0,)]


async def test_a_catalog_activation_never_touches_another_source(knowledge_schema: KnowledgeTestDB) -> None:
    db = knowledge_schema
    doc = SourceRef("document", "doc-a")
    clinics = SourceRef("catalog", "clinics")
    providers = SourceRef("catalog", "providers")
    for version in range(2):
        await ingest_once(db, doc, [doc_chunk("doc-a", 0, f"body v{version}")], meta("Doc", f"v{version}"))
    await ingest_once(db, clinics, [rec_chunk("clinic-1", 1, "clinic one")], meta("Clinics", "c"), by_unit=True)
    await _catalog_versions(db, providers, 1)

    others = (
        "SELECT g.id::text, g.xmin::text, c.id::text, c.xmin::text FROM generations g "
        "JOIN chunks c ON c.generation_id = g.id WHERE g.source_id <> 'providers' ORDER BY g.id, c.id"
    )
    before = await rows(db, others)
    assert before
    await _catalog_versions_from(db, providers, start=1, count=3)
    assert await rows(db, others) == before
    doc_status = dict(await rows(db, "SELECT status, count(*) FROM generations WHERE source_id = 'doc-a' GROUP BY 1"))
    assert doc_status == {"active": 1, "retired": 1}


async def _catalog_versions_from(db: KnowledgeTestDB, source: SourceRef, *, start: int, count: int) -> None:
    for version in range(start, start + count):
        chunks = [rec_chunk(f"prov-{i}", 1, f"provider {i} v{version}") for i in range(2)]
        await ingest_once(db, source, chunks, meta("Providers", f"v{version}"), by_unit=True)


async def test_catalog_rollback_is_a_reingest(knowledge_schema: KnowledgeTestDB) -> None:
    db = knowledge_schema
    source = SourceRef("catalog", "providers")
    good = [rec_chunk(f"prov-{i}", 1, f"provider {i} good") for i in range(3)]
    bad = [rec_chunk(f"prov-{i}", 1, f"provider {i} BAD") for i in range(3)]
    active_sql = (
        "SELECT c.document_id, c.ordinal, c.content_hash, c.text FROM chunks c JOIN generations g "
        "ON g.id = c.generation_id WHERE g.status = 'active' AND g.source_id = 'providers' "
        "ORDER BY c.document_id, c.ordinal"
    )
    await ingest_once(db, source, good, meta("Providers", "good"), by_unit=True)
    after_first = await rows(db, active_sql)
    await ingest_once(db, source, bad, meta("Providers", "bad"), by_unit=True)  # prunes the good generation
    assert await rows(db, active_sql) != after_first
    assert await rows(db, "SELECT count(*) FROM generations WHERE status = 'retired'") == [(0,)]

    await ingest_once(db, source, good, meta("Providers", "good"), by_unit=True)
    assert await rows(db, active_sql) == after_first
    assert await rows(db, "SELECT count(*) FROM generations WHERE status = 'retired'") == [(0,)]


async def test_record_document_status_writes_only_when_it_differs(knowledge_schema: KnowledgeTestDB) -> None:
    db = knowledge_schema
    source = SourceRef("document", "doc-a")
    assert await record_document_status(db.session_factory, source, "failed", document=meta()) is True
    before = await snapshot(db, "documents")
    assert await record_document_status(db.session_factory, source, "failed") is False
    assert await snapshot(db, "documents") == before  # A7: same status, same xmin
    assert await record_document_status(db.session_factory, source, "unchanged") is True
    assert await snapshot(db, "documents") != before

    # With no metadata a new row is the most restrictive audience, never wider.
    bare = SourceRef("document", "doc-bare")
    assert await record_document_status(db.session_factory, bare, "failed") is True
    assert await rows(db, "SELECT audience FROM documents WHERE source_id = 'doc-bare'") == [("admin",)]


async def test_retire_source_removes_chunks_from_the_active_count(knowledge_schema: KnowledgeTestDB) -> None:
    db = knowledge_schema
    a, b = SourceRef("document", "doc-a"), SourceRef("document", "doc-b")
    await ingest_once(db, a, [doc_chunk("doc-a", i, f"a {i}") for i in range(3)], meta())
    await ingest_once(db, b, [doc_chunk("doc-b", 0, "b 0")], meta("B"))

    assert await document_state(db.session_factory, a) == (_hash("x"), True)
    assert await vanished_sources(db.session_factory, "document", {"doc-b"}) == ["doc-a"]

    assert await retire_source(db.session_factory, a) is True
    assert await active_chunk_count(db.session_factory, a) == 0
    assert await active_chunk_count(db.session_factory) == 1
    assert await rows(db, "SELECT last_status FROM documents WHERE source_id = 'doc-a'") == [("deleted",)]
    assert await document_state(db.session_factory, a) == (_hash("x"), False)
    assert await retire_source(db.session_factory, a) is False  # nothing left to change


async def test_staging_is_batched_and_reports_each_batch(knowledge_schema: KnowledgeTestDB) -> None:
    db = knowledge_schema
    source = SourceRef("document", "big-doc")
    chunks = [doc_chunk("big-doc", i, f"body {i}") for i in range(130)]
    reported: list[int] = []
    generation_id = await stage_generation(
        db.session_factory, source, chunks, candidate_keys=[c.key for c in chunks], on_batch=reported.append
    )
    assert WRITE_BATCH == 64
    assert reported == [64, 128, 130]  # D-26, A21
    assert await rows(db, "SELECT count(*) FROM chunks WHERE generation_id = :g", g=generation_id) == [(130,)]


async def test_page_round_trip_follows_a19(knowledge_schema: KnowledgeTestDB) -> None:
    db = knowledge_schema
    doc = SourceRef("document", "doc-p")
    cat = SourceRef("catalog", "providers")

    await ingest_once(db, doc, [doc_chunk("doc-p", 0, "page three", page=3)], meta())
    await ingest_once(db, cat, [rec_chunk("E1", 1, "part one"), rec_chunk("E1", 2, "part two")], meta("providers"), by_unit=True)
    pages = dict(await rows(db, "SELECT ordinal, page FROM chunks"))
    assert pages["p3/0"] == 3
    assert pages["record"] is None and pages["record-2"] is None

    bad_cases = {
        "document chunk with no page": _chunk("d", "p1/0", None, "x"),
        "document chunk with page 0": _chunk("d", "p1/0", 0, "x"),
        "record chunk with a page": _chunk("d", "record", 1, "x"),
        "record-2 chunk with a page": _chunk("d", "record-2", 1, "x"),
        "record-1 is not a record ordinal": _chunk("d", "record-1", None, "x"),
    }
    for label, chunk in bad_cases.items():
        victim = SourceRef("document", "doc-bad")
        with pytest.raises(IntegrityError, match="ck_chunks_page_a19"):
            await stage_generation(db.session_factory, victim, [chunk], candidate_keys=[chunk.key])
        assert not await rows(db, "SELECT 1 FROM generations WHERE source_id = 'doc-bad'"), label


def test_repository_imports_no_temporal_or_embedder_client() -> None:
    source = inspect.getsource(repo)
    assert "temporalio" not in source
    assert "embedder" not in source.lower().replace("embedder client", "")
