"""One full catalog-sync round on Temporal (07-02, FRESH-01).

Each test runs against a per-test schema with a fake embedder and a mutable fake catalog. The
expected re-embed count is computed independently of the workflow: the production renderer and
chunker are run over the fake catalog rows before and after an edit and the content hashes are
diffed per (document_id, ordinal).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import text

from libs.embedding import SUPPORTED_MODELS
from services.knowledge.activities.ingest import chunk_records
from services.knowledge.chunking import load_token_counter, record_fits
from services.knowledge.records.renderers import render_catalog
from services.knowledge.workflows.contracts import CORPUS_WORKFLOW_ID, SyncInput
from tests.knowledge.ingest.conftest import MODEL, FakeCatalog, snapshot
from tests.knowledge.sync.conftest import SyncEnv, run_sync, search_all, seed_catalog

pytestmark = pytest.mark.integration

NEW_SPECIALTY = "Hepatology"


def rendered_hashes(catalog: FakeCatalog) -> dict[tuple[str, str], str]:
    """(document_id, ordinal) -> content_hash of every catalog chunk the production renderer and
    chunker produce for the catalog rows as they stand now."""
    count_tokens = load_token_counter()
    rendered = render_catalog(
        catalog.clinics,
        catalog.departments,
        catalog.providers,
        catalog.templates,
        as_of=datetime.now(UTC).date(),
        fits=record_fits(SUPPORTED_MODELS[MODEL], count_tokens),
        count_tokens=count_tokens,
    )
    assert not rendered.failures
    kept, failed = chunk_records(rendered.records, MODEL, count_tokens)
    assert not failed
    return {(chunk.document_id, chunk.ordinal): chunk.content_hash for _, chunks in kept for chunk in chunks}


async def active_catalog_chunk_text(sf: Any, document_id: str) -> list[str]:
    async with sf() as session:
        rows = await session.execute(
            text(
                "SELECT c.text FROM chunks c JOIN generations g ON g.id = c.generation_id "
                "WHERE g.source_kind = 'catalog' AND g.status = 'active' AND c.document_id = :did "
                "ORDER BY c.ordinal"
            ),
            {"did": document_id},
        )
        return [row.text for row in rows]


async def active_catalog_chunk_count(sf: Any) -> int:
    async with sf() as session:
        return (
            await session.execute(
                text(
                    "SELECT count(*) FROM chunks c JOIN generations g ON g.id = c.generation_id "
                    "WHERE g.source_kind = 'catalog' AND g.status = 'active'"
                )
            )
        ).scalar_one()


async def document_snapshot(sf: Any) -> dict[str, list[tuple[Any, ...]]]:
    """Identity and xmin of every document-source row, to prove a catalog round never touches them."""
    async with sf() as session:
        chunks = await session.execute(
            text(
                "SELECT c.id::text, c.xmin::text FROM chunks c JOIN generations g ON g.id = c.generation_id "
                "WHERE g.source_kind = 'document' ORDER BY c.id"
            )
        )
        generations = await session.execute(
            text("SELECT id::text, xmin::text, status FROM generations WHERE source_kind = 'document' ORDER BY id")
        )
        documents = await session.execute(
            text("SELECT id::text, xmin::text, last_status FROM documents WHERE source_kind = 'document' ORDER BY id")
        )
        return {
            "chunks": [tuple(row) for row in chunks],
            "generations": [tuple(row) for row in generations],
            "documents": [tuple(row) for row in documents],
        }


async def last_run_input(env: SyncEnv, workflow_id: str) -> tuple[dict[str, Any], str | None]:
    """The input of a workflow's latest run, and the id of the workflow that started it as a child."""
    history = await env.client.get_workflow_handle(workflow_id).fetch_history()
    started = next(e for e in history.events if e.HasField("workflow_execution_started_event_attributes"))
    attrs = started.workflow_execution_started_event_attributes
    decoded = await env.client.data_converter.decode(list(attrs.input.payloads))
    parent = attrs.parent_workflow_execution.workflow_id or None
    return decoded[0], parent


# --- Task 1: a specialty edit becomes searchable text through one round -------------------------


async def test_specialty_edit_is_re_embedded_by_one_full_round(sync_env: SyncEnv) -> None:
    sf, catalog, embedder = sync_env.a.session_factory, sync_env.a.catalog, sync_env.a.embedder
    await seed_catalog(sync_env, ["network-faq"])  # one document too, so "documents are left alone" is real
    documents_before = await document_snapshot(sf)
    assert documents_before["chunks"], "precondition: the seed run stored document chunks"

    provider_id = catalog.providers[0]["id"]
    assert NEW_SPECIALTY not in " ".join(await active_catalog_chunk_text(sf, provider_id))
    before = rendered_hashes(catalog)
    embedded_before = embedder.texts_embedded

    catalog.provider(provider_id)["specialties"] = [NEW_SPECIALTY]
    after = rendered_hashes(catalog)
    changed = [key for key, digest in after.items() if before.get(key) != digest]
    # Every changed entity is single-part, so the by-unit restage equals the per-key hash diff.
    changed_entities = {document_id for document_id, _ in changed}
    assert all(ordinal == "record" for document_id, ordinal in after if document_id in changed_entities)
    total = await active_catalog_chunk_count(sf)
    assert total == len(before) == len(after)
    assert 1 <= len(changed) < total
    assert (provider_id, "record") in changed

    result = await run_sync(sync_env, SyncInput("full"))

    assert result.outcome == "ok" and result.mode == "full"
    assert set(result.statuses) == {"clinics", "departments", "providers"}
    assert NEW_SPECIALTY in " ".join(await active_catalog_chunk_text(sf, provider_id))
    assert embedder.texts_embedded - embedded_before == len(changed)
    assert result.embedded == len(changed)

    # The round was an ingest-corpus run started by the sync workflow with no documents.
    run_input, parent = await last_run_input(sync_env, CORPUS_WORKFLOW_ID)
    assert run_input["document_ids"] == [] and run_input["include_catalog"] is True
    assert parent is not None and parent.startswith("test-sync-")

    # Documents were neither re-read nor rewritten.
    assert await document_snapshot(sf) == documents_before


# --- Task 2: nothing changed, nothing embedded; clinic and department edits are searchable ------


async def test_no_change_round_embeds_and_writes_nothing(sync_env: SyncEnv) -> None:
    sf, embedder = sync_env.a.session_factory, sync_env.a.embedder
    await seed_catalog(sync_env)
    first = await run_sync(sync_env, SyncInput("full"))
    assert first.outcome == "ok" and set(first.statuses.values()) == {"unchanged"}

    embedded, calls = embedder.texts_embedded, len(embedder.calls)
    chunks, generations = await snapshot(sf, "chunks"), await snapshot(sf, "generations")
    assert chunks and generations

    second = await run_sync(sync_env, SyncInput("full"))

    assert second.outcome == "ok" and second.embedded == 0
    assert second.statuses == {"clinics": "unchanged", "departments": "unchanged", "providers": "unchanged"}
    assert embedder.texts_embedded == embedded and len(embedder.calls) == calls
    assert await snapshot(sf, "chunks") == chunks
    assert await snapshot(sf, "generations") == generations


async def test_clinic_and_department_detail_edits_are_searchable_after_one_round(sync_env: SyncEnv) -> None:
    catalog = sync_env.a.catalog
    old_clinic, old_department = "Alder Grove Clinic", "Podiatry Studio"
    new_clinic, new_department = "Birch Hollow Centre", "Sleep Laboratory"
    assert not set(old_clinic.split()) & set(new_clinic.split())
    assert not set(old_department.split()) & set(new_department.split())

    clinic_id = catalog.add_clinic(old_clinic, "UTC", key="edit-clinic")
    department_id = catalog.add_department(clinic_id, old_department, key="edit-department")
    provider_id = catalog.add_provider(department_id, "Dr. Mira Okafor", ["Podiatry"], [(1, "09:00", "12:00")])
    ours = {clinic_id, department_id, provider_id}

    await run_sync(sync_env, SyncInput("full"))
    rows = [row for row in await search_all(sync_env) if row.document_id in ours]
    # Precondition: the old details are what the index holds before the edit.
    assert any(row.document_id == clinic_id and old_clinic in row.text and old_department in row.text for row in rows)
    assert any(row.document_id == department_id and old_department in row.text for row in rows)

    next(row for row in catalog.clinics if row["id"] == clinic_id).update(name=new_clinic, timezone="Europe/Berlin")
    next(row for row in catalog.departments if row["id"] == department_id).update(name=new_department)

    result = await run_sync(sync_env, SyncInput("full"))
    assert result.outcome == "ok"

    rows = [row for row in await search_all(sync_env) if row.document_id in ours]
    assert any(
        row.document_id == clinic_id
        and new_clinic in row.text
        and "Europe/Berlin" in row.text
        and new_department in row.text
        for row in rows
    )
    assert any(row.document_id == department_id and new_department in row.text for row in rows)
    assert {row.document_id for row in rows} == ours
    for row in rows:
        assert old_clinic not in row.text and old_department not in row.text, row.document_id
