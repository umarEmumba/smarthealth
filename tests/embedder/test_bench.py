"""Unit tests for scripts/embedder_bench.py and scripts/embedder_bench_worker.py (plan 04-11).

Pure functions only: percentiles, hit@1, the amended D-07 rule (truth table), the
better-measured choice, the workload threshold, the realized D-08 reading and the MiniLM file
list resolution. Nothing here starts a container or loads a model.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def bench() -> ModuleType:
    return _load("embedder_bench")


@pytest.fixture(scope="module")
def worker() -> ModuleType:
    return _load("embedder_bench_worker")


def _good(**overrides: Any) -> dict[str, Any]:
    """A median record that passes every threshold."""
    base: dict[str, Any] = {
        "runs_total": 3,
        "runs_valid": 3,
        "peak_rss_mib": 400.0,
        "throughput_chunks_per_s": 20.0,
        "query_p95_ms": 20.0,
        "dim": 384,
        "dim_ok": True,
        "norm_ok": True,
        "hit_at_1_with_instruction": 18,
        "hit_at_1_without_instruction": 17,
    }
    base.update(overrides)
    return base


SELF_OK = {"bge-small": True, "minilm": True}


# -- worker -----------------------------------------------------------------------------------


def test_percentile_on_known_lists(worker: ModuleType) -> None:
    values = [10.0, 20.0, 30.0, 40.0, 50.0]
    assert worker.percentile(values, 50) == 30.0
    assert worker.percentile(values, 0) == 10.0
    assert worker.percentile(values, 100) == 50.0
    assert worker.percentile(values, 95) == pytest.approx(48.0)
    assert worker.percentile([7.0], 95) == 7.0
    assert worker.percentile([5.0, 1.0, 3.0], 50) == 3.0
    with pytest.raises(ValueError):
        worker.percentile([], 50)


def test_hit_at_1_counts_argmax_cosine_matches(worker: ModuleType) -> None:
    chunks = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    queries = [[0.9, 0.1, 0.0], [0.1, 0.9, 0.0], [0.7, 0.0, 0.7]]
    assert worker.hit_at_1(chunks, queries, [0, 1, 2]) == 2  # the third query is a tie-break to 0
    assert worker.hit_at_1(chunks, queries, [0, 1, 0]) == 3
    with pytest.raises(ValueError):
        worker.hit_at_1(chunks, queries, [0, 1])


def test_make_chunks_lands_between_240_and_260_tokens_and_is_deterministic(
    worker: ModuleType,
) -> None:
    class FakeCounter:
        def token_count(self, text: str) -> int:
            return len(text.split()) + 2  # one token per word plus two special tokens

    first = worker.make_chunks(FakeCounter(), 4, 250, seed=1)
    again = worker.make_chunks(FakeCounter(), 4, 250, seed=1)
    other = worker.make_chunks(FakeCounter(), 4, 250, seed=2)
    assert first == again
    assert first != other
    assert all(240 <= FakeCounter().token_count(c) <= 260 for c in first)


def test_vector_checks_flag_wrong_dim_and_norm(worker: ModuleType) -> None:
    unit = [1.0] + [0.0] * 383
    assert worker.vector_checks([unit], 384)["dim_ok"] is True
    assert worker.vector_checks([unit], 384)["norm_ok"] is True
    assert worker.vector_checks([[1.0, 0.0]], 384)["dim_ok"] is False
    assert worker.vector_checks([[2.0] + [0.0] * 383], 384)["norm_ok"] is False


def test_sanity_set_has_twenty_chunks_and_twenty_labelled_queries() -> None:
    import json

    data = json.loads((SCRIPTS / "embedder_sanity_set.json").read_text(encoding="utf-8"))
    ids = [c["id"] for c in data["chunks"]]
    assert ids == [f"c{i:02d}" for i in range(1, 21)]
    assert len(data["queries"]) == 20
    assert sorted(q["relevant"] for q in data["queries"]) == ids  # one query per passage


# -- median_runs ------------------------------------------------------------------------------


def test_median_runs_takes_medians_and_flags_contention_and_oom(bench: ModuleType) -> None:
    runs = [
        {"peak_rss_mib": 300.0, "norm_ok": True, "contended": False, "cgroup_peak_mib": None},
        {"peak_rss_mib": 500.0, "norm_ok": True, "contended": True, "cgroup_peak_mib": None},
        {"peak_rss_mib": 400.0, "norm_ok": True, "contended": False, "cgroup_peak_mib": None},
        {"oom": True, "error": "exit 137"},
    ]
    median = bench.median_runs(runs)
    assert median["peak_rss_mib"] == 400.0
    assert median["contended"] is True
    assert median["norm_ok"] is True
    assert median["cgroup_peak_mib"] is None
    assert (median["runs_valid"], median["oom_runs"]) == (3, 1)


# -- D-07 amended rule -------------------------------------------------------------------------


def _outcome(bench: ModuleType, bge: dict[str, Any], minilm: dict[str, Any] | None) -> str:
    return bench.d07_outcome(bench.d07_verdicts(bge, minilm, SELF_OK))


def test_bge_passing_everything_keeps_bge(bench: ModuleType) -> None:
    assert _outcome(bench, _good(), _good()) == "keep-bge"


def test_bge_fails_latency_and_minilm_passes_all_switches(bench: ModuleType) -> None:
    assert _outcome(bench, _good(query_p95_ms=80.0), _good()) == "switch-minilm"


def test_both_fail_only_throughput_is_indeterminate_throughput(bench: ModuleType) -> None:
    slow = {"throughput_chunks_per_s": 8.0}
    assert _outcome(bench, _good(**slow), _good(throughput_chunks_per_s=10.0)) == (
        "indeterminate-throughput"
    )


def test_both_fail_memory_is_indeterminate(bench: ModuleType) -> None:
    assert _outcome(bench, _good(peak_rss_mib=700.0), _good(peak_rss_mib=720.0)) == "indeterminate"


def test_both_fail_throughput_but_one_also_fails_latency_is_indeterminate(
    bench: ModuleType,
) -> None:
    bge = _good(throughput_chunks_per_s=8.0, query_p95_ms=90.0)
    assert _outcome(bench, bge, _good(throughput_chunks_per_s=9.0)) == "indeterminate"


def test_minilm_missing_with_bge_failing_is_indeterminate(bench: ModuleType) -> None:
    assert _outcome(bench, _good(peak_rss_mib=700.0), None) == "indeterminate"
    assert _outcome(bench, _good(), None) == "keep-bge"


def test_hit_at_1_rule_allows_one_query_below_minilm(bench: ModuleType) -> None:
    minilm = _good(hit_at_1_with_instruction=18, hit_at_1_without_instruction=18)
    ok = _good(hit_at_1_with_instruction=17, hit_at_1_without_instruction=15)
    bad = _good(hit_at_1_with_instruction=16, hit_at_1_without_instruction=14)
    assert bench.d07_verdicts(ok, minilm, SELF_OK)["bge-small"]["failed"] == []
    failed = bench.d07_verdicts(bad, minilm, SELF_OK)["bge-small"]
    assert failed["failed"] == ["hit_at_1_vs_minilm"]
    assert failed["thresholds"]["hit_at_1_vs_minilm"]["value"] == 16
    assert failed["thresholds"]["hit_at_1_vs_minilm"]["limit"] == 17


def test_offline_failure_counts_as_a_failed_threshold(bench: ModuleType) -> None:
    verdicts = bench.d07_verdicts(_good(), _good(), {"bge-small": False, "minilm": True})
    assert verdicts["bge-small"]["failed"] == ["offline_start"]


def test_verdicts_carry_value_limit_and_relative_miss(bench: ModuleType) -> None:
    verdicts = bench.d07_verdicts(_good(peak_rss_mib=660.0), _good(), SELF_OK)
    miss = verdicts["bge-small"]["thresholds"]["peak_rss_mib"]
    assert miss == {"pass": False, "value": 660.0, "limit": 600, "relative_miss": 0.1}
    assert verdicts["bge-small"]["thresholds"]["throughput"]["pass"] is True


# -- better_measured ---------------------------------------------------------------------------


def test_better_measured_prefers_fewer_failures(bench: ModuleType) -> None:
    bge = _good(peak_rss_mib=700.0, throughput_chunks_per_s=5.0)
    minilm = _good(throughput_chunks_per_s=5.0)
    assert bench.better_measured(bench.d07_verdicts(bge, minilm, SELF_OK)) == "minilm"


def test_better_measured_equal_counts_use_smaller_summed_miss(bench: ModuleType) -> None:
    bge = _good(throughput_chunks_per_s=3.0)  # miss 0.8
    minilm = _good(throughput_chunks_per_s=9.0)  # miss 0.4
    assert bench.better_measured(bench.d07_verdicts(bge, minilm, SELF_OK)) == "minilm"
    bge2 = _good(throughput_chunks_per_s=9.0)
    minilm2 = _good(throughput_chunks_per_s=3.0)
    assert bench.better_measured(bench.d07_verdicts(bge2, minilm2, SELF_OK)) == "bge-small"


def test_better_measured_full_tie_is_bge_small(bench: ModuleType) -> None:
    slow = _good(throughput_chunks_per_s=9.0)
    assert bench.better_measured(bench.d07_verdicts(slow, dict(slow), SELF_OK)) == "bge-small"


# -- workload threshold, D-08 reading, file list ------------------------------------------------


def test_workload_threshold_is_about_3_33(bench: ModuleType) -> None:
    assert bench.workload_threshold(600, 180) == pytest.approx(3.3333, abs=1e-3)
    with pytest.raises(ValueError):
        bench.workload_threshold(600, 0)


def test_d08_realized_copies_projection_and_computes_percent(bench: ModuleType) -> None:
    stats = {
        "vm_mem_total_bytes": 1000,
        "total_mem_usage_bytes": 600,
        "container_count": 2,
        "containers": {
            "smarthealth-embedder-1": {"mem_usage_bytes": 250},
            "smarthealth-knowledge-1": {"mem_usage_bytes": 190},
            "smarthealth-redis-1": {"mem_usage_bytes": 160},
        },
    }
    projection = {"projected_pct": 72.9, "idle_pct": 58.2, "outcome": "separate-container"}
    result = bench.d08_realized(stats, projection, {"topology": "separate-container"})
    assert result["realized_pct"] == 60.0
    assert result["projected_pct"] == 72.9
    assert result["projected_outcome"] == "separate-container"
    assert result["realized_minus_projected_pct"] == -12.9
    assert result["topology"] == "separate-container"
    assert set(result["phase4_containers_bytes"]) == {
        "smarthealth-embedder-1",
        "smarthealth-knowledge-1",
    }


def test_resolve_model_files_picks_the_onnx_and_the_support_files(bench: ModuleType) -> None:
    listing = [
        ".gitattributes",
        "README.md",
        "config.json",
        "model.onnx",
        "special_tokens_map.json",
        "tokenizer.json",
        "tokenizer_config.json",
        "vocab.txt",
    ]
    files = bench.resolve_model_files("repo", "sha", lister=lambda _r, _v: listing)
    assert files == [
        "config.json",
        "model.onnx",
        "special_tokens_map.json",
        "tokenizer.json",
        "tokenizer_config.json",
    ]
    only_optimized = ["config.json", "model_optimized.onnx", "tokenizer.json"]
    assert bench.resolve_model_files("r", "s", lister=lambda _r, _v: only_optimized) == [
        "config.json",
        "model_optimized.onnx",
        "tokenizer.json",
    ]
    assert bench.resolve_model_files("r", "s", lister=lambda _r, _v: ["config.json"]) == []
