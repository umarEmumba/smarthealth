"""Ingestion workflows on `knowledge-tq` (Phase 5, 05-07, ING-05, D-27, D-28, A8).

`IngestCorpusWorkflow` (id `ingest-corpus`) plans a run, stages the catalog ONCE (A21), fans out
one `IngestDocumentWorkflow` per document and one `IngestCatalogWorkflow` per entity type,
aggregates their statuses, retires vanished sources, writes one audit entry and ends failed
(`IngestRunFailed`, statuses in the details) when any document or whole entity type failed; a
failed catalog RECORD never fails the run (A23).

`IngestDocumentWorkflow` takes one manifest document through prepare, stage, a bounded embed
loop and activation. It never raises for a document-level failure: it records the status
`failed` (best effort) and returns a `DocumentResult` carrying the error type (the same string
as the ApplicationError type, A26a) and the page when the cause named one, so the parent run
continues with every other document (D-28).

Sandbox rules: this module imports only temporalio, the standard library, the sandbox-safe
contracts module and `libs.temporal_policies`, inside `imports_passed_through()`; it reads no
settings, touches no database and holds no clock of its own. The embed batch ceiling is read
from the contracts module at call time, so a test can lower it for one run.
"""

from __future__ import annotations

import asyncio
import dataclasses
import re
from datetime import timedelta

from temporalio import workflow
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import ActivityError, ApplicationError, ChildWorkflowError

with workflow.unsafe.imports_passed_through():
    import services.knowledge.workflows.contracts as contracts
    from libs.temporal_policies import KNOWLEDGE_TASK_QUEUE
    from services.knowledge.workflows.contracts import (
        ACT_ACTIVATE_GENERATION,
        ACT_AUDIT_RUN,
        ACT_EMBED_CHUNKS,
        ACT_PLAN_RUN,
        ACT_PREPARE_DOCUMENT,
        ACT_RECORD_STATUS,
        ACT_RETIRE_SOURCE,
        ACT_STAGE_CATALOG,
        ACT_STAGE_DOCUMENT,
        CATALOG_ENTITY_TYPES,
        CATALOG_STAGE_ACTIVITY,
        EMBED_ACTIVITY,
        INGEST_ACTIVITY,
        RECORD_FAILURE_SAMPLE,
        RUN_FAILED_TYPE,
        ActivateInput,
        ActivateResult,
        AuditInput,
        CatalogRef,
        CatalogStageInput,
        CatalogStageResult,
        CorpusResult,
        DocumentRef,
        DocumentResult,
        EmbedInput,
        EmbedResult,
        IngestCorpusInput,
        PrepareResult,
        RunPlan,
        StageDocumentInput,
        StageResult,
        StatusInput,
        catalog_workflow_id,
        document_workflow_id,
        error_type_of,
    )

_PAGE = re.compile(r"page=(\d+)")


def failure_type(err: ActivityError) -> str:
    """The ApplicationError type when the cause is one, else `error_type_of` the cause class."""
    cause = err.cause
    if isinstance(cause, ApplicationError) and cause.type:
        return cause.type
    return error_type_of(type(cause).__name__)


def failure_page(err: ActivityError) -> int | None:
    """The page an ApplicationError message names ("... page=2"), if any."""
    cause = err.cause
    if isinstance(cause, ApplicationError):
        found = _PAGE.search(cause.message)
        if found:
            return int(found.group(1))
    return None


async def record_status(inp: StatusInput) -> bool:
    return await workflow.execute_activity(ACT_RECORD_STATUS, inp, result_type=bool, **INGEST_ACTIVITY)


async def embed_all(generation_id: str) -> int:
    """Call ACT_EMBED_CHUNKS until nothing is pending, so no single attempt embeds an unbounded
    generation. Returns the number of chunks embedded."""
    embedded = 0
    while True:
        result = await workflow.execute_activity(
            ACT_EMBED_CHUNKS,
            EmbedInput(generation_id, contracts.EMBED_BATCHES_PER_CALL),
            result_type=EmbedResult,
            **EMBED_ACTIVITY,
        )
        embedded += result.embedded
        if result.remaining == 0:
            return embedded


@workflow.defn(name="IngestDocumentWorkflow")
class IngestDocumentWorkflow:
    @workflow.run
    async def run(self, ref: DocumentRef) -> DocumentResult:
        source_id = ref.document_id
        try:
            prepared = await workflow.execute_activity(
                ACT_PREPARE_DOCUMENT, ref, result_type=PrepareResult, **INGEST_ACTIVITY
            )
            if prepared.status == "unchanged":
                await record_status(StatusInput("document", source_id, "unchanged", ref.clinic_id))
                return DocumentResult("document", source_id, "unchanged")

            staged = await workflow.execute_activity(
                ACT_STAGE_DOCUMENT,
                StageDocumentInput(ref, prepared.document_hash),
                result_type=StageResult,
                **INGEST_ACTIVITY,
            )
            if staged.generation_id is None:
                await record_status(
                    StatusInput("document", source_id, "unchanged", ref.clinic_id, prepared.document_hash)
                )
                return DocumentResult("document", source_id, "unchanged", chunks=staged.total)

            embedded = await embed_all(staged.generation_id)
            activated = await workflow.execute_activity(
                ACT_ACTIVATE_GENERATION,
                ActivateInput(
                    staged.generation_id, "document", source_id, ref.clinic_id, prepared.document_hash
                ),
                result_type=ActivateResult,
                **INGEST_ACTIVITY,
            )
            return DocumentResult(
                "document", source_id, activated.status, chunks=staged.total, embedded=embedded
            )
        except ActivityError as err:
            error_type, page = failure_type(err), failure_page(err)
            workflow.logger.warning(
                "knowledge.ingest.document_failed source=%s error_type=%s", source_id, error_type
            )
            try:
                await record_status(StatusInput("document", source_id, "failed", ref.clinic_id))
            except ActivityError:
                pass  # best effort: the failure is already in the result
            return DocumentResult("document", source_id, "failed", error_type=error_type, page=page)


@workflow.defn(name="IngestCatalogWorkflow")
class IngestCatalogWorkflow:
    """Embeds and activates the generation the parent staged for one entity type. It receives
    ids and counts only (no record text); the failure accounting is copied from the stage (A23)."""

    @workflow.run
    async def run(self, ref: CatalogRef) -> DocumentResult:
        stage = ref.stage
        source_id = ref.entity_type
        accounting = {
            "entities_active": stage.entities_active,
            "entities_stored": stage.entities_stored,
            "failed_count": stage.failed_count,
            "failed_by_type": stage.failed_by_type,
            "failed_sample": stage.failed_sample,
        }
        try:
            if stage.generation_id is None:
                await record_status(StatusInput("catalog", source_id, "unchanged"))
                return DocumentResult("catalog", source_id, "unchanged", chunks=stage.total, **accounting)
            embedded = await embed_all(stage.generation_id)
            activated = await workflow.execute_activity(
                ACT_ACTIVATE_GENERATION,
                ActivateInput(stage.generation_id, "catalog", source_id, None, ""),
                result_type=ActivateResult,
                **INGEST_ACTIVITY,
            )
            return DocumentResult(
                "catalog", source_id, activated.status, chunks=stage.total, embedded=embedded, **accounting
            )
        except ActivityError as err:
            error_type = failure_type(err)
            workflow.logger.warning(
                "knowledge.ingest.catalog_failed source=%s error_type=%s", source_id, error_type
            )
            try:
                await record_status(StatusInput("catalog", source_id, "failed"))
            except ActivityError:
                pass
            return DocumentResult("catalog", source_id, "failed", error_type=error_type, **accounting)


def _child_failure(source_kind: str, source_id: str, err: ChildWorkflowError) -> DocumentResult:
    cause = err.cause
    error_type = cause.type if isinstance(cause, ApplicationError) and cause.type else error_type_of(
        type(cause).__name__
    )
    return DocumentResult(source_kind, source_id, "failed", error_type=error_type)


async def _audit_run(outcome: str, counts: dict[str, int]) -> None:
    """Write the run's one audit entry; an audit failure never changes the run's outcome."""
    try:
        await workflow.execute_activity(
            ACT_AUDIT_RUN,
            AuditInput(
                workflow_id=workflow.info().workflow_id,
                run_id=workflow.info().run_id,
                outcome=outcome,
                counts=counts,
            ),
            result_type=bool,
            **INGEST_ACTIVITY,
        )
    except ActivityError:
        workflow.logger.warning("knowledge.ingest.audit_failed")


@workflow.defn(name="IngestCorpusWorkflow")
class IngestCorpusWorkflow:
    @workflow.run
    async def run(self, inp: IngestCorpusInput) -> CorpusResult:
        try:
            plan = await workflow.execute_activity(ACT_PLAN_RUN, inp, result_type=RunPlan, **INGEST_ACTIVITY)
        except ActivityError:
            # WR-06: a run that dies in plan_run (bad manifest, unknown document, stray file, a
            # refused retirement) still leaves one audit entry, then fails with the same error.
            await _audit_run("failure", {"plan_failed": 1})
            raise

        results: list[DocumentResult] = []
        for document_id, reason in plan.unresolved.items():
            try:
                await record_status(StatusInput("document", document_id, "failed"))
            except ActivityError:
                pass
            results.append(DocumentResult("document", document_id, "failed", error_type=reason))

        # The catalog is fetched and rendered ONCE per run, here, and staged as one building
        # generation per entity type; the children only embed and activate (A21).
        stages: list[StageResult] = []
        if inp.include_catalog:
            try:
                staged = await workflow.execute_activity(
                    ACT_STAGE_CATALOG,
                    CatalogStageInput(
                        as_of=workflow.now().date().isoformat(),
                        clinic_ids=plan.catalog_clinic_ids,
                        clinic_error=plan.catalog_clinic_error,
                    ),
                    result_type=CatalogStageResult,
                    start_to_close_timeout=timedelta(seconds=inp.catalog_stage_timeout_seconds),
                    **CATALOG_STAGE_ACTIVITY,
                )
                stages = staged.results
            except ActivityError as err:
                error_type = failure_type(err)
                for entity in CATALOG_ENTITY_TYPES:
                    try:
                        await record_status(StatusInput("catalog", entity, "failed"))
                    except ActivityError:
                        pass
                    results.append(DocumentResult("catalog", entity, "failed", error_type=error_type))

        async def document(ref: DocumentRef) -> DocumentResult:
            try:
                return await workflow.execute_child_workflow(
                    IngestDocumentWorkflow.run,
                    ref,
                    id=document_workflow_id(ref.document_id),
                    task_queue=KNOWLEDGE_TASK_QUEUE,
                    id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE,
                )
            except ChildWorkflowError as err:
                return _child_failure("document", ref.document_id, err)

        async def catalog(stage: StageResult) -> DocumentResult:
            try:
                return await workflow.execute_child_workflow(
                    IngestCatalogWorkflow.run,
                    CatalogRef(stage.source_id, stage),
                    id=catalog_workflow_id(stage.source_id),
                    task_queue=KNOWLEDGE_TASK_QUEUE,
                    id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE,
                )
            except ChildWorkflowError as err:
                return _child_failure("catalog", stage.source_id, err)

        children = await asyncio.gather(
            *[document(ref) for ref in plan.documents], *[catalog(stage) for stage in stages]
        )
        results.extend(children)

        for document_id in plan.vanished:
            try:
                await workflow.execute_activity(
                    ACT_RETIRE_SOURCE,
                    StatusInput("document", document_id, "deleted"),
                    result_type=bool,
                    **INGEST_ACTIVITY,
                )
                results.append(DocumentResult("document", document_id, "deleted"))
            except ActivityError as err:
                results.append(DocumentResult("document", document_id, "failed", error_type=failure_type(err)))

        by_type: dict[str, int] = {}
        sample: list[str] = []
        record_failures = 0
        for result in results:
            record_failures += result.failed_count
            for error_type, count in result.failed_by_type.items():
                by_type[error_type] = by_type.get(error_type, 0) + count
            for failed in result.failed_sample:
                if len(sample) < RECORD_FAILURE_SAMPLE:
                    sample.append(f"{result.source_id}:{failed.entity_id}:{failed.error_type}")
        failures = [f"{r.source_id}:{r.error_type}" for r in results if r.status == "failed"]
        corpus = CorpusResult(
            workflow_id=workflow.info().workflow_id,
            results=results,
            failures=failures,
            record_failure_count=record_failures,
            record_failures_by_type=by_type,
            record_failure_sample=sample,
        )

        counts = {status: sum(1 for r in results if r.status == status) for status in contracts.STATUSES}
        counts["record_failures"] = record_failures
        await _audit_run("failure" if failures else "success", counts)
        if failures:
            raise ApplicationError(
                "ingest run failed", dataclasses.asdict(corpus), type=RUN_FAILED_TYPE, non_retryable=True
            )
        return corpus


WORKFLOWS = [IngestCorpusWorkflow, IngestDocumentWorkflow, IngestCatalogWorkflow]
