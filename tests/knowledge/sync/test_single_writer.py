"""One catalog writer (07-02, FRESH-01, T-07-06): every sync round starts its child under the
fixed `ingest-corpus` id the admin CLI also uses.

A round that finds that id open reports `busy` and leaves the other run's building generation
alone; a child that fails fails the round with `CatalogSyncFailed`; an unknown mode is rejected.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from temporalio import workflow
from temporalio.client import WorkflowFailureError
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import ApplicationError, ChildWorkflowError, WorkflowAlreadyStartedError
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

from libs.temporal import start_ingest
from libs.temporal_policies import KNOWLEDGE_TASK_QUEUE
from services.knowledge.repository.generations import SourceRef, StagedChunk, stage_generation
from services.knowledge.workflows.contracts import (
    CORPUS_WORKFLOW_ID,
    INVALID_SYNC_INPUT_TYPE,
    RUN_FAILED_TYPE,
    SYNC_FAILED_TYPE,
    CorpusResult,
    IngestCorpusInput,
    SyncInput,
    catalog_only_input,
)
from services.knowledge.workflows.ingest import IngestCorpusWorkflow
from services.knowledge.workflows.sync import is_already_started
from tests.knowledge.sync.conftest import SyncEnv, run_sync, seed_catalog

pytestmark = pytest.mark.integration


@workflow.defn(name="ProbeChildAlreadyStarted")
class ProbeChildAlreadyStarted:
    """Starts the sync round's child exactly as CatalogSyncWorkflow does and reports the class of
    the exception the SDK raised and the class of its cause (A2)."""

    @workflow.run
    async def run(self) -> str:
        try:
            await workflow.execute_child_workflow(
                "IngestCorpusWorkflow",
                catalog_only_input(300),
                id=CORPUS_WORKFLOW_ID,
                task_queue=KNOWLEDGE_TASK_QUEUE,
                id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE,
                result_type=CorpusResult,
            )
        except Exception as err:  # noqa: BLE001 - a probe: it only reports what was raised
            return f"{type(err).__name__}/{type(getattr(err, 'cause', None)).__name__}"
        return "started"


def _already_started() -> WorkflowAlreadyStartedError:
    return WorkflowAlreadyStartedError(CORPUS_WORKFLOW_ID, "IngestCorpusWorkflow")


def _child_error(cause: BaseException) -> ChildWorkflowError:
    error = ChildWorkflowError(
        "child failed",
        namespace="default",
        workflow_id=CORPUS_WORKFLOW_ID,
        run_id="run",
        workflow_type="IngestCorpusWorkflow",
        initiated_event_id=1,
        started_event_id=2,
        retry_state=None,
    )
    error.__cause__ = cause
    return error


def test_is_already_started_accepts_both_shapes() -> None:
    assert is_already_started(_already_started()) is True
    assert is_already_started(_child_error(_already_started())) is True
    assert is_already_started(_child_error(ApplicationError("boom", type=RUN_FAILED_TYPE))) is False
    assert is_already_started(ApplicationError("boom")) is False


async def test_sdk_raises_already_started_directly_for_an_open_child_id(sync_env: SyncEnv) -> None:
    """A2, pinned for temporalio 1.34.0: a child start under an open id raises
    WorkflowAlreadyStartedError in the parent itself (no ChildWorkflowError wrapper)."""
    open_run = await start_ingest(
        sync_env.client,
        IngestCorpusWorkflow.run,
        IngestCorpusInput(document_ids=[], include_catalog=True),
        workflow_id=CORPUS_WORKFLOW_ID,
        task_queue="no-worker-tq",
    )
    try:
        async with Worker(
            sync_env.client,
            task_queue="probe-tq",
            workflows=[ProbeChildAlreadyStarted],
            workflow_runner=UnsandboxedWorkflowRunner(),  # the probe lives in a test module
        ):
            seen = await sync_env.client.execute_workflow(
                ProbeChildAlreadyStarted.run, id=f"test-probe-{uuid.uuid4().hex[:12]}", task_queue="probe-tq"
            )
    finally:
        await open_run.terminate()
    assert seen == "WorkflowAlreadyStartedError/NoneType"


async def _building_generations(sync_env: SyncEnv) -> list[str]:
    async with sync_env.a.session_factory() as session:
        rows = await session.execute(
            text(
                "SELECT id::text FROM generations "
                "WHERE source_kind = 'catalog' AND source_id = 'providers' AND status = 'building'"
            )
        )
        return [row[0] for row in rows]


async def test_round_is_busy_while_ingest_corpus_runs(sync_env: SyncEnv) -> None:
    key = ("zz-staged-by-another-run", "record")
    staged = await stage_generation(
        sync_env.a.session_factory,
        SourceRef("catalog", "providers"),
        [
            StagedChunk(
                document_id=key[0],
                ordinal=key[1],
                page=None,
                section="provider",
                clinic_id=None,
                audience="public",
                model="m",
                dimension=384,
                chunker_version="test",
                content_hash="0" * 64,
                text="staged by another writer",
                token_count=4,
            )
        ],
        candidate_keys=[key],
    )
    assert await _building_generations(sync_env) == [str(staged)]

    # No worker polls this queue, so the first run stays open for the whole round.
    open_run = await start_ingest(
        sync_env.client,
        IngestCorpusWorkflow.run,
        IngestCorpusInput(document_ids=[], include_catalog=True),
        workflow_id=CORPUS_WORKFLOW_ID,
        task_queue="no-worker-tq",
    )
    try:
        result = await run_sync(sync_env, SyncInput("full"))

        assert result.outcome == "busy" and result.mode == "full"
        assert result.embedded == 0 and result.statuses == {}
        assert await _building_generations(sync_env) == [str(staged)]
        assert (await open_run.describe()).status.name == "RUNNING"
    finally:
        await open_run.terminate()

    # With the id free again the same round runs and the stage replaces the abandoned generation.
    again = await run_sync(sync_env, SyncInput("full"))
    assert again.outcome == "ok"


async def test_failed_child_fails_the_round(sync_env: SyncEnv) -> None:
    catalog, embedder = sync_env.a.catalog, sync_env.a.embedder
    await seed_catalog(sync_env)
    catalog.providers[0]["specialties"] = ["Hepatology"]  # something to embed
    embedder.fail_next = 10_000  # every attempt answers 503 until retries are exhausted

    with pytest.raises(WorkflowFailureError) as excinfo:
        await run_sync(sync_env, SyncInput("full"))

    cause = excinfo.value.cause
    assert isinstance(cause, ApplicationError)
    assert cause.type == SYNC_FAILED_TYPE
    assert list(cause.details) == [{"error_type": RUN_FAILED_TYPE}]


async def test_unknown_mode_is_rejected(sync_env: SyncEnv) -> None:
    with pytest.raises(WorkflowFailureError) as excinfo:
        await run_sync(sync_env, SyncInput("weekly"))
    cause = excinfo.value.cause
    assert isinstance(cause, ApplicationError) and cause.type == INVALID_SYNC_INPUT_TYPE
