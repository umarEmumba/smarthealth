"""Ingestion workflows on `knowledge-tq` (Phase 5, 05-07, ING-05, D-27, D-28, A8).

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

import re

from temporalio import workflow
from temporalio.exceptions import ActivityError, ApplicationError

with workflow.unsafe.imports_passed_through():
    import services.knowledge.workflows.contracts as contracts
    from services.knowledge.workflows.contracts import (
        ACT_ACTIVATE_GENERATION,
        ACT_EMBED_CHUNKS,
        ACT_PREPARE_DOCUMENT,
        ACT_RECORD_STATUS,
        ACT_STAGE_DOCUMENT,
        EMBED_ACTIVITY,
        INGEST_ACTIVITY,
        ActivateInput,
        ActivateResult,
        DocumentRef,
        DocumentResult,
        EmbedInput,
        EmbedResult,
        PrepareResult,
        StageDocumentInput,
        StageResult,
        StatusInput,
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


WORKFLOWS = [IngestDocumentWorkflow]
