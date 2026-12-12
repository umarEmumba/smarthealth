"""The single-sourced relevance quality bar (RET-04, A5, A6) and its abstain calibration.

`data/golden/relevance_bar.json` is the only definition of the bar. The schema forbids extra keys
so a per-query score cannot be written into it, and calibration never touches the floors (T-6-11).
Failure strings carry metric names and numbers only, never query text (T-6-12).

Pure standard library plus pydantic: no database, HTTP or embedder import.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from services.knowledge.golden import REPO_ROOT

BAR_PATH = REPO_ROOT / "data" / "golden" / "relevance_bar.json"

RelativeBar = Literal["dense_mrr_ge_bm25", "dense_hit_at_3_ge_bm25"]


class Floors(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hit_at_3: float = Field(ge=0, le=1)
    hit_at_5: float = Field(ge=0, le=1)
    mrr: float = Field(ge=0, le=1)


class CalibratedOn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str
    revision: str
    golden_version: int
    corpus_manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class Calibration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    oos_abstain_rate: float = Field(ge=0, le=1)
    in_scope_false_abstain_rate: float = Field(ge=0, le=1)
    oos_count: int = Field(ge=0)
    in_scope_count: int = Field(ge=0)


class RelevanceBar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1]
    status: Literal["uncalibrated", "calibrated"]
    floors: Floors
    relative: list[RelativeBar]
    abstain_threshold: float = Field(ge=0, le=1)
    calibrated_on: CalibratedOn | None
    calibration: Calibration | None
    notes: str

    @model_validator(mode="after")
    def _status_matches_calibration(self) -> RelevanceBar:
        has_both = self.calibrated_on is not None and self.calibration is not None
        has_none = self.calibrated_on is None and self.calibration is None
        if self.status == "calibrated" and not has_both:
            raise ValueError("status calibrated requires calibrated_on and calibration")
        if self.status == "uncalibrated" and not has_none:
            raise ValueError("status uncalibrated requires calibrated_on and calibration to be null")
        return self


def load_relevance_bar(path: Path = BAR_PATH) -> RelevanceBar:
    return RelevanceBar.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))


@dataclass(frozen=True, slots=True)
class BarVerdict:
    passed: bool
    failures: tuple[str, ...]


def meets_bar(
    dense: Mapping[str, float], bm25: Mapping[str, float], bar: RelevanceBar
) -> BarVerdict:
    """Check dense overall metrics against the floors and the relative bars versus BM25."""
    failures: list[str] = []
    for key, floor in (
        ("hit@3", bar.floors.hit_at_3),
        ("hit@5", bar.floors.hit_at_5),
        ("mrr", bar.floors.mrr),
    ):
        if dense[key] < floor:
            failures.append(f"{key} {dense[key]} is below the floor {floor}")
    if "dense_mrr_ge_bm25" in bar.relative and dense["mrr"] < bm25["mrr"]:
        failures.append(f"mrr {dense['mrr']} is below the BM25 baseline {bm25['mrr']}")
    if "dense_hit_at_3_ge_bm25" in bar.relative and dense["hit@3"] < bm25["hit@3"]:
        failures.append(f"hit@3 {dense['hit@3']} is below the BM25 baseline {bm25['hit@3']}")
    return BarVerdict(passed=not failures, failures=tuple(failures))


@dataclass(frozen=True, slots=True)
class ThresholdPoint:
    threshold: float
    oos_abstain_rate: float
    false_abstain_rate: float
    balanced_accuracy: float


def _rate(values: Sequence[float], threshold: float) -> float:
    if not values:
        return 0.0
    return sum(1 for value in values if value < threshold) / len(values)


def _point(oos_top: Sequence[float], in_scope_top: Sequence[float], threshold: float) -> ThresholdPoint:
    oos_rate = _rate(oos_top, threshold)
    false_rate = _rate(in_scope_top, threshold)
    return ThresholdPoint(
        threshold=threshold,
        oos_abstain_rate=round(oos_rate, 4),
        false_abstain_rate=round(false_rate, 4),
        balanced_accuracy=round((oos_rate + (1 - false_rate)) / 2, 4),
    )


def sweep_thresholds(
    oos_top: Sequence[float], in_scope_top: Sequence[float], thresholds: Sequence[float]
) -> list[ThresholdPoint]:
    """Rates at each threshold; a query abstains when its top-1 similarity is below it."""
    return [_point(oos_top, in_scope_top, threshold) for threshold in thresholds]


def choose_threshold(oos_top: Sequence[float], in_scope_top: Sequence[float]) -> ThresholdPoint:
    """Lowest 0.01-grid value strictly above every out-of-scope top-1 similarity (A6).

    The 1e-9 guard keeps a value that sits on the grid (0.29 * 100 is 28.999999999999996) from
    flooring one step low and landing on, rather than above, the out-of-scope maximum.
    """
    if not oos_top:
        raise ValueError("choose_threshold needs at least one out-of-scope similarity")
    threshold = round(math.floor(max(oos_top) * 100 + 1e-9) / 100 + 0.01, 2)
    return _point(oos_top, in_scope_top, threshold)


def apply_calibration(
    bar: RelevanceBar,
    point: ThresholdPoint,
    calibrated_on: CalibratedOn,
    *,
    oos_count: int,
    in_scope_count: int,
) -> RelevanceBar:
    """Record a calibration: only threshold, calibrated_on and calibration change, never the floors."""
    data = bar.model_dump()
    data.update(
        status="calibrated",
        abstain_threshold=point.threshold,
        calibrated_on=calibrated_on.model_dump(),
        calibration={
            "oos_abstain_rate": point.oos_abstain_rate,
            "in_scope_false_abstain_rate": point.false_abstain_rate,
            "oos_count": oos_count,
            "in_scope_count": in_scope_count,
        },
    )
    return RelevanceBar.model_validate(data)


def write_relevance_bar(bar: RelevanceBar, path: Path = BAR_PATH) -> None:
    text = json.dumps(bar.model_dump(mode="json"), indent=2, sort_keys=True) + "\n"
    Path(path).write_text(text, encoding="utf-8")
