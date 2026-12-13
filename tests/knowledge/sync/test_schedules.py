"""Knowledge Schedules (plan 07-06, FRESH-01 and FRESH-02): the drain and full Schedules start
`CatalogSyncWorkflow` on `knowledge-tq` with SKIP overlap and a pinned `SyncInput`, and the
documented delay is derived from the same settings.

The integration test runs against the Compose Temporal. Its Schedules are created PAUSED under a
`test-<hex>` prefix and deleted in teardown, so they never fire against the live worker and the real
`knowledge-catalog-sync-*` Schedules are never touched (T-07-25).
"""

from __future__ import annotations

import contextlib
import os
import uuid
from collections.abc import AsyncIterator
from datetime import timedelta
from types import SimpleNamespace

import pytest
import pytest_asyncio
from pydantic import ValidationError
from temporalio.client import Client, ScheduleActionStartWorkflow, ScheduleOverlapPolicy
from temporalio.service import RPCError

from libs.temporal_policies import KNOWLEDGE_TASK_QUEUE
from services.knowledge.config import KnowledgeSettings, settings
from services.knowledge.schedules import (
    DRAIN_SCHEDULE,
    EVENT_DELAY_PROMISE_SECONDS,
    EVENT_LAG_ALLOWANCE_S,
    FULL_SCHEDULE,
    ROUND_ALLOWANCE_S,
    ensure_schedules,
    event_delay_bound_seconds,
    scheduled_delay_bound_seconds,
    schedule_definitions,
    starvation_bound_seconds,
)
from services.knowledge.workflows.contracts import CATALOG_SYNC_WORKFLOW, SyncInput

TEMPORAL_ADDRESS = os.environ.get("TEMPORAL_ADDRESS", "localhost:7233")


# --- delay bounds and settings (pure) --------------------------------------------------------


def test_the_event_delay_bound_is_within_the_published_promise() -> None:
    assert EVENT_DELAY_PROMISE_SECONDS == 120
    assert event_delay_bound_seconds(settings) <= EVENT_DELAY_PROMISE_SECONDS
    assert event_delay_bound_seconds(settings) == (
        EVENT_LAG_ALLOWANCE_S
        + settings.sync_debounce_seconds
        + settings.sync_drain_interval_seconds
        + ROUND_ALLOWANCE_S
    )


def test_the_scheduled_delay_bound_is_the_full_interval_plus_one_round() -> None:
    assert scheduled_delay_bound_seconds(settings) == settings.sync_full_interval_seconds + ROUND_ALLOWANCE_S
    assert scheduled_delay_bound_seconds(settings) == 960


def test_the_starvation_bound_replaces_the_debounce_with_the_max_wait() -> None:
    assert starvation_bound_seconds(settings) == (
        EVENT_LAG_ALLOWANCE_S
        + settings.sync_max_wait_seconds
        + settings.sync_drain_interval_seconds
        + ROUND_ALLOWANCE_S
    )
    assert starvation_bound_seconds(settings) >= event_delay_bound_seconds(settings)


def test_the_defaults_are_the_flagged_assumption_values() -> None:
    assert settings.sync_drain_interval_seconds == 30
    assert settings.sync_full_interval_seconds == 900
    assert settings.sync_debounce_seconds == 20
    assert settings.sync_max_wait_seconds == 120


def test_debounce_above_max_wait_is_rejected() -> None:
    with pytest.raises(ValidationError):
        KnowledgeSettings(KNOWLEDGE_SYNC_DEBOUNCE_SECONDS=200, KNOWLEDGE_SYNC_MAX_WAIT_SECONDS=100)


def test_the_sync_settings_are_bounded() -> None:
    for alias, bad in (
        ("KNOWLEDGE_SYNC_DRAIN_INTERVAL_SECONDS", 5),
        ("KNOWLEDGE_SYNC_DRAIN_INTERVAL_SECONDS", 301),
        ("KNOWLEDGE_SYNC_FULL_INTERVAL_SECONDS", 59),
        ("KNOWLEDGE_SYNC_FULL_INTERVAL_SECONDS", 86401),
        ("KNOWLEDGE_SYNC_DEBOUNCE_SECONDS", -1),
        ("KNOWLEDGE_SYNC_MAX_WAIT_SECONDS", 0),
    ):
        with pytest.raises(ValidationError):
            KnowledgeSettings(**{alias: bad})


def test_definitions_follow_the_settings_they_are_given() -> None:
    """Pins the definition to the settings object, so a hard-coded interval would be caught."""
    custom = SimpleNamespace(
        sync_drain_interval_seconds=45,
        sync_full_interval_seconds=1200,
        sync_debounce_seconds=7,
        sync_max_wait_seconds=77,
        catalog_stage_timeout_seconds=333,
    )
    by_id = dict(schedule_definitions("p", custom, paused=True))
    assert set(by_id) == {f"p-{DRAIN_SCHEDULE}", f"p-{FULL_SCHEDULE}"}
    drain, full = by_id[f"p-{DRAIN_SCHEDULE}"], by_id[f"p-{FULL_SCHEDULE}"]
    assert [i.every for i in drain.spec.intervals] == [timedelta(seconds=45)]
    assert [i.every for i in full.spec.intervals] == [timedelta(seconds=1200)]
    for schedule, mode in ((drain, "drain"), (full, "full")):
        assert schedule.state.paused is True
        assert schedule.policy.overlap == ScheduleOverlapPolicy.SKIP
        assert schedule.action.args == [
            SyncInput(mode, stage_timeout_seconds=333, debounce_seconds=7, max_wait_seconds=77)
        ]


# --- Compose Temporal -------------------------------------------------------------------------


@pytest_asyncio.fixture
async def compose_temporal() -> AsyncIterator[Client]:
    yield await Client.connect(TEMPORAL_ADDRESS)


@pytest_asyncio.fixture
async def id_prefix(compose_temporal: Client) -> AsyncIterator[str]:
    prefix = f"test-{uuid.uuid4().hex[:12]}"
    try:
        yield prefix
    finally:
        for name in (DRAIN_SCHEDULE, FULL_SCHEDULE):
            with contextlib.suppress(RPCError):
                await compose_temporal.get_schedule_handle(f"{prefix}-{name}").delete()


@pytest.mark.integration
async def test_ensure_schedules_registers_drain_and_full_then_is_a_no_op(
    compose_temporal: Client, id_prefix: str
) -> None:
    created = await ensure_schedules(compose_temporal, id_prefix=id_prefix, paused=True)
    assert sorted(created) == sorted([f"{id_prefix}-{DRAIN_SCHEDULE}", f"{id_prefix}-{FULL_SCHEDULE}"])

    expected = {
        f"{id_prefix}-{DRAIN_SCHEDULE}": ("drain", timedelta(seconds=settings.sync_drain_interval_seconds)),
        f"{id_prefix}-{FULL_SCHEDULE}": ("full", timedelta(seconds=settings.sync_full_interval_seconds)),
    }
    for schedule_id, (mode, every) in expected.items():
        description = await compose_temporal.get_schedule_handle(schedule_id).describe()
        schedule = description.schedule
        assert schedule.state.paused is True, "test Schedules must never fire on the live worker"
        assert schedule.policy.overlap == ScheduleOverlapPolicy.SKIP
        action = schedule.action
        assert isinstance(action, ScheduleActionStartWorkflow)
        assert action.workflow == CATALOG_SYNC_WORKFLOW == "CatalogSyncWorkflow"
        assert action.id == f"{schedule_id}-run"
        assert action.task_queue == KNOWLEDGE_TASK_QUEUE == "knowledge-tq"
        assert [i.every for i in schedule.spec.intervals] == [every]
        # Research Pitfall 9: the stored argument carries the settings values.
        decoded = await compose_temporal.data_converter.decode(list(action.args), [SyncInput])
        assert decoded == [
            SyncInput(
                mode,
                stage_timeout_seconds=settings.catalog_stage_timeout_seconds,
                debounce_seconds=settings.sync_debounce_seconds,
                max_wait_seconds=settings.sync_max_wait_seconds,
            )
        ]

    # Worker restart: registering again creates nothing and raises nothing.
    assert await ensure_schedules(compose_temporal, id_prefix=id_prefix, paused=True) == []
