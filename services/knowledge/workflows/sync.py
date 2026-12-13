"""Scheduled catalog sync workflow on `knowledge-tq` (Phase 7, 07-02, FRESH-01).

`CatalogSyncWorkflow` in `full` mode runs one catalog-only round through the existing Phase 5
pipeline: it starts `IngestCorpusWorkflow` as a child with `document_ids=[]` and the catalog
included, under the fixed id `ingest-corpus` that the admin CLI also uses. The hash diff,
staging, embedding, activation and deactivation are reused, not forked; only records whose
rendered text changed are embedded.

Sandbox rules of `workflows/ingest.py` apply: this module imports only temporalio, the standard
library, the sandbox-safe contracts module and `libs.temporal_policies`, inside
`imports_passed_through()`; it reads no settings and touches no database. The child is addressed
by its type name string, so the ingest module is not imported into the sandbox.
"""

from __future__ import annotations

from temporalio import workflow
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import ApplicationError

with workflow.unsafe.imports_passed_through():
    from libs.temporal_policies import KNOWLEDGE_TASK_QUEUE
    from services.knowledge.workflows.contracts import (
        CATALOG_SYNC_WORKFLOW,
        CORPUS_WORKFLOW_ID,
        INVALID_SYNC_INPUT_TYPE,
        CorpusResult,
        SyncInput,
        SyncResult,
        catalog_only_input,
    )

INGEST_CORPUS_WORKFLOW = "IngestCorpusWorkflow"
"""The child's registered type name (workflows/ingest.py)."""


@workflow.defn(name=CATALOG_SYNC_WORKFLOW)
class CatalogSyncWorkflow:
    @workflow.run
    async def run(self, inp: SyncInput) -> SyncResult:
        if inp.mode != "full":
            raise ApplicationError("unsupported sync mode", type=INVALID_SYNC_INPUT_TYPE, non_retryable=True)

        corpus = await workflow.execute_child_workflow(
            INGEST_CORPUS_WORKFLOW,
            catalog_only_input(inp.stage_timeout_seconds),
            id=CORPUS_WORKFLOW_ID,
            task_queue=KNOWLEDGE_TASK_QUEUE,
            id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE,
            result_type=CorpusResult,
        )
        catalog_results = [r for r in corpus.results if r.source_kind == "catalog"]
        return SyncResult(
            inp.mode,
            "ok",
            embedded=sum(r.embedded for r in corpus.results),
            statuses={r.source_id: r.status for r in catalog_results},
        )


SYNC_WORKFLOWS = [CatalogSyncWorkflow]
