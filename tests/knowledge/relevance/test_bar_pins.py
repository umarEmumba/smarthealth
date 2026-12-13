"""Pure pins that tie the calibrated abstain threshold to the model, the corpus and the code (06-09).

No database, no Docker, no marker. The threshold is an operating point of one embedder model on one
corpus manifest and one golden set; when any of them changes, these fail loudly so the threshold is
recalibrated (python -m services.knowledge.evaluate, then apply_calibration) instead of silently
drifting (A6, Pitfall 9).
"""

from __future__ import annotations

from services.knowledge.config import KnowledgeSettings, settings
from services.knowledge.evaluation.bar import load_relevance_bar
from services.knowledge.evaluation.runner import manifest_sha256
from services.knowledge.golden import load_golden

RECALIBRATE = "recalibrate: run the evaluation CLI in the knowledge container and apply_calibration (plan 06-09)"


def test_bar_is_calibrated() -> None:
    bar = load_relevance_bar()
    assert bar.status == "calibrated", RECALIBRATE
    assert bar.calibrated_on is not None and bar.calibration is not None
    assert (bar.floors.hit_at_3, bar.floors.hit_at_5, bar.floors.mrr) == (0.85, 0.90, 0.75)
    assert bar.calibration.oos_count > 0 and bar.calibration.in_scope_count > 0


def test_calibrated_on_matches_the_configured_model() -> None:
    calibrated_on = load_relevance_bar().calibrated_on
    assert calibrated_on is not None, RECALIBRATE
    assert calibrated_on.model == settings.embedding_model, RECALIBRATE
    assert calibrated_on.revision, "the model revision the threshold was calibrated on must be recorded"


def test_calibrated_on_matches_the_golden_set_and_manifest() -> None:
    calibrated_on = load_relevance_bar().calibrated_on
    golden = load_golden()
    assert calibrated_on is not None, RECALIBRATE
    assert calibrated_on.golden_version == golden.version, RECALIBRATE
    assert calibrated_on.corpus_manifest_sha256 == golden.corpus_manifest_sha256, RECALIBRATE
    assert calibrated_on.corpus_manifest_sha256 == manifest_sha256(), RECALIBRATE


def test_code_default_threshold_equals_the_bar() -> None:
    default = KnowledgeSettings.model_fields["abstain_threshold"].default
    assert default == load_relevance_bar().abstain_threshold, (
        "the abstain_threshold default in services/knowledge/config.py must equal the calibrated bar"
    )
