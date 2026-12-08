"""Benchmark bge-small and all-MiniLM-L6-v2 at the embedder container's real limits (plan 04-11).

Host orchestrator for D-07 as amended by owner decision 3 (2026-12-07). For each model it runs
`scripts/embedder_bench_worker.py` three times in a fresh container started with
`--network none --memory 768m --memory-swap 768m --cpus 2` and two threads, records the CPU
use of the other containers just before each run (a contended run is labelled, never hidden),
takes medians, applies the D-07 thresholds and the amended outcome rule, and writes
04-EMBEDDER-BENCH.json with status "provisional" until the owner confirms the decision.

    python scripts/embedder_bench.py --repeats 3 --out PATH --stats-after PATH

The rule is fixed here before any number is read:

* keep-bge: bge-small passes every threshold;
* switch-minilm: bge-small fails at least one threshold and MiniLM passes all;
* indeterminate-throughput: both models fail, and each fails ONLY the 15 chunks/s throughput
  threshold (reported next to a workload-derived threshold of about 600 chunks in 180 s);
* indeterminate: anything else (both miss memory or latency, or MiniLM could not be built and
  bge-small misses a threshold).

Only the Phase 4 container that holds the model (the embedder) is stopped during the runs, and
it is started again. Standard library only; the Hub is contacted at build time only, to
correct the MiniLM file list, never at runtime.
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
PHASE_DIR = REPO_ROOT / ".planning" / "phases" / "04-knowledge-foundation"
COMPOSE_FILE = REPO_ROOT / "infra" / "docker-compose.yml"
DOCKERFILE = REPO_ROOT / "services" / "embedder" / "Dockerfile"
WORKER = REPO_ROOT / "scripts" / "embedder_bench_worker.py"
SANITY_SET = REPO_ROOT / "scripts" / "embedder_sanity_set.json"
STATS_SNAPSHOT = REPO_ROOT / "scripts" / "docker_stats_snapshot.py"

RULE_LINE = "rule: D-07 as amended by owner decision 3 (2026-12-07)"

THRESHOLDS: dict[str, float] = {
    "peak_rss_mib": 600,
    "throughput_min": 15.0,
    "query_p95_ms_max": 50.0,
    "dim": 384,
}
HIT1_MAX_BELOW_MINILM = 1
WORKLOAD_CHUNKS = 600
WORKLOAD_SECONDS = 180

CONTENDED_ABOVE_CPU_PERCENT = 100.0  # other containers' summed CPU, of the VM's 800

MINILM_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
MINILM_REPO = "Qdrant/all-MiniLM-L6-v2-onnx"
MINILM_REVISION = "d13954661f83248295ba75c1ed411eef3b7b936e"
MINILM_FILES = "config.json,model.onnx,special_tokens_map.json,tokenizer.json,tokenizer_config.json"
MINILM_BUILD_ARGS: dict[str, str] = {
    "MODEL_NAME": MINILM_MODEL_NAME,
    "MODEL_REPO": MINILM_REPO,
    "MODEL_REVISION": MINILM_REVISION,
    "MODEL_FILES": MINILM_FILES,
}
MINILM_IMAGE = "smarthealth-embedder:minilm"
BGE_IMAGE_CANDIDATES = ("smarthealth-embedder:latest", "smarthealth-embedder:phase4")

# Worker memory-capped exactly like the embedder service in Compose.
RUN_LIMITS = ["--network", "none", "--memory", "768m", "--memory-swap", "768m", "--cpus", "2"]
RUN_ENV = [
    "-e", "OMP_NUM_THREADS=2",
    "-e", "TOKENIZERS_PARALLELISM=false",
    "-e", "EMBEDDER_THREADS=2",
    "-e", "EMBEDDER_BATCH_SIZE=8",
    "-e", "PYTHONPATH=/app",
]  # fmt: skip

_PER_RUN_NUMERIC_TIMEOUT = 900


# ---------------------------------------------------------------------------------------------
# Pure functions (unit-tested)
# ---------------------------------------------------------------------------------------------


def median_runs(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Median of every numeric field over the runs that finished; booleans are all(), except
    `contended`, which is any(). OOM-killed runs are counted and excluded from the medians."""
    valid = [r for r in runs if not r.get("oom") and not r.get("error")]
    result: dict[str, Any] = {
        "runs_total": len(runs),
        "runs_valid": len(valid),
        "oom_runs": sum(1 for r in runs if r.get("oom")),
        "error_runs": sum(1 for r in runs if r.get("error") and not r.get("oom")),
    }
    if not valid:
        return result
    for key in valid[0]:
        values = [r[key] for r in valid if r.get(key) is not None]
        if not values:
            result[key] = None
        elif key == "contended":
            result[key] = any(values)
        elif all(isinstance(v, bool) for v in values):
            result[key] = all(values)
        elif all(isinstance(v, (int, float)) for v in values):
            result[key] = statistics.median(values)
        else:
            result[key] = values[0]
    return result


def _relative_miss(value: float, limit: float, kind: str) -> float:
    if kind == "max":
        return max(0.0, (value - limit) / limit)
    return max(0.0, (limit - value) / limit)


def _model_verdict(median: dict[str, Any], selfcheck_ok: bool | None) -> dict[str, Any]:
    """Per-threshold pass/fail with the measured value and, when failed, the relative miss."""
    thresholds: dict[str, dict[str, Any]] = {}

    def record(name: str, value: Any, limit: Any, passed: bool, miss: float) -> None:
        thresholds[name] = {
            "pass": bool(passed),
            "value": value,
            "limit": limit,
            "relative_miss": round(miss, 6) if not passed else 0.0,
        }

    rss = median.get("peak_rss_mib")
    if rss is None:
        record("peak_rss_mib", None, THRESHOLDS["peak_rss_mib"], False, 1.0)
    else:
        limit = THRESHOLDS["peak_rss_mib"]
        record("peak_rss_mib", rss, limit, rss <= limit, _relative_miss(rss, limit, "max"))

    tp = median.get("throughput_chunks_per_s")
    if tp is None:
        record("throughput", None, THRESHOLDS["throughput_min"], False, 1.0)
    else:
        limit = THRESHOLDS["throughput_min"]
        record("throughput", tp, limit, tp >= limit, _relative_miss(tp, limit, "min"))

    p95 = median.get("query_p95_ms")
    if p95 is None:
        record("query_p95_ms", None, THRESHOLDS["query_p95_ms_max"], False, 1.0)
    else:
        limit = THRESHOLDS["query_p95_ms_max"]
        record("query_p95_ms", p95, limit, p95 <= limit, _relative_miss(p95, limit, "max"))

    dim = median.get("dim")
    dim_pass = dim == THRESHOLDS["dim"] and bool(median.get("dim_ok")) and bool(median.get("norm_ok"))
    record("dim_and_norm", dim, THRESHOLDS["dim"], dim_pass, 1.0)

    record("offline_start", bool(selfcheck_ok), True, bool(selfcheck_ok), 1.0)

    failed = sorted(name for name, t in thresholds.items() if not t["pass"])
    return {
        "measured": True,
        "thresholds": thresholds,
        "failed": failed,
        "failed_count": len(failed),
        "summed_relative_miss": round(sum(t["relative_miss"] for t in thresholds.values()), 6),
    }


def _bge_hit1(median: dict[str, Any]) -> int:
    """bge-small's hit@1 is taken in its better setting (with or without the instruction)."""
    return int(
        max(
            median.get("hit_at_1_with_instruction") or 0,
            median.get("hit_at_1_without_instruction") or 0,
        )
    )


def d07_verdicts(
    bge: dict[str, Any],
    minilm: dict[str, Any] | None,
    selfcheck: dict[str, Any],
) -> dict[str, Any]:
    """Apply every D-07 threshold to each measured model. `minilm` is None when the MiniLM
    image could not be built or produced no valid run."""
    verdicts: dict[str, Any] = {"bge-small": _model_verdict(bge, selfcheck.get("bge-small"))}
    if minilm is None or not minilm.get("runs_valid"):
        verdicts["minilm"] = {"measured": False, "reason": "no valid MiniLM measurement"}
    else:
        verdicts["minilm"] = _model_verdict(minilm, selfcheck.get("minilm"))

    # The hit@1 rule compares bge-small with MiniLM, so it needs both measured.
    bge_verdict = verdicts["bge-small"]
    if verdicts["minilm"]["measured"] and minilm is not None:
        bge_hit = _bge_hit1(bge)
        minilm_hit = int(
            max(
                minilm.get("hit_at_1_with_instruction") or 0,
                minilm.get("hit_at_1_without_instruction") or 0,
            )
        )
        passed = bge_hit >= minilm_hit - HIT1_MAX_BELOW_MINILM
        miss = 0.0 if passed else (minilm_hit - HIT1_MAX_BELOW_MINILM - bge_hit) / max(minilm_hit, 1)
        bge_verdict["thresholds"]["hit_at_1_vs_minilm"] = {
            "pass": passed,
            "value": bge_hit,
            "limit": minilm_hit - HIT1_MAX_BELOW_MINILM,
            "relative_miss": round(miss, 6),
        }
        bge_verdict["failed"] = sorted(n for n, t in bge_verdict["thresholds"].items() if not t["pass"])
        bge_verdict["failed_count"] = len(bge_verdict["failed"])
        bge_verdict["summed_relative_miss"] = round(
            sum(t["relative_miss"] for t in bge_verdict["thresholds"].values()), 6
        )
    else:
        bge_verdict["thresholds"]["hit_at_1_vs_minilm"] = {
            "pass": True,
            "value": _bge_hit1(bge),
            "limit": None,
            "relative_miss": 0.0,
            "note": "not evaluated: MiniLM was not measured",
        }
    return verdicts


def d07_outcome(verdicts: dict[str, Any]) -> str:
    """keep-bge | switch-minilm | indeterminate-throughput | indeterminate (amended D-07)."""
    bge = verdicts["bge-small"]
    minilm = verdicts["minilm"]
    if bge["failed_count"] == 0:
        return "keep-bge"
    if not minilm["measured"]:
        return "indeterminate"
    if minilm["failed_count"] == 0:
        return "switch-minilm"
    if bge["failed"] == ["throughput"] and minilm["failed"] == ["throughput"]:
        return "indeterminate-throughput"
    return "indeterminate"


def better_measured(verdicts: dict[str, Any]) -> str:
    """Fewer failed thresholds, then the smaller summed relative miss, then bge-small."""
    bge = verdicts["bge-small"]
    minilm = verdicts["minilm"]
    if not minilm["measured"]:
        return "bge-small"
    if minilm["failed_count"] != bge["failed_count"]:
        return "minilm" if minilm["failed_count"] < bge["failed_count"] else "bge-small"
    if round(minilm["summed_relative_miss"], 9) < round(bge["summed_relative_miss"], 9):
        return "minilm"
    return "bge-small"


def workload_threshold(corpus_chunks: float, target_seconds: float) -> float:
    """Chunks per second needed to re-embed `corpus_chunks` within `target_seconds`."""
    if target_seconds <= 0:
        raise ValueError("target_seconds must be positive")
    return corpus_chunks / target_seconds


def d08_realized(
    stats_after: dict[str, Any], projection: dict[str, Any], topology: dict[str, Any]
) -> dict[str, Any]:
    """The realized memory reading next to the 04-D08 projection (informational only)."""
    vm_total = int(stats_after["vm_mem_total_bytes"])
    total = int(stats_after["total_mem_usage_bytes"])
    realized_pct = round(total / vm_total * 100, 2)
    projected_pct = float(projection["projected_pct"])
    containers = stats_after.get("containers", {})
    return {
        "idle_before_pct": projection.get("idle_pct"),
        "projected_pct": projected_pct,
        "projected_outcome": projection.get("outcome"),
        "realized_total_bytes": total,
        "realized_pct": realized_pct,
        "realized_minus_projected_pct": round(realized_pct - projected_pct, 2),
        "vm_total_bytes": vm_total,
        "container_count": stats_after.get("container_count"),
        "phase4_containers_bytes": {
            name: c["mem_usage_bytes"]
            for name, c in containers.items()
            if "knowledge" in name or "embedder" in name
        },
        "topology": topology.get("topology"),
        "topology_source": "04-TOPOLOGY.json",
        "note": "informational; the topology is not re-decided here (D-08)",
    }


_ONNX_PREFERENCE = ("model.onnx", "model_optimized.onnx")
_SUPPORT_FILES = ("config.json", "special_tokens_map.json", "tokenizer.json", "tokenizer_config.json")


def resolve_model_files(
    repo: str, revision: str, lister: Callable[[str, str], list[str]] | None = None
) -> list[str]:
    """The tokenizer/config files plus the single ONNX model file that exist at `revision`.

    Returns [] when the revision holds no usable ONNX file. `lister(repo, revision)` returns the
    repository's file names; the default asks the Hub (build time only).
    """
    files = (lister or _hub_list_files)(repo, revision)
    onnx = [f for f in files if "/" not in f and f.endswith(".onnx")]
    model_file = next((f for f in _ONNX_PREFERENCE if f in onnx), onnx[0] if len(onnx) == 1 else None)
    if model_file is None:
        return []
    support = [f for f in _SUPPORT_FILES if f in files]
    return sorted([*support, model_file])


def _hub_list_files(repo: str, revision: str) -> list[str]:
    try:
        from huggingface_hub import list_repo_files  # noqa: PLC0415

        return list(list_repo_files(repo, revision=revision))
    except ImportError:
        pass
    url = f"https://huggingface.co/api/models/{repo}/tree/{revision}"
    # Fixed https host built from pinned constants; build time only (never at runtime).
    with urllib.request.urlopen(url, timeout=30) as response:  # noqa: S310  # nosemgrep: dynamic-urllib-use-detected
        return [item["path"] for item in json.loads(response.read()) if item.get("type") == "file"]


# ---------------------------------------------------------------------------------------------
# Docker plumbing
# ---------------------------------------------------------------------------------------------


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _run(cmd: list[str], timeout: float = 600) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        cmd, capture_output=True, text=True, check=False, timeout=timeout, cwd=REPO_ROOT
    )


def _image_exists(image: str) -> bool:
    return _run(["docker", "image", "inspect", image], 60).returncode == 0


def _build_minilm(files: str) -> tuple[bool, str | None]:
    args: list[str] = []
    for key, value in {**MINILM_BUILD_ARGS, "MODEL_FILES": files}.items():
        args += ["--build-arg", f"{key}={value}"]
    proc = _run(
        ["docker", "build", "-f", str(DOCKERFILE), *args, "-t", MINILM_IMAGE, str(REPO_ROOT)], 1800
    )
    if proc.returncode == 0:
        return True, None
    return False, (proc.stderr or proc.stdout)[-1500:]


def ensure_minilm_image() -> dict[str, Any]:
    """Build the MiniLM image unless it exists; retry once with the file list the pinned
    revision really holds. Returns the minilm_build record."""
    record: dict[str, Any] = {"ok": False, "files": MINILM_FILES, "error": None, "retried": False}
    if _image_exists(MINILM_IMAGE):
        record.update(ok=True, note="image already present, not rebuilt")
        return record
    ok, error = _build_minilm(MINILM_FILES)
    if ok:
        record["ok"] = True
        return record
    record["first_error"] = error
    try:
        corrected = resolve_model_files(MINILM_REPO, MINILM_REVISION)
    except (OSError, ValueError, urllib.error.URLError) as exc:
        record["error"] = f"could not list the revision's files: {type(exc).__name__}"
        return record
    if not corrected:
        record["error"] = "no usable ONNX model file at the pinned revision"
        return record
    record["retried"] = True
    record["files"] = ",".join(corrected)
    ok, error = _build_minilm(record["files"])
    record["ok"] = ok
    record["error"] = error
    return record


def _selfcheck(image: str) -> dict[str, Any]:
    proc = _run(
        ["docker", "run", "--rm", *RUN_LIMITS, image, "python", "-m", "services.embedder.selfcheck"],
        600,
    )
    return {
        "ok": proc.returncode == 0,
        "exit_code": proc.returncode,
        "output": (proc.stdout.strip().splitlines() or [""])[-1][:400],
    }


def _other_cpu_percent() -> float:
    """Summed CPU percent of every running container, read just before a run."""
    proc = _run(["docker", "stats", "--no-stream", "--format", "{{.CPUPerc}}"], 120)
    total = 0.0
    for line in proc.stdout.splitlines():
        text = line.strip().rstrip("%")
        if text:
            try:
                total += float(text)
            except ValueError:
                continue
    return round(total, 2)


def _run_worker(image: str, label: str) -> dict[str, Any]:
    cmd = [
        "docker", "run", "--rm", *RUN_LIMITS, *RUN_ENV,
        "--mount", f"type=bind,source={WORKER},target=/bench/embedder_bench_worker.py,readonly",
        "--mount", f"type=bind,source={SANITY_SET},target=/bench/sanity.json,readonly",
        image, "python", "/bench/embedder_bench_worker.py",
        "--label", label, "--sanity", "/bench/sanity.json",
    ]  # fmt: skip
    cpu = _other_cpu_percent()
    contention = {
        "other_containers_cpu_percent": cpu,
        "contended": cpu > CONTENDED_ABOVE_CPU_PERCENT,
        "read_at": _now(),
    }
    started = time.perf_counter()
    proc = _run(cmd, _PER_RUN_NUMERIC_TIMEOUT)
    record: dict[str, Any] = {}
    if proc.returncode == 137:
        record = {"oom": True, "error": "exit 137 (out-of-memory kill)"}
    elif proc.returncode != 0:
        record = {"error": f"worker exit {proc.returncode}: {proc.stderr[-400:]}"}
    else:
        try:
            record = json.loads(proc.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            record = {"error": "worker printed no JSON"}
    record.update(
        exit_code=proc.returncode,
        wall_seconds=round(time.perf_counter() - started, 2),
        contention=contention,
        contended=contention["contended"],
        other_containers_cpu_percent=cpu,
    )
    return record


def _compose(*args: str) -> subprocess.CompletedProcess[str]:
    return _run(["docker", "compose", "-f", str(COMPOSE_FILE), *args], 300)


def _wait_healthy(service: str, seconds: float = 180) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        proc = _compose("ps", "--format", "{{.Service}} {{.Health}}", service)
        if f"{service} healthy" in proc.stdout:
            return True
        time.sleep(5)
    return False


# ---------------------------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------------------------


def _holder_service(topology: dict[str, Any]) -> str:
    return "embedder" if topology.get("topology") == "separate-container" else "knowledge"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--out", required=True)
    parser.add_argument("--stats-after", required=True)
    args = parser.parse_args(argv)

    topology = json.loads((PHASE_DIR / "04-TOPOLOGY.json").read_text(encoding="utf-8"))
    projection = json.loads((PHASE_DIR / "04-D08-PROJECTION.json").read_text(encoding="utf-8"))
    holder = _holder_service(topology)

    bge_image = next((i for i in BGE_IMAGE_CANDIDATES if _image_exists(i)), None)
    if bge_image is None:
        print("no bge-small embedder image found; build the embedder first", file=sys.stderr)
        return 1

    minilm_build = ensure_minilm_image()
    minilm_image = MINILM_IMAGE if minilm_build["ok"] else None

    selfcheck_detail = {"bge-small": _selfcheck(bge_image)}
    if minilm_image:
        selfcheck_detail["minilm"] = _selfcheck(minilm_image)
    selfcheck: dict[str, Any] = {k: v["ok"] for k, v in selfcheck_detail.items()}
    selfcheck["minilm"] = selfcheck.get("minilm")
    selfcheck["details"] = selfcheck_detail

    # After snapshot: every Phase 4 container idle, taken before anything is stopped.
    snap = _run(
        [
            sys.executable, str(STATS_SNAPSHOT), "capture",
            "--out", str(args.stats_after), "--label", "after-new-containers",
        ],
        180,
    )  # fmt: skip
    if snap.returncode != 0:
        print(f"after snapshot failed: {snap.stderr}", file=sys.stderr)
        return 1
    stats_after = json.loads(Path(args.stats_after).read_text(encoding="utf-8"))

    models = {"bge-small": bge_image}
    if minilm_image:
        models["minilm"] = minilm_image
    runs: dict[str, list[dict[str, Any]]] = {name: [] for name in models}

    # Only the Phase 4 container that holds the model is stopped (D-09); it is started again.
    stop = _compose("stop", holder)
    if stop.returncode != 0:
        print(f"could not stop {holder}: {stop.stderr}", file=sys.stderr)
        return 1
    try:
        for repeat in range(args.repeats):
            for name, image in models.items():
                result = _run_worker(image, f"{name}-{repeat + 1}")
                runs[name].append(result)
                print(
                    f"{name} run {repeat + 1}: exit {result['exit_code']} "
                    f"contended={result['contended']}",
                    flush=True,
                )
                if result.get("oom"):
                    print("a benchmark container was OOM-killed: stopping", file=sys.stderr)
                    raise SystemExit(3)
    finally:
        _compose("up", "-d", "--no-deps", holder)
        healthy = _wait_healthy(holder)
        print(f"{holder} healthy again: {healthy}", flush=True)

    bge_median = median_runs(runs["bge-small"])
    minilm_median = median_runs(runs["minilm"]) if "minilm" in runs else None
    verdicts = d07_verdicts(bge_median, minilm_median, selfcheck)
    outcome = d07_outcome(verdicts)

    record = {
        "status": "provisional",
        "owner_decision": None,
        "rule": RULE_LINE,
        "generated_at": _now(),
        "limits": {
            "network": "none",
            "memory": "768m",
            "memory_swap": "768m",
            "cpus": 2,
            "threads": 2,
            "batch_size": 8,
        },
        "thresholds": THRESHOLDS,
        "images": {"bge-small": bge_image, "minilm": minilm_image},
        "stopped_during_runs": holder,
        "selfcheck": selfcheck,
        "minilm_build": minilm_build,
        "runs": runs,
        "medians": {"bge-small": bge_median, "minilm": minilm_median},
        "contended_runs": {
            name: sum(1 for r in rs if r.get("contended")) for name, rs in runs.items()
        },
        "d07_verdicts": verdicts,
        "d07_outcome": outcome,
        "better_measured": better_measured(verdicts),
        "workload_threshold": {
            "corpus_chunks": WORKLOAD_CHUNKS,
            "target_seconds": WORKLOAD_SECONDS,
            "chunks_per_s": round(workload_threshold(WORKLOAD_CHUNKS, WORKLOAD_SECONDS), 4),
            "note": "Phase 5 inputs, recorded so Phase 5 can correct them",
        },
        "d08_realized": d08_realized(stats_after, projection, topology),
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(record, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    print(f"outcome {outcome}; better measured {record['better_measured']}; wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
