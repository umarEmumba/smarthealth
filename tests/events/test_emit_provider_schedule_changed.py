"""Unit tests for scripts/emit_provider_schedule_changed.py (plan 07-07, OD-7-3).

The record must validate against the ProviderScheduleChanged Avro schema, carry
ids only, and have no field outside the schema. No Kafka or registry is touched.
"""

from __future__ import annotations

import importlib.util
import io
import json
import uuid
from pathlib import Path

import fastavro
import pytest
from fastavro import parse_schema

from libs.events.catalog import EVENT_CATALOG, EventType
from libs.events.registry import load_schema_str

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "emit_provider_schedule_changed.py"


def _load():
    spec = importlib.util.spec_from_file_location("emit_provider_schedule_changed", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


emit = _load()


def _schema():
    return parse_schema(json.loads(load_schema_str(EventType.PROVIDER_SCHEDULE_CHANGED)))


def test_record_validates_against_the_avro_schema() -> None:
    provider = uuid.uuid4()
    record = emit.build_record(provider)
    fastavro.validation.validate(record, _schema(), raise_errors=True)
    buf = io.BytesIO()
    fastavro.schemaless_writer(buf, _schema(), record)
    assert buf.getvalue()


def test_record_has_ids_only_and_no_field_outside_the_schema() -> None:
    provider = uuid.uuid4()
    template = uuid.uuid4()
    record = emit.build_record(provider, template_id=template, change_type="template_deactivated")
    declared = {f["name"] for f in json.loads(load_schema_str(EventType.PROVIDER_SCHEDULE_CHANGED))["fields"]}
    assert set(record) == declared
    assert record["aggregate_id"] == record["provider_id"] == str(provider)
    assert record["template_id"] == str(template)
    assert record["event_type"] == EventType.PROVIDER_SCHEDULE_CHANGED
    assert record["schema_version"] == 1
    assert EVENT_CATALOG[EventType.PROVIDER_SCHEDULE_CHANGED].schema_file == "ProviderScheduleChanged.avsc"


def test_fresh_ids_unless_given_and_unknown_change_type_refused() -> None:
    provider = uuid.uuid4()
    first = emit.build_record(provider)
    second = emit.build_record(provider)
    assert first["event_id"] != second["event_id"]
    assert first["change_event_id"] != second["change_event_id"]
    given = uuid.uuid4()
    assert emit.build_record(provider, event_id=given)["event_id"] == str(given)
    with pytest.raises(ValueError):
        emit.build_record(provider, change_type="patient_name_changed")
    with pytest.raises(ValueError):
        emit.build_record("not-a-uuid")
