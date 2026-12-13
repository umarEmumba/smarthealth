"""The RET-04 evaluation CLI: argument defaults, the one-line JSON contract and exit codes.

The subprocess test runs the real CLI on the host with the hash control (no embedder container
needed) against the live `knowledge_db`; it fails, never skips, when the corpus is not ingested.
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
import structlog

from services.knowledge import evaluate
from services.knowledge.embedder_client import EmbedderUnavailable
from services.knowledge.evaluation.bar import BAR_PATH
from services.knowledge.evaluation.runner import GoldenPinMismatch
from services.knowledge.evaluation.store import EvalStoreUnavailable
from services.knowledge.golden import load_golden
from services.knowledge.search.service import SearchUnavailable

REPO_ROOT = Path(__file__).resolve().parents[3]
DOCKERFILE = REPO_ROOT / "services" / "knowledge" / "Dockerfile"


@pytest.fixture(autouse=True)
def _restore_logging_after_in_process_main() -> Iterator[None]:
    """`evaluate.main()` repoints structlog at the current `sys.stderr`, which is pytest's capture
    file for this test and closed afterwards. Left in place, every later test in the session that
    logs through structlog fails with "I/O operation on closed file", so restore it per test."""
    structlog_config = structlog.get_config()
    httpx_levels = {name: logging.getLogger(name).level for name in ("httpx", "httpcore")}
    yield
    structlog.configure(**structlog_config)
    for name, level in httpx_levels.items():
        logging.getLogger(name).setLevel(level)


def test_parse_args_defaults() -> None:
    args = evaluate.parse_args([])
    assert args.format == "table"
    assert args.embedder == "service"
    assert args.live_diagnostic is False
    assert args.bar == BAR_PATH
    assert args.seed == 20261211


def test_unknown_embedder_is_a_usage_error() -> None:
    with pytest.raises(SystemExit) as exit_info:
        evaluate.parse_args(["--embedder", "gpt"])
    assert exit_info.value.code == 2


def _report() -> dict:
    def metrics(value: float) -> dict:
        overall = {"n": 36, "hit@1": value, "hit@3": value, "hit@5": value, "mrr": value}
        return {"overall": overall, "by_bucket": {}}

    return {
        "embedder": "hash",
        "model": "m",
        "model_revision": "control",
        "golden_version": 0,
        "golden_status": "reviewed",
        "bar_status": "uncalibrated",
        "search_mode": "ann",
        "ef_search": 40,
        "store": {"document_chunks": 244, "catalog_chunks": 18},
        "metrics": {name: metrics(0.5) for name in ("dense", "bm25", "random", "rrf", "exact")},
        "ann_vs_exact": {"overlap_at_10_mean": 1.0, "overlap_at_10_min": 1.0, "ann_short_results": 0},
        "abstain": {"threshold": 0.55, "oos_below_threshold": True, "in_scope_false_abstain_rate": 0.1},
        "verdict": {"passed": False, "failures": ["mrr 0.5 is below the floor 0.75"]},
    }


def test_format_report_table_has_the_metric_rows_and_no_query_text() -> None:
    table = evaluate.format_report(_report(), "table")
    for name in ("dense", "bm25", "random"):
        assert any(line.startswith(name) for line in table.splitlines())
    assert "hit@1" in table and "hit@3" in table and "hit@5" in table and "mrr" in table
    for query in load_golden().queries:
        assert query.query not in table


def test_format_report_json_is_one_line() -> None:
    line = evaluate.format_report(_report(), "json")
    assert "\n" not in line
    assert json.loads(line)["embedder"] == "hash"


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (EvalStoreUnavailable("a manifest document has no active generation with chunks"), 2),
        (GoldenPinMismatch(), 2),
        (EmbedderUnavailable("ConnectError"), 3),
        (SearchUnavailable("embedder"), 3),
        (SearchUnavailable("database"), 2),
    ],
)
def test_main_maps_failures_to_exit_codes(
    error: Exception, code: int, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def failing(args: object) -> tuple[int, dict]:
        raise error

    monkeypatch.setattr(evaluate, "run", failing)
    assert evaluate.main(["--format", "json"]) == code
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["status"] == "error"


def test_main_returns_the_run_exit_code_and_prints_the_report(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fake(args: object) -> tuple[int, dict]:
        return 1, _report()

    monkeypatch.setattr(evaluate, "run", fake)
    assert evaluate.main(["--format", "json"]) == 1
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["verdict"]["passed"] is False


def test_in_process_main_leaves_no_structlog_factory_bound_to_a_closed_stream() -> None:
    """Runs after the in-process `main()` tests above: their redirect must not leak to later tests."""
    factory = structlog.get_config()["logger_factory"]
    stream = getattr(factory, "_file", None)
    assert stream is None or not stream.closed


def test_hash_embedder_cli_run_fails_the_bar_with_one_json_line_and_no_query_text() -> None:
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "services.knowledge.evaluate", "--embedder", "hash", "--format", "json"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env={**__import__("os").environ, "OTEL_SDK_DISABLED": "true"},
    )
    assert done.returncode == 1, done.stderr[-500:]
    lines = [line for line in done.stdout.splitlines() if line.strip()]
    assert len(lines) == 1
    report = json.loads(lines[0])
    assert report["verdict"]["passed"] is False
    assert report["embedder"] == "hash"
    assert report["model_revision"] == "control"
    for query in load_golden().queries:
        assert query.query not in done.stdout
        assert query.query not in done.stderr


def test_dockerfile_copies_the_golden_set_before_pip_install_with_one_cmd() -> None:
    text = DOCKERFILE.read_text()
    assert text.count("COPY data/golden ./data/golden") == 1
    assert text.index("COPY data/golden") < text.index("pip install")
    assert text.count("\nCMD ") == 1
