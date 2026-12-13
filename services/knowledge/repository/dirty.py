"""The dirty-source queue (FRESH-02): one marker per provider, written by the consumer and
read by the drain tick.

Kafka is a change signal only. The `knowledge-index` consumer calls `mark_dirty` inside its
idempotency transaction; the drain tick (07-05) reads `due_count`, takes `db_now()` as its
round start `t0`, syncs, and finally `clear_up_to(t0)`. Clearing by time, never by key, is the
invariant: a marker written after `t0` (an event that arrived mid-round) survives to the next
round, so a change is never lost between the read and the clear.

Every time comparison uses the database clock (`now()` / `clock_timestamp()`), never Python's,
so the consumer and the tick share one clock. All statements are module-level `text()` with
bound parameters. `mark_dirty` never commits: the caller owns the transaction (like `claim_event`).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

__all__ = [
    "PROVIDER_AVAILABILITY",
    "SOURCE_TYPES",
    "Backlog",
    "backlog",
    "clear_up_to",
    "db_now",
    "due_count",
    "mark_dirty",
]

PROVIDER_AVAILABILITY = "provider_availability"
SOURCE_TYPES = frozenset({PROVIDER_AVAILABILITY})

SessionFactory = Callable[[], AsyncSession]

_MARK_SQL = text(
    """
    INSERT INTO dirty_sources (source_type, source_id)
    VALUES (:source_type, :source_id)
    ON CONFLICT (source_type, source_id) DO UPDATE
    SET last_marked_at = GREATEST(dirty_sources.last_marked_at, now()),
        event_count = dirty_sources.event_count + 1
    """
)

_NOW_SQL = text("SELECT clock_timestamp()")

_DUE_SQL = text(
    """
    SELECT count(*) FROM dirty_sources
    WHERE last_marked_at <= now() - make_interval(secs => :debounce)
       OR first_marked_at <= now() - make_interval(secs => :max_wait)
    """
)

_CLEAR_SQL = text("DELETE FROM dirty_sources WHERE last_marked_at <= :t0")

_BACKLOG_SQL = text(
    """
    SELECT count(*) AS rows,
           COALESCE(EXTRACT(EPOCH FROM (clock_timestamp() - min(first_marked_at))), 0) AS oldest_age
    FROM dirty_sources
    """
)


@dataclass(frozen=True)
class Backlog:
    """How many markers wait and how long the oldest has waited (database clock)."""

    rows: int
    oldest_age_seconds: float


async def mark_dirty(session: AsyncSession, source_type: str, source_id: uuid.UUID) -> None:
    """Upsert one marker in the caller's session and transaction; never commits.

    A second mark for the same key bumps `last_marked_at` and `event_count` (one row per
    source, never one per event). `GREATEST` keeps `ck_dirty_sources_order` true when two
    concurrent transactions commit out of start order (`now()` is the transaction start time). `first_marked_at` keeps the first mark so the max-wait
    bound measures from the start of a burst.
    """
    if source_type not in SOURCE_TYPES:
        raise ValueError(f"unknown dirty source type: {source_type!r}")
    await session.execute(_MARK_SQL, {"source_type": source_type, "source_id": source_id})


async def db_now(session_factory: SessionFactory) -> datetime:
    """The database's wall clock (`clock_timestamp()`), the round start `t0` of a sync."""
    async with session_factory() as session:
        return (await session.execute(_NOW_SQL)).scalar_one()


async def due_count(session_factory: SessionFactory, *, debounce_seconds: int, max_wait_seconds: int) -> int:
    """Markers ready to drain: quiet for `debounce_seconds`, or waiting longer than `max_wait_seconds`."""
    async with session_factory() as session:
        result = await session.execute(
            _DUE_SQL, {"debounce": debounce_seconds, "max_wait": max_wait_seconds}
        )
        return int(result.scalar_one())


async def clear_up_to(session_factory: SessionFactory, t0: datetime) -> int:
    """Delete markers last marked at or before `t0`; returns the deleted count.

    Never delete by key: a marker re-written after `t0` must survive for the next round.
    """
    async with session_factory() as session, session.begin():
        result = await session.execute(_CLEAR_SQL, {"t0": t0})
        return int(result.rowcount or 0)  # type: ignore[attr-defined]


async def backlog(session_factory: SessionFactory) -> Backlog:
    """Row count and oldest marker age from the database clock (0.0 when empty)."""
    async with session_factory() as session:
        row = (await session.execute(_BACKLOG_SQL)).one()
        return Backlog(rows=int(row.rows), oldest_age_seconds=float(row.oldest_age))
