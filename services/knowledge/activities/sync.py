"""Catalog-sync bookkeeping activities (Phase 7, 07-05, FRESH-01, FRESH-02).

`begin` runs before a sync round: it reads the round start `t0` from the DATABASE clock (the
consumer's markers use the same clock) together with the dirty-queue backlog and, for a drain,
the number of due markers. `finish` runs after the round: on outcome `ok` it clears the markers
last marked at or before `t0`; on `busy` and `failed` it clears nothing, so a marker survives
until a round that read the exports after it was written has succeeded.

The clear is a time comparison, never a delete by key (`repository.dirty.clear_up_to`): a marker
written while the round was running has `last_marked_at` after `t0` and is drained by the next
round. Payloads are timestamps and counts only; logs carry mode, outcome and counts only.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from temporalio import activity

from libs.observability.logging import get_logger
from services.knowledge.repository.dirty import backlog, clear_up_to, db_now, due_count
from services.knowledge.workflows.contracts import (
    ACT_SYNC_BEGIN,
    ACT_SYNC_FINISH,
    BeginInput,
    BeginResult,
    FinishInput,
    FinishResult,
)

log = get_logger(__name__)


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
            cleared = await clear_up_to(self._sf, datetime.fromisoformat(inp.t0))
        log.info(
            "knowledge.sync.finish",
            mode=inp.mode,
            outcome=inp.outcome,
            cleared=cleared,
            embedded=inp.embedded,
        )
        return FinishResult(cleared=cleared)
