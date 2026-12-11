"""The activity chain on one real document, and the A16 refusal (05-07 Task 1, the tracer).

Activity bodies run through `ActivityEnvironment.run` in the order the workflow will use them.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text
from temporalio.exceptions import ApplicationError

from scripts.corpus_content import DocumentSpec, Heading, Para
from scripts.generate_corpus import render_pdf
from services.knowledge.activities.ingest import parse_and_chunk
from services.knowledge.chunking import ChunkContext, load_token_counter
from services.knowledge.corpus import load_manifest, read_verified_bytes
from services.knowledge.workflows.contracts import (
    EMBED_BATCHES_PER_CALL,
    ActivateInput,
    DocumentRef,
    EmbedInput,
    StageDocumentInput,
    StatusInput,
)
from tests.knowledge.ingest.conftest import MODEL, ActivitiesEnv, snapshot

pytestmark = pytest.mark.integration


def _expected_chunk_count(root: Path, document_id: str) -> int:
    manifest = load_manifest(root)
    entry = next(item for item in manifest.documents if item.document_id == document_id)
    ctx = ChunkContext(entry.document_id, entry.doc_type, entry.audience, None, MODEL)
    chunks = parse_and_chunk(document_id, read_verified_bytes(root, entry), ctx, load_token_counter())
    return len(chunks)


async def test_one_document_through_the_activity_chain(activities_env: ActivitiesEnv) -> None:
    env, acts, sf = activities_env.env, activities_env.activities, activities_env.session_factory
    ref = DocumentRef("network-faq")
    expected = _expected_chunk_count(activities_env.corpus_root, "network-faq")
    assert expected > 1

    prepared = await env.run(acts.prepare_document, ref)
    assert prepared.status == "changed"
    assert len(prepared.document_hash) == 64

    staged = await env.run(acts.stage_document, StageDocumentInput(ref, prepared.document_hash))
    assert staged.generation_id is not None
    assert staged.to_embed == expected and staged.total == expected and staged.unchanged == 0

    while True:
        embedded = await env.run(acts.embed_chunks, EmbedInput(staged.generation_id, EMBED_BATCHES_PER_CALL))
        if embedded.remaining == 0:
            break
    assert activities_env.embedder.texts_embedded == expected

    activated = await env.run(
        acts.activate_generation,
        ActivateInput(staged.generation_id, "document", "network-faq", None, prepared.document_hash),
    )
    assert activated.status == "created"

    async with sf() as session:
        total, nulls, pages, models, dims = (
            await session.execute(
                text(
                    "SELECT count(*), count(*) FILTER (WHERE embedding IS NULL), "
                    "count(*) FILTER (WHERE page IS NOT NULL AND page >= 1), "
                    "array_agg(DISTINCT model), array_agg(DISTINCT dimension) "
                    "FROM chunks c JOIN generations g ON g.id = c.generation_id WHERE g.status = 'active'"
                )
            )
        ).one()
    assert total == expected and nulls == 0 and pages == expected
    assert models == [MODEL] and dims == [384]

    again = await env.run(acts.prepare_document, ref)
    assert again.status == "unchanged" and again.document_hash == prepared.document_hash
    chunks_before, generations_before = await snapshot(sf, "chunks"), await snapshot(sf, "generations")
    assert await env.run(acts.record_status, _status("network-faq", "unchanged")) is True  # last_status moves
    assert await snapshot(sf, "chunks") == chunks_before
    assert await snapshot(sf, "generations") == generations_before


def _status(source_id: str, status: str) -> StatusInput:
    return StatusInput("document", source_id, status)


async def test_pinned_patient_shaped_pdf_is_refused(activities_env: ActivitiesEnv) -> None:
    """A16: a manifest-pinned PDF that carries a medical record number and a phone number is
    refused at staging with ids and the pattern kind only, and nothing is stored."""
    root = activities_env.corpus_root
    spec = DocumentSpec(
        document_id="clinic-a-faq",
        title="Clinic FAQ",
        doc_type="faq",
        audience="public",
        clinic_slug="clinic-a",
        header_text="Northbridge Family Clinic | Clinic FAQ",
        footer_label="Synthetic demo content",
        elements=(
            Heading(1, "Clinic FAQ"),
            Heading(2, "Records"),
            Para("The record is filed under MRN 83920417 for the front desk."),
            Para("Call the clinic on +1 555 014 7293 to ask about a record."),
        ),
    )
    data, pages = render_pdf(spec, 20261208)
    (root / "clinic-a-faq.pdf").write_bytes(data)
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    for entry in manifest["documents"]:
        if entry["document_id"] == "clinic-a-faq":
            entry.update(sha256=hashlib.sha256(data).hexdigest(), size_bytes=len(data), pages=pages)
    manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")

    env, acts, sf = activities_env.env, activities_env.activities, activities_env.session_factory
    ref = DocumentRef("clinic-a-faq", clinic_id=str(uuid.uuid4()))
    prepared = await env.run(acts.prepare_document, ref)  # the pin verifies
    with pytest.raises(ApplicationError) as caught:
        await env.run(acts.stage_document, StageDocumentInput(ref, prepared.document_hash))

    error = caught.value
    assert error.type == "PatientShapedText" and error.non_retryable
    message = str(error)
    assert "clinic-a-faq" in message and "page=" in message and "pattern=" in message
    assert "83920417" not in message and "555 014" not in message and "MRN" not in message
    async with sf() as session:
        generations = (await session.execute(text("SELECT count(*) FROM generations"))).scalar_one()
        chunks = (await session.execute(text("SELECT count(*) FROM chunks"))).scalar_one()
    assert generations == 0 and chunks == 0
