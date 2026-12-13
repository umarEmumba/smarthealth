"""Event-to-index tracer (07-05, FRESH-02): a burst of `provider.schedule_changed` events for one
provider, handled by the real knowledge-index handler, costs one drain round, one catalog walk and
one embed call of one text, and the new weekly window is in the stored, active provider chunk.

The expected changed-chunk count is computed independently of the workflow (production renderer
and chunker over the fake catalog before and after the edit), as in 07-02.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import text

from libs.events.catalog import EventType, topic_for
from libs.events.consumer import EventEnvelope
from services.knowledge.consumer import handle_event
from services.knowledge.workflows.contracts import SyncInput
from tests.events.standins import event_record
from tests.knowledge.sync.conftest import SyncEnv, run_sync, seed_catalog
from tests.knowledge.sync.test_catalog_sync import active_catalog_chunk_text, rendered_hashes

pytestmark = pytest.mark.integration

NEW_END = "23:45"
BURST = 25


def _envelope(provider_id: str, offset: int) -> EventEnvelope:
    """An envelope built from a decoded event record, distinct event id per call."""
    record = event_record(
        EventType.PROVIDER_SCHEDULE_CHANGED,
        provider_id=provider_id,
        aggregate_id=provider_id,
        change_type="template_updated",
    )
    return EventEnvelope(
        event_id=uuid.UUID(record["event_id"]),
        event_type=record["event_type"],
        aggregate_id=record["aggregate_id"],
        occurred_at=record["occurred_at"],
        schema_version=record["schema_version"],
        payload=record,
        topic=topic_for(EventType.PROVIDER_SCHEDULE_CHANGED),
        partition=0,
        offset=offset,
    )


async def _burst(sf: Any, provider_id: str, count: int) -> None:
    for offset in range(count):
        await handle_event(_envelope(provider_id, offset), session_factory=sf)


async def _dirty_rows(sf: Any) -> list[Any]:
    async with sf() as session:
        return list(
            (await session.execute(text("SELECT source_id::text AS source_id, event_count FROM dirty_sources"))).all()
        )


def _provider_with_template(env: SyncEnv, *, skip: set[str] = frozenset()) -> str:
    templates = env.a.catalog.templates
    return next(t["provider_id"] for t in templates if t["provider_id"] not in skip)


def _edit_first_template(env: SyncEnv, provider_id: str) -> None:
    template = next(t for t in env.a.catalog.templates if t["provider_id"] == provider_id)
    assert template["end_time"] != NEW_END and template["start_time"] < NEW_END
    template["end_time"] = NEW_END


async def test_a_burst_for_one_provider_costs_one_round_and_one_embed(sync_env: SyncEnv) -> None:
    sf, catalog, embedder = sync_env.a.session_factory, sync_env.a.catalog, sync_env.a.embedder
    await seed_catalog(sync_env)
    provider_id = _provider_with_template(sync_env)
    assert f"to {NEW_END}" not in " ".join(await active_catalog_chunk_text(sf, provider_id))

    before = rendered_hashes(catalog)
    _edit_first_template(sync_env, provider_id)
    after = rendered_hashes(catalog)
    changed = [key for key, digest in after.items() if before.get(key) != digest]
    assert changed == [(provider_id, "record")]  # only the provider record prints its windows

    await _burst(sf, provider_id, BURST)
    rows = await _dirty_rows(sf)
    assert [(r.source_id, r.event_count) for r in rows] == [(provider_id, BURST)]

    calls_before = list(embedder.calls)
    providers_fetched = catalog.fetches["providers"]

    result = await run_sync(sync_env, SyncInput("drain", debounce_seconds=0, max_wait_seconds=120))

    assert result.outcome == "ok" and result.mode == "drain"
    assert result.due == 1 and result.cleared == 1
    # One round, one embed call carrying one text: not one per event.
    assert embedder.calls[len(calls_before):] == [1]
    assert result.embedded == len(changed) == 1
    assert catalog.fetches["providers"] == providers_fetched + 1
    assert await _dirty_rows(sf) == []
    assert f"to {NEW_END}" in " ".join(await active_catalog_chunk_text(sf, provider_id))


async def test_a_burst_across_two_providers_embeds_only_the_changed_one(sync_env: SyncEnv) -> None:
    sf, catalog, embedder = sync_env.a.session_factory, sync_env.a.catalog, sync_env.a.embedder
    await seed_catalog(sync_env)
    changed_provider = _provider_with_template(sync_env)
    quiet_provider = _provider_with_template(sync_env, skip={changed_provider})
    _edit_first_template(sync_env, changed_provider)

    await _burst(sf, changed_provider, 7)
    await _burst(sf, quiet_provider, 5)
    assert {(r.source_id, r.event_count) for r in await _dirty_rows(sf)} == {
        (changed_provider, 7),
        (quiet_provider, 5),
    }

    calls_before = len(embedder.calls)
    result = await run_sync(sync_env, SyncInput("drain", debounce_seconds=0, max_wait_seconds=120))

    assert result.outcome == "ok" and result.due == 2 and result.cleared == 2
    assert embedder.calls[calls_before:] == [1]
    assert await _dirty_rows(sf) == []
    assert f"to {NEW_END}" in " ".join(await active_catalog_chunk_text(sf, changed_provider))
    assert f"to {NEW_END}" not in " ".join(await active_catalog_chunk_text(sf, quiet_provider))
