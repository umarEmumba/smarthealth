"""RET-04 real-model quality gate (plan 06-09, OD-3).

The real embedder model lives behind the `embedder` container, and the knowledge search reaches it
over the Compose network, so the gate runs where that network is: the evaluation CLI inside the
`knowledge` container, started with `docker compose exec -T` (the same way the ingest CLI is
started in tests/e2e/test_knowledge_ingest.py). No embedder host port is published for the gate.

This module carries no marker and no conditional bypass. A missing Docker, a stopped stack, a stale image or a CLI
that prints anything but one JSON line FAILS with an instruction (T-6-37): a quality gate that
stays green when its dependency is down is no gate. The bar itself is read from `relevance_bar.json`
through `load_relevance_bar()`, never from a literal in this file. The golden set is never edited
and the floors are never lowered to make this pass (D-36).

All output is ids, counts and numbers; no golden query text is printed on failure.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from services.knowledge.config import settings
from services.knowledge.evaluation.bar import BAR_PATH, load_relevance_bar
from services.knowledge.golden import load_golden

REPO_ROOT = Path(__file__).resolve().parents[3]
COMPOSE_FILE = REPO_ROOT / "infra" / "docker-compose.yml"
CLI_HANG_GUARD_SECONDS = 300  # a failure bound, not an estimate
REBUILD = "docker compose -f infra/docker-compose.yml build knowledge && docker compose -f infra/docker-compose.yml up -d knowledge"
START_STACK = "docker compose -f infra/docker-compose.yml up -d"

# A27: on the clean eval store the ANN and exact top 10 are the same list (research: 43 of 43).
ANN_EXACT_MEAN_MIN = 0.95
ANN_EXACT_MIN_MIN = 0.8

# The raw stdout of the one CLI run, kept so the no-query-text check reads what was really printed.
_RAW_STDOUT: list[str] = []


def _run_eval_cli() -> dict[str, Any]:
    """Run the evaluation CLI inside the knowledge container; the parsed report.

    Exit 0 (bar passed) and exit 1 (bar failed) both print a report, and the tests below assert on
    the numbers so the failure message shows them. Exit 2 and 3 are precondition failures.
    """
    argv = [
        "docker",
        "compose",
        "-f",
        str(COMPOSE_FILE),
        "exec",
        "-T",
        "knowledge",
        "python",
        "-m",
        "services.knowledge.evaluate",
        "--format",
        "json",
        "--live-diagnostic",
    ]
    try:
        completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
            argv,
            capture_output=True,
            text=True,
            timeout=CLI_HANG_GUARD_SECONDS,
            check=False,
        )
    except FileNotFoundError:
        pytest.fail(f"docker is not installed or not on PATH; the real-model gate needs the stack: {START_STACK}", pytrace=False)
    except subprocess.TimeoutExpired:
        pytest.fail(f"the evaluation CLI did not finish within {CLI_HANG_GUARD_SECONDS} s", pytrace=False)

    lines = [line for line in completed.stdout.strip().splitlines() if line.strip()]
    if not lines:
        pytest.fail(
            "the evaluation CLI printed nothing on stdout "
            f"(exit {completed.returncode}); is the knowledge container running? start it with: "
            f"{START_STACK}. stderr tail: {completed.stderr[-400:]}",
            pytrace=False,
        )
    if len(lines) != 1:
        pytest.fail(f"stdout must carry exactly one JSON line, found {len(lines)}", pytrace=False)
    _RAW_STDOUT[:] = [completed.stdout, completed.stderr]
    try:
        report = json.loads(lines[0])
    except ValueError:
        pytest.fail(f"stdout is not JSON (exit {completed.returncode})", pytrace=False)
    if not isinstance(report, dict):
        pytest.fail("stdout JSON is not an object", pytrace=False)
    if report.get("status") == "error" or completed.returncode in (2, 3):
        pytest.fail(
            f"the evaluation could not run (exit {completed.returncode}): {json.dumps(report)[:600]}",
            pytrace=False,
        )
    host_bar_sha = hashlib.sha256(BAR_PATH.read_bytes()).hexdigest()
    if report.get("bar_sha256") != host_bar_sha:
        pytest.fail(
            "the knowledge image carries a different relevance_bar.json than the working tree "
            f"(stale image): rebuild the knowledge image with: {REBUILD}",
            pytrace=False,
        )
    return report


@pytest.fixture(scope="module")
def real_report() -> dict[str, Any]:
    return _run_eval_cli()


def _dense(report: dict[str, Any]) -> dict[str, float]:
    return report["metrics"]["dense"]["overall"]


def test_real_model_clears_the_bar(real_report: dict[str, Any]) -> None:
    bar = load_relevance_bar()
    dense = _dense(real_report)
    assert real_report["verdict"]["passed"], real_report["verdict"]["failures"]
    assert dense["hit@3"] >= bar.floors.hit_at_3, f"hit@3 {dense['hit@3']} < floor {bar.floors.hit_at_3}"
    assert dense["hit@5"] >= bar.floors.hit_at_5, f"hit@5 {dense['hit@5']} < floor {bar.floors.hit_at_5}"
    assert dense["mrr"] >= bar.floors.mrr, f"mrr {dense['mrr']} < floor {bar.floors.mrr}"


def test_real_model_beats_keyword_and_random(real_report: dict[str, Any]) -> None:
    dense = _dense(real_report)
    bm25 = real_report["metrics"]["bm25"]["overall"]
    random = real_report["metrics"]["random"]["overall"]
    assert dense["mrr"] >= bm25["mrr"], f"dense mrr {dense['mrr']} < bm25 mrr {bm25['mrr']}"
    assert dense["hit@3"] >= bm25["hit@3"], f"dense hit@3 {dense['hit@3']} < bm25 hit@3 {bm25['hit@3']}"
    for key in ("hit@1", "hit@3", "hit@5", "mrr"):
        assert dense[key] > random[key], f"dense {key} {dense[key]} does not beat random {random[key]}"


def test_ann_matches_exact_on_the_eval_store(real_report: dict[str, Any]) -> None:
    overlap = real_report["ann_vs_exact"]
    assert overlap["overlap_at_10_mean"] >= ANN_EXACT_MEAN_MIN, overlap
    assert overlap["overlap_at_10_min"] >= ANN_EXACT_MIN_MIN, overlap


def test_report_names_the_real_model(real_report: dict[str, Any]) -> None:
    golden = load_golden()
    assert real_report["model"] == settings.embedding_model
    assert real_report["embedder"] == "service"
    revision = real_report["model_revision"]
    assert isinstance(revision, str) and revision and revision != "control"
    assert real_report["golden_status"] == "reviewed"
    assert real_report["corpus_manifest_sha256"] == golden.corpus_manifest_sha256


def test_output_carries_no_query_text(real_report: dict[str, Any]) -> None:
    del real_report  # requests the fixture so the CLI has run
    assert _RAW_STDOUT, "the CLI has not run"
    raw = "\n".join(_RAW_STDOUT)
    leaked = [query.id for query in load_golden().queries if query.query in raw]
    assert not leaked, f"golden query text found in the CLI output for ids {leaked}"


def test_out_of_scope_falls_below_the_calibrated_threshold(real_report: dict[str, Any]) -> None:
    bar = load_relevance_bar()
    assert bar.calibration is not None, "the bar is not calibrated"
    abstain = real_report["abstain"]
    assert real_report["bar_status"] == "calibrated"
    assert abstain["threshold"] == bar.abstain_threshold
    assert abstain["oos_below_threshold"] is True, abstain["oos_top1"]
    assert abs(abstain["in_scope_false_abstain_rate"] - bar.calibration.in_scope_false_abstain_rate) < 1e-9
