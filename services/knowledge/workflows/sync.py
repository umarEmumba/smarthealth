"""Scheduled catalog sync workflow on `knowledge-tq` (Phase 7, 07-02 and 07-05, FRESH-01, FRESH-02).

`CatalogSyncWorkflow` runs one catalog-only round through the existing Phase 5
pipeline: it starts `IngestCorpusWorkflow` as a child with `document_ids=[]` and the catalog
included, under the fixed id `ingest-corpus` that the admin CLI also uses. The hash diff,
staging, embedding, activation and deactivation are reused, not forked; only records whose
rendered text changed are embedded.

Two modes (07-05): `full` always runs a round; `drain` runs one only when a dirty marker is due
(debounced, bounded by a max wait) and otherwise returns `idle` without touching an export. Both
read `t0` from the database clock in a `begin` activity before the round and, when it succeeded,
clear the markers last marked at or before `t0` in a `finish` activity.

Sandbox rules of `workflows/ingest.py` apply: this module imports only temporalio, the standard
library, the sandbox-safe contracts module and `libs.temporal_policies`, inside
`imports_passed_through()`; it reads no settings and touches no database. The child is addressed
by its type name string, so the ingest module is not imported into the sandbox.
"""

from __future__ import annotations

from temporalio import workflow
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import (
    ActivityError,
    ApplicationError,
    ChildWorkflowError,
    WorkflowAlreadyStartedError,
)

with workflow.unsafe.imports_passed_through():
    from libs.temporal_policies import KNOWLEDGE_TASK_QUEUE
    from services.knowledge.workflows.contracts import (
        ACT_SYNC_BEGIN,
        ACT_SYNC_FINISH,
        CATALOG_SYNC_WORKFLOW,
        CORPUS_WORKFLOW_ID,
        INVALID_SYNC_INPUT_TYPE,
        SYNC_ACTIVITY,
        SYNC_FAILED_TYPE,
        SYNC_MODES,
        BeginInput,
        BeginResult,
        CorpusResult,
        FinishInput,
        FinishResult,
        SyncInput,
        SyncResult,
        catalog_only_input,
        error_type_of,
    )

INGEST_CORPUS_WORKFLOW = "IngestCorpusWorkflow"
"""The child's registered type name (workflows/ingest.py)."""


def is_already_started(err: BaseException) -> bool:
    """True when `err` says the child id is already open: a `WorkflowAlreadyStartedError` itself,
    or a `ChildWorkflowError` whose cause is one (the SDK surfaces either shape, A2)."""
    if isinstance(err, WorkflowAlreadyStartedError):
        return True
    return isinstance(err, ChildWorkflowError) and isinstance(err.cause, WorkflowAlreadyStartedError)


def _child_error_type(err: BaseException) -> str:
    cause = err.cause if isinstance(err, ChildWorkflowError) else err
    if isinstance(cause, ApplicationError) and cause.type:
        return cause.type
    return error_type_of(type(cause).__name__)


@workflow.defn(name=CATALOG_SYNC_WORKFLOW)
class CatalogSyncWorkflow:
    """Run order: begin (t0 from the database clock), the idle short-circuit for a drain with no
    due marker, one child round, finish (clear the markers at or before t0 on success)."""

    @workflow.run
    async def run(self, inp: SyncInput) -> SyncResult:
        if inp.mode not in SYNC_MODES:
            raise ApplicationError("unsupported sync mode", type=INVALID_SYNC_INPUT_TYPE, non_retryable=True)

        # t0 is read before the child starts, so a marker written during the round is newer
        # than t0 and survives the clear (research Pitfall 3).
        begin = await workflow.execute_activity(
            ACT_SYNC_BEGIN,
            BeginInput(inp.mode, inp.debounce_seconds, inp.max_wait_seconds),
            result_type=BeginResult,
            **SYNC_ACTIVITY,
        )
        if inp.mode == "drain" and begin.due == 0:
            # Nothing is due: no round, no export walk, no embed call. `begin` counted the idle tick.
            return SyncResult(inp.mode, "idle", due=0)

        # One catalog writer: the child runs under the id the admin CLI uses, so a start while
        # another run is open is a skip (busy), never a second writer that would delete the other
        # run's building generation.
        try:
            corpus = await workflow.execute_child_workflow(
                INGEST_CORPUS_WORKFLOW,
                catalog_only_input(inp.stage_timeout_seconds),
                id=CORPUS_WORKFLOW_ID,
                task_queue=KNOWLEDGE_TASK_QUEUE,
                id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE,
                result_type=CorpusResult,
            )
        except (WorkflowAlreadyStartedError, ChildWorkflowError) as err:
            if is_already_started(err):
                workflow.logger.info("knowledge.sync.busy mode=%s", inp.mode)
                await self._finish_quietly(inp, begin, "busy")
                return SyncResult(inp.mode, "busy", due=begin.due)
            error_type = _child_error_type(err)
            workflow.logger.warning("knowledge.sync.failed mode=%s error_type=%s", inp.mode, error_type)
            await self._finish_quietly(inp, begin, "failed")
            raise ApplicationError(
                "catalog sync round failed",
                {"error_type": error_type},
                type=SYNC_FAILED_TYPE,
                non_retryable=True,
            ) from None

        embedded = sum(r.embedded for r in corpus.results)
        catalog_results = [r for r in corpus.results if r.source_kind == "catalog"]
        finished = await workflow.execute_activity(
            ACT_SYNC_FINISH,
            FinishInput(inp.mode, "ok", begin.t0, embedded),
            result_type=FinishResult,
            **SYNC_ACTIVITY,
        )
        return SyncResult(
            inp.mode,
            "ok",
            embedded=embedded,
            due=begin.due,
            cleared=finished.cleared,
            statuses={r.source_id: r.status for r in catalog_results},
        )

    async def _finish_quietly(self, inp: SyncInput, begin: BeginResult, outcome: str) -> None:
        """Finish on the busy and failed paths: it clears nothing, so a failure here is logged and
        never masks the round's own outcome."""
        try:
            await workflow.execute_activity(
                ACT_SYNC_FINISH,
                FinishInput(inp.mode, outcome, begin.t0),
                result_type=FinishResult,
                **SYNC_ACTIVITY,
            )
        except ActivityError:
            workflow.logger.warning("knowledge.sync.finish_failed mode=%s outcome=%s", inp.mode, outcome)


SYNC_WORKFLOWS = [CatalogSyncWorkflow]
