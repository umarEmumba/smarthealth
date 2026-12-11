"""IngestDocumentWorkflow on Temporal, the EmbedderClient contract and the error-type table
(05-07 Task 2). One module for both the workflow tests and the client tests (A22): the workflow
tests are integration tests, the client and table tests are plain units."""

from __future__ import annotations

import ast
import json
import uuid
from pathlib import Path
from typing import Any, get_args

import httpx
import pytest
from sqlalchemy import text
from temporalio.client import Client

import libs.temporal_policies as policies
from libs.temporal_policies import KNOWLEDGE_TASK_QUEUE
from services.knowledge.activities import ingest as activities_module
from services.knowledge.activities.ingest import (
    AmbiguousClinicError,
    PatientShapedTextError,
    UnknownClinicError,
    UnknownDocumentError,
)
from services.knowledge.catalog_client import CatalogPagingError
from services.knowledge.chunking import ChunkOverBudget
from services.knowledge.corpus import ManifestHashMismatch, ManifestInvalid, UnmanifestedFile, UnsafeManifestPath
from services.knowledge.embedder_client import (
    MAX_TEXTS,
    EmbedderClient,
    EmbedderContractError,
    EmbedderUnavailable,
    TruncatedChunkError,
)
from services.knowledge.parsing import HiddenTextError, OcrRequiredError, PdfStructureError
from services.knowledge.records import AMBIGUOUS_CLINIC, UNKNOWN_CLINIC, RecordContractError, UnsafeFieldError
from services.knowledge.records.renderers import FailureType
from services.knowledge.repository.generations import GenerationStateError, IncompleteGenerationError
from services.knowledge.workflows import contracts
from services.knowledge.workflows.contracts import (
    ACT_EMBED_CHUNKS,
    ERROR_TYPES,
    INGEST_NON_RETRYABLE,
    RECORD_ERROR_TYPES,
    DocumentRef,
    DocumentResult,
    document_workflow_id,
    error_type_of,
)
from services.knowledge.workflows.ingest import IngestDocumentWorkflow
from tests.knowledge.ingest.conftest import MODEL, IngestEnv, pin_patient_shaped_pdf, snapshot

# --- helpers -------------------------------------------------------------------------------


async def run_document(client: Client, ref: DocumentRef) -> DocumentResult:
    return await client.execute_workflow(
        IngestDocumentWorkflow.run,
        ref,
        id=f"{document_workflow_id(ref.document_id)}-{uuid.uuid4().hex[:8]}",
        task_queue=KNOWLEDGE_TASK_QUEUE,
    )


async def scheduled_activity_names(client: Client, workflow_id: str) -> list[str]:
    history = await client.get_workflow_handle(workflow_id).fetch_history()
    return [
        event.activity_task_scheduled_event_attributes.activity_type.name
        for event in history.events
        if event.HasField("activity_task_scheduled_event_attributes")
    ]


# --- workflow (integration) ----------------------------------------------------------------


@pytest.mark.integration
async def test_document_workflow_creates_then_is_unchanged(ingest_env: IngestEnv) -> None:
    sf = ingest_env.a.session_factory
    ref = DocumentRef("network-faq")

    first = await run_document(ingest_env.client, ref)
    assert first.status == "created" and first.chunks > 1 and first.embedded == first.chunks
    assert ingest_env.a.embedder.texts_embedded == first.chunks
    async with sf() as session:
        active = (
            await session.execute(
                text(
                    "SELECT count(*), count(*) FILTER (WHERE embedding IS NULL) FROM chunks c "
                    "JOIN generations g ON g.id = c.generation_id WHERE g.status = 'active'"
                )
            )
        ).one()
    assert tuple(active) == (first.chunks, 0)

    chunks_before, generations_before = await snapshot(sf, "chunks"), await snapshot(sf, "generations")
    second = await run_document(ingest_env.client, ref)
    assert second.status == "unchanged"
    assert ingest_env.a.embedder.texts_embedded == first.chunks  # nothing was embedded again
    assert await snapshot(sf, "chunks") == chunks_before
    assert await snapshot(sf, "generations") == generations_before


@pytest.mark.integration
async def test_embed_loop_runs_until_nothing_is_pending(
    ingest_env: IngestEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(contracts, "EMBED_BATCHES_PER_CALL", 1)
    ingest_env.a.activities._batch_size = 4
    sf = ingest_env.a.session_factory
    ref = DocumentRef("network-faq")
    workflow_id = f"loop-{uuid.uuid4().hex[:8]}"
    result = await ingest_env.client.execute_workflow(
        IngestDocumentWorkflow.run, ref, id=workflow_id, task_queue=KNOWLEDGE_TASK_QUEUE
    )
    assert result.status == "created" and result.chunks > 8

    names = await scheduled_activity_names(ingest_env.client, workflow_id)
    embed_calls = names.count(ACT_EMBED_CHUNKS)
    assert embed_calls == -(-result.chunks // 4)  # one batch of at most 4 per call, until none remain
    assert ingest_env.a.embedder.calls[0] == 4 and max(ingest_env.a.embedder.calls) == 4
    async with sf() as session:
        nulls = (await session.execute(text("SELECT count(*) FROM chunks WHERE embedding IS NULL"))).scalar_one()
    assert nulls == 0


@pytest.mark.integration
async def test_a_transient_embedder_failure_is_retried(ingest_env: IngestEnv) -> None:
    ingest_env.a.embedder.fail_next = 1
    result = await run_document(ingest_env.client, DocumentRef("network-faq"))
    assert result.status == "created" and result.embedded == result.chunks


@pytest.mark.integration
async def test_patient_shaped_document_fails_alone(ingest_env: IngestEnv) -> None:
    pin_patient_shaped_pdf(ingest_env.a.corpus_root)
    sf = ingest_env.a.session_factory
    workflow_id = f"canary-{uuid.uuid4().hex[:8]}"
    result = await ingest_env.client.execute_workflow(
        IngestDocumentWorkflow.run,
        DocumentRef("clinic-a-faq", clinic_id=str(uuid.uuid4())),
        id=workflow_id,
        task_queue=KNOWLEDGE_TASK_QUEUE,
    )
    assert result.status == "failed"
    history_json = (await ingest_env.client.get_workflow_handle(workflow_id).fetch_history()).to_json()
    assert "83920417" not in history_json and "555 014" not in history_json and "MRN" not in history_json
    assert result.error_type == "PatientShapedText"
    assert isinstance(result.page, int) and result.page >= 1
    async with sf() as session:
        status = (
            await session.execute(text("SELECT last_status FROM documents WHERE source_id = 'clinic-a-faq'"))
        ).scalar_one()
        generations = (await session.execute(text("SELECT count(*) FROM generations"))).scalar_one()
    assert status == "failed" and generations == 0
    assert "83920417" not in json.dumps(result.__dict__, default=str)


# --- EmbedderClient (unit; no database) ----------------------------------------------------


def make_client(handler: Any) -> tuple[EmbedderClient, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def recording(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(recording))
    return EmbedderClient("http://embedder.test", http, expected_model=MODEL), requests


def reply(count: int, *, model: str = MODEL, dim: int = 384, truncated: list[bool] | None = None) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": model,
            "revision": "r",
            "dim": dim,
            "mode": "document",
            "vectors": [[0.5] * dim for _ in range(count)],
            "truncated": truncated if truncated is not None else [False] * count,
        },
    )


async def test_embedder_client_happy_path() -> None:
    client, requests = make_client(lambda request: reply(len(json.loads(request.content)["texts"])))
    vectors = await client.embed_documents(["alpha", "beta"])
    assert len(vectors) == 2 and all(len(vector) == 384 for vector in vectors)
    sent = json.loads(requests[0].content)
    assert sent == {"mode": "document", "texts": ["alpha", "beta"]}
    assert requests[0].url.path == "/embed" and "authorization" not in requests[0].headers


async def test_embedder_client_rejects_truncated_vectors() -> None:
    client, _ = make_client(lambda request: reply(2, truncated=[False, True]))
    with pytest.raises(TruncatedChunkError) as caught:
        await client.embed_documents(["secret alpha", "secret beta"])
    assert caught.value.count == 1
    assert "secret" not in str(caught.value)


@pytest.mark.parametrize(
    "response",
    [
        reply(2, dim=128),
        reply(2, model="some/other-model"),
        reply(1),  # one vector for two texts
        httpx.Response(200, json={"model": MODEL, "dim": 384, "vectors": "nope", "truncated": []}),
        httpx.Response(200, text="not json"),
        httpx.Response(422, json={"detail": [{"msg": "echoes secret alpha"}]}),
        httpx.Response(413, text="too large"),
    ],
)
async def test_embedder_client_rejects_a_bad_response(response: httpx.Response) -> None:
    client, _ = make_client(lambda request: response)
    with pytest.raises(EmbedderContractError) as caught:
        await client.embed_documents(["secret alpha", "secret beta"])
    assert "secret" not in str(caught.value)


@pytest.mark.parametrize("status", [500, 502, 503])
async def test_embedder_client_treats_a_server_error_as_unavailable(status: int) -> None:
    client, requests = make_client(lambda request: httpx.Response(status, text="secret alpha"))
    with pytest.raises(EmbedderUnavailable) as caught:
        await client.embed_documents(["secret alpha"])
    assert len(requests) == 1  # one attempt: Temporal owns the retries
    assert "secret" not in str(caught.value)


async def test_embedder_client_treats_a_transport_error_as_unavailable() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused for secret alpha")

    client, _ = make_client(boom)
    with pytest.raises(EmbedderUnavailable) as caught:
        await client.embed_documents(["secret alpha"])
    assert "secret" not in str(caught.value)


async def test_embedder_client_refuses_oversized_input_before_any_request() -> None:
    client, requests = make_client(lambda request: reply(1))
    with pytest.raises(EmbedderContractError):
        await client.embed_documents(["x"] * (MAX_TEXTS + 1))
    with pytest.raises(EmbedderContractError):
        await client.embed_documents(["y" * 8001])
    with pytest.raises(EmbedderContractError):
        await client.embed_documents([])
    assert requests == []


# --- the error-type table (unit) -----------------------------------------------------------

_OWNING_CLASSES = [
    OcrRequiredError,
    HiddenTextError,
    PdfStructureError,
    ManifestInvalid,
    ManifestHashMismatch,
    UnsafeManifestPath,
    UnmanifestedFile,
    ChunkOverBudget,
    UnsafeFieldError,
    RecordContractError,
    CatalogPagingError,
    IncompleteGenerationError,
    GenerationStateError,
    EmbedderContractError,
    TruncatedChunkError,
    UnknownDocumentError,
    UnknownClinicError,
    AmbiguousClinicError,
    PatientShapedTextError,
]


def test_error_type_table_is_the_single_source() -> None:
    assert set(ERROR_TYPES) == {cls.__name__ for cls in _OWNING_CLASSES}
    for name, error_type in ERROR_TYPES.items():
        assert error_type == (name[: -len("Error")] if name.endswith("Error") else name)
    assert {cls.__name__ for cls in activities_module.DOMAIN_EXCEPTIONS} == set(ERROR_TYPES)

    assert INGEST_NON_RETRYABLE == sorted(set(ERROR_TYPES.values()))
    assert not hasattr(policies, "INGEST_NON_RETRYABLE")
    assert "EmbedderUnavailable" not in ERROR_TYPES.values()
    assert "PatientShapedText" in INGEST_NON_RETRYABLE

    # The record vocabulary equals 05-04's RecordFailure Literal and sits inside the table.
    assert set(RECORD_ERROR_TYPES) == set(get_args(FailureType))
    assert set(RECORD_ERROR_TYPES) <= set(ERROR_TYPES.values())
    assert {UNKNOWN_CLINIC, AMBIGUOUS_CLINIC} <= set(ERROR_TYPES.values())
    assert error_type_of("TimeoutError") == "Timeout"
    assert error_type_of("EmbedderUnavailable") == "EmbedderUnavailable"
    assert error_type_of("OcrRequiredError") == "OcrRequired"

    # Static scan of the activities module: ApplicationError is built only inside
    # to_application_error, and no ERROR_TYPES value appears as a string literal.
    tree = ast.parse(Path(activities_module.__file__).read_text())
    builders: set[str] = set()
    for function in (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
        for call in (n for n in ast.walk(function) if isinstance(n, ast.Call)):
            if isinstance(call.func, ast.Name) and call.func.id == "ApplicationError":
                builders.add(function.name)
    assert builders == {"to_application_error"}
    literals = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert not (literals & set(ERROR_TYPES.values()))
