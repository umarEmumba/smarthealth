"""Idle-memory snapshot and the amended D-08 topology rule (plan 04-01, D-08).

Two subcommands:

    python scripts/docker_stats_snapshot.py capture --out PATH [--label TEXT]
    python scripts/docker_stats_snapshot.py d08 --stats PATH \\
        --add NAME=BYTES [--add NAME=BYTES]... --out PATH

`capture` records `docker stats --no-stream` for every running container plus
the Docker VM's total memory as JSON. `d08` applies the D-08 rule as amended by
owner decision 3 (2026-12-07), BEFORE the embedder container is deployed:

    projected_pct = (idle total + declared added limits) / VM total * 100

    projected_pct <= 83.0            -> "separate-container"
    83.0 < projected_pct <= 87.0     -> "borderline"   (the owner decides)
    projected_pct > 87.0             -> "in-process-fallback"

The declared added limits are the `mem_limit` values of the containers Phase 4
adds (the knowledge service and the embedder). The knowledge limit stands in
for the knowledge container's unmeasured idle use: it is conservative (the real
idle use is lower), and the owner sees both the idle and the projected
percentage at the 04-09 checkpoint.

Standard library only. The band constants are fixed here, before any pre-add
number exists, so the rule cannot drift toward the measurement.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

D08_SEPARATE_MAX_PCT = 83.0
D08_FALLBACK_ABOVE_PCT = 87.0
D08_RULE_LINE = "rule: D-08 as amended by owner decision 3 (2026-12-07)"

_UNITS = {
    "b": 1,
    "kb": 1000,
    "mb": 1000**2,
    "gb": 1000**3,
    "tb": 1000**4,
    "kib": 1024,
    "mib": 1024**2,
    "gib": 1024**3,
    "tib": 1024**4,
}
_SIZE_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([A-Za-z]+)\s*$")


def parse_size(text: str) -> int:
    """Convert a docker size string such as '1.2GiB' or '12kB' to bytes."""
    match = _SIZE_RE.match(text)
    if not match:
        raise ValueError(f"unparseable size: {text!r}")
    unit = match.group(2).lower()
    if unit not in _UNITS:
        raise ValueError(f"unknown size unit in {text!r}")
    return int(round(float(match.group(1)) * _UNITS[unit]))


def _percent(text: str) -> float:
    return float(text.strip().rstrip("%") or 0)


def parse_stats(lines: list[str], vm_total_bytes: int) -> dict[str, Any]:
    """Parse `docker stats --format '{{json .}}'` lines into the snapshot dict."""
    containers: dict[str, dict[str, Any]] = {}
    for line in lines:
        if not line.strip():
            continue
        row = json.loads(line)
        usage, _, limit = str(row["MemUsage"]).partition("/")
        containers[row["Name"]] = {
            "mem_usage_bytes": parse_size(usage),
            "mem_limit_bytes": parse_size(limit),
            "cpu_percent": _percent(str(row.get("CPUPerc", "0"))),
        }
    total = sum(c["mem_usage_bytes"] for c in containers.values())
    return {
        "containers": containers,
        "container_count": len(containers),
        "total_mem_usage_bytes": total,
        "vm_mem_total_bytes": vm_total_bytes,
        "percent_of_vm": round(total / vm_total_bytes * 100, 2) if vm_total_bytes else 0.0,
        "total_cpu_percent": round(sum(c["cpu_percent"] for c in containers.values()), 2),
    }


def d08_projection(stats: dict[str, Any], added: dict[str, int]) -> dict[str, Any]:
    """Apply the amended D-08 rule to an idle snapshot and the declared added limits."""
    vm_total = int(stats["vm_mem_total_bytes"])
    if vm_total <= 0:
        raise ValueError("vm_mem_total_bytes must be positive")
    idle = int(stats["total_mem_usage_bytes"])
    added_total = sum(added.values())
    projected = idle + added_total
    projected_pct = round(projected / vm_total * 100, 2)
    if projected_pct <= D08_SEPARATE_MAX_PCT:
        outcome = "separate-container"
    elif projected_pct > D08_FALLBACK_ABOVE_PCT:
        outcome = "in-process-fallback"
    else:
        outcome = "borderline"
    return {
        "idle_total_bytes": idle,
        "added_bytes": added_total,
        "projected_bytes": projected,
        "vm_total_bytes": vm_total,
        "idle_pct": round(idle / vm_total * 100, 2),
        "projected_pct": projected_pct,
        "outcome": outcome,
    }


def _docker(*args: str) -> str:
    proc = subprocess.run(["docker", *args], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"docker {args[0]} failed (exit {proc.returncode})")
    return proc.stdout


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _cmd_capture(args: argparse.Namespace) -> int:
    try:
        lines = _docker("stats", "--no-stream", "--format", "{{json .}}").splitlines()
        vm_total = int(json.loads(_docker("info", "--format", "{{json .MemTotal}}")))
    except (RuntimeError, ValueError, OSError) as exc:
        print(f"capture failed: {exc}", file=sys.stderr)
        return 1
    snapshot = parse_stats(lines, vm_total)
    snapshot["captured_at"] = _now()
    snapshot["label"] = args.label
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(snapshot, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    print(
        f"{snapshot['container_count']} containers, "
        f"{snapshot['total_mem_usage_bytes']} bytes = {snapshot['percent_of_vm']}% of VM, "
        f"cpu {snapshot['total_cpu_percent']}%"
    )
    return 0


def _parse_add(items: list[str]) -> dict[str, int]:
    added: dict[str, int] = {}
    for item in items:
        name, sep, value = item.partition("=")
        if not sep or not name or not value.isdigit():
            raise ValueError(f"--add needs NAME=BYTES, got {item!r}")
        added[name] = int(value)
    return added


def _cmd_d08(args: argparse.Namespace) -> int:
    try:
        stats = json.loads(Path(args.stats).read_text(encoding="utf-8"))
        added = _parse_add(args.add)
        result = d08_projection(stats, added)
    except (OSError, ValueError, KeyError) as exc:
        print(f"d08 failed: {exc}", file=sys.stderr)
        return 1
    result.update(
        {
            "added_limits": added,
            "input_file": Path(args.stats).name,
            "snapshot_captured_at": stats.get("captured_at"),
            "computed_at": _now(),
            "separate_max_pct": D08_SEPARATE_MAX_PCT,
            "fallback_above_pct": D08_FALLBACK_ABOVE_PCT,
            "rule": D08_RULE_LINE,
        }
    )
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    print(f"D-08: idle {result['idle_pct']}% projected {result['projected_pct']}% -> {result['outcome']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    cap = sub.add_parser("capture", help="record docker stats and VM memory as JSON")
    cap.add_argument("--out", required=True)
    cap.add_argument("--label", default="")
    d08 = sub.add_parser("d08", help="apply the amended D-08 rule to a capture")
    d08.add_argument("--stats", required=True, help="capture JSON")
    d08.add_argument("--add", action="append", default=[], metavar="NAME=BYTES")
    d08.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    return _cmd_capture(args) if args.command == "capture" else _cmd_d08(args)


if __name__ == "__main__":
    sys.exit(main())
