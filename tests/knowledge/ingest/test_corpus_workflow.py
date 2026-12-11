"""The corpus parent and catalog children end to end on Temporal (05-07 Task 3).

Everything runs against a per-test schema with a fake embedder and a mutable fake catalog:
statuses, document and record failure isolation, unchanged re-runs, one-edit replacement,
deactivation, clinic resolution, workflow ids, the failure cap, once-per-run catalog staging,
heartbeats, the stage timeout from the run input and the run audit.
"""

from __future__ import annotations

import dataclasses
import json
import shutil
import time
from datetime import date
from dataclasses import dataclass
from typing import Any

import pytest
from pymongo import AsyncMongoClient
from sqlalchemy import text
from temporalio.client import WorkflowFailureError, WorkflowHandle
from temporalio.exceptions import ActivityError, ApplicationError, WorkflowAlreadyStartedError

from libs.audit.writer import AUDIT_COLLECTION_NAME
from libs.config import shared_settings
from libs.embedding import SUPPORTED_MODELS
from libs.temporal import start_ingest
from libs.temporal_policies import KNOWLEDGE_TASK_QUEUE
from scripts.corpus_content import CLINIC_NAMES
from services.knowledge.activities import ingest as activities_module
from services.knowledge.activities.ingest import parse_and_chunk
from services.knowledge.chunking import ChunkContext, load_token_counter, record_fits
from services.knowledge.corpus import load_manifest, read_verified_bytes
from services.knowledge.records.renderers import RecordFailure, render_catalog
from services.knowledge.workflows import contracts
from services.knowledge.workflows.contracts import (
    ACT_EMBED_CHUNKS,
    ACT_STAGE_CATALOG,
    CATALOG_ENTITY_TYPES,
    CORPUS_WORKFLOW_ID,
    ENTITY_TYPE_OF_SOURCE,
    RECORD_ERROR_TYPES,
    RECORD_FAILURE_SAMPLE,
    CatalogStageInput,
    IngestCorpusInput,
    catalog_workflow_id,
    document_workflow_id,
)
from services.knowledge.workflows.ingest import IngestCorpusWorkflow
from tests.knowledge.ingest.conftest import (
    MODEL,
    FakeCatalog,
    IngestEnv,
    add_oversized_entities,
    decoded_activity_results,
    edit_clause,
    snapshot,
    words,
)

pytestmark = pytest.mark.integration

CORPUS_DOCUMENTS = 13
CLINIC_B_DOCUMENTS = 4


# --- helpers -------------------------------------------------------------------------------


@dataclass
class Run:
    handle: WorkflowHandle
    payload: dict[str, Any]  # the CorpusResult as a dict, from the result or the failure details
    error: WorkflowFailureError | None

    @property
    def results(self) -> dict[tuple[str, str], dict[str, Any]]:
        return {(r["source_kind"], r["source_id"]): r for r in self.payload["results"]}

    def status(self, kind: str, source_id: str) -> str:
        return self.results[(kind, source_id)]["status"]

    def statuses(self) -> set[str]:
        return {r["status"] for r in self.payload["results"]}


async def run_corpus(env: IngestEnv, inp: IngestCorpusInput | None = None) -> Run:
    handle = await start_ingest(
        env.client,
        IngestCorpusWorkflow.run,
        inp or IngestCorpusInput(),
        workflow_id=CORPUS_WORKFLOW_ID,
        task_queue=KNOWLEDGE_TASK_QUEUE,
    )
    try:
        result = await handle.result()
    except WorkflowFailureError as err:
        assert isinstance(err.cause, ApplicationError)
        assert err.cause.type == contracts.RUN_FAILED_TYPE, err.cause
        return Run(handle, err.cause.details[0], err)
    return Run(handle, dataclasses.asdict(result), None)


async def all_snapshots(sf: Any) -> dict[str, list[tuple[Any, ...]]]:
    return {table: await snapshot(sf, table) for table in ("chunks", "generations", "documents")}


async def history_events(env: IngestEnv, workflow_id: str) -> list[Any]:
    return list((await env.client.get_workflow_handle(workflow_id).fetch_history()).events)


def scheduled_names(events: list[Any]) -> list[str]:
    return [
        e.activity_task_scheduled_event_attributes.activity_type.name
        for e in events
        if e.HasField("activity_task_scheduled_event_attributes")
    ]


async def active_catalog_chunks(sf: Any, source_id: str) -> list[Any]:
    async with sf() as session:
        rows = await session.execute(
            text(
                "SELECT c.document_id, c.ordinal, c.page, c.audience, c.clinic_id::text AS clinic_id, c.section "
                "FROM chunks c JOIN generations g ON g.id = c.generation_id "
                "WHERE g.source_kind = 'catalog' AND g.source_id = :sid AND g.status = 'active' "
                "ORDER BY c.document_id, c.ordinal"
            ),
            {"sid": source_id},
        )
        return list(rows)


def ordinals_for(count: int) -> list[str]:
    return ["record"] + [f"record-{k}" for k in range(2, count + 1)]


def by_entity(chunks: list[Any]) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {}
    for chunk in chunks:
        grouped.setdefault(chunk.document_id, []).append(chunk.ordinal)
    return grouped


def provider_clinic(catalog: FakeCatalog, provider_id: str) -> str:
    department = next(d for d in catalog.departments if d["id"] == catalog.provider(provider_id)["department_id"])
    return department["clinic_id"]


# --- the full run ----------------------------------------------------------------------------


async def test_full_run_creates_every_source(ingest_env: IngestEnv) -> None:
    sf, catalog = ingest_env.a.session_factory, ingest_env.a.catalog
    started = time.monotonic()
    run = await run_corpus(ingest_env)
    elapsed = time.monotonic() - started

    assert run.error is None
    assert len(run.payload["results"]) == CORPUS_DOCUMENTS + 3
    assert run.statuses() == {"created"}
    assert run.payload["failures"] == [] and run.payload["record_failure_count"] == 0

    async with sf() as session:
        stored = dict(
            (row.source_kind + ":" + row.source_id, row.last_status)
            for row in await session.execute(text("SELECT source_kind, source_id, last_status FROM documents"))
        )
    assert stored == {f"{kind}:{sid}": r["status"] for (kind, sid), r in run.results.items()}

    # Every active entity has at least one part; ordinals have no gap; document_id is the entity id.
    expected_clinic = {c["id"]: c["id"] for c in catalog.clinics}
    expected_clinic.update({d["id"]: d["clinic_id"] for d in catalog.departments})
    expected_clinic.update({p["id"]: provider_clinic(catalog, p["id"]) for p in catalog.providers})
    entities = {
        "clinics": {c["id"] for c in catalog.clinics},
        "departments": {d["id"] for d in catalog.departments},
        "providers": {p["id"] for p in catalog.providers},
    }
    part_counts: dict[str, int] = {}
    for source_id in CATALOG_ENTITY_TYPES:
        chunks = await active_catalog_chunks(sf, source_id)
        grouped = by_entity(chunks)
        assert set(grouped) == entities[source_id]
        for entity_id, ordinals in grouped.items():
            assert ordinals == ordinals_for(len(ordinals)), "ordinals have a gap"
            part_counts[entity_id] = len(ordinals)
        assert {c.audience for c in chunks} == {"public"}
        assert all(c.clinic_id == expected_clinic[c.document_id] for c in chunks)
        assert all(c.page is None for c in chunks)  # A19: a record has no PDF page
        assert {c.section for c in chunks} == {ENTITY_TYPE_OF_SOURCE[source_id]}
        result = run.results[("catalog", source_id)]
        assert len(grouped) == result["entities_stored"] == result["entities_active"]
        assert result["failed_count"] == 0 and result["failed_sample"] == []

    async with sf() as session:
        document_chunks = (
            await session.execute(
                text(
                    "SELECT count(*), count(*) FILTER (WHERE page >= 1), count(*) FILTER (WHERE embedding IS NULL) "
                    "FROM chunks c JOIN generations g ON g.id = c.generation_id "
                    "WHERE g.source_kind = 'document' AND g.status = 'active'"
                )
            )
        ).one()
        total = (await session.execute(text("SELECT count(*) FROM chunks"))).scalar_one()
    assert document_chunks[0] > 100 and document_chunks[0] == document_chunks[1] and document_chunks[2] == 0
    print(  # noqa: T201 - recorded in the plan summary
        f"FULL-RUN seconds={elapsed:.1f} chunks={total} document_chunks={document_chunks[0]} "
        f"catalog={ {s: sum(len(v) for v in by_entity(await active_catalog_chunks(sf, s)).values()) for s in CATALOG_ENTITY_TYPES} } "
        f"multi_part={ {k: v for k, v in part_counts.items() if v > 1} }"
    )


async def test_second_and_third_runs_write_nothing(ingest_env: IngestEnv) -> None:
    sf, embedder = ingest_env.a.session_factory, ingest_env.a.embedder
    await run_corpus(ingest_env)
    first = await all_snapshots(sf)
    embedded = embedder.texts_embedded

    second = await run_corpus(ingest_env)
    assert second.error is None and second.statuses() == {"unchanged"}
    assert embedder.texts_embedded == embedded
    after_second = await all_snapshots(sf)
    assert after_second["chunks"] == first["chunks"]
    assert after_second["generations"] == first["generations"]

    third = await run_corpus(ingest_env)
    assert third.statuses() == {"unchanged"}
    assert await all_snapshots(sf) == after_second


async def test_one_edit_replaces_only_changed_chunks(ingest_env: IngestEnv) -> None:
    root, embedder = ingest_env.a.corpus_root, ingest_env.a.embedder
    await run_corpus(ingest_env)

    def keyed(document_id: str) -> dict[tuple[str, str], str]:
        manifest = load_manifest(root)
        entry = next(d for d in manifest.documents if d.document_id == document_id)
        ctx = ChunkContext(entry.document_id, entry.doc_type, entry.audience, None, MODEL)
        chunks = parse_and_chunk(document_id, read_verified_bytes(root, entry), ctx, load_token_counter())
        return {(c.document_id, c.ordinal): c.content_hash for c in chunks}

    before = keyed("network-appointment-policy")
    edit_clause(root, "network-appointment-policy", "at most three future appointments", "at most four future appointments")
    after = keyed("network-appointment-policy")
    changed = sum(1 for key, digest in after.items() if before.get(key) != digest)
    assert 1 <= changed < len(after)

    embedded = embedder.texts_embedded
    run = await run_corpus(ingest_env)
    assert run.error is None
    assert run.status("document", "network-appointment-policy") == "replaced"
    assert embedder.texts_embedded - embedded == changed
    others = {key: r["status"] for key, r in run.results.items() if key != ("document", "network-appointment-policy")}
    assert set(others.values()) == {"unchanged"}


# --- document failures -----------------------------------------------------------------------


async def test_image_only_fixture_fails_its_document_and_the_run(ingest_env: IngestEnv) -> None:
    sf = ingest_env.a.session_factory
    run = await run_corpus(ingest_env, IngestCorpusInput(include_image_only=True))

    assert run.error is not None
    failed = run.results[("document", "fixture-image-only")]
    assert failed["status"] == "failed" and failed["error_type"] == "OcrRequired" and failed["page"] == 2
    corpus = [r for (kind, sid), r in run.results.items() if kind == "document" and sid != "fixture-image-only"]
    assert len(corpus) == CORPUS_DOCUMENTS and {r["status"] for r in corpus} == {"created"}
    assert run.payload["failures"] == ["fixture-image-only:OcrRequired"]
    async with sf() as session:
        status = (
            await session.execute(text("SELECT last_status FROM documents WHERE source_id = 'fixture-image-only'"))
        ).scalar_one()
    assert status == "failed"
    description = await run.handle.describe()
    assert description.status.name == "FAILED"


async def test_unknown_clinic_fails_only_its_documents(ingest_env: IngestEnv) -> None:
    ingest_env.a.catalog.remove_clinic(CLINIC_NAMES["clinic-b"])
    run = await run_corpus(ingest_env)

    assert run.error is not None
    manifest = load_manifest(ingest_env.a.corpus_root)
    clinic_b = {d.document_id for d in manifest.documents if d.clinic_slug == "clinic-b"}
    assert len(clinic_b) == CLINIC_B_DOCUMENTS
    for document_id in clinic_b:
        result = run.results[("document", document_id)]
        assert result["status"] == "failed" and result["error_type"] == "UnknownClinic"
    others = {k: r["status"] for k, r in run.results.items() if k[0] == "document" and k[1] not in clinic_b}
    assert set(others.values()) == {"created"} and len(others) == CORPUS_DOCUMENTS - CLINIC_B_DOCUMENTS
    events = await history_events(ingest_env, CORPUS_WORKFLOW_ID)
    started = [
        e.start_child_workflow_execution_initiated_event_attributes.workflow_id
        for e in events
        if e.HasField("start_child_workflow_execution_initiated_event_attributes")
    ]
    assert not any(workflow_id.removeprefix("ingest-document-") in clinic_b for workflow_id in started)
    assert set(started) >= {catalog_workflow_id(entity) for entity in CATALOG_ENTITY_TYPES}


async def test_stray_pdf_fails_plan_run_before_any_child(ingest_env: IngestEnv) -> None:
    root = ingest_env.a.corpus_root
    shutil.copy(root / "network-faq.pdf", root / "stray.pdf")
    handle = await start_ingest(
        ingest_env.client, IngestCorpusWorkflow.run, IngestCorpusInput(),
        workflow_id=CORPUS_WORKFLOW_ID, task_queue=KNOWLEDGE_TASK_QUEUE,
    )
    with pytest.raises(WorkflowFailureError) as caught:
        await handle.result()
    cause = caught.value.cause
    assert isinstance(cause, ActivityError) and isinstance(cause.cause, ApplicationError)
    assert cause.cause.type == "UnmanifestedFile"
    events = await history_events(ingest_env, CORPUS_WORKFLOW_ID)
    assert not any(e.HasField("start_child_workflow_execution_initiated_event_attributes") for e in events)


async def test_a_plan_run_failure_writes_one_failure_audit_entry_and_a_readable_error_type(
    ingest_env: IngestEnv, mongo_client: AsyncMongoClient
) -> None:
    """05 review WR-06: the real failure is WorkflowFailureError > ActivityError > ApplicationError;
    the CLI prints the inner type, and the failed run still leaves an audit entry."""
    from services.knowledge.ingest_cli import format_failure  # noqa: PLC0415

    ingest_env.a.activities._mongo = mongo_client
    collection = mongo_client[shared_settings.mongo_db_name][AUDIT_COLLECTION_NAME]
    root = ingest_env.a.corpus_root
    shutil.copy(root / "network-faq.pdf", root / "stray.pdf")
    handle = await start_ingest(
        ingest_env.client, IngestCorpusWorkflow.run, IngestCorpusInput(),
        workflow_id=CORPUS_WORKFLOW_ID, task_queue=KNOWLEDGE_TASK_QUEUE,
    )
    run_id = handle.result_run_id
    try:
        with pytest.raises(WorkflowFailureError) as caught:
            await handle.result()
        assert isinstance(caught.value.cause, ActivityError), "the wrapper the old code stopped at"
        printed = format_failure(caught.value, run_id=run_id or "")
        assert printed["error_type"] == "UnmanifestedFile"
        assert printed["status"] == "failed"

        entries = [doc async for doc in collection.find({"action": "knowledge.ingest", "entity_id": run_id})]
        assert len(entries) == 1
        assert entries[0]["outcome"] == "failure"
        assert entries[0]["changes"]["fields"] == ["plan_failed=1"]
    finally:
        await collection.delete_many({"action": "knowledge.ingest", "entity_id": run_id})


async def test_a_manifest_that_would_retire_every_active_document_fails_plan_run(ingest_env: IngestEnv) -> None:
    """05 review WR-03: keeping one document of thirteen is an edit; keeping none of the active
    ones is a truncated corpus. The run is refused and nothing is retired."""
    sf, root = ingest_env.a.session_factory, ingest_env.a.corpus_root
    await run_corpus(ingest_env)

    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    first, *rest = manifest["documents"]
    replacement = dict(first, document_id="brand-new-document", path="brand-new-document.pdf")
    (root / first["path"]).rename(root / replacement["path"])
    for entry in rest:
        (root / entry["path"]).unlink()
    manifest["documents"] = [replacement]
    manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")

    handle = await start_ingest(
        ingest_env.client, IngestCorpusWorkflow.run, IngestCorpusInput(),
        workflow_id=CORPUS_WORKFLOW_ID, task_queue=KNOWLEDGE_TASK_QUEUE,
    )
    with pytest.raises(WorkflowFailureError) as caught:
        await handle.result()
    cause = caught.value.cause
    assert isinstance(cause, ActivityError) and isinstance(cause.cause, ApplicationError)
    assert cause.cause.type == "ManifestInvalid"
    async with sf() as session:
        retired = (await session.execute(text("SELECT count(*) FROM generations WHERE status = 'retired'"))).scalar_one()
    assert retired == 0


async def test_filtered_run_and_dropped_document(ingest_env: IngestEnv) -> None:
    sf, root = ingest_env.a.session_factory, ingest_env.a.corpus_root
    await run_corpus(ingest_env)

    filtered = await run_corpus(ingest_env, IngestCorpusInput(document_ids=["network-faq"], include_catalog=False))
    assert list(filtered.results) == [("document", "network-faq")]
    assert filtered.status("document", "network-faq") == "unchanged"
    async with sf() as session:  # nothing else was retired
        retired = (await session.execute(text("SELECT count(*) FROM generations WHERE status = 'retired'"))).scalar_one()
    assert retired == 0

    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["documents"] = [d for d in manifest["documents"] if d["document_id"] != "admin-records-access-review"]
    manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
    (root / "admin-records-access-review.pdf").unlink()

    full = await run_corpus(ingest_env)
    assert full.error is None
    assert full.status("document", "admin-records-access-review") == "deleted"
    async with sf() as session:
        row = (
            await session.execute(
                text(
                    "SELECT d.last_status, (SELECT count(*) FROM generations g WHERE g.source_id = d.source_id "
                    "AND g.status = 'active') FROM documents d WHERE d.source_id = 'admin-records-access-review'"
                )
            )
        ).one()
    assert tuple(row) == ("deleted", 0)


# --- catalog entities -------------------------------------------------------------------------


async def test_oversized_entity_is_stored_whole_as_parts(ingest_env: IngestEnv) -> None:
    sf, catalog, embedder = ingest_env.a.session_factory, ingest_env.a.catalog, ingest_env.a.embedder
    _, _, provider_id = add_oversized_entities(catalog)
    run = await run_corpus(ingest_env)
    assert run.status("catalog", "providers") == "created"

    chunks = [c for c in await active_catalog_chunks(sf, "providers") if c.document_id == provider_id]
    parts = len(chunks)
    assert parts >= 2 and [c.ordinal for c in chunks] == ordinals_for(parts)
    async with sf() as session:
        joined = " ".join(
            row.text
            for row in await session.execute(
                text(
                    "SELECT c.text FROM chunks c JOIN generations g ON g.id = c.generation_id "
                    "WHERE g.source_id = 'providers' AND g.status = 'active' AND c.document_id = :d"
                ),
                {"d": provider_id},
            )
        )
    provider = catalog.provider(provider_id)
    assert all(specialty in joined for specialty in provider["specialties"])
    assert joined.count(" to ") >= 21, "every weekly window is present"

    before_snapshot = await all_snapshots(sf)
    second = await run_corpus(ingest_env)
    assert second.statuses() == {"unchanged"}
    after_second = await all_snapshots(sf)
    assert after_second["chunks"] == before_snapshot["chunks"]
    assert after_second["generations"] == before_snapshot["generations"]

    # Remove one Monday window: the whole entity is restaged, nothing else changes.
    monday = next(t for t in catalog.templates if t["provider_id"] == provider_id and t["day_of_week"] == 0)
    catalog.templates.remove(monday)
    embedded = embedder.texts_embedded
    third = await run_corpus(ingest_env)
    assert third.status("catalog", "providers") == "replaced"
    assert third.status("catalog", "clinics") == "unchanged" and third.status("catalog", "departments") == "unchanged"
    new_chunks = [c for c in await active_catalog_chunks(sf, "providers") if c.document_id == provider_id]
    new_parts = len(new_chunks)
    assert 1 <= new_parts <= parts and [c.ordinal for c in new_chunks] == ordinals_for(new_parts)
    assert embedder.texts_embedded - embedded == new_parts, "every part of the entity was restaged and embedded"

    stage = (await decoded_activity_results(ingest_env.client, CORPUS_WORKFLOW_ID, ACT_STAGE_CATALOG))[-1]
    providers_stage = next(r for r in stage["results"] if r["source_id"] == "providers")
    activations = await decoded_activity_results(
        ingest_env.client, catalog_workflow_id("providers"), contracts.ACT_ACTIVATE_GENERATION
    )
    assert activations[-1]["removed"] == providers_stage["removed"] == parts - new_parts
    # Entities that did not change keep their row ids: they were carried, not rewritten.
    after = await all_snapshots(sf)
    other_provider_rows = {row[0] for row in before_snapshot["chunks"]} & {row[0] for row in after["chunks"]}
    assert len(other_provider_rows) >= 1


async def test_deactivated_provider_disappears(ingest_env: IngestEnv) -> None:
    sf, catalog = ingest_env.a.session_factory, ingest_env.a.catalog
    _, _, provider_id = add_oversized_entities(catalog)
    await run_corpus(ingest_env)
    assert len([c for c in await active_catalog_chunks(sf, "providers") if c.document_id == provider_id]) >= 2

    catalog.provider(provider_id)["is_active"] = False
    run = await run_corpus(ingest_env)
    assert run.status("catalog", "providers") == "replaced"
    assert not [c for c in await active_catalog_chunks(sf, "providers") if c.document_id == provider_id]
    assert run.results[("catalog", "providers")]["failed_count"] == 0


async def test_provider_turning_unsafe_loses_all_chunks(ingest_env: IngestEnv) -> None:
    sf, catalog = ingest_env.a.session_factory, ingest_env.a.catalog
    _, _, provider_id = add_oversized_entities(catalog)
    await run_corpus(ingest_env)
    assert [c for c in await active_catalog_chunks(sf, "providers") if c.document_id == provider_id]

    catalog.provider(provider_id)["full_name"] = "Dr. Rowan 1234567"
    run = await run_corpus(ingest_env)
    assert run.error is None
    result = run.results[("catalog", "providers")]
    assert result["status"] == "replaced" and result["failed_count"] == 1
    assert not [c for c in await active_catalog_chunks(sf, "providers") if c.document_id == provider_id]


@pytest.mark.parametrize("scope", ["all", "corpus-clinics"])
async def test_catalog_scope(ingest_env: IngestEnv, scope: str) -> None:
    sf, catalog = ingest_env.a.session_factory, ingest_env.a.catalog
    other_clinic = catalog.add_clinic("Harbourside Walk-in Centre", "Europe/London")
    other_department = catalog.add_department(other_clinic, "Urgent Care")
    other_provider = catalog.add_provider(other_department, "Dr. Imogen Hale", ["Urgent Care"])
    ingest_env.a.activities._catalog_scope = scope

    run = await run_corpus(ingest_env)
    assert run.error is None
    stored: set[str] = set()
    for source_id in CATALOG_ENTITY_TYPES:
        stored |= set(by_entity(await active_catalog_chunks(sf, source_id)))
    others = {other_clinic, other_department, other_provider}
    if scope == "all":
        assert others <= stored
    else:
        assert not (others & stored)
        resolved = {catalog.clinic_id_of(name) for name in CLINIC_NAMES.values()}
        for source_id in CATALOG_ENTITY_TYPES:
            assert {c.clinic_id for c in await active_catalog_chunks(sf, source_id)} <= resolved


async def test_corpus_clinics_scope_with_an_unresolved_clinic_fails_catalog_staging(ingest_env: IngestEnv) -> None:
    ingest_env.a.catalog.remove_clinic(CLINIC_NAMES["clinic-b"])
    ingest_env.a.activities._catalog_scope = "corpus-clinics"
    run = await run_corpus(ingest_env)
    for source_id in CATALOG_ENTITY_TYPES:
        result = run.results[("catalog", source_id)]
        assert result["status"] == "failed" and result["error_type"] == "UnknownClinic"


async def test_bad_catalog_records_fail_alone(ingest_env: IngestEnv, monkeypatch: pytest.MonkeyPatch) -> None:
    sf, catalog = ingest_env.a.session_factory, ingest_env.a.catalog
    department = catalog.departments[0]["id"]
    digits = catalog.add_provider(department, "Dr. Casey 1234567", ["Family Medicine"])
    phone = catalog.add_provider(department, "Dr. Jordan +1 555 014 7293", ["Family Medicine"])
    marker = "zzflagged"
    specialties = [words(f"spec-{n}", 110) for n in range(9)] + [f"zz {marker} {words('tail', 80)}"]
    multi = catalog.add_provider(department, "Dr. Morgan Reyes", specialties)

    # Precondition: the third provider really is multi-part and the marker sits in its last part only.
    count_tokens = load_token_counter()
    probe = render_catalog(
        catalog.clinics, catalog.departments, catalog.providers, catalog.templates,
        as_of=date(2026, 12, 10),
        fits=record_fits(SUPPORTED_MODELS[MODEL], count_tokens),
        count_tokens=count_tokens,
    )
    parts = next(r.parts for r in probe.records if r.entity_id == multi)
    assert len(parts) >= 2
    assert [marker in part for part in parts] == [False] * (len(parts) - 1) + [True]

    # The department and clinic records also print a provider's specialties, so the stand-in
    # detector hit is limited to provider parts (stored text starts with the entity type).
    original = activities_module.find_patient_shaped
    monkeypatch.setattr(
        activities_module,
        "find_patient_shaped",
        lambda value: "digit_run" if marker in value and value.startswith("provider\n") else original(value),
    )
    recorded: list[tuple[str, dict[str, Any]]] = []

    class Recorder:
        def info(self, event: str, **kwargs: Any) -> None:
            recorded.append((event, kwargs))

        warning = info

    monkeypatch.setattr(activities_module, "log", Recorder())
    counter = activities_module.RECORDS_FAILED_TOTAL
    before = {
        error_type: counter.labels(entity_type="provider", error_type=error_type)._value.get()
        for error_type in RECORD_ERROR_TYPES
    }

    run = await run_corpus(ingest_env)
    assert run.error is None, "record failures alone never fail the run"
    providers = run.results[("catalog", "providers")]
    assert providers["status"] in {"created", "replaced"}
    assert providers["failed_count"] == 3
    sample = providers["failed_sample"]
    assert {s["entity_id"] for s in sample[:2]} == {digits, phone}
    assert [s["error_type"] for s in sample] == ["UnsafeField", "UnsafeField", "PatientShapedText"]
    assert sample[2]["entity_id"] == multi
    assert providers["entities_active"] - providers["entities_stored"] == 3

    stored = by_entity(await active_catalog_chunks(sf, "providers"))
    assert not ({digits, phone, multi} & set(stored))
    corpus_providers = {p["id"] for p in catalog.providers} - {digits, phone, multi}
    assert corpus_providers <= set(stored)

    assert run.payload["record_failure_count"] == 3
    assert run.payload["record_failures_by_type"] == {"UnsafeField": 2, "PatientShapedText": 1}
    assert sorted(run.payload["record_failure_sample"]) == sorted(
        f"providers:{s['entity_id']}:{s['error_type']}" for s in sample
    )
    assert {s["error_type"] for s in sample} <= set(RECORD_ERROR_TYPES)

    after = {
        error_type: counter.labels(entity_type="provider", error_type=error_type)._value.get()
        for error_type in RECORD_ERROR_TYPES
    }
    assert after["UnsafeField"] - before["UnsafeField"] == 2 and after["PatientShapedText"] - before["PatientShapedText"] == 1
    failed_events = [kw for event, kw in recorded if event == "knowledge.ingest.record_failed"]
    assert sorted(kw["entity_id"] for kw in failed_events) == sorted([digits, phone, multi])
    for kw in failed_events:
        assert set(kw) == {"entity_type", "entity_id", "error_type"}


async def test_record_failures_are_capped(ingest_env: IngestEnv, monkeypatch: pytest.MonkeyPatch) -> None:
    catalog = ingest_env.a.catalog
    department = catalog.departments[0]["id"]
    extra = RECORD_FAILURE_SAMPLE + 5
    for n in range(extra):
        catalog.add_provider(department, f"Dr. Bulk 70{n:05d}", ["Family Medicine"])
    events: list[str] = []

    class Recorder:
        def info(self, event: str, **kwargs: Any) -> None:
            events.append(event)

        warning = info

    monkeypatch.setattr(activities_module, "log", Recorder())
    run = await run_corpus(ingest_env)
    assert run.error is None
    assert run.payload["record_failure_count"] == extra
    assert sum(run.payload["record_failures_by_type"].values()) == extra
    assert len(run.payload["record_failure_sample"]) == RECORD_FAILURE_SAMPLE
    providers = run.results[("catalog", "providers")]
    assert providers["failed_count"] == extra and len(providers["failed_sample"]) == RECORD_FAILURE_SAMPLE
    assert events.count("knowledge.ingest.record_failed") == extra

    events_history = await history_events(ingest_env, CORPUS_WORKFLOW_ID)
    completed = [e for e in events_history if e.HasField("workflow_execution_completed_event_attributes")]
    payload_bytes = sum(
        len(p.data) for e in completed for p in e.workflow_execution_completed_event_attributes.result.payloads
    )
    assert 0 < payload_bytes < 16 * 1024


# --- once per run, heartbeats, timeout, failure ------------------------------------------------


async def test_catalog_is_fetched_and_rendered_once_per_run(ingest_env: IngestEnv) -> None:
    catalog = ingest_env.a.catalog
    await run_corpus(ingest_env)
    assert catalog.fetches["departments"] == 1
    assert catalog.fetches["providers"] == 1
    assert catalog.fetches["availability_templates"] == 1
    assert catalog.fetches["clinics"] <= 2

    parent = scheduled_names(await history_events(ingest_env, CORPUS_WORKFLOW_ID))
    assert parent.count(ACT_STAGE_CATALOG) == 1
    for entity in CATALOG_ENTITY_TYPES:
        names = scheduled_names(await history_events(ingest_env, catalog_workflow_id(entity)))
        assert ACT_STAGE_CATALOG not in names
        assert set(names) <= {ACT_EMBED_CHUNKS, contracts.ACT_ACTIVATE_GENERATION, contracts.ACT_RECORD_STATUS}


async def test_stage_catalog_heartbeats_per_batch(activities_env: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    catalog, env, acts = activities_env.catalog, activities_env.env, activities_env.activities
    catalog.page_size = 2
    department = catalog.departments[0]["id"]
    for n in range(140):
        catalog.add_provider(department, f"Dr. Heartbeat {words(str(n), 20)}", ["Family Medicine"], key=str(n))
    monkeypatch.setattr(activities_module, "RECORD_SLICE", 50)

    result = await env.run(acts.stage_catalog, CatalogStageInput(as_of="2026-12-10"))
    beats = activities_env.heartbeats
    phases = {"fetch", "render", "chunk", "write"}
    assert all(isinstance(b[0], str) and b[0] in phases and all(isinstance(x, int) for x in b[1:]) for b in beats)

    for index, rows in enumerate((len(catalog.clinics), len(catalog.departments), len(catalog.providers), len(catalog.templates))):
        fetched = [b for b in beats if b[0] == "fetch" and b[1] == index]
        assert len(fetched) >= -(-rows // 2), f"export {index} did not heartbeat per page"
    assert len([b for b in beats if b[0] == "render"]) == 1
    records = next(b for b in beats if b[0] == "render")[1]
    assert len([b for b in beats if b[0] == "chunk"]) == -(-records // 50)
    providers_total = next(r for r in result.results if r.source_id == "providers").total
    assert providers_total >= 140
    writes = [b for b in beats if b[0] == "write"]
    assert len(writes) >= -(-providers_total // 64) + 2  # the providers batches plus clinics and departments
    assert any(b == ("write", providers_total) for b in writes)


@pytest.mark.parametrize("seconds", [777, contracts.CATALOG_STAGE_TIMEOUT_DEFAULT_S])
async def test_catalog_stage_timeout_comes_from_input(ingest_env: IngestEnv, seconds: int) -> None:
    inp = (
        IngestCorpusInput(catalog_stage_timeout_seconds=seconds)
        if seconds != contracts.CATALOG_STAGE_TIMEOUT_DEFAULT_S
        else IngestCorpusInput()
    )
    await run_corpus(ingest_env, inp)
    events = await history_events(ingest_env, CORPUS_WORKFLOW_ID)
    scheduled = [
        e.activity_task_scheduled_event_attributes
        for e in events
        if e.HasField("activity_task_scheduled_event_attributes")
        and e.activity_task_scheduled_event_attributes.activity_type.name == ACT_STAGE_CATALOG
    ]
    assert len(scheduled) == 1
    assert scheduled[0].start_to_close_timeout.seconds == seconds
    assert scheduled[0].heartbeat_timeout.seconds == 120


async def test_catalog_staging_failure_fails_the_catalog_sources_only(ingest_env: IngestEnv) -> None:
    ingest_env.a.catalog.paging_error = "providers"
    run = await run_corpus(ingest_env)

    assert run.error is not None
    for entity in CATALOG_ENTITY_TYPES:
        result = run.results[("catalog", entity)]
        assert result["status"] == "failed" and result["error_type"] == "CatalogPaging"
    documents = [r for (kind, _), r in run.results.items() if kind == "document"]
    assert len(documents) == CORPUS_DOCUMENTS and {r["status"] for r in documents} == {"created"}
    events = await history_events(ingest_env, CORPUS_WORKFLOW_ID)
    children = [
        e.start_child_workflow_execution_initiated_event_attributes.workflow_id
        for e in events
        if e.HasField("start_child_workflow_execution_initiated_event_attributes")
    ]
    assert not any(child.startswith("ingest-catalog-") for child in children)


async def test_a_catalog_generation_larger_than_one_embed_call_is_embedded_completely(
    ingest_env: IngestEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    sf = ingest_env.a.session_factory
    monkeypatch.setattr(contracts, "EMBED_BATCHES_PER_CALL", 1)
    ingest_env.a.activities._batch_size = 4
    run = await run_corpus(ingest_env, IngestCorpusInput(document_ids=["network-faq"]))
    assert run.error is None and run.status("catalog", "providers") == "created"
    names = scheduled_names(await history_events(ingest_env, catalog_workflow_id("providers")))
    assert names.count(ACT_EMBED_CHUNKS) > 1
    async with sf() as session:
        nulls = (await session.execute(text("SELECT count(*) FROM chunks WHERE embedding IS NULL"))).scalar_one()
    assert nulls == 0


# --- ids, starter, audit -----------------------------------------------------------------------


async def test_concurrent_corpus_start_is_rejected(ingest_env: IngestEnv) -> None:
    client = ingest_env.client
    inp = IngestCorpusInput(document_ids=["network-faq"], include_catalog=False)
    # No worker polls this queue, so the first run stays open while the second start is tried.
    first = await start_ingest(
        client, IngestCorpusWorkflow.run, inp, workflow_id=CORPUS_WORKFLOW_ID, task_queue="no-worker-tq"
    )
    with pytest.raises(WorkflowAlreadyStartedError):
        await start_ingest(
            client, IngestCorpusWorkflow.run, inp, workflow_id=CORPUS_WORKFLOW_ID, task_queue=KNOWLEDGE_TASK_QUEUE
        )
    await first.terminate()

    done = await start_ingest(
        client, IngestCorpusWorkflow.run, inp, workflow_id=CORPUS_WORKFLOW_ID, task_queue=KNOWLEDGE_TASK_QUEUE
    )
    await done.result()
    again = await start_ingest(
        client, IngestCorpusWorkflow.run, inp, workflow_id=CORPUS_WORKFLOW_ID, task_queue=KNOWLEDGE_TASK_QUEUE
    )
    await again.result()  # a start after completion succeeds


async def test_child_workflow_ids_and_one_audit_entry(ingest_env: IngestEnv, mongo_client: AsyncMongoClient) -> None:
    ingest_env.a.activities._mongo = mongo_client
    collection = mongo_client[shared_settings.mongo_db_name][AUDIT_COLLECTION_NAME]
    run = await run_corpus(ingest_env)
    run_id = run.handle.result_run_id
    try:
        for document_id in ("network-faq", "clinic-a-faq"):
            description = await ingest_env.client.get_workflow_handle(document_workflow_id(document_id)).describe()
            assert description.status is not None
        for entity in CATALOG_ENTITY_TYPES:
            await ingest_env.client.get_workflow_handle(catalog_workflow_id(entity)).describe()

        entries = [doc async for doc in collection.find({"action": "knowledge.ingest", "entity_id": run_id})]
        assert len(entries) == 1
        entry = entries[0]
        assert entry["actor_id"] == "service:knowledge" and entry["entity_type"] == "ingestion_run"
        assert entry["outcome"] == "success"
        assert entry["dedupe_key"] == f"{CORPUS_WORKFLOW_ID}:{run_id}"
        fields = entry["changes"]["fields"]
        assert "created=16" in fields and all("=" in f and f.split("=")[1].isdigit() for f in fields)
    finally:
        await collection.delete_many({"action": "knowledge.ingest", "entity_id": run_id})


def test_entity_type_mapping_and_record_vocabulary() -> None:
    assert tuple(ENTITY_TYPE_OF_SOURCE) == CATALOG_ENTITY_TYPES
    assert set(ENTITY_TYPE_OF_SOURCE.values()) == {"clinic", "department", "provider"}
    assert "availability_templates" not in ENTITY_TYPE_OF_SOURCE
    assert set(RECORD_ERROR_TYPES) == {"UnsafeField", "PatientShapedText"}
    assert RecordFailure("clinic", "x", "UnsafeField").error_type in RECORD_ERROR_TYPES
