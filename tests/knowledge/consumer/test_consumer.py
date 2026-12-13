"""The knowledge-index handler (07-01, FRESH-02): one claim and one per-provider marker in one
transaction, replays and bursts collapse to one row, invalid events write nothing."""

from __future__ import annotations

import ast
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from libs.events.catalog import EventType
from libs.events.consumer import EventEnvelope, NonRetryableEventError
from services.knowledge import consumer
from services.knowledge.consumer import CONSUMER_NAME, handle_event

pytestmark = pytest.mark.integration

CONSUMER_FILE = Path(consumer.__file__)
MARKER_COLUMNS = {"source_type", "source_id", "first_marked_at", "last_marked_at", "event_count"}


def _envelope(
    provider_id: uuid.UUID | None = None,
    *,
    event_id: uuid.UUID | None = None,
    payload: dict[str, Any] | None = None,
    aggregate_id: str | None = None,
) -> EventEnvelope:
    provider_id = provider_id or uuid.uuid4()
    body: dict[str, Any] = {"provider_id": str(provider_id), "change_type": "template_updated"}
    if payload is not None:
        body = payload
    return EventEnvelope(
        event_id=event_id or uuid.uuid4(),
        event_type=EventType.PROVIDER_SCHEDULE_CHANGED,
        aggregate_id=aggregate_id if aggregate_id is not None else str(provider_id),
        occurred_at=datetime.now(UTC),
        schema_version=1,
        payload=body,
        topic="smarthealth.provider.events",
        partition=0,
        offset=1,
    )


async def _rows(db: Any, sql: str) -> list[Any]:
    async with db.session_factory() as session:
        return list((await session.execute(text(sql))).all())


async def test_first_event_claims_and_marks_one_row(knowledge_schema: Any) -> None:
    provider_id = uuid.uuid4()
    envelope = _envelope(provider_id)
    await handle_event(envelope, session_factory=knowledge_schema.session_factory)

    claims = await _rows(knowledge_schema, "SELECT event_id, consumer FROM processed_events")
    assert [(c.event_id, c.consumer) for c in claims] == [(envelope.event_id, CONSUMER_NAME)]
    dirty = await _rows(
        knowledge_schema, "SELECT source_type, source_id, event_count FROM dirty_sources"
    )
    assert [(d.source_type, d.source_id, d.event_count) for d in dirty] == [
        ("provider_availability", provider_id, 1)
    ]


async def test_replay_is_a_no_op(knowledge_schema: Any) -> None:
    provider_id = uuid.uuid4()
    envelope = _envelope(provider_id)
    await handle_event(envelope, session_factory=knowledge_schema.session_factory)
    before = await _rows(knowledge_schema, "SELECT * FROM dirty_sources")
    await handle_event(envelope, session_factory=knowledge_schema.session_factory)
    after = await _rows(knowledge_schema, "SELECT * FROM dirty_sources")

    assert len(await _rows(knowledge_schema, "SELECT 1 FROM processed_events")) == 1
    assert len(after) == 1 and after[0].event_count == 1
    assert after[0].last_marked_at == before[0].last_marked_at


async def test_ten_events_for_one_provider_leave_one_row_with_event_count_ten(
    knowledge_schema: Any,
) -> None:
    provider_id = uuid.uuid4()
    for _ in range(10):
        await handle_event(_envelope(provider_id), session_factory=knowledge_schema.session_factory)

    dirty = await _rows(knowledge_schema, "SELECT source_id, event_count FROM dirty_sources")
    assert [(d.source_id, d.event_count) for d in dirty] == [(provider_id, 10)]
    assert len(await _rows(knowledge_schema, "SELECT 1 FROM processed_events")) == 10


async def test_failed_effect_rolls_back_the_claim(
    knowledge_schema: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider_id = uuid.uuid4()
    envelope = _envelope(provider_id)
    real_mark_dirty = consumer.mark_dirty
    calls = {"n": 0}

    async def flaky(session: Any, source_type: str, source_id: uuid.UUID) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("marker write failed")
        await real_mark_dirty(session, source_type, source_id)

    monkeypatch.setattr(consumer, "mark_dirty", flaky)

    with pytest.raises(RuntimeError):
        await handle_event(envelope, session_factory=knowledge_schema.session_factory)
    assert await _rows(knowledge_schema, "SELECT 1 FROM processed_events") == []
    assert await _rows(knowledge_schema, "SELECT 1 FROM dirty_sources") == []

    await handle_event(envelope, session_factory=knowledge_schema.session_factory)
    assert len(await _rows(knowledge_schema, "SELECT 1 FROM processed_events")) == 1
    dirty = await _rows(knowledge_schema, "SELECT source_id FROM dirty_sources")
    assert [d.source_id for d in dirty] == [provider_id]


@pytest.mark.parametrize(
    "case",
    ["missing-key", "not-a-uuid", "differs-from-aggregate"],
)
async def test_invalid_provider_id_is_non_retryable_and_writes_nothing(
    knowledge_schema: Any, case: str
) -> None:
    provider_id = uuid.uuid4()
    if case == "missing-key":
        envelope = _envelope(provider_id, payload={"change_type": "template_updated"})
    elif case == "not-a-uuid":
        envelope = _envelope(provider_id, payload={"provider_id": "not-a-uuid"})
    else:
        envelope = _envelope(provider_id, payload={"provider_id": str(uuid.uuid4())})

    with pytest.raises(NonRetryableEventError) as excinfo:
        await handle_event(envelope, session_factory=knowledge_schema.session_factory)
    assert str(excinfo.value) == "InvalidEvent"
    assert await _rows(knowledge_schema, "SELECT 1 FROM processed_events") == []
    assert await _rows(knowledge_schema, "SELECT 1 FROM dirty_sources") == []


async def test_extra_payload_fields_never_reach_the_marker(knowledge_schema: Any) -> None:
    provider_id = uuid.uuid4()
    extras = {"note": "needs a quiet room on fridays", "full_name": "Dr Example Person"}
    rich = _envelope(
        provider_id,
        payload={"provider_id": str(provider_id), "change_type": "template_updated", **extras},
    )
    await handle_event(rich, session_factory=knowledge_schema.session_factory)

    dirty = await _rows(knowledge_schema, "SELECT * FROM dirty_sources")
    assert len(dirty) == 1
    row = dirty[0]
    assert set(row._mapping.keys()) == MARKER_COLUMNS
    assert row.source_type == "provider_availability"
    assert row.source_id == provider_id
    assert row.event_count == 1
    values = {str(v) for v in row._mapping.values()}
    assert not values & set(extras.values())
    assert not any(extra in value for value in values for extra in extras.values())

    # The same row an id-only event writes (counters aside from timestamps).
    other = uuid.uuid4()
    await handle_event(
        _envelope(other, payload={"provider_id": str(other)}),
        session_factory=knowledge_schema.session_factory,
    )
    plain = await _rows(
        knowledge_schema,
        f"SELECT source_type, event_count FROM dirty_sources WHERE source_id = '{other}'",
    )
    assert (plain[0].source_type, plain[0].event_count) == (row.source_type, row.event_count)


def test_handler_never_imports_the_embedder_or_temporal() -> None:
    tree = ast.parse(CONSUMER_FILE.read_text())
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
            imported.extend(f"{node.module}.{alias.name}" for alias in node.names)
    forbidden = ("services.knowledge.embedder_client", "services.knowledge.catalog_client", "temporalio")
    offenders = [m for m in imported if any(m == f or m.startswith(f + ".") for f in forbidden)]
    assert offenders == []


# --------------------------------------------------------------------------- process wiring (Task 2)


def test_build_consumer_subscribes_to_the_provider_topic_only() -> None:
    built = consumer.build_consumer(metrics_port=None, heartbeat_path=None)
    try:
        assert built.group_id == "knowledge-index"
        assert built.topics == ["smarthealth.provider.events"]
        assert built.dlq_topic == "smarthealth.dlq.knowledge-index"
        assert set(built._handlers) == {"provider.schedule_changed"}
    finally:
        built.close()


def test_the_group_and_its_dlq_topic_are_catalogued() -> None:
    from libs.events.catalog import CONSUMER_GROUPS, DLQ_TOPICS

    assert "knowledge-index" in CONSUMER_GROUPS
    assert DLQ_TOPICS["knowledge-index"] == "smarthealth.dlq.knowledge-index"


def test_consumer_settings_defaults_and_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    from pydantic import ValidationError

    from services.knowledge.config import KnowledgeSettings

    defaults = KnowledgeSettings()
    assert defaults.consumer_metrics_port == 9100
    assert defaults.consumer_heartbeat_path == "/tmp/knowledge-consumer.alive"
    assert defaults.consumer_start == "earliest"

    monkeypatch.setenv("KNOWLEDGE_CONSUMER_START", "latest")
    assert KnowledgeSettings().consumer_start == "latest"
    monkeypatch.setenv("KNOWLEDGE_CONSUMER_START", "middle")
    with pytest.raises(ValidationError):
        KnowledgeSettings()
