"""Failed and busy rounds keep their markers; sync metrics report rounds, backlog and freshness
(07-05, FRESH-02, T-07-18, T-07-20).

Counters are read from the default registry as a difference before and after each run: the metrics
are process-global, so no test assumes a starting value.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from prometheus_client import REGISTRY
from sqlalchemy import text
from temporalio.client import WorkflowFailureError
from temporalio.exceptions import ApplicationError

from libs.temporal import start_ingest
from services.knowledge.activities.sync import record_round
from services.knowledge.repository.dirty import db_now, mark_dirty
from services.knowledge.workflows.contracts import (
    CORPUS_WORKFLOW_ID,
    SYNC_FAILED_TYPE,
    IngestCorpusInput,
    SyncInput,
)
from services.knowledge.workflows.ingest import IngestCorpusWorkflow
from tests.knowledge.sync.conftest import SyncEnv, run_sync, seed_catalog

pytestmark = pytest.mark.integration

SOURCE = "provider_availability"


def _value(name: str, **labels: str) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0.0


def _rounds(mode: str, outcome: str) -> float:
    return _value("knowledge_sync_rounds_total", mode=mode, outcome=outcome)


async def _mark(sf: Any, source_id: uuid.UUID) -> None:
    async with sf() as session, session.begin():
        await mark_dirty(session, SOURCE, source_id)


async def _marker_count(sf: Any) -> int:
    async with sf() as session:
        return (await session.execute(text("SELECT count(*) FROM dirty_sources"))).scalar_one()


async def test_failed_round_keeps_markers(sync_env: SyncEnv) -> None:
    sf, catalog, embedder = sync_env.a.session_factory, sync_env.a.catalog, sync_env.a.embedder
    await seed_catalog(sync_env)
    catalog.providers[0]["specialties"] = ["Hepatology"]  # something to embed
    await _mark(sf, uuid.UUID(catalog.providers[0]["id"]))
    embedder.fail_next = 10_000  # every attempt answers 503 until the retries are exhausted
    failed_before = _rounds("drain", "failed")
    cleared_before = _value("knowledge_sync_cleared_total")

    with pytest.raises(WorkflowFailureError) as excinfo:
        await run_sync(sync_env, SyncInput("drain", debounce_seconds=0))

    cause = excinfo.value.cause
    assert isinstance(cause, ApplicationError) and cause.type == SYNC_FAILED_TYPE
    assert await _marker_count(sf) == 1
    assert _rounds("drain", "failed") == failed_before + 1
    assert _value("knowledge_sync_cleared_total") == cleared_before

    # The marker is still due: once the embedder answers, the next round clears it.
    embedder.fail_next = 0
    again = await run_sync(sync_env, SyncInput("drain", debounce_seconds=0))
    assert again.outcome == "ok" and again.cleared == 1
    assert await _marker_count(sf) == 0


async def test_busy_round_keeps_markers(sync_env: SyncEnv) -> None:
    sf, catalog = sync_env.a.session_factory, sync_env.a.catalog
    await _mark(sf, uuid.UUID(catalog.providers[0]["id"]))
    busy_before = _rounds("drain", "busy")
    # No worker polls this queue, so the first run stays open for the whole round.
    open_run = await start_ingest(
        sync_env.client,
        IngestCorpusWorkflow.run,
        IngestCorpusInput(document_ids=[], include_catalog=True),
        workflow_id=CORPUS_WORKFLOW_ID,
        task_queue="no-worker-tq",
    )
    try:
        result = await run_sync(sync_env, SyncInput("drain", debounce_seconds=0))

        assert result.outcome == "busy" and result.due == 1 and result.cleared == 0
        assert await _marker_count(sf) == 1
        assert _rounds("drain", "busy") == busy_before + 1
    finally:
        await open_run.terminate()


async def test_ok_round_sets_freshness_and_backlog(sync_env: SyncEnv) -> None:
    sf, catalog = sync_env.a.session_factory, sync_env.a.catalog
    await seed_catalog(sync_env)
    for provider in catalog.providers[:2]:
        await _mark(sf, uuid.UUID(provider["id"]))
    ok_before = _rounds("drain", "ok")
    cleared_before = _value("knowledge_sync_cleared_total")
    seconds_before = _value("knowledge_sync_round_seconds_count", mode="drain")

    result = await run_sync(sync_env, SyncInput("drain", debounce_seconds=0))

    assert result.outcome == "ok" and result.cleared == 2
    assert _rounds("drain", "ok") == ok_before + 1
    assert _value("knowledge_sync_cleared_total") == cleared_before + 2
    assert _value("knowledge_sync_round_seconds_count", mode="drain") == seconds_before + 1
    assert _value("knowledge_sync_dirty_backlog") == 2  # the rows present at begin
    assert _value("knowledge_sync_dirty_oldest_seconds") >= 0
    last_success = _value("knowledge_sync_last_success_timestamp_seconds", mode="drain")
    assert last_success > 0
    assert abs((await db_now(sf)).timestamp() - last_success) < 60


async def test_idle_is_counted_once(sync_env: SyncEnv) -> None:
    idle_before = _rounds("drain", "idle")

    result = await run_sync(sync_env, SyncInput("drain"))

    assert result.outcome == "idle"
    assert _rounds("drain", "idle") == idle_before + 1


def test_record_round_refuses_unknown_labels() -> None:
    with pytest.raises(ValueError):
        record_round("drain", "weird")
    with pytest.raises(ValueError):
        record_round("hourly", "ok")
