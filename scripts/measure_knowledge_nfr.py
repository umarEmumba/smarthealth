"""Measure the knowledge search latency (KNFR-01) and read the ingest history (KNFR-03).

    python scripts/measure_knowledge_nfr.py search --label quiet|during-sync [--duration SECONDS]
    python scripts/measure_knowledge_nfr.py prom [--window 7d] [--prometheus URL]

LOCAL STACK ONLY. Run ONE measurement at a time: never in parallel with another measurement, a
drill or an e2e run, because the searches share the gateway budget (300 requests per minute per
client IP) with everything else on the stack and a concurrent run would be mixed into the result.
Both subcommands print ONE JSON line (sorted keys) on stdout and log to stderr. The output carries
counts, ids and timings only: never a golden query text, a password or a token.

search  Sends the golden-set queries through the gateway (the path a user takes,
        `POST /api/knowledge/search`) OPEN-LOOP: request i is started at start + i / rate whatever
        became of the earlier ones, so a slow response never lowers the offered load. The rate, the
        result count k, the duration ceiling and the thresholds all come from the registry
        `loadtest/knowledge_nfr.json` (targets.search_rate_rps, search_k, search_duration_s,
        search_p95_ms, search_p99_ms, search_error_rate_max). There is deliberately NO option for
        the rate or k; `--duration` may shorten a run, never stretch it. Percentiles are
        nearest-rank over the latency of every request (a timeout counts as the timeout value, so
        it cannot flatter the percentile). A 429 means the gateway budget throttled the run: the
        result is reported as invalid with reason rate_limited and the exit code is 3. Credentials
        come from SMARTHEALTH_E2E_ADMIN_EMAIL and SMARTHEALTH_E2E_ADMIN_PASSWORD only; no account
        is created.

prom    Reads Prometheus history with instant queries only (read-only): chunks embedded, embed
        stage seconds, chunks per embed second (against targets.ingest_embed_chunks_per_s_min) and,
        per sync mode, the rounds timed, the share finishing within
        `services.knowledge.schedules.ROUND_ALLOWANCE_S`, the p95 round time and the outcomes of
        the last day.

Exit codes: 0 a valid run (the verdict is in `met`), 2 a setup error (missing credentials or
registry key, login refused, Prometheus unreachable), 3 an invalid run (a 429 was seen).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import sys
import time
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from services.knowledge.golden import load_golden  # noqa: E402
from services.knowledge.schedules import ROUND_ALLOWANCE_S  # noqa: E402

EXIT_OK = 0
EXIT_SETUP = 2
EXIT_INVALID = 3

DEFAULT_NFR = REPO_ROOT / "loadtest" / "knowledge_nfr.json"
SEARCH_PATH = "/api/knowledge/search"
LOGIN_PATH = "/api/auth/login"
PERCENTILE_METHOD = "nearest-rank"
REQUEST_TIMEOUT_S = 10.0
SYNC_MODES = ("full", "drain")
FULL_ROUND_SHARE_MIN = 0.95

EMAIL_ENV = "SMARTHEALTH_E2E_ADMIN_EMAIL"
PASSWORD_ENV = "SMARTHEALTH_E2E_ADMIN_PASSWORD"

SEARCH_KEYS = (
    "search_rate_rps",
    "search_duration_s",
    "search_runs",
    "search_k",
    "search_p95_ms",
    "search_p99_ms",
    "search_error_rate_max",
)
PROM_KEYS = ("ingest_embed_chunks_per_s_min",)

Fetch = Callable[[str], list[dict[str, Any]]]


class SetupError(Exception):
    """A precondition failed before any measurement. The message names no secret value."""


def log(message: str) -> None:
    print(message, file=sys.stderr)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def nearest_rank(values: Sequence[float], percentile: float) -> float:
    """Nearest-rank percentile: the value at 1-based rank ceil(p / 100 * n) of the sorted values."""
    if not values:
        raise ValueError("nearest_rank needs at least one value")
    ordered = sorted(values)
    rank = max(1, math.ceil(percentile / 100 * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


def load_targets(path: Path, required: Sequence[str]) -> dict[str, Any]:
    """The registry targets, failing closed when the file or a required key is missing."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        targets = data["targets"]
    except (OSError, ValueError, KeyError, TypeError):
        raise SetupError("the NFR registry is missing or unreadable") from None
    missing = [key for key in required if not isinstance(targets, dict) or key not in targets]
    if missing:
        raise SetupError(f"the NFR registry lacks targets: {', '.join(missing)}")
    return {key: targets[key] for key in required}


# --- search ---------------------------------------------------------------------------------


async def _login(client: httpx.AsyncClient, email: str, password: str) -> str:
    try:
        response = await client.post(LOGIN_PATH, json={"email": email, "password": password})
    except httpx.HTTPError as exc:
        raise SetupError(f"gateway login failed: {type(exc).__name__}") from None
    if response.status_code != 200:
        raise SetupError(f"gateway login failed: {response.status_code}")
    try:
        token = response.json()["access_token"]
    except (ValueError, KeyError, TypeError):
        raise SetupError("gateway login returned no access token") from None
    if not isinstance(token, str) or not token:
        raise SetupError("gateway login returned no access token")
    return token


async def run_search(
    client: httpx.AsyncClient,
    targets: dict[str, Any],
    *,
    label: str,
    duration_s: int,
    queries: Sequence[str],
    token: str,
) -> tuple[int, dict[str, Any]]:
    """Send the open-loop search load and return (exit code, one report)."""
    rate = targets["search_rate_rps"]
    k = targets["search_k"]
    total = max(1, round(rate * duration_s))
    headers = {"Authorization": f"Bearer {token}"}
    started_at = _now()
    start = time.monotonic()

    async def one(index: int) -> tuple[str, float]:
        delay = start + index / rate - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)
        sent = time.monotonic()
        try:
            response = await client.post(
                SEARCH_PATH,
                json={"query": queries[index % len(queries)], "k": k},
                headers=headers,
                timeout=REQUEST_TIMEOUT_S,
            )
            status = str(response.status_code)
        except httpx.TimeoutException:
            return "timeout", REQUEST_TIMEOUT_S * 1000
        except httpx.HTTPError:
            status = "error"
        return status, (time.monotonic() - sent) * 1000

    outcomes = await asyncio.gather(*(one(index) for index in range(total)))
    ended_at = _now()

    latencies = [latency for _, latency in outcomes]
    counts = Counter(status for status, _ in outcomes)
    failures = sum(count for status, count in counts.items() if status != "200")
    error_rate = failures / len(outcomes)
    p95 = nearest_rank(latencies, 95)
    p99 = nearest_rank(latencies, 99)
    invalid = counts.get("429", 0) > 0
    report: dict[str, Any] = {
        "status": "invalid" if invalid else "ok",
        "label": label,
        "path": SEARCH_PATH,
        "rate_rps": rate,
        "duration_s": duration_s,
        "k": k,
        "requests": len(outcomes),
        "status_counts": dict(sorted(counts.items())),
        "error_rate": round(error_rate, 6),
        "p50_ms": round(nearest_rank(latencies, 50), 1),
        "p95_ms": round(p95, 1),
        "p99_ms": round(p99, 1),
        "max_ms": round(max(latencies), 1),
        "percentile_method": PERCENTILE_METHOD,
        "started_at": started_at,
        "ended_at": ended_at,
        "targets": {key: targets[key] for key in SEARCH_KEYS},
        "met": {
            "p95": p95 <= targets["search_p95_ms"],
            "p99": p99 <= targets["search_p99_ms"],
            "error_rate": error_rate <= targets["search_error_rate_max"],
        },
    }
    if invalid:
        report["reason"] = "rate_limited"
        report["met"] = None
        return EXIT_INVALID, report
    return EXIT_OK, report


async def _search_command(args: argparse.Namespace, transport: httpx.AsyncBaseTransport | None) -> tuple[int, dict]:
    targets = load_targets(args.nfr, SEARCH_KEYS)
    ceiling = targets["search_duration_s"]
    duration = args.duration if args.duration is not None else ceiling
    if duration < 1 or duration > ceiling:
        raise SetupError(f"--duration must be between 1 and the registry value {ceiling}")
    email = os.environ.get(EMAIL_ENV, "")
    password = os.environ.get(PASSWORD_ENV, "")
    if not email or not password:
        raise SetupError(f"set {EMAIL_ENV} and {PASSWORD_ENV}")
    queries = [query.query for query in load_golden().queries]
    async with httpx.AsyncClient(base_url=args.gateway, transport=transport, timeout=REQUEST_TIMEOUT_S) as client:
        token = await _login(client, email, password)
        return await run_search(client, targets, label=args.label, duration_s=duration, queries=queries, token=token)


# --- prometheus history ---------------------------------------------------------------------


def default_fetch(base_url: str) -> Fetch:
    """Instant-query reader for `GET {base}/api/v1/query` (read-only)."""

    def fetch(query: str) -> list[dict[str, Any]]:
        response = httpx.get(f"{base_url.rstrip('/')}/api/v1/query", params={"query": query}, timeout=15.0)
        response.raise_for_status()
        body = response.json()
        if body.get("status") != "success":
            raise ValueError("prometheus query was not successful")
        return body["data"]["result"]

    return fetch


def _sample(entry: dict[str, Any]) -> float | None:
    try:
        value = float(entry["value"][1])
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    return None if math.isnan(value) else value


def _scalar(result: list[dict[str, Any]]) -> float | None:
    """The sum of every sample in an instant result, None when there is none (or only NaN)."""
    values = [value for value in (_sample(entry) for entry in result) if value is not None]
    return round(sum(values), 3) if values else None


def _allowance_bucket(result: list[dict[str, Any]]) -> float | None:
    for entry in result:
        try:
            if float(entry["metric"]["le"]) == ROUND_ALLOWANCE_S:
                return _sample(entry)
        except (KeyError, TypeError, ValueError):
            continue
    return None


def _outcomes(result: list[dict[str, Any]]) -> dict[str, float]:
    found: dict[str, float] = {}
    for entry in result:
        value = _sample(entry)
        if value is not None:
            found[str(entry.get("metric", {}).get("outcome", ""))] = round(value, 3)
    return dict(sorted(found.items()))


def run_prom(fetch: Fetch, targets: dict[str, Any], window: str) -> tuple[int, dict[str, Any]]:
    chunks = _scalar(fetch(f"sum(increase(knowledge_ingest_chunks_embedded_total[{window}]))"))
    embed_seconds = _scalar(fetch(f'sum(increase(knowledge_ingest_stage_seconds_sum{{stage="embed"}}[{window}]))'))
    embed_calls = _scalar(fetch(f'sum(increase(knowledge_ingest_stage_seconds_count{{stage="embed"}}[{window}]))'))
    per_second = round(chunks / embed_seconds, 3) if chunks is not None and embed_seconds else None

    modes: dict[str, dict[str, Any]] = {}
    for mode in SYNC_MODES:
        selector = f'{{mode="{mode}"}}'
        rounds = _scalar(fetch(f"sum(increase(knowledge_sync_round_seconds_count{selector}[{window}]))"))
        total = _scalar(fetch(f"sum(increase(knowledge_sync_round_seconds_sum{selector}[{window}]))"))
        within = _allowance_bucket(
            fetch(f"sum by (le) (increase(knowledge_sync_round_seconds_bucket{selector}[{window}]))")
        )
        p95 = _scalar(
            fetch(
                "histogram_quantile(0.95, sum by (le) "
                f"(increase(knowledge_sync_round_seconds_bucket{selector}[{window}])))"
            )
        )
        outcomes = _outcomes(fetch(f"sum by (outcome) (increase(knowledge_sync_rounds_total{selector}[1d]))"))
        modes[mode] = {
            "rounds": rounds,
            "mean_s": round(total / rounds, 3) if total is not None and rounds else None,
            "share_within_allowance": round(within / rounds, 6) if within is not None and rounds else None,
            "p95_s": p95,
            "outcomes_1d": outcomes,
        }

    floor = targets["ingest_embed_chunks_per_s_min"]
    full_share = modes["full"]["share_within_allowance"]
    report = {
        "status": "ok",
        "window": window,
        "queried_at": _now(),
        "chunks_embedded": chunks,
        "embed_seconds": embed_seconds,
        "embed_calls": embed_calls,
        "chunks_per_embed_second": per_second,
        "round_allowance_s": ROUND_ALLOWANCE_S,
        "modes": modes,
        "targets": {**targets, "round_allowance_s": ROUND_ALLOWANCE_S, "full_round_share_min": FULL_ROUND_SHARE_MIN},
        "met": {
            "embed_throughput": None if per_second is None else per_second >= floor,
            "full_round": None if full_share is None else full_share >= FULL_ROUND_SHARE_MIN,
        },
    }
    return EXIT_OK, report


# --- entry point ----------------------------------------------------------------------------


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="scripts/measure_knowledge_nfr.py",
        description="Measure the knowledge search latency and read the ingest history. One run at a time.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    search = sub.add_parser("search", help="open-loop search latency through the gateway (KNFR-01)")
    search.add_argument("--label", choices=("quiet", "during-sync"), required=True)
    search.add_argument("--duration", type=int, default=None, metavar="SECONDS", help="at most the registry value")
    search.add_argument("--nfr", type=Path, default=DEFAULT_NFR)
    search.add_argument("--gateway", default=os.environ.get("SMARTHEALTH_GATEWAY_URL", "http://localhost:8000"))

    prom = sub.add_parser("prom", help="read Prometheus history for ingest throughput and round time (KNFR-03)")
    prom.add_argument("--window", default="7d")
    prom.add_argument("--prometheus", default=os.environ.get("SMARTHEALTH_PROMETHEUS_URL", "http://localhost:9090"))
    prom.add_argument("--nfr", type=Path, default=DEFAULT_NFR)
    return parser.parse_args(argv)


def main(
    argv: Sequence[str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    fetch: Fetch | None = None,
) -> int:
    args = parse_args(argv)
    try:
        if args.command == "search":
            code, payload = asyncio.run(_search_command(args, transport))
        else:
            targets = load_targets(args.nfr, PROM_KEYS)
            try:
                code, payload = run_prom(fetch or default_fetch(args.prometheus), targets, args.window)
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                raise SetupError(f"prometheus unavailable: {type(exc).__name__}") from None
    except SetupError as exc:
        code, payload = EXIT_SETUP, {"status": "error", "error_type": "SetupError", "message": str(exc)}
    print(json.dumps(payload, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
