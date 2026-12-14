"""The retrieval NFR numbers have ONE registry: `loadtest/knowledge_nfr.json` (plan 08-01, D-08).

`docs/knowledge-nfr.md` carries a machine-readable `key | value | unit` table. Numbers that already
have an owning file (the relevance floors, the event promise, the round allowance and the scheduled
bound) are *referenced* from the registry, never copied, and this test resolves each reference
against its owner. It fails when the doc drifts from the registry or from an owner, when a
referenced number is copied into `targets`, when a headline target is changed (a missed target is
recorded as not met and never lowered), when a key collides with `loadtest/nfr.json`, or when an
NFR id has no status row.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from services.knowledge.config import settings
from services.knowledge.evaluation.bar import load_relevance_bar
from services.knowledge.schedules import (
    EVENT_DELAY_PROMISE_SECONDS,
    ROUND_ALLOWANCE_S,
    scheduled_delay_bound_seconds,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
REGISTRY = REPO_ROOT / "loadtest" / "knowledge_nfr.json"
PART_A_NFR = REPO_ROOT / "loadtest" / "nfr.json"
DOC = REPO_ROOT / "docs" / "knowledge-nfr.md"

KNFR_IDS = [f"KNFR-{n:02d}" for n in range(1, 5)]

# `| key | value | unit |` - key in backticks or bare, value a plain number.
TABLE_ROW = re.compile(
    r"^\|\s*`?(?P<key>[a-z0-9_]+)`?\s*\|\s*(?P<value>-?\d+(?:\.\d+)?)\s*\|\s*(?P<unit>[^|]+?)\s*\|\s*$",
    re.MULTILINE,
)

# The only way a reference string is resolved: an explicit table, no eval, no dynamic import.
RESOLVERS: dict[str, Callable[[], float]] = {
    "data/golden/relevance_bar.json#floors.hit_at_3": lambda: load_relevance_bar().floors.hit_at_3,
    "data/golden/relevance_bar.json#floors.hit_at_5": lambda: load_relevance_bar().floors.hit_at_5,
    "data/golden/relevance_bar.json#floors.mrr": lambda: load_relevance_bar().floors.mrr,
    "services/knowledge/schedules.py#EVENT_DELAY_PROMISE_SECONDS": lambda: EVENT_DELAY_PROMISE_SECONDS,
    "services/knowledge/schedules.py#scheduled_delay_bound_seconds": lambda: scheduled_delay_bound_seconds(
        settings
    ),
    "services/knowledge/schedules.py#ROUND_ALLOWANCE_S": lambda: ROUND_ALLOWANCE_S,
}

HEADLINE_TARGETS = {
    "search_rate_rps": 4,
    "search_duration_s": 120,
    "search_runs": 3,
    "search_k": 5,
    "search_p95_ms": 200,
    "search_p99_ms": 500,
    "search_error_rate_max": 0.01,
    "ingest_embed_chunks_per_s_min": 10,
}


def _registry() -> dict[str, Any]:
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


def _resolved() -> dict[str, float]:
    registry = _registry()
    values: dict[str, float] = {k: float(v) for k, v in registry["targets"].items()}
    for key, ref in registry["references"].items():
        assert ref in RESOLVERS, f"{key}: reference {ref!r} has no resolver in this test"
        values[key] = float(RESOLVERS[ref]())
    return values


def _table() -> dict[str, float]:
    """Rows of the doc's machine-readable table whose key is a registry key."""
    wanted = set(_resolved())
    rows: dict[str, float] = {}
    for match in TABLE_ROW.finditer(DOC.read_text(encoding="utf-8")):
        if match["key"] in wanted:
            assert match["key"] not in rows, f"duplicate row for {match['key']}"
            rows[match["key"]] = float(match["value"])
    return rows


def test_registry_has_the_documented_shape() -> None:
    registry = _registry()
    assert set(registry) == {
        "version",
        "demand_model",
        "targets",
        "references",
        "units",
        "justification",
        "nfr_ids",
    }
    assert registry["version"] == 1
    assert isinstance(registry["demand_model"], str) and registry["demand_model"]


def test_targets_are_flat_numbers() -> None:
    targets = _registry()["targets"]
    assert targets, "targets must not be empty"
    for key, value in targets.items():
        assert isinstance(value, (int, float)) and not isinstance(value, bool), key


def test_every_key_has_a_unit_and_a_one_line_justification() -> None:
    registry = _registry()
    keys = set(registry["targets"]) | set(registry["references"])
    assert set(registry["units"]) == keys
    assert set(registry["justification"]) == keys
    for key, text in registry["justification"].items():
        assert isinstance(text, str) and text.strip(), key
        assert "\n" not in text, key
        assert len(text) <= 300, (key, len(text))


def test_references_resolve_and_are_not_copied() -> None:
    registry = _registry()
    assert not set(registry["targets"]) & set(registry["references"]), "a referenced number was copied"
    assert registry["references"] == {
        "golden_hit_at_3": "data/golden/relevance_bar.json#floors.hit_at_3",
        "golden_hit_at_5": "data/golden/relevance_bar.json#floors.hit_at_5",
        "golden_mrr": "data/golden/relevance_bar.json#floors.mrr",
        "freshness_event_promise_s": "services/knowledge/schedules.py#EVENT_DELAY_PROMISE_SECONDS",
        "freshness_scheduled_bound_s": "services/knowledge/schedules.py#scheduled_delay_bound_seconds",
        "ingest_round_p95_s_max": "services/knowledge/schedules.py#ROUND_ALLOWANCE_S",
    }
    resolved = _resolved()
    assert resolved["golden_hit_at_3"] == pytest.approx(load_relevance_bar().floors.hit_at_3)
    assert resolved["freshness_event_promise_s"] == EVENT_DELAY_PROMISE_SECONDS
    assert resolved["freshness_scheduled_bound_s"] == scheduled_delay_bound_seconds(settings)
    assert resolved["ingest_round_p95_s_max"] == ROUND_ALLOWANCE_S


def test_doc_table_equals_the_registry_key_for_key() -> None:
    table = _table()
    resolved = _resolved()
    assert set(table) == set(resolved), (
        f"missing={sorted(set(resolved) - set(table))} extra={sorted(set(table) - set(resolved))}"
    )
    for key, value in resolved.items():
        assert table[key] == pytest.approx(value), f"{key}: doc {table[key]} != {value}"


def test_no_key_collides_with_part_a_nfr_json() -> None:
    part_a = set(json.loads(PART_A_NFR.read_text(encoding="utf-8")))
    registry = _registry()
    keys = set(registry["targets"]) | set(registry["references"])
    assert not keys & part_a, sorted(keys & part_a)


def test_headline_targets_are_the_stated_proposals() -> None:
    targets = _registry()["targets"]
    for key, expected in HEADLINE_TARGETS.items():
        assert targets[key] == expected, f"{key}: a target change must be a deliberate edit of this test"
    assert set(targets) == set(HEADLINE_TARGETS)


def test_nfr_ids_cover_every_key() -> None:
    registry = _registry()
    ids = registry["nfr_ids"]
    assert sorted(ids) == KNFR_IDS
    keys = set(registry["targets"]) | set(registry["references"])
    seen: list[str] = []
    for knfr_id in KNFR_IDS:
        assert ids[knfr_id]["keys"], knfr_id
        seen.extend(ids[knfr_id]["keys"])
    assert len(seen) == len(set(seen)), "a key appears under two ids"
    assert set(seen) == keys


STATUS = re.compile(r"^(Not yet measured|\*\*Measured \d{4}-\d{2}-\d{2}, (met|not met)\*\*)")


@pytest.mark.parametrize("knfr_id", KNFR_IDS)
def test_every_knfr_id_has_a_requirements_row_with_a_status(knfr_id: str) -> None:
    rows = [
        line
        for line in DOC.read_text(encoding="utf-8").splitlines()
        if re.match(rf"^\|\s*{knfr_id}\s*\|", line)
    ]
    assert len(rows) == 1, f"{knfr_id}: expected one requirements row, found {len(rows)}"
    cells = [c.strip() for c in rows[0].strip().strip("|").split("|")]
    assert len(cells) == 6, f"{knfr_id}: expected ID, Requirement, Target, How, Status, Samples"
    assert STATUS.match(cells[4]), f"{knfr_id}: status cell {cells[4]!r}"
    assert cells[5], f"{knfr_id}: samples cell is empty"


def test_doc_states_the_single_source_demand_model_and_known_limits() -> None:
    doc = DOC.read_text(encoding="utf-8")
    for needle in (
        "knowledge_nfr.json",
        "relevance_bar.json",
        "schedules.py",
        "Demand model",
        "0.614",
        "1,691",
        "test_deactivated_clinic_leaves_search",
        "Debezium",
    ):
        assert needle in doc, needle
    assert "never lowered" in doc and "not met" in doc


MEASURED = re.compile(r"^\*\*Measured \d{4}-\d{2}-\d{2}, (met|not met)\*\*")
SAMPLE_SIZE = re.compile(r"\bn=\d+")


def _status_and_samples(knfr_id: str) -> tuple[str, str]:
    rows = [
        line
        for line in DOC.read_text(encoding="utf-8").splitlines()
        if re.match(rf"^\|\s*{knfr_id}\s*\|", line)
    ]
    assert len(rows) == 1, f"{knfr_id}: expected one requirements row, found {len(rows)}"
    cells = [c.strip() for c in rows[0].strip().strip("|").split("|")]
    assert len(cells) == 6, f"{knfr_id}: expected ID, Requirement, Target, How, Status, Samples"
    return cells[4], cells[5]


def test_every_measured_status_names_a_sample_size() -> None:
    """A row that claims a measurement must say how many samples stand behind it (D-10)."""
    for knfr_id in KNFR_IDS:
        status, samples = _status_and_samples(knfr_id)
        if status.startswith("**Measured"):
            assert SAMPLE_SIZE.search(samples), f"{knfr_id}: samples cell {samples!r} has no n=<count>"


def test_every_nfr_has_a_measured_status() -> None:
    """RET-06: no KNFR row may stay 'Not yet measured'; each says met or not met with a date."""
    for knfr_id in KNFR_IDS:
        status, samples = _status_and_samples(knfr_id)
        assert MEASURED.match(status), f"{knfr_id}: status cell {status!r} is not a dated met / not met"
        assert SAMPLE_SIZE.search(samples), f"{knfr_id}: samples cell {samples!r} has no n=<count>"
