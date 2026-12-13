"""knowledge-index consumer: `python -m services.knowledge.consumer` (07-01; FRESH-02).

Kafka is a change signal only. A `provider.schedule_changed` event tells the knowledge
service that a provider's availability MAY have changed; it never carries record text and
this module never uses a payload field as content. The handler does one cheap write in one
transaction: `claim_event` (consumer `knowledge-index`) then `mark_dirty`, one marker per
provider. A burst of N events for one provider is one row (`event_count` N), and the drain
tick (07-05) later re-reads the owners' export routes once. The handler never calls the
embedder and never starts a Temporal workflow.

Failure classification mirrors the analytics consumer: a missing or non-uuid `provider_id`,
or one that differs from `aggregate_id`, can never succeed (`NonRetryableEventError`, one
attempt then the DLQ); a database or network outage is `TransientEventError` (the base
retries, bounded); a marker write that fails rolls the claim back so the retry re-applies it.

Logs carry the event id, event type, the change type only when it is a known value (else the
literal `other`) and an error class name: never a payload value.
"""

from __future__ import annotations

import asyncio
import sys
import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from libs.db.postgres import get_session_factory
from libs.events import classify
from libs.events.catalog import DLQ_TOPICS, EventType, topic_for
from libs.events.consumer import (
    EventConsumer,
    EventEnvelope,
    NonRetryableEventError,
    TransientEventError,
)
from libs.events.idempotency import claim_event
from libs.events.registry import warm_up
from libs.events.start_offsets import pin_start_offsets
from libs.observability.logging import configure_logging, get_logger
from libs.observability.otel import configure_tracer_provider
from services.knowledge.config import settings
from services.knowledge.repository.dirty import PROVIDER_AVAILABILITY, mark_dirty

__all__ = [
    "CONSUMER_NAME",
    "GROUP_ID",
    "HANDLED_EVENT_TYPES",
    "KNOWN_CHANGE_TYPES",
    "build_consumer",
    "handle_event",
    "main",
]

log = get_logger(__name__)

GROUP_ID = "knowledge-index"
CONSUMER_NAME = GROUP_ID  # the `processed_events.consumer` value
SERVICE_NAME = "smarthealth-knowledge-consumer"

HANDLED_EVENT_TYPES = (EventType.PROVIDER_SCHEDULE_CHANGED,)
KNOWN_CHANGE_TYPES = frozenset({"template_updated", "template_deactivated", "provider_deactivated"})

SessionFactory = Callable[[], AsyncSession]


def _loggable_change_type(envelope: EventEnvelope) -> str:
    """The change type when it is a known value, else `other`: a free-form string never reaches a log."""
    change_type = envelope.payload.get("change_type")
    return change_type if change_type in KNOWN_CHANGE_TYPES else "other"


def _provider_id(envelope: EventEnvelope) -> uuid.UUID:
    """The validated provider id: a uuid that equals the envelope's `aggregate_id`."""
    provider_id = uuid.UUID(str(envelope.payload["provider_id"]))
    if str(provider_id) != envelope.aggregate_id:
        raise ValueError("provider_id differs from aggregate_id")
    return provider_id


async def handle_event(
    envelope: EventEnvelope, *, session_factory: SessionFactory | None = None
) -> None:
    """Claim the event id and mark its provider dirty, in one transaction.

    `session_factory` is an injection point for tests; production leaves it None and uses the
    process's own knowledge_db factory, created lazily on the calling loop.
    """
    try:
        provider_id = _provider_id(envelope)
        factory = session_factory or get_session_factory(settings.database_url)
        async with factory() as db, db.begin():
            if not await claim_event(db, event_id=envelope.event_id, consumer=CONSUMER_NAME):
                return  # already marked: nothing to commit
            await mark_dirty(db, PROVIDER_AVAILABILITY, provider_id)
    except (KeyError, ValueError, TypeError) as exc:
        log.warning(
            "knowledge.invalid_event",
            event_id=str(envelope.event_id),
            event_type=envelope.event_type,
            error=type(exc).__name__,
        )
        raise NonRetryableEventError("InvalidEvent") from exc
    except Exception as exc:  # noqa: BLE001 - classified below, re-raised if not transient
        if classify.is_transient(exc):
            log.warning(
                "knowledge.consumer_transient_failure",
                event_id=str(envelope.event_id),
                error=type(exc).__name__,
            )
            raise TransientEventError(type(exc).__name__) from exc
        raise
    else:
        log.info(
            "knowledge.provider_marked",
            event_id=str(envelope.event_id),
            event_type=envelope.event_type,
            change_type=_loggable_change_type(envelope),
        )


def build_consumer(**overrides: Any) -> EventConsumer:
    """The knowledge-index consumer: group `knowledge-index`, the provider topic only,
    DLQ `smarthealth.dlq.knowledge-index`, a handler for `provider.schedule_changed` only."""
    topics = sorted({topic_for(event_type) for event_type in HANDLED_EVENT_TYPES})
    kwargs: dict[str, Any] = {
        "group_id": GROUP_ID,
        "topics": topics,
        "handlers": {event_type: handle_event for event_type in HANDLED_EVENT_TYPES},
        "dlq_topic": DLQ_TOPICS[GROUP_ID],
        "heartbeat_path": settings.consumer_heartbeat_path,
        "metrics_port": settings.consumer_metrics_port,
        # Where a NEW group starts (D-13); a committed offset always wins.
        "consumer_overrides": {"auto.offset.reset": settings.consumer_start},
    }
    kwargs.update(overrides)
    return EventConsumer(**kwargs)


def main() -> int:
    configure_logging()
    configure_tracer_provider(SERVICE_NAME)
    # Resolve the event schema ids once, retried while the registry starts; a registry that
    # never comes up exits non-zero and the orchestrator restarts the container.
    asyncio.run(warm_up(HANDLED_EVENT_TYPES))
    topics = sorted({topic_for(event_type) for event_type in HANDLED_EVENT_TYPES})
    pinned = pin_start_offsets(GROUP_ID, topics, settings.consumer_start)
    consumer = build_consumer()
    log.info(
        "consumer.started",
        group=GROUP_ID,
        start=settings.consumer_start,
        pinned_partitions=len(pinned),
    )
    consumer.run()  # returns on SIGTERM/SIGINT after closing cleanly
    log.info("consumer.stopped", group=GROUP_ID)
    return 0


if __name__ == "__main__":
    sys.exit(main())
