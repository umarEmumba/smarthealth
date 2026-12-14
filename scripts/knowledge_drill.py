#!/usr/bin/env python
"""Embedder outage and slow-stage drills for the knowledge retrieval dashboard (plan 08-03, D-07).

LOCAL DEV STACK ONLY. Owner approval is required before `--execute` (recorded in plan 08-08).
Without `--execute` every subcommand prints one dry-run JSON line and touches nothing.

What it does, and only this: `docker compose -f infra/docker-compose.yml <action> embedder` with
<action> one of stop, start, pause, unpause. No other service and no other action can be passed
(`compose_argv` raises before a subprocess runs). The embedder is restored in a `finally` block on
every path, including an interrupt: `start` after the outage (never left down longer than
`OUTAGE_CAP_SECONDS` by this script's own timers) and `unpause` after every pause.

Subcommands:

* `outage`: stop the embedder, send five searches, read what the dashboard's own panel expressions
  show, start the embedder, then read the Jaeger trace of the first failed search.
* `slow`: for each cycle pause the embedder, start a search, wait about one second, unpause: the
  embed stage is slow but the search succeeds (no delay hook exists in production code).

`--check-dashboard` resolves every title in `REQUIRED_PANEL_TITLES` against the dashboard file and
exits 2 naming any missing one, with no Docker or HTTP call; `--execute` always runs that check
first. Credentials come from SMARTHEALTH_E2E_ADMIN_EMAIL and SMARTHEALTH_E2E_ADMIN_PASSWORD (exit 2
when missing). Output is one JSON line carrying statuses, counts, durations and the job, outcome,
stage and mode label values only: never the query, a token, a password or any other label.

Exit codes: 0 done and the embedder restored, 1 an error or the embedder not restored, 2 refused
before any action (setup, dashboard, credentials or baseline).
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
COMPOSE_FILE = REPO_ROOT / "infra" / "docker-compose.yml"
DEFAULT_DASHBOARD = REPO_ROOT / "infra" / "grafana" / "dashboards" / "smarthealth-knowledge-retrieval.json"

EMBEDDER_SERVICE = "embedder"
ALLOWED_ACTIONS = ("stop", "start", "pause", "unpause")
EMBEDDER_JOB = "smarthealth-embedder"

# The dashboard contract fixed in plan 08-01; the one place these titles are written down here.
UP_PANEL = "Up · knowledge scrape targets"
LATENCY_PANEL = "Search · stage latency p50/p95/p99"
OUTCOME_PANEL = "Search · requests by outcome"
EMBED_PANEL = "Search · embed stage p95 by outcome"
EMBEDDER_PANEL = "Embedder · requests by mode and outcome"
REQUIRED_PANEL_TITLES = (UP_PANEL, LATENCY_PANEL, OUTCOME_PANEL, EMBED_PANEL, EMBEDDER_PANEL)
OUTAGE_PANELS = (UP_PANEL, OUTCOME_PANEL, EMBED_PANEL, EMBEDDER_PANEL)
SLOW_PANELS = (EMBED_PANEL, LATENCY_PANEL)

KEPT_LABELS = ("job", "outcome", "stage", "mode")
EMBED_SPAN = "knowledge.search.embed"
DB_SPAN = "knowledge.search.db"

SEARCH_PATH = "/api/knowledge/search"
LOGIN_PATH = "/api/auth/login"
ADMIN_EMAIL_ENV = "SMARTHEALTH_E2E_ADMIN_EMAIL"
ADMIN_PASSWORD_ENV = "SMARTHEALTH_E2E_ADMIN_PASSWORD"

OUTAGE_CAP_SECONDS = 120.0
UP_ZERO_WAIT_SECONDS = 90.0
OUTAGE_SEARCHES = 5
OUTAGE_SEARCH_GAP_SECONDS = 2.0
SCRAPE_WAIT_SECONDS = 35.0
RESTORE_WAIT_SECONDS = 180.0
TRACE_WAIT_SECONDS = 60.0
PAUSE_SECONDS = 1.0
SLOW_EMBED_MIN_MS = 500.0
DEFAULT_CYCLES = 8
COMPOSE_TIMEOUT_SECONDS = 180


class SetupError(Exception):
    """A refusal before any Docker action (login, baseline search)."""


class PanelNotFound(Exception):
    """A required dashboard panel title is not in the dashboard file."""


class DrillError(Exception):
    """A drill step did not reach its expected state."""


# --- the Compose helper: four actions, one service ---------------------------------------------


def compose_argv(action: str, service: str = EMBEDDER_SERVICE) -> list[str]:
    """The fixed argv for one allowed action on the embedder; anything else raises."""
    if action not in ALLOWED_ACTIONS:
        raise ValueError(f"compose action {action!r} is not allowed; allowed: {', '.join(ALLOWED_ACTIONS)}")
    if service != EMBEDDER_SERVICE:
        raise ValueError(f"only the {EMBEDDER_SERVICE} service may be touched, not {service!r}")
    return ["docker", "compose", "-f", str(COMPOSE_FILE), action, service]


def compose_action(action: str) -> None:
    subprocess.run(  # noqa: S603 - fixed argv built by compose_argv, no shell
        compose_argv(action),
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
        timeout=COMPOSE_TIMEOUT_SECONDS,
    )


def embedder_health() -> str:
    """Read-only: Compose's health (or state) of the embedder container."""
    result = subprocess.run(  # noqa: S603 - fixed argv, no shell
        ["docker", "compose", "-f", str(COMPOSE_FILE), "ps", "-a", "--format", "json", EMBEDDER_SERVICE],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=COMPOSE_TIMEOUT_SECONDS,
    )
    raw = result.stdout.strip()
    if not raw:
        return "missing"
    row = json.loads(raw.splitlines()[0])
    return str(row.get("Health") or row.get("State") or "unknown")


# --- dashboard panels and parsing ---------------------------------------------------------------


def _iter_panels(panels: list[dict[str, Any]]) -> Any:
    for panel in panels:
        yield panel
        yield from _iter_panels(panel.get("panels") or [])


def panel_exprs(dashboard: dict[str, Any], title: str) -> list[str]:
    """The target expressions of the panel with this exact title, or `PanelNotFound`."""
    for panel in _iter_panels(dashboard.get("panels") or []):
        if panel.get("title") == title:
            return [str(target["expr"]) for target in panel.get("targets") or [] if target.get("expr")]
    raise PanelNotFound(f"dashboard has no panel titled {title!r}")


def missing_panel_titles(dashboard: dict[str, Any]) -> list[str]:
    missing = []
    for title in REQUIRED_PANEL_TITLES:
        try:
            panel_exprs(dashboard, title)
        except PanelNotFound:
            missing.append(title)
    return missing


def _tag_map(span: dict[str, Any]) -> dict[str, Any]:
    return {tag["key"]: tag.get("value") for tag in span.get("tags") or []}


def parse_trace(trace: dict[str, Any]) -> dict[str, Any]:
    """Services, the embed span's status and error type, and embed and db durations in ms."""
    services = sorted({trace["processes"][span["processID"]]["serviceName"] for span in trace["spans"]})
    embed = next((s for s in trace["spans"] if s["operationName"] == EMBED_SPAN), None)
    db = next((s for s in trace["spans"] if s["operationName"] == DB_SPAN), None)
    embed_tags = _tag_map(embed) if embed else {}
    return {
        "services": services,
        "embed_status": embed_tags.get("otel.status_code"),
        "embed_error_type": embed_tags.get("error.type"),
        "embed_ms": embed["duration"] / 1000.0 if embed else None,
        "db_ms": db["duration"] / 1000.0 if db else None,
    }


# --- runtime ------------------------------------------------------------------------------------


@dataclass
class Config:
    gateway: str
    prometheus: str
    jaeger: str
    dashboard: dict[str, Any]
    email: str
    password: str = field(repr=False)
    query: str = field(repr=False)
    cycles: int = DEFAULT_CYCLES


@dataclass
class Deps:
    client: httpx.Client
    compose: Callable[[str], None]
    health: Callable[[], str]
    sleep: Callable[[float], None] = time.sleep
    monotonic: Callable[[], float] = time.monotonic
    now: Callable[[], str] = lambda: datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731


def _traceparent() -> tuple[str, str]:
    trace_id = secrets.token_hex(16)
    return trace_id, f"00-{trace_id}-{secrets.token_hex(8)}-01"


def _login(cfg: Config, deps: Deps) -> str:
    try:
        response = deps.client.post(
            f"{cfg.gateway.rstrip('/')}{LOGIN_PATH}", json={"email": cfg.email, "password": cfg.password}
        )
    except httpx.HTTPError as exc:
        raise SetupError(f"gateway login failed: {type(exc).__name__}") from None
    if response.status_code != 200:
        raise SetupError(f"gateway login failed: {response.status_code}")
    try:
        return str(response.json()["access_token"])
    except (ValueError, KeyError):
        raise SetupError("gateway login returned no access token") from None


def _search(cfg: Config, deps: Deps, token: str) -> dict[str, Any]:
    """One search with a fresh traceparent; status is None when the request itself failed."""
    trace_id, traceparent = _traceparent()
    started = deps.monotonic()
    status: int | None
    try:
        response = deps.client.post(
            f"{cfg.gateway.rstrip('/')}{SEARCH_PATH}",
            json={"query": cfg.query, "k": 5},
            headers={"Authorization": f"Bearer {token}", "traceparent": traceparent},
        )
        status = response.status_code
    except httpx.HTTPError:
        status = None
    return {"status": status, "trace_id": trace_id, "latency_ms": round((deps.monotonic() - started) * 1000.0, 1)}


def _instant(deps: Deps, prometheus: str, expr: str) -> list[dict[str, Any]]:
    response = deps.client.get(f"{prometheus.rstrip('/')}/api/v1/query", params={"query": expr})
    response.raise_for_status()
    body = response.json()
    if body.get("status") != "success":
        raise DrillError("Prometheus query was not successful")
    return list(body["data"]["result"])


def evaluate_panels(
    client: httpx.Client, prometheus: str, dashboard: dict[str, Any], titles: tuple[str, ...] | list[str]
) -> dict[str, list[dict[str, Any]]]:
    """Instant-query each panel's own target expressions; keep job, outcome, stage, mode and the value."""
    evidence: dict[str, list[dict[str, Any]]] = {}
    for title in titles:
        panels: list[dict[str, Any]] = []
        for index, expr in enumerate(panel_exprs(dashboard, title)):
            response = client.get(
                f"{prometheus.rstrip('/')}/api/v1/query", params={"query": expr.replace("$__rate_interval", "5m")}
            )
            response.raise_for_status()
            result = response.json()["data"]["result"]
            series = [
                {
                    "labels": {k: v for k, v in item["metric"].items() if k in KEPT_LABELS},
                    "value": str(item["value"][1]),
                }
                for item in result
            ]
            panels.append({"expr_index": index, "series": series})
        evidence[title] = panels
    return evidence


def fetch_trace_evidence(cfg: Config, deps: Deps, trace_id: str) -> dict[str, Any]:
    """Poll Jaeger (up to `TRACE_WAIT_SECONDS`) for the trace with an embed span; parsed evidence."""
    deadline = deps.monotonic() + TRACE_WAIT_SECONDS
    while True:
        response = deps.client.get(f"{cfg.jaeger.rstrip('/')}/api/traces/{trace_id}")
        if response.status_code == 200:
            data = response.json().get("data") or []
            if data and any(s["operationName"] == EMBED_SPAN for s in data[0]["spans"]):
                return {"trace_id": trace_id, **parse_trace(data[0])}
        if deps.monotonic() >= deadline:
            return {"trace_id": trace_id, "error": "trace not found in Jaeger in time"}
        deps.sleep(3.0)


def _record(evidence: dict[str, Any], deps: Deps, action: str) -> None:
    evidence["actions"].append({"action": action, "at": deps.now()})


def _new_evidence(drill: str, deps: Deps) -> dict[str, Any]:
    return {
        "drill": drill,
        "executed": True,
        "started_at": deps.now(),
        "ended_at": None,
        "actions": [],
        "search_statuses": [],
        "prometheus": {},
        "trace": {},
        "restored": False,
        "diagnosed": False,
        "error": None,
    }


def _baseline(cfg: Config, deps: Deps, evidence: dict[str, Any]) -> str:
    token = _login(cfg, deps)
    result = _search(cfg, deps, token)
    evidence["search_statuses"].append(result["status"])
    if result["status"] != 200:
        raise SetupError(f"baseline search answered {result['status']}; no action taken")
    return token


def _outcome_rose(prometheus: dict[str, Any], outcome: str) -> bool:
    for panel in prometheus.get(OUTCOME_PANEL, []):
        for series in panel["series"]:
            if series["labels"].get("outcome") == outcome and float(series["value"]) > 0:
                return True
    return False


def run_outage(cfg: Config, deps: Deps) -> dict[str, Any]:
    """Stop the embedder, observe, ALWAYS start it again, then read the failed search's trace."""
    evidence = _new_evidence("outage", deps)
    token = _baseline(cfg, deps, evidence)  # SetupError here means nothing was touched
    up_reached_zero = False
    stopped_at: float | None = None
    failed_trace: str | None = None
    try:
        try:
            deps.compose("stop")
            stopped_at = deps.monotonic()
            _record(evidence, deps, "stop")

            def remaining() -> float:
                return OUTAGE_CAP_SECONDS - (deps.monotonic() - (stopped_at or 0.0))

            wait_until = deps.monotonic() + min(UP_ZERO_WAIT_SECONDS, max(remaining(), 0.0))
            while True:
                result = _instant(deps, cfg.prometheus, f'up{{job="{EMBEDDER_JOB}"}}')
                if result and float(result[0]["value"][1]) == 0.0:
                    up_reached_zero = True
                    break
                if deps.monotonic() >= wait_until:
                    raise DrillError("embedder up did not reach 0 in time")
                deps.sleep(5.0)

            for _ in range(OUTAGE_SEARCHES):
                found = _search(cfg, deps, token)
                evidence["search_statuses"].append(found["status"])
                if failed_trace is None and found["status"] != 200:
                    failed_trace = found["trace_id"]
                deps.sleep(OUTAGE_SEARCH_GAP_SECONDS)

            deps.sleep(max(0.0, min(SCRAPE_WAIT_SECONDS, remaining())))
            evidence["prometheus"] = evaluate_panels(deps.client, cfg.prometheus, cfg.dashboard, OUTAGE_PANELS)
        except Exception as exc:  # noqa: BLE001 - recorded by class name; the restore below still runs
            evidence["error"] = type(exc).__name__
    finally:
        if stopped_at is not None:
            try:
                deps.compose("start")
                _record(evidence, deps, "start")
                evidence["outage_seconds"] = round(deps.monotonic() - stopped_at, 1)
                deadline = deps.monotonic() + RESTORE_WAIT_SECONDS
                healthy = deps.health() == "healthy"
                while not healthy and deps.monotonic() < deadline:
                    deps.sleep(3.0)
                    healthy = deps.health() == "healthy"
                evidence["restore_search_status"] = _search(cfg, deps, token)["status"] if healthy else None
                evidence["restored"] = healthy and evidence["restore_search_status"] == 200
            except Exception as exc:  # noqa: BLE001
                evidence["restore_error"] = type(exc).__name__

    if failed_trace is not None and evidence["error"] is None:
        try:
            evidence["trace"] = fetch_trace_evidence(cfg, deps, failed_trace)
        except Exception as exc:  # noqa: BLE001
            evidence["trace"] = {"error": type(exc).__name__}
    evidence["diagnosed"] = bool(
        up_reached_zero
        and _outcome_rose(evidence["prometheus"], "unavailable")
        and evidence["trace"].get("embed_status") == "ERROR"
    )
    evidence["ended_at"] = deps.now()
    return evidence


def run_slow(cfg: Config, deps: Deps) -> dict[str, Any]:
    """Pause the embedder for about a second under a search, cycle after cycle; ALWAYS unpause."""
    evidence = _new_evidence("slow", deps)
    token = _baseline(cfg, deps, evidence)
    paused = False
    ok_trace: str | None = None
    try:
        try:
            for _ in range(cfg.cycles):
                try:
                    deps.compose("pause")
                    paused = True
                    _record(evidence, deps, "pause")
                    with ThreadPoolExecutor(max_workers=1) as pool:
                        future = pool.submit(_search, cfg, deps, token)
                        deps.sleep(PAUSE_SECONDS)
                        deps.compose("unpause")
                        paused = False
                        _record(evidence, deps, "unpause")
                        found = future.result()
                finally:
                    if paused:
                        deps.compose("unpause")
                        paused = False
                        _record(evidence, deps, "unpause")
                evidence["search_statuses"].append(found["status"])
                evidence.setdefault("client_latency_ms", []).append(found["latency_ms"])
                if ok_trace is None and found["status"] == 200:
                    ok_trace = found["trace_id"]
            deps.sleep(SCRAPE_WAIT_SECONDS)
            evidence["prometheus"] = evaluate_panels(deps.client, cfg.prometheus, cfg.dashboard, SLOW_PANELS)
        except Exception as exc:  # noqa: BLE001 - recorded by class name; the embedder is already unpaused
            evidence["error"] = type(exc).__name__
    finally:
        if paused:  # defence in depth: a BaseException between the inner finally and here
            deps.compose("unpause")
            paused = False
        evidence["restored"] = not paused

    if ok_trace is not None and evidence["error"] is None:
        try:
            evidence["trace"] = fetch_trace_evidence(cfg, deps, ok_trace)
        except Exception as exc:  # noqa: BLE001
            evidence["trace"] = {"error": type(exc).__name__}
    cycle_statuses = evidence["search_statuses"][1:]
    answered = sum(1 for status in cycle_statuses if status == 200)
    embed_ms, db_ms = evidence["trace"].get("embed_ms"), evidence["trace"].get("db_ms")
    evidence["diagnosed"] = bool(
        cycle_statuses
        and answered * 2 > len(cycle_statuses)
        and embed_ms is not None
        and embed_ms >= SLOW_EMBED_MIN_MS
        and (db_ms is None or embed_ms > db_ms)
    )
    evidence["ended_at"] = deps.now()
    return evidence


# --- command line -------------------------------------------------------------------------------

PLANNED_STEPS = {
    "outage": [
        "check the dashboard panels",
        "log in through the gateway and send one baseline search (must answer 200)",
        "docker compose stop embedder",
        "wait until up for smarthealth-embedder is 0 (at most 90 s)",
        "send 5 searches 2 s apart, each with a fresh traceparent",
        "wait 35 s for scrapes, then evaluate the dashboard panel expressions",
        "docker compose start embedder (in finally), wait healthy, confirm one search answers 200",
        "read the first failed search's trace from Jaeger",
    ],
    "slow": [
        "check the dashboard panels",
        "log in through the gateway and send one baseline search (must answer 200)",
        "per cycle: docker compose pause embedder, start a search, wait 1 s, docker compose unpause embedder",
        "wait 35 s for scrapes, then evaluate the dashboard panel expressions",
        "read one successful cycle's trace from Jaeger",
    ],
}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Embedder outage and slow-stage drills (local dev stack only).")
    sub = parser.add_subparsers(dest="drill", required=True)
    for name, help_text in (("outage", "stop the embedder"), ("slow", "pause the embedder under a search")):
        child = sub.add_parser(name, help=help_text)
        child.add_argument("--execute", action="store_true", help="really run the drill (default: dry run)")
        child.add_argument("--check-dashboard", action="store_true", help="only validate the dashboard panel titles")
        child.add_argument("--dashboard", type=Path, default=DEFAULT_DASHBOARD)
        child.add_argument("--gateway", default=os.environ.get("SMARTHEALTH_GATEWAY_URL", "http://localhost:8000"))
        child.add_argument(
            "--prometheus", default=os.environ.get("SMARTHEALTH_PROMETHEUS_URL", "http://localhost:9090")
        )
        child.add_argument("--jaeger", default=os.environ.get("SMARTHEALTH_JAEGER_URL", "http://localhost:16686"))
        if name == "slow":
            child.add_argument("--cycles", type=int, default=DEFAULT_CYCLES)
    return parser


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, sort_keys=True))  # noqa: T201 - the one JSON line this tool prints


def _load_dashboard(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None


def _golden_query() -> str:
    from services.knowledge.golden import load_golden  # noqa: PLC0415 - only needed with --execute

    for item in load_golden().queries:
        if item.bucket != "out_of_scope":
            return item.query
    raise SetupError("the golden set has no in-scope query")


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)

    if not args.execute and not args.check_dashboard:
        _emit({"drill": args.drill, "executed": False, "planned_steps": PLANNED_STEPS[args.drill]})
        return 0

    dashboard = _load_dashboard(args.dashboard)
    missing = list(REQUIRED_PANEL_TITLES) if dashboard is None else missing_panel_titles(dashboard)
    if missing:
        _emit({"dashboard_ok": False, "missing_panels": missing})
        print(f"dashboard is missing required panels: {missing}", file=sys.stderr)  # noqa: T201
        return 2
    if args.check_dashboard:
        _emit({"dashboard_ok": True, "panels": list(REQUIRED_PANEL_TITLES)})
        return 0
    assert dashboard is not None

    email, password = os.environ.get(ADMIN_EMAIL_ENV), os.environ.get(ADMIN_PASSWORD_ENV)
    if not email or not password:
        print(f"set {ADMIN_EMAIL_ENV} and {ADMIN_PASSWORD_ENV} before --execute", file=sys.stderr)  # noqa: T201
        return 2

    try:
        cfg = Config(
            gateway=args.gateway,
            prometheus=args.prometheus,
            jaeger=args.jaeger,
            dashboard=dashboard,
            email=email,
            password=password,
            query=_golden_query(),
            cycles=getattr(args, "cycles", DEFAULT_CYCLES),
        )
        with httpx.Client(timeout=30.0, limits=httpx.Limits(max_keepalive_connections=0)) as client:
            deps = Deps(client=client, compose=compose_action, health=embedder_health)
            result = run_outage(cfg, deps) if args.drill == "outage" else run_slow(cfg, deps)
    except SetupError as exc:
        print(f"refused: {exc}", file=sys.stderr)  # noqa: T201
        return 2
    _emit(result)
    return 0 if result["restored"] and result["error"] is None else 1


if __name__ == "__main__":
    raise SystemExit(main())
