"""The single-sourced relevance quality bar (RET-04, A5, A6) and its abstain calibration.

`data/golden/relevance_bar.json` is the only definition of the bar. The schema forbids extra keys
so a per-query score cannot be written into it, and calibration never touches the floors (T-6-11).
Failure strings carry metric names and numbers only, never query text (T-6-12).

Pure standard library plus pydantic: no database, HTTP or embedder import.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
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
