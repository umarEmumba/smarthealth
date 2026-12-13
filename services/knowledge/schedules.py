"""Idempotent registration of Knowledge's Temporal Schedules (plan 07-06; FRESH-01, FRESH-02).

The knowledge worker calls `ensure_schedules(client)` at every start, after connecting and before
polling. Creating a Schedule whose id already exists raises `ScheduleAlreadyRunningError`, which
means "already registered", so restarts and several workers are harmless. An existing Schedule is
left as it is (an operator may have paused or tuned it).

* `{prefix}-catalog-sync-drain` -> `CatalogSyncWorkflow` (mode `drain`) every
  `sync_drain_interval_seconds` (30 s): turns due dirty markers into one catalog round, or
  returns `idle` without a round when nothing is due.
* `{prefix}-catalog-sync-full`  -> `CatalogSyncWorkflow` (mode `full`) every
  `sync_full_interval_seconds` (900 s): re-walks every catalog export and backstops events that
  were lost, produced before the consumer first started, or never emitted (a catalog edit that no
  event announces).

Both use `ScheduleOverlapPolicy.SKIP` (a run still in progress makes the next tick skip), start the
workflow on `knowledge-tq` under a deterministic id (`{prefix}-catalog-sync-drain-run`, ...;
Temporal appends the scheduled time to each run's id), and carry a `SyncInput` with the mode, the
catalog stage timeout, the debounce and the max wait from settings. The round itself runs as the
`ingest-corpus` child, so a CLI run and a scheduled round never write at the same time.

Documented delay (A1 / OD-7-5; Phase 8 RET-06 measures and single-sources these with the other
NFRs). All bounds are derived from the same settings the Schedules use:

* A template update or deactivation, or a provider deactivation, is searchable within
  EVENT_DELAY_PROMISE_SECONDS (120 s) of the event:
  `event_delay_bound_seconds` = EVENT_LAG_ALLOWANCE_S + debounce + drain interval +
  ROUND_ALLOWANCE_S = 5 + 20 + 30 + 60 = 115 s by default.
* A provider re-marked continuously cannot starve a round forever: `starvation_bound_seconds` =
  EVENT_LAG_ALLOWANCE_S + max wait + drain interval + ROUND_ALLOWANCE_S = 215 s by default.
* Any other catalog edit becomes searchable within one full interval plus one round:
  `scheduled_delay_bound_seconds` = full interval + ROUND_ALLOWANCE_S = 960 s by default.

One-time update (research Pitfall 9): `ensure_schedules` never updates an existing Schedule, so a
changed `KNOWLEDGE_SYNC_*` interval, debounce, max wait or `KNOWLEDGE_CATALOG_STAGE_TIMEOUT_SECONDS`
does not reach a Schedule that already exists. Either update the Schedule once through the Temporal
CLI (`temporal schedule update`, check the flags of your CLI version), or delete it
(`temporal schedule delete --schedule-id knowledge-catalog-sync-drain`, and likewise
`knowledge-catalog-sync-full`) and restart the knowledge worker; the next start recreates it from
settings. `tests/knowledge/sync/test_schedules.py` pins the action arguments and intervals to
settings, so drift in the definitions themselves is caught.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from temporalio.client import (
    Client,
    Schedule,
    ScheduleActionStartWorkflow,
    ScheduleAlreadyRunningError,
    ScheduleIntervalSpec,
    ScheduleOverlapPolicy,
    SchedulePolicy,
    ScheduleSpec,
    ScheduleState,
)

from libs.observability.logging import get_logger
from libs.temporal_policies import KNOWLEDGE_TASK_QUEUE
from services.knowledge.config import settings
from services.knowledge.workflows.contracts import CATALOG_SYNC_WORKFLOW, SyncInput

__all__ = [
    "DRAIN_SCHEDULE",
    "EVENT_DELAY_PROMISE_SECONDS",
    "EVENT_LAG_ALLOWANCE_S",
    "FULL_SCHEDULE",
    "ROUND_ALLOWANCE_S",
    "ensure_schedules",
    "event_delay_bound_seconds",
    "scheduled_delay_bound_seconds",
    "schedule_definitions",
    "starvation_bound_seconds",
]

log = get_logger(__name__)

DRAIN_SCHEDULE = "catalog-sync-drain"
FULL_SCHEDULE = "catalog-sync-full"

# Allowance for the event to reach the consumer and mark its provider dirty (producer flush,
# broker, consumer poll and commit).
EVENT_LAG_ALLOWANCE_S = 5
# Allowance for one catalog round (about 13 s measured in research Q5, rounded up generously).
ROUND_ALLOWANCE_S = 60
# The published promise for the event path.
EVENT_DELAY_PROMISE_SECONDS = 120


def event_delay_bound_seconds(settings_: Any) -> int:
    """Worst case from an event to a searchable index: event lag, one debounce window, one drain
    tick that just missed the row, and one round."""
    return (
        EVENT_LAG_ALLOWANCE_S
        + settings_.sync_debounce_seconds
        + settings_.sync_drain_interval_seconds
        + ROUND_ALLOWANCE_S
    )


def starvation_bound_seconds(settings_: Any) -> int:
    """Worst case for a provider re-marked continuously: the max wait replaces the debounce."""
    return (
        EVENT_LAG_ALLOWANCE_S
        + settings_.sync_max_wait_seconds
        + settings_.sync_drain_interval_seconds
        + ROUND_ALLOWANCE_S
    )


def scheduled_delay_bound_seconds(settings_: Any) -> int:
    """Worst case for a catalog edit no event announces: one full interval plus one round."""
    return settings_.sync_full_interval_seconds + ROUND_ALLOWANCE_S


def _definition(
    prefix: str, name: str, mode: str, every_seconds: int, settings_: Any, paused: bool
) -> tuple[str, Schedule]:
    schedule_id = f"{prefix}-{name}"
    return (
        schedule_id,
        Schedule(
            action=ScheduleActionStartWorkflow(
                CATALOG_SYNC_WORKFLOW,
                SyncInput(
                    mode,
                    stage_timeout_seconds=settings_.catalog_stage_timeout_seconds,
                    debounce_seconds=settings_.sync_debounce_seconds,
                    max_wait_seconds=settings_.sync_max_wait_seconds,
                ),
                id=f"{schedule_id}-run",
                task_queue=KNOWLEDGE_TASK_QUEUE,
            ),
            spec=ScheduleSpec(intervals=[ScheduleIntervalSpec(every=timedelta(seconds=every_seconds))]),
            policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
            state=ScheduleState(paused=paused),
        ),
    )


def schedule_definitions(
    prefix: str, settings_: Any = settings, *, paused: bool = False
) -> list[tuple[str, Schedule]]:
    """The drain and full Schedules for `prefix` (ids `{prefix}-catalog-sync-drain` and
    `{prefix}-catalog-sync-full`), built from `settings_`."""
    return [
        _definition(prefix, DRAIN_SCHEDULE, "drain", settings_.sync_drain_interval_seconds, settings_, paused),
        _definition(prefix, FULL_SCHEDULE, "full", settings_.sync_full_interval_seconds, settings_, paused),
    ]


async def ensure_schedules(
    client: Client, *, id_prefix: str = "knowledge", paused: bool = False
) -> list[str]:
    """Create the drain and full Schedules unless they exist.

    Returns the ids created by THIS call (empty when both already existed). Other RPC errors
    propagate: the worker treats them as a failed start.
    """
    created: list[str] = []
    for schedule_id, schedule in schedule_definitions(id_prefix, settings, paused=paused):
        try:
            await client.create_schedule(schedule_id, schedule)
        except ScheduleAlreadyRunningError:
            log.info("schedule.already_registered", schedule_id=schedule_id)
            continue
        log.info("schedule.registered", schedule_id=schedule_id)
        created.append(schedule_id)
    return created
