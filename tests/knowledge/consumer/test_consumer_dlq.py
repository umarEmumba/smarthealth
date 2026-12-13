"""Dead-letter behaviour of the knowledge-index consumer (07-04, FRESH-02, roadmap criterion 4).

Driven through the REAL consumer base (`EventConsumer._handle_message`, `_decode`, `_commit`,
`_dead_letter`, `_retry_later`) with the stand-in Kafka consumer from `tests/events/standins.py`,
so no broker is needed. Only `_write_dlq` is replaced, by a recorder of what the base would have
produced to `smarthealth.dlq.knowledge-index`.

`_handle_message` is synchronous and runs the handler on the consumer's own persistent event
loop, so the async tests call it through `asyncio.to_thread` (a loop cannot be started from
inside a running one). The per-test schema engine uses `NullPool`, so each handler connection is
opened on the consumer's loop and no pooled connection crosses loops.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import pytest
import sqlalchemy.exc
from confluent_kafka.serialization import SerializationError
from sqlalchemy import text

from libs.events.catalog import DLQ_TOPICS, EventType
from libs.events.consumer import DESERIALIZATION_ERROR, EventConsumer, EventEnvelope, Outcome
from services.knowledge.consumer import GROUP_ID, build_consumer, handle_event
from tests.events.standins import (
    FakeMessage,
    StandInKafkaConsumer,
    event_record,
    install,
    stub_decoder,
)

PROVIDER_TOPIC = "smarthealth.provider.events"
KNOWLEDGE_DLQ = "smarthealth.dlq.knowledge-index"
EXCEPTION_TEXT = "SENTINEL-exception-text-must-not-leave-the-process"


class _DialectError(Exception):
    """What the SQLAlchemy asyncpg dialect puts in `DBAPIError.orig`."""

    def __init__(self, code: str) -> None:
        super().__init__("db error")
        self.sqlstate = code
        self.pgcode = code


class _RaisingSession:
    """A session whose `__aenter__` raises: a connection that cannot be opened."""

    def __init__(self, error: BaseException) -> None:
        self._error = error

    async def __aenter__(self) -> Any:
        raise self._error

    async def __aexit__(self, *exc: object) -> None:
        return None


@dataclass(slots=True)
class _Rig:
    consumer: EventConsumer
    stand_in: StandInKafkaConsumer
    dlq: list[tuple[str, bytes | None, bytes | None, list[tuple[str, bytes | None]]]]
    handler_calls: list[uuid.UUID] = field(default_factory=list)


def _build(
    session_factory: Callable[[], Any], *, handler_override: Any = None
) -> _Rig:
    """The real knowledge-index consumer with an injected session factory, the stand-in Kafka
    consumer installed and the DLQ write recorded instead of produced."""
    handler_calls: list[uuid.UUID] = []

    async def handler(envelope: EventEnvelope) -> None:
        handler_calls.append(envelope.event_id)
        if handler_override is not None:
            await handler_override(envelope)
            return
        await handle_event(envelope, session_factory=session_factory)

    consumer = build_consumer(
        handlers={EventType.PROVIDER_SCHEDULE_CHANGED: handler},
        metrics_port=None,
        heartbeat_path=None,
        backoff_seconds=0.01,
    )
    stand_in = StandInKafkaConsumer()
    install(consumer, stand_in)
    dlq: list[tuple[str, bytes | None, bytes | None, list[tuple[str, bytes | None]]]] = []

    def record_dlq(
        key: bytes | None, value: bytes | None, headers: list[tuple[str, bytes | None]]
    ) -> None:
        dlq.append((consumer.dlq_topic, key, value, headers))

    consumer._write_dlq = record_dlq  # type: ignore[method-assign]  # noqa: SLF001
    return _Rig(consumer=consumer, stand_in=stand_in, dlq=dlq, handler_calls=handler_calls)


def _headers(entry: tuple[str, bytes | None, bytes | None, list[tuple[str, bytes | None]]]) -> dict[str, bytes | None]:
    return dict(entry[3])


def _message(offset: int, *, value: bytes = b"opaque-avro-bytes", **kw: Any) -> FakeMessage:
    return FakeMessage(topic=PROVIDER_TOPIC, offset=offset, value=value, **kw)


async def _handle(rig: _Rig, message: FakeMessage) -> Outcome:
    return await asyncio.to_thread(rig.consumer._handle_message, message)  # noqa: SLF001


async def _close(rig: _Rig) -> None:
    """Close off the running loop: `EventConsumer.close` drives its own runner."""
    await asyncio.to_thread(rig.consumer.close)


async def _dirty_ids(db: Any) -> list[uuid.UUID]:
    async with db.session_factory() as session:
        rows = (await session.execute(text("SELECT source_id FROM dirty_sources"))).all()
    return [row.source_id for row in rows]


def _poison_decoder(_value: Any, _context: Any) -> dict[str, Any]:
    raise SerializationError("not avro")


def _schedule_changed(provider_id: uuid.UUID, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "provider_id": str(provider_id),
        "aggregate_id": str(provider_id),
        "change_type": "template_updated",
        "change_event_id": str(uuid.uuid4()),
        "template_id": None,
    }
    payload.update(overrides)
    return event_record(EventType.PROVIDER_SCHEDULE_CHANGED, **payload)


@pytest.mark.integration
async def test_undecodable_message_is_dead_lettered_and_the_next_one_is_processed(
    knowledge_schema: Any,
) -> None:
    rig = _build(knowledge_schema.session_factory)
    provider_id = uuid.uuid4()
    try:
        # Message 1: bytes the registry-backed decoder cannot read.
        rig.consumer._deserializer = _poison_decoder  # type: ignore[assignment]  # noqa: SLF001
        poison = _message(7, value=b"\x00garbage", key=b"provider-key")
        assert await _handle(rig, poison) is Outcome.DEAD_LETTERED

        assert rig.dlq == [(KNOWLEDGE_DLQ, b"provider-key", b"\x00garbage", rig.dlq[0][3])]
        assert _headers(rig.dlq[0])["dlq.error_type"] == DESERIALIZATION_ERROR.encode()
        assert _headers(rig.dlq[0])["dlq.consumer_group"] == GROUP_ID.encode()
        assert rig.stand_in.commits == [7]
        assert rig.handler_calls == []
        assert await _dirty_ids(knowledge_schema) == []

        # Message 2, the next offset on the same partition, is handled normally.
        rig.consumer._deserializer = stub_decoder(_schedule_changed(provider_id))  # type: ignore[assignment]  # noqa: SLF001
        assert await _handle(rig, _message(8)) is Outcome.PROCESSED

        assert rig.stand_in.commits == [7, 8]
        assert len(rig.dlq) == 1
        assert await _dirty_ids(knowledge_schema) == [provider_id]
    finally:
        await _close(rig)


@pytest.mark.integration
@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"provider_id": None}, id="missing-provider-id"),
        pytest.param({"provider_id": "not-a-uuid"}, id="non-uuid-provider-id"),
        pytest.param({"aggregate_id": "mismatch"}, id="aggregate-id-differs"),
    ],
)
async def test_invalid_payload_is_dead_lettered_after_one_attempt(
    knowledge_schema: Any, overrides: dict[str, Any]
) -> None:
    rig = _build(knowledge_schema.session_factory)
    provider_id = uuid.uuid4()
    record = _schedule_changed(provider_id)
    if overrides.get("provider_id", "") is None:
        del record["provider_id"]
    elif "aggregate_id" in overrides:
        record["aggregate_id"] = str(uuid.uuid4())  # a valid uuid, but not the provider's
    else:
        record.update(overrides)
    try:
        rig.consumer._deserializer = stub_decoder(record)  # type: ignore[assignment]  # noqa: SLF001
        assert await _handle(rig, _message(21)) is Outcome.DEAD_LETTERED

        assert len(rig.handler_calls) == 1  # not retried: it can never succeed
        assert len(rig.dlq) == 1
        headers = _headers(rig.dlq[0])
        assert headers["dlq.error_type"] == b"NonRetryableEventError"
        assert headers["dlq.attempts"] == b"1"
        assert rig.stand_in.commits == [21]
        assert rig.stand_in.seeks == []
        assert await _dirty_ids(knowledge_schema) == []
    finally:
        await _close(rig)


def test_database_outage_is_retried_not_dead_lettered() -> None:
    """SQLSTATE class 08 (connection exception) is a TransientEventError: hold the message."""
    error = sqlalchemy.exc.DBAPIError("SELECT 1", {}, _DialectError("08006"))
    rig = _build(lambda: _RaisingSession(error))
    try:
        rig.consumer._deserializer = stub_decoder(_schedule_changed(uuid.uuid4()))  # type: ignore[assignment]  # noqa: SLF001
        assert rig.consumer._handle_message(_message(33)) is Outcome.RETRY_LATER  # noqa: SLF001

        assert rig.dlq == []
        assert rig.stand_in.commits == []
        assert rig.stand_in.commit_calls == 0
        assert rig.stand_in.seeks == [(PROVIDER_TOPIC, 0, 33)]
        assert rig.consumer._dlq_producer is None  # noqa: SLF001
    finally:
        rig.consumer.close()


@pytest.mark.integration
async def test_unknown_event_type_is_ignored_and_committed(knowledge_schema: Any) -> None:
    rig = _build(knowledge_schema.session_factory)
    try:
        rig.consumer._deserializer = stub_decoder(  # type: ignore[assignment]  # noqa: SLF001
            event_record("appointment.booked", appointment_id=str(uuid.uuid4()))
        )
        assert await _handle(rig, _message(40)) is Outcome.IGNORED

        assert rig.stand_in.commits == [40]
        assert rig.handler_calls == []
        assert rig.dlq == []
        assert await _dirty_ids(knowledge_schema) == []
    finally:
        await _close(rig)


async def test_dlq_headers_carry_types_only() -> None:
    """The copy keeps the original key, value and headers; the added headers are `dlq.*` type
    and position fields. A handler failure's message text never leaves the process."""

    async def failing(_envelope: EventEnvelope) -> None:
        from libs.events.consumer import NonRetryableEventError  # noqa: PLC0415

        raise NonRetryableEventError(EXCEPTION_TEXT)

    rig = _build(lambda: None, handler_override=failing)
    original_headers = [("eventType", b"provider.schedule_changed"), ("traceparent", b"00-abc-def-01")]
    try:
        rig.consumer._deserializer = stub_decoder(_schedule_changed(uuid.uuid4()))  # type: ignore[assignment]  # noqa: SLF001
        message = _message(50, key=b"the-key", value=b"the-value", headers=original_headers)
        assert await _handle(rig, message) is Outcome.DEAD_LETTERED

        (entry,) = rig.dlq
        assert entry[:3] == (KNOWLEDGE_DLQ, b"the-key", b"the-value")
        added = [(k, v) for k, v in entry[3] if k not in {name for name, _ in original_headers}]
        assert [(k, v) for k, v in entry[3] if k in {name for name, _ in original_headers}] == original_headers
        assert {k for k, _ in added} == {
            "dlq.error_type",
            "dlq.consumer_group",
            "dlq.original_topic",
            "dlq.original_partition",
            "dlq.original_offset",
            "dlq.attempts",
        }
        for key, value in entry[3]:
            assert EXCEPTION_TEXT.encode() not in (value or b""), key
            assert EXCEPTION_TEXT not in key
        assert _headers(entry)["dlq.error_type"] == b"NonRetryableEventError"
    finally:
        await _close(rig)


def test_the_consumer_subscribes_to_the_provider_topic_only() -> None:
    consumer = build_consumer(metrics_port=None, heartbeat_path=None)
    try:
        assert consumer.topics == [PROVIDER_TOPIC]
        assert consumer.group_id == GROUP_ID
        assert consumer.dlq_topic == DLQ_TOPICS[GROUP_ID] == KNOWLEDGE_DLQ
        for other in ("appointment", "visit", "patient"):
            assert not any(other in topic for topic in consumer.topics)
    finally:
        consumer.close()
