"""Bar schema, pass/fail semantics and abstain-threshold calibration on hand values (06-03, RET-04, A5, A6).

Tests never write the committed bar file: round trips go through tmp_path only.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from services.knowledge.evaluation.bar import (
    BAR_PATH,
    CalibratedOn,
    RelevanceBar,
    apply_calibration,
    choose_threshold,
    load_relevance_bar,
    meets_bar,
    sweep_thresholds,
    write_relevance_bar,
)

DENSE = {"hit@3": 0.94, "hit@5": 0.97, "mrr": 0.828}
BM25 = {"hit@3": 0.81, "hit@5": 0.89, "mrr": 0.764}
RANDOM = {"hit@3": 0.17, "hit@5": 0.25, "mrr": 0.150}

OOS_TOP = [0.283, 0.336, 0.469, 0.470, 0.478, 0.530, 0.545]
IN_SCOPE_TOP = [0.325, 0.385, 0.449, 0.476, 0.491] + [round(0.6 + 0.01 * i, 2) for i in range(31)]


def _bar() -> RelevanceBar:
    return load_relevance_bar()


def _calibrated_on() -> CalibratedOn:
    return CalibratedOn(
        model="bge-small", revision="abc123", golden_version=0, corpus_manifest_sha256="a" * 64
    )


def test_committed_bar_file_validates_and_pins_the_floors() -> None:
    bar = load_relevance_bar(BAR_PATH)
    assert (bar.floors.hit_at_3, bar.floors.hit_at_5, bar.floors.mrr) == (0.85, 0.90, 0.75)
    assert sorted(bar.relative) == ["dense_hit_at_3_ge_bm25", "dense_mrr_ge_bm25"]
    assert bar.status == "calibrated"  # recalibrated by plan 06-09; test_bar_pins.py pins the record


def test_real_model_preview_numbers_pass_the_bar() -> None:
    verdict = meets_bar(DENSE, BM25, _bar())
    assert verdict.passed
    assert verdict.failures == ()


def test_random_preview_numbers_fail_the_bar() -> None:
    verdict = meets_bar(RANDOM, BM25, _bar())
    assert not verdict.passed
    floor_failures = [f for f in verdict.failures if "floor" in f]
    assert len(floor_failures) == 3
    assert any("BM25" in f for f in verdict.failures)


def test_dense_below_bm25_fails_only_the_relative_mrr_bar() -> None:
    dense = {"hit@3": 0.94, "hit@5": 0.97, "mrr": 0.80}
    bm25 = {"hit@3": 0.81, "hit@5": 0.89, "mrr": 0.82}
    verdict = meets_bar(dense, bm25, _bar())
    assert not verdict.passed
    assert len(verdict.failures) == 1
    assert "mrr" in verdict.failures[0] and "BM25" in verdict.failures[0]


def test_choose_threshold_for_the_research_lists() -> None:
    point = choose_threshold(OOS_TOP, IN_SCOPE_TOP)
    assert point.threshold == 0.55
    assert point.oos_abstain_rate == 1.0
    assert point.false_abstain_rate == pytest.approx(5 / 36, abs=1e-4)
    assert all(top < point.threshold for top in OOS_TOP)


def test_choose_threshold_is_strictly_above_an_exact_grid_maximum() -> None:
    assert choose_threshold([0.55, 0.3], [0.9]).threshold == 0.56
    assert choose_threshold([0.29], [0.9]).threshold == 0.30


def test_sweep_reports_hand_computed_rates() -> None:
    points = {p.threshold: p for p in sweep_thresholds(OOS_TOP, IN_SCOPE_TOP, [0.35, 0.45, 0.50, 0.55])}
    expected = {
        0.35: (2 / 7, 1 / 36),
        0.45: (2 / 7, 3 / 36),
        0.50: (5 / 7, 5 / 36),
        0.55: (1.0, 5 / 36),
    }
    for threshold, (oos_rate, false_rate) in expected.items():
        assert points[threshold].oos_abstain_rate == pytest.approx(oos_rate, abs=1e-4)
        assert points[threshold].false_abstain_rate == pytest.approx(false_rate, abs=1e-4)
    assert points[0.55].balanced_accuracy == pytest.approx((1.0 + (1 - 5 / 36)) / 2, abs=1e-4)


def test_schema_rejects_calibrated_without_calibration_record() -> None:
    data = json.loads(BAR_PATH.read_text(encoding="utf-8"))
    data["status"] = "calibrated"
    data["calibrated_on"] = None  # the committed bar is calibrated (06-09); drop the record
    data["calibration"] = None
    with pytest.raises(ValidationError):
        RelevanceBar.model_validate(data)


def test_schema_rejects_uncalibrated_with_a_calibration_record() -> None:
    bar = _bar()
    calibrated = apply_calibration(
        bar, choose_threshold(OOS_TOP, IN_SCOPE_TOP), _calibrated_on(), oos_count=7, in_scope_count=36
    )
    data = calibrated.model_dump()
    data["status"] = "uncalibrated"
    with pytest.raises(ValidationError):
        RelevanceBar.model_validate(data)


def test_schema_rejects_extra_keys() -> None:
    data = json.loads(BAR_PATH.read_text(encoding="utf-8"))
    data["per_query_scores"] = {"para-001": 0.9}
    with pytest.raises(ValidationError):
        RelevanceBar.model_validate(data)


def test_apply_calibration_round_trips_and_leaves_floors_alone(tmp_path: Path) -> None:
    bar = _bar()
    point = choose_threshold(OOS_TOP, IN_SCOPE_TOP)
    calibrated = apply_calibration(bar, point, _calibrated_on(), oos_count=7, in_scope_count=36)
    assert calibrated.status == "calibrated"
    assert calibrated.abstain_threshold == point.threshold
    assert calibrated.floors == bar.floors
    assert calibrated.calibration is not None and calibrated.calibration.oos_count == 7

    target = tmp_path / "relevance_bar.json"
    write_relevance_bar(calibrated, target)
    text = target.read_text(encoding="utf-8")
    assert text.endswith("\n")
    assert load_relevance_bar(target) == calibrated
    assert BAR_PATH.read_text(encoding="utf-8") != text
