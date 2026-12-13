"""Drain rules (07-05, FRESH-01, FRESH-02, T-07-18): idle ticks do nothing, the debounce window holds
a row back, the max wait forces a row through, a marker written during a round survives that round's
clear, and a successful full round clears what it saw.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import pytest
from sqlalchemy import text

from libs.temporal_policies import KNOWLEDGE_TASK_QUEUE
from services.knowledge.repository.dirty import mark_dirty
from services.knowledge.workflows.contracts import (
    ACT_SYNC_BEGIN,
    CATALOG_SYNC_WORKFLOW,
    SyncInput,
    SyncResult,
)
from tests.knowledge.ingest.conftest import decoded_activity_results
from tests.knowledge.sync.conftest import SyncEnv, run_sync, seed_catalog

pytestmark = pytest.mark.integration

SOURCE = "provider_availability"


async def _mark(sf: Any, source_id: uuid.UUID) -> None:
    async with sf() as session, session.begin():
        await mark_dirty(session, SOURCE, source_id)


async def _rows(sf: Any) -> list[Any]:
    async with sf() as session:
        return list(
            (
                await session.execute(
                    text("SELECT source_id, first_marked_at, last_marked_at FROM dirty_sources ORDER BY source_id")
                )
            ).all()
        )


async def _run_with_id(env: SyncEnv, inp: SyncInput) -> tuple[SyncResult, str]:
    workflow_id = f"test-sync-{uuid.uuid4().hex[:12]}"
    result = await env.client.execute_workflow(
        CATALOG_SYNC_WORKFLOW, inp, id=workflow_id, task_queue=KNOWLEDGE_TASK_QUEUE, result_type=SyncResult
    )
    return result, workflow_id


async def test_idle_tick_starts_no_round(sync_env: SyncEnv) -> None:
    catalog, embedder = sync_env.a.catalog, sync_env.a.embedder
    fetches, calls = dict(catalog.fetches), list(embedder.calls)

    result = await run_sync(sync_env, SyncInput("drain"))

    assert result.outcome == "idle" and result.mode == "drain" and result.due == 0
    assert catalog.fetches == fetches
    assert embedder.calls == calls


async def test_a_row_inside_the_debounce_window_is_not_drained(sync_env: SyncEnv) -> None:
    sf, catalog, embedder = sync_env.a.session_factory, sync_env.a.catalog, sync_env.a.embedder
    await _mark(sf, uuid.uuid4())
    fetches, calls = dict(catalog.fetches), list(embedder.calls)

    result = await run_sync(sync_env, SyncInput("drain", debounce_seconds=3600, max_wait_seconds=7200))

    assert result.outcome == "idle" and result.due == 0
    assert len(await _rows(sf)) == 1
    assert catalog.fetches == fetches and embedder.calls == calls


async def test_max_wait_forces_a_row_through(sync_env: SyncEnv) -> None:
    sf = sync_env.a.session_factory
    await seed_catalog(sync_env)
    await _mark(sf, uuid.uuid4())
    # First marked 200 s ago, re-marked just now: the debounce alone would hold it back forever.
    async with sf() as session, session.begin():
        await session.execute(text("UPDATE dirty_sources SET first_marked_at = now() - make_interval(secs => 200)"))

    result = await run_sync(sync_env, SyncInput("drain", debounce_seconds=3600, max_wait_seconds=120))

    assert result.outcome == "ok" and result.due == 1 and result.cleared == 1
    assert await _rows(sf) == []


async def test_marker_written_during_a_round_survives(sync_env: SyncEnv) -> None:
    sf, catalog = sync_env.a.session_factory, sync_env.a.catalog
    await seed_catalog(sync_env)
    marked, mid_round = uuid.uuid4(), uuid.uuid4()
    await _mark(sf, marked)

    real_fetch_all = catalog.fetch_all
    fired = False

    async def fetch_all(entity: str, **kwargs: Any) -> list[dict]:
        nonlocal fired
        if entity == "providers" and not fired:
            fired = True
            await _mark(sf, mid_round)  # its own committed transaction, after t0
        return await real_fetch_all(entity, **kwargs)

    catalog.fetch_all = fetch_all  # type: ignore[method-assign]

    result, workflow_id = await _run_with_id(sync_env, SyncInput("drain", debounce_seconds=0, max_wait_seconds=120))

    assert fired
    assert result.outcome == "ok" and result.due == 1 and result.cleared == 1
    begin = (await decoded_activity_results(sync_env.client, workflow_id, ACT_SYNC_BEGIN))[0]
    t0 = datetime.fromisoformat(begin["t0"])
    survivors = await _rows(sf)
    assert [row.source_id for row in survivors] == [mid_round]
    assert survivors[0].last_marked_at > t0

    second = await run_sync(sync_env, SyncInput("drain", debounce_seconds=0, max_wait_seconds=120))

    assert second.outcome == "ok" and second.due == 1 and second.cleared == 1
    assert await _rows(sf) == []


async def test_full_round_clears_markers_up_to_t0(sync_env: SyncEnv) -> None:
    sf = sync_env.a.session_factory
    await seed_catalog(sync_env)
    await _mark(sf, uuid.uuid4())
    # A full round ignores the debounce: the row is only a few milliseconds old.

    result = await run_sync(sync_env, SyncInput("full", debounce_seconds=3600))

    assert result.outcome == "ok" and result.mode == "full"
    assert result.due == 1 and result.cleared == 1
    assert await _rows(sf) == []
