"""Chunk store: generations, staging, embedding and activation (ING-05, D-23 to D-26).

Every test runs on the `knowledge_schema` fixture: a private schema inside knowledge_db,
so the live `public` tables the running service owns are never touched.
"""

from __future__ import annotations

import hashlib
import uuid

import pytest

from services.knowledge.repository.generations import (
    DocumentMeta,
    SourceRef,
    StagedChunk,
    active_chunk_count,
    activate_generation,
    pending_embeddings,
    stage_generation,
    store_embeddings,
)
from tests.knowledge.conftest import KnowledgeTestDB

pytestmark = pytest.mark.integration

MODEL = "sentence-transformers/all-MiniLM-L6-v2"


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _unit_vector(index: int) -> list[float]:
    vector = [0.0] * 384
    vector[index % 384] = 1.0
    return vector


def doc_chunk(document_id: str, n: int, body: str, *, page: int = 1) -> StagedChunk:
    """A document-source chunk: ordinal contains '/', page >= 1 (A19)."""
    return StagedChunk(
        document_id=document_id,
        ordinal=f"p{page}/{n}",
        page=page,
        section="Intro",
        clinic_id=None,
        audience="public",
        model=MODEL,
        dimension=384,
        chunker_version="chunker-1",
        content_hash=_hash(f"{document_id}|{n}|{body}"),
        text=body,
        token_count=max(1, len(body.split())),
    )


async def embed_all(db: KnowledgeTestDB, generation_id: uuid.UUID) -> int:
    """Fill every pending embedding with a unit vector; returns the rows filled."""
    filled = 0
    while True:
        pending = await pending_embeddings(db.session_factory, generation_id, 32)
        if not pending:
            return filled
        vectors = {row[0]: _unit_vector(filled + i) for i, row in enumerate(pending)}
        filled += await store_embeddings(db.session_factory, generation_id, vectors)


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

    meta = DocumentMeta(title="Tracer", audience="public", clinic_id=None, content_hash=_hash("tracer"))
    result = await activate_generation(
        db.session_factory, generation_id, source=source, document=meta, status="created"
    )

    assert await active_chunk_count(db.session_factory, source) == 3
    assert (result.carried, result.removed, result.already_active) == (0, 0, False)

    async with db.session_factory() as session:
        from sqlalchemy import text

        status = (
            await session.execute(
                text("SELECT last_status FROM documents WHERE source_kind = 'document' AND source_id = 'tracer-doc'")
            )
        ).scalar_one()
        vector = (
            await session.execute(
                text(
                    "SELECT embedding FROM chunks WHERE generation_id = :g AND ordinal = 'p1/0'"
                ),
                {"g": generation_id},
            )
        ).scalar_one()
    assert status == "created"
    # The column binds and reads back as text; a 384-element vector literal.
    values = [float(x) for x in str(vector).strip("[]").split(",")]
    assert len(values) == 384
