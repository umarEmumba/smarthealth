"""Produce one ProviderScheduleChanged event straight to Kafka (Phase 7, plan 07-07, OD-7-3).

    python scripts/emit_provider_schedule_changed.py --provider-id UUID \\
        [--event-id UUID] [--change-type TYPE] [--template-id UUID] \\
        [--bootstrap localhost:9092] [--registry http://localhost:8081]

Why this exists: Debezium is down on this Compose stack (every connector task FAILED,
replication slots lost; a Phase 3 carry-over outside Phase 7), so the Provider
outbox-to-Kafka leg cannot be exercised. This host-side script writes the same Avro
record the outbox would relay, so the knowledge-index consumer, the marker, the drain
round and the clear can be proven live. It does NOT prove the Provider-API-to-index
path: the outbox-to-Kafka leg stays unverified on this stack.

The record carries ids, a change type and timestamps only (PHI-free). It is a dev-only
host script, not part of any image. The serializer is the strict one from
`libs.events.registry` (it never registers schemas).

Output: one JSON line (event_id, provider_id, partition, offset) on stdout.
Exit codes: 0 delivered, 1 delivery or serialization error, 2 usage error.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
import uuid
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from confluent_kafka import KafkaError, Producer  # noqa: E402
from confluent_kafka.serialization import MessageField, SerializationContext  # noqa: E402

from libs.config import shared_settings  # noqa: E402
from libs.events.catalog import EventType, topic_for  # noqa: E402
from libs.events.registry import serializer_for  # noqa: E402

CHANGE_TYPES = ("template_updated", "template_deactivated", "provider_deactivated")
SCHEMA_VERSION = 1
DELIVERY_TIMEOUT_SECONDS = 30.0


def build_record(
    provider_id: str | uuid.UUID,
    *,
    event_id: str | uuid.UUID | None = None,
    change_type: str = "template_updated",
    template_id: str | uuid.UUID | None = None,
    now: datetime.datetime | None = None,
) -> dict[str, Any]:
    """The full Avro record for one provider.schedule_changed event (ids only)."""
    if change_type not in CHANGE_TYPES:
        raise ValueError(f"change_type must be one of {CHANGE_TYPES}")
    when = now or datetime.datetime.now(datetime.UTC)
    provider = str(uuid.UUID(str(provider_id)))
    return {
        "event_id": str(uuid.UUID(str(event_id))) if event_id else str(uuid.uuid4()),
        "event_type": EventType.PROVIDER_SCHEDULE_CHANGED,
        "schema_version": SCHEMA_VERSION,
        "occurred_at": when,
        "aggregate_id": provider,
        "provider_id": provider,
        "change_event_id": str(uuid.uuid4()),
        "change_type": change_type,
        "template_id": str(uuid.UUID(str(template_id))) if template_id else None,
        "changed_at": when,
    }


def produce(record: dict[str, Any], *, bootstrap: str, registry_url: str) -> tuple[int, int]:
    """Serialise `record` and produce it, keyed by provider id; return (partition, offset)."""
    shared_settings.schema_registry_url = registry_url
    topic = topic_for(EventType.PROVIDER_SCHEDULE_CHANGED)
    body = serializer_for(EventType.PROVIDER_SCHEDULE_CHANGED)(
        record, SerializationContext(topic, MessageField.VALUE)
    )
    if body is None:
        raise ValueError("serializer returned no bytes")

    outcome: dict[str, Any] = {}

    def _delivered(err: KafkaError | None, msg: Any) -> None:
        if err is not None:
            outcome["error"] = err
        else:
            outcome["position"] = (msg.partition(), msg.offset())

    producer = Producer({"bootstrap.servers": bootstrap, "enable.idempotence": True})
    producer.produce(
        topic,
        key=str(record["aggregate_id"]).encode(),
        value=body,
        on_delivery=_delivered,
    )
    remaining = producer.flush(DELIVERY_TIMEOUT_SECONDS)
    if "error" in outcome:
        raise RuntimeError(f"delivery failed: {outcome['error'].name()}")
    if remaining or "position" not in outcome:
        raise RuntimeError("delivery was not confirmed before the timeout")
    return outcome["position"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--provider-id", required=True)
    parser.add_argument("--event-id")
    parser.add_argument("--change-type", default="template_updated", choices=CHANGE_TYPES)
    parser.add_argument("--template-id")
    parser.add_argument("--bootstrap", default="localhost:9092")
    parser.add_argument("--registry", default="http://localhost:8081")
    args = parser.parse_args(argv)
    try:
        record = build_record(
            args.provider_id,
            event_id=args.event_id,
            change_type=args.change_type,
            template_id=args.template_id,
        )
    except ValueError as exc:
        print(f"usage error: {exc}", file=sys.stderr)
        return 2
    try:
        partition, offset = produce(record, bootstrap=args.bootstrap, registry_url=args.registry)
    except Exception as exc:
        print(f"emit failed: {type(exc).__name__}", file=sys.stderr)
        return 1
    print(
        json.dumps(
            {
                "event_id": record["event_id"],
                "provider_id": record["provider_id"],
                "partition": partition,
                "offset": offset,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
