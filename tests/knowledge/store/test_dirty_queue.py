"""The dirty-source queue reads and the clear rule (07-01, FRESH-02).

Every test runs on the `knowledge_schema` fixture, so the live `public.dirty_sources` is never
touched. Backdating is done with an UPDATE in the test: the code under test reads the database
clock only, so this is the same instrument it uses in production.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from services.knowledge.repository.dirty import (
    PROVIDER_AVAILABILITY,
    Backlog,
    backlog,
    clear_up_to,
    db_now,
    due_count,
    mark_dirty,
)
from tests.knowledge.conftest import KnowledgeTestDB

pytestmark = pytest.mark.integration

DEBOUNCE = 60
MAX_WAIT = 600


async def _mark(db: KnowledgeTestDB, provider_id: uuid.UUID | None = None) -> uuid.UUID:
    provider_id = provider_id or uuid.uuid4()
    async with db.session_factory() as session, session.begin():
        await mark_dirty(session, PROVIDER_AVAILABILITY, provider_id)
    return provider_id


async def _backdate(
    db: KnowledgeTestDB, provider_id: uuid.UUID, *, last_s: int = 0, first_s: int = 0
) -> None:
    """Move a marker's timestamps `last_s` / `first_s` seconds into the past."""
    async with db.session_factory() as session, session.begin():
        await session.execute(
            text(
                "UPDATE dirty_sources SET "
                "first_marked_at = now() - make_interval(secs => :f), "
                "last_marked_at = now() - make_interval(secs => :l) "
                "WHERE source_id = :id"
            ),
            {"f": max(first_s, last_s), "l": last_s, "id": provider_id},
        )


async def _count(db: KnowledgeTestDB) -> int:
    async with db.session_factory() as session:
        return (await session.execute(text("SELECT count(*) FROM dirty_sources"))).scalar_one()


async def test_due_count_respects_debounce(knowledge_schema: KnowledgeTestDB) -> None:
    provider_id = await _mark(knowledge_schema)
    assert await due_count(
        knowledge_schema.session_factory, debounce_seconds=DEBOUNCE, max_wait_seconds=MAX_WAIT
    ) == 0

    await _backdate(knowledge_schema, provider_id, last_s=DEBOUNCE + 1)
    assert await due_count(
        knowledge_schema.session_factory, debounce_seconds=DEBOUNCE, max_wait_seconds=MAX_WAIT
    ) == 1


async def test_due_count_respects_max_wait(knowledge_schema: KnowledgeTestDB) -> None:
    provider_id = await _mark(knowledge_schema)
    # Marked just now (still inside the debounce window) but the burst started 601 s ago.
    await _backdate(knowledge_schema, provider_id, last_s=0, first_s=MAX_WAIT + 1)
    assert await due_count(
        knowledge_schema.session_factory, debounce_seconds=DEBOUNCE, max_wait_seconds=MAX_WAIT
    ) == 1


async def test_clear_up_to_keeps_later_markers(knowledge_schema: KnowledgeTestDB) -> None:
    old_a = await _mark(knowledge_schema)
    old_b = await _mark(knowledge_schema)
    await _backdate(knowledge_schema, old_a, last_s=30)
    await _backdate(knowledge_schema, old_b, last_s=20)
    survivor = await _mark(knowledge_schema)  # marked before t0 too ...
    t0 = await db_now(knowledge_schema.session_factory)
    await _mark(knowledge_schema, survivor)  # ... and re-marked after t0, mid-round

    deleted = await clear_up_to(knowledge_schema.session_factory, t0)

    assert deleted == 2
    async with knowledge_schema.session_factory() as session:
        remaining = (await session.execute(text("SELECT source_id, event_count FROM dirty_sources"))).all()
    assert [(r.source_id, r.event_count) for r in remaining] == [(survivor, 2)]


async def test_backlog_counts_rows_and_oldest_age(knowledge_schema: KnowledgeTestDB) -> None:
    assert await backlog(knowledge_schema.session_factory) == Backlog(0, 0.0)

    first = await _mark(knowledge_schema)
    await _mark(knowledge_schema)
    await _backdate(knowledge_schema, first, last_s=120)

    result = await backlog(knowledge_schema.session_factory)
    assert result.rows == 2
    assert result.oldest_age_seconds >= 120


async def test_mark_dirty_rejects_an_unknown_source_type(knowledge_schema: KnowledgeTestDB) -> None:
    async with knowledge_schema.session_factory() as session, session.begin():
        with pytest.raises(ValueError):
            await mark_dirty(session, "patient_record", uuid.uuid4())
    assert await _count(knowledge_schema) == 0
