"""Catalog-sync test fixtures (07-02): a time-skipping worker that runs the ingestion workflows
and `CatalogSyncWorkflow` over the Phase 5 activities environment (fake embedder, mutable fake
catalog, per-test schema).

`activities_env` and `corpus_copy` are re-exported from the ingestion conftest, because pytest
does not share a sibling folder's conftest fixtures.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

import pytest_asyncio
from sqlalchemy import text
from temporalio.client import Client
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from libs.temporal import start_ingest
from libs.temporal_policies import KNOWLEDGE_TASK_QUEUE
from services.knowledge.activities.sync import SyncActivities
from services.knowledge.scope import SearchScope
from services.knowledge.search.repository import ChunkRow, scoped_search
from services.knowledge.workflows.contracts import (
    CATALOG_SYNC_WORKFLOW,
    CORPUS_WORKFLOW_ID,
    CorpusResult,
    IngestCorpusInput,
    SyncInput,
    SyncResult,
    catalog_only_input,
)
from services.knowledge.workflows.ingest import IngestCorpusWorkflow, WORKFLOWS
from services.knowledge.workflows.sync import SYNC_WORKFLOWS
from tests.knowledge.ingest.conftest import (  # noqa: F401
    ActivitiesEnv,
    _unit_vector,
    activities_env,
    corpus_copy,
)

ADMIN_SCOPE = SearchScope(frozenset({"public", "staff", "admin"}), True, None)


@dataclass
class SyncEnv:
    """A running worker on `knowledge-tq` for the ingestion and sync workflows."""

    a: ActivitiesEnv
    client: Client
    temporal: WorkflowEnvironment


@pytest_asyncio.fixture
async def sync_env(temporal_env: WorkflowEnvironment, activities_env: ActivitiesEnv) -> AsyncIterator[SyncEnv]:  # noqa: F811
    async with Worker(
        temporal_env.client,
        task_queue=KNOWLEDGE_TASK_QUEUE,
        workflows=[*WORKFLOWS, *SYNC_WORKFLOWS],
        activities=[
            *activities_env.activities.all(),
            *SyncActivities(activities_env.session_factory).all(),
        ],
        activity_executor=activities_env.pool,
        max_concurrent_activities=2,
    ):
        yield SyncEnv(activities_env, temporal_env.client, temporal_env)


async def run_sync(env: SyncEnv, inp: SyncInput) -> SyncResult:
    """Run one sync round to completion under a fresh `test-sync-<hex>` id."""
    return await env.client.execute_workflow(
        CATALOG_SYNC_WORKFLOW,
        inp,
        id=f"test-sync-{uuid.uuid4().hex[:12]}",
        task_queue=KNOWLEDGE_TASK_QUEUE,
        result_type=SyncResult,
    )


async def seed_catalog(env: SyncEnv, document_ids: list[str] | None = None) -> CorpusResult:
    """One IngestCorpusWorkflow run under `ingest-corpus`: catalog only by default, or the catalog
    plus the named corpus documents (so a test can prove documents are left alone)."""
    inp = catalog_only_input(300) if document_ids is None else IngestCorpusInput(
        document_ids=list(document_ids), include_catalog=True, catalog_stage_timeout_seconds=300
    )
    handle = await start_ingest(
        env.client,
        IngestCorpusWorkflow.run,
        inp,
        workflow_id=CORPUS_WORKFLOW_ID,
        task_queue=KNOWLEDGE_TASK_QUEUE,
    )
    return await handle.result()


async def search_all(env: SyncEnv) -> list[ChunkRow]:
    """Every active chunk the admin scope can see, through the production scoped search statement:
    exact mode, k equal to the active chunk count, so a chunk is absent only if the statement
    excludes it."""
    sf = env.a.session_factory
    async with sf() as session:
        active = (
            await session.execute(
                text(
                    "SELECT count(*) FROM chunks c JOIN generations g ON g.id = c.generation_id "
                    "WHERE g.status = 'active'"
                )
            )
        ).scalar_one()
    assert active > 0
    async with sf() as session, session.begin():
        found = await scoped_search(session, ADMIN_SCOPE, _unit_vector("sync-probe"), active, ef_search=40, mode="exact")
    assert len(found.rows) == active
    return list(found.rows)
