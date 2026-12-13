"""Catalog-sync bookkeeping activities (Phase 7, 07-05, FRESH-01, FRESH-02).

`begin` runs before a sync round: it reads the round start `t0` from the DATABASE clock (the
consumer's markers use the same clock) together with the dirty-queue backlog and, for a drain,
the number of due markers. `finish` runs after the round: on outcome `ok` it clears the markers
last marked at or before `t0`; on `busy` and `failed` it clears nothing, so a marker survives
until a round that read the exports after it was written has succeeded.

The clear is a time comparison, never a delete by key (`repository.dirty.clear_up_to`): a marker
written while the round was running has `last_marked_at` after `t0` and is drained by the next
round. Payloads are timestamps and counts only; logs carry mode, outcome and counts only.

Metrics (default registry, served by the worker's metrics server) use labels from `SYNC_MODES` and
`SYNC_OUTCOMES` only; `record_round` refuses anything else, so a provider id, an error text or a
record text can never become a label (T-07-20).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from prometheus_client import Counter, Gauge, Histogram
from temporalio import activity

from libs.observability.logging import get_logger
from services.knowledge.repository.dirty import backlog, clear_up_to, db_now, due_count
from services.knowledge.workflows.contracts import (
    ACT_SYNC_BEGIN,
    ACT_SYNC_FINISH,
    SYNC_MODES,
    SYNC_OUTCOMES,
    BeginInput,
    BeginResult,
    FinishInput,
    FinishResult,
)

log = get_logger(__name__)

# --- metrics (labels from SYNC_MODES and SYNC_OUTCOMES only, T-07-20) ------------------------

SYNC_ROUNDS = Counter(
    "knowledge_sync_rounds_total",
    "Catalog sync rounds by mode and outcome (ok, idle, busy, failed).",
    ["mode", "outcome"],
)
SYNC_ROUND_SECONDS = Histogram(
    "knowledge_sync_round_seconds",
    "Seconds from the round start t0 to its finish, successful rounds only, by mode.",
    ["mode"],
    buckets=(1, 2.5, 5, 10, 20, 30, 60, 120, 300, 600, 1800),
)
SYNC_DIRTY_BACKLOG = Gauge(
    "knowledge_sync_dirty_backlog", "Dirty-queue markers present when the last sync round began."
)
SYNC_DIRTY_OLDEST_SECONDS = Gauge(
    "knowledge_sync_dirty_oldest_seconds",
    "Age in seconds of the oldest dirty-queue marker when the last sync round began (0 when empty).",
)
SYNC_LAST_SUCCESS = Gauge(
    "knowledge_sync_last_success_timestamp_seconds",
    "Unix time of the start (t0) of the last successful sync round: everything marked before it is indexed.",
    ["mode"],
)
SYNC_CLEARED = Counter(
    "knowledge_sync_cleared_total", "Dirty-queue markers cleared by successful sync rounds."
)


def record_round(mode: str, outcome: str) -> None:
    """Count one round outcome. A label outside `SYNC_MODES` / `SYNC_OUTCOMES` is a programming
    error (`ValueError`), never reachable from a payload."""
    if mode not in SYNC_MODES:
        raise ValueError("unknown sync mode")
    if outcome not in SYNC_OUTCOMES:
        raise ValueError("unknown sync outcome")
    SYNC_ROUNDS.labels(mode=mode, outcome=outcome).inc()


class SyncActivities:
    """The sync bookkeeping activities; the session factory is injected."""

    def __init__(self, session_factory: Callable[[], Any]) -> None:
        self._sf = session_factory

    def all(self) -> list[Callable[..., Any]]:
        """Every activity, for `Worker(activities=...)`."""
        return [self.begin, self.finish]

    @activity.defn(name=ACT_SYNC_BEGIN)
    async def begin(self, inp: BeginInput) -> BeginResult:
        """Read `t0` from the database clock, the backlog and the due count."""
        t0 = await db_now(self._sf)
        queue = await backlog(self._sf)
        if inp.mode == "drain":
            due = await due_count(
                self._sf, debounce_seconds=inp.debounce_seconds, max_wait_seconds=inp.max_wait_seconds
            )
        else:
            due = queue.rows  # a full round covers every marker present
        SYNC_DIRTY_BACKLOG.set(queue.rows)
        SYNC_DIRTY_OLDEST_SECONDS.set(queue.oldest_age_seconds)
        if inp.mode == "drain" and due == 0:
            record_round(inp.mode, "idle")  # the workflow returns right after begin; counted once here
        log.info("knowledge.sync.begin", mode=inp.mode, due=due, backlog=queue.rows)
        return BeginResult(
            t0=t0.isoformat(),
            due=due,
            backlog=queue.rows,
            oldest_age_seconds=queue.oldest_age_seconds,
        )

    @activity.defn(name=ACT_SYNC_FINISH)
    async def finish(self, inp: FinishInput) -> FinishResult:
        """Clear the markers this round saw, on success only."""
        cleared = 0
        if inp.outcome == "ok":
            t0 = datetime.fromisoformat(inp.t0)
            cleared = await clear_up_to(self._sf, t0)
            SYNC_CLEARED.inc(cleared)
            elapsed = (await db_now(self._sf) - t0).total_seconds()
            SYNC_ROUND_SECONDS.labels(mode=inp.mode).observe(max(elapsed, 0.0))
            SYNC_LAST_SUCCESS.labels(mode=inp.mode).set(t0.timestamp())
        # Counted last, so an activity retry after a failed clear does not count the round twice.
        record_round(inp.mode, inp.outcome)
        log.info(
            "knowledge.sync.finish",
            mode=inp.mode,
            outcome=inp.outcome,
            cleared=cleared,
            embedded=inp.embedded,
        )
        return FinishResult(cleared=cleared)
