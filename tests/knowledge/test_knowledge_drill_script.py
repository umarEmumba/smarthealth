"""Unit tests for scripts/knowledge_drill.py (plan 08-03, D-07).

No Docker, no network: subprocess.run is monkeypatched to raise whenever a test does not expect a
call, HTTP goes through `httpx.MockTransport`, and time is a fake clock. The tests cover the dry
run, the dashboard check, the four allowed Compose actions on the embedder only, restore and
unpause in `finally`, the outage time cap, and the trace and panel parsing.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import httpx
import pytest

from scripts import knowledge_drill as drill

REQUIRED = drill.REQUIRED_PANEL_TITLES


def _dashboard(titles: tuple[str, ...] = REQUIRED, *, nested: bool = True) -> dict[str, Any]:
    panels = [
        {"title": title, "targets": [{"expr": f'vector({index}) # {title[:4]}'}, {"expr": "up"}]}
        for index, title in enumerate(titles)
    ]
    if nested and panels:
        # A collapsed row holds the last panel, as Grafana stores it.
        row = {"title": "row", "type": "row", "panels": [panels.pop()], "targets": []}
        panels.append(row)
    return {"panels": panels}


def _trace(*, embed_status: str | None = "ERROR", embed_us: int = 1_500_000, db_us: int = 12_000) -> dict[str, Any]:
    def tags(**items: Any) -> list[dict[str, Any]]:
        return [{"key": key, "type": "string", "value": value} for key, value in items.items()]

    embed_tags = tags(**{"search.k": "5"})
    if embed_status is not None:
        embed_tags += tags(**{"otel.status_code": embed_status, "error.type": "SearchUnavailable"})
    return {
        "traceID": "t",
        "processes": {
            "p1": {"serviceName": "smarthealth-gateway"},
            "p2": {"serviceName": "smarthealth-knowledge"},
        },
        "spans": [
            {"spanID": "a", "operationName": "POST /api/knowledge/search", "processID": "p1", "tags": [], "duration": 2_000_000},
            {"spanID": "b", "operationName": "knowledge.search.embed", "processID": "p2", "tags": embed_tags, "duration": embed_us},
            {"spanID": "c", "operationName": "knowledge.search.db", "processID": "p2", "tags": [], "duration": db_us},
        ],
    }


@pytest.fixture(autouse=True)
def _no_subprocess(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("subprocess.run must not be called in this test")

    monkeypatch.setattr(drill.subprocess, "run", refuse)


# --- dry run and dashboard check ----------------------------------------------------------------


@pytest.mark.parametrize("name", ["outage", "slow"])
def test_dry_run_prints_one_json_line_and_touches_nothing(
    name: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("no HTTP in a dry run")

    monkeypatch.setattr(httpx, "request", refuse)
    monkeypatch.setattr(httpx.Client, "send", refuse)
    assert drill.main([name]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert payload["executed"] is False and payload["drill"] == name
    assert payload["planned_steps"] and all(isinstance(step, str) for step in payload["planned_steps"])


def test_check_dashboard_passes_with_every_required_title(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "d.json"
    path.write_text(json.dumps(_dashboard()))
    assert drill.main(["outage", "--check-dashboard", "--dashboard", str(path)]) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["dashboard_ok"] is True


def test_check_dashboard_names_the_missing_title(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "d.json"
    path.write_text(json.dumps(_dashboard(REQUIRED[:-1])))
    assert drill.main(["slow", "--check-dashboard", "--dashboard", str(path)]) == 2
    out = capsys.readouterr()
    assert REQUIRED[-1] in out.out + out.err


def test_the_required_titles_are_the_dashboard_contract() -> None:
    assert "Search · embed stage p95 by outcome" in REQUIRED
    assert "Up · knowledge scrape targets" in REQUIRED
    assert len(set(REQUIRED)) == len(REQUIRED) == 5


def test_execute_without_credentials_exits_2_before_any_docker_action(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "d.json"
    path.write_text(json.dumps(_dashboard()))
    monkeypatch.delenv("SMARTHEALTH_E2E_ADMIN_EMAIL", raising=False)
    monkeypatch.delenv("SMARTHEALTH_E2E_ADMIN_PASSWORD", raising=False)
    assert drill.main(["outage", "--execute", "--dashboard", str(path)]) == 2  # subprocess.run would raise


def test_execute_with_a_dashboard_missing_a_title_exits_2_before_any_docker_action(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "d.json"
    path.write_text(json.dumps(_dashboard(REQUIRED[:2])))
    monkeypatch.setenv("SMARTHEALTH_E2E_ADMIN_EMAIL", "a@example.com")
    monkeypatch.setenv("SMARTHEALTH_E2E_ADMIN_PASSWORD", "x")
    assert drill.main(["slow", "--execute", "--dashboard", str(path)]) == 2


# --- the Compose helper -------------------------------------------------------------------------


@pytest.mark.parametrize("action", ["stop", "start", "pause", "unpause"])
def test_compose_argv_accepts_the_four_actions_on_the_embedder_only(action: str) -> None:
    argv = drill.compose_argv(action)
    assert argv[:2] == ["docker", "compose"] and argv[-2:] == [action, "embedder"]
    assert argv[argv.index("-f") + 1].endswith("infra/docker-compose.yml")
    assert not any(isinstance(part, str) and part.startswith("--") and "force" in part for part in argv)


@pytest.mark.parametrize("action", ["down", "kill", "rm", "restart", "up", "exec", "stop embedder", ""])
def test_compose_argv_refuses_any_other_action(action: str) -> None:
    with pytest.raises(ValueError):
        drill.compose_argv(action)


@pytest.mark.parametrize("service", ["postgres", "knowledge", "gateway", "embedder postgres", ""])
def test_compose_argv_refuses_any_other_service(service: str) -> None:
    with pytest.raises(ValueError):
        drill.compose_argv("stop", service)


def test_a_refused_action_never_reaches_subprocess(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(drill.subprocess, "run", lambda argv, **kw: calls.append(argv))
    with pytest.raises(ValueError):
        drill.compose_action("down")
    drill.compose_action("pause")
    assert len(calls) == 1 and calls[0][-2:] == ["pause", "embedder"]


# --- parsing ------------------------------------------------------------------------------------


def test_parse_trace_extracts_services_embed_status_and_durations() -> None:
    parsed = drill.parse_trace(_trace())
    assert parsed["services"] == ["smarthealth-gateway", "smarthealth-knowledge"]
    assert parsed["embed_status"] == "ERROR"
    assert parsed["embed_error_type"] == "SearchUnavailable"
    assert parsed["embed_ms"] == 1500.0
    assert parsed["db_ms"] == 12.0


def test_parse_trace_without_a_db_span_or_status() -> None:
    trace = _trace(embed_status=None)
    trace["spans"] = [s for s in trace["spans"] if s["operationName"] != "knowledge.search.db"]
    parsed = drill.parse_trace(trace)
    assert parsed["embed_status"] is None and parsed["db_ms"] is None and parsed["embed_ms"] == 1500.0


def test_panel_lookup_finds_a_panel_by_exact_title_including_in_a_row() -> None:
    dashboard = _dashboard()
    for title in REQUIRED:
        exprs = drill.panel_exprs(dashboard, title)
        assert len(exprs) == 2 and exprs[1] == "up"


def test_panel_lookup_names_a_missing_title() -> None:
    with pytest.raises(drill.PanelNotFound, match="No such panel"):
        drill.panel_exprs(_dashboard(), "No such panel")
    with pytest.raises(drill.PanelNotFound):
        drill.panel_exprs(_dashboard(), REQUIRED[0].lower())  # exact title only


# --- the drills, against a fake world -----------------------------------------------------------


class FakeWorld:
    """A stand-in for the stack: embedder state, a fake clock, canned Prometheus and Jaeger."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.state = "running"  # running | stopped | paused
        self.actions: list[str] = []
        self.searches = 0
        self.fail_on: str | None = None  # "prom" makes Prometheus raise
        self.stopped_at: float | None = None
        self.down_total = 0.0
        self.healthy_after_start = True
        self.paused_search_ms = 1500

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def compose(self, action: str) -> None:
        self.actions.append(action)
        if action == "stop":
            self.state, self.stopped_at = "stopped", self.now
        elif action == "start":
            self.state = "running"
            if self.stopped_at is not None:
                self.down_total = self.now - self.stopped_at
        elif action == "pause":
            self.state = "paused"
        elif action == "unpause":
            self.state = "running"

    def health(self) -> str:
        return "healthy" if self.state == "running" and self.healthy_after_start else "starting"

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/auth/login":
            return httpx.Response(200, json={"access_token": "tok"})
        if path == "/api/knowledge/search":
            self.searches += 1
            assert request.headers["traceparent"].startswith("00-")
            return httpx.Response(503 if self.state == "stopped" else 200, json={})
        if path == "/api/v1/query":
            if self.fail_on == "prom":
                raise httpx.ConnectError("boom")
            expr = request.url.params["query"]
            if expr.startswith("up{job=\"smarthealth-embedder\""):
                value = "0" if self.state == "stopped" else "1"
                return httpx.Response(200, json=self._vector({"job": "smarthealth-embedder"}, value))
            return httpx.Response(200, json=self._vector({"outcome": "unavailable", "stage": "embed", "extra": "x"}, "3"))
        if path.startswith("/api/traces/"):
            embed_status = "ERROR" if self.stopped_at is not None and self.state != "paused" else None
            return httpx.Response(
                200,
                json={"data": [_trace(embed_status=embed_status, embed_us=self.paused_search_ms * 1000)]},
            )
        return httpx.Response(404)

    @staticmethod
    def _vector(metric: dict[str, str], value: str) -> dict[str, Any]:
        return {"status": "success", "data": {"result": [{"metric": metric, "value": [0, value]}]}}

    def deps(self) -> drill.Deps:
        client = httpx.Client(transport=httpx.MockTransport(self.handler), timeout=5.0)
        return drill.Deps(
            client=client,
            compose=self.compose,
            health=self.health,
            sleep=self.sleep,
            monotonic=self.monotonic,
            now=lambda: "2026-12-14T00:00:00Z",
        )


def _config(**overrides: Any) -> drill.Config:
    base: dict[str, Any] = {
        "gateway": "http://gw",
        "prometheus": "http://prom",
        "jaeger": "http://jg",
        "dashboard": _dashboard(),
        "email": "a@example.com",
        "password": "pw",
        "query": "how do I book",
        "cycles": 3,
    }
    base.update(overrides)
    return drill.Config(**base)


def test_outage_drill_restores_the_embedder_and_records_the_evidence() -> None:
    world = FakeWorld()
    result = drill.run_outage(_config(), world.deps())
    assert world.actions == ["stop", "start"]
    assert result["restored"] is True and result["executed"] is True and result["drill"] == "outage"
    assert result["diagnosed"] is True
    assert result["search_statuses"][0] == 200  # the baseline
    assert result["search_statuses"][1:] == [503] * 5
    assert set(result["prometheus"]) == {
        "Up · knowledge scrape targets",
        "Search · requests by outcome",
        "Search · embed stage p95 by outcome",
        "Embedder · requests by mode and outcome",
    }
    series = result["prometheus"]["Search · requests by outcome"][0]["series"][0]
    assert series["labels"] == {"outcome": "unavailable", "stage": "embed"}  # only the known labels
    assert result["trace"]["embed_status"] == "ERROR"
    assert 0 < result["outage_seconds"] <= drill.OUTAGE_CAP_SECONDS
    assert [a["action"] for a in result["actions"]] == ["stop", "start"]
    assert json.dumps(result)  # serialisable
    assert "pw" not in json.dumps(result) and "tok" not in json.dumps(result)
    assert "how do I book" not in json.dumps(result)


def test_outage_drill_starts_the_embedder_again_when_a_step_after_the_stop_fails() -> None:
    world = FakeWorld()
    world.fail_on = "prom"
    result = drill.run_outage(_config(), world.deps())
    assert world.actions == ["stop", "start"]
    assert world.state == "running"
    assert result["restored"] is True
    assert result["diagnosed"] is False
    assert result["error"] == "ConnectError"


def test_outage_drill_restores_on_a_keyboard_interrupt() -> None:
    world = FakeWorld()
    deps = world.deps()

    def interrupt(seconds: float) -> None:
        if world.state == "stopped":
            raise KeyboardInterrupt
        world.sleep(seconds)

    deps.sleep = interrupt
    with pytest.raises(KeyboardInterrupt):
        drill.run_outage(_config(), deps)
    assert world.actions == ["stop", "start"] and world.state == "running"


def test_outage_drill_never_waits_past_the_outage_cap() -> None:
    world = FakeWorld()
    original = world.handler

    def never_down(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/query" and request.url.params["query"].startswith("up{"):
            return httpx.Response(200, json=world._vector({"job": "smarthealth-embedder"}, "1"))
        return original(request)

    deps = world.deps()
    deps.client = httpx.Client(transport=httpx.MockTransport(never_down), timeout=5.0)
    result = drill.run_outage(_config(), deps)
    assert world.actions == ["stop", "start"]
    assert result["diagnosed"] is False and "error" in result
    assert world.down_total <= drill.OUTAGE_CAP_SECONDS + 5


def test_outage_drill_does_not_stop_anything_when_the_baseline_search_fails() -> None:
    world = FakeWorld()
    world.state = "stopped"  # the baseline answers 503
    with pytest.raises(drill.SetupError):
        drill.run_outage(_config(), world.deps())
    assert world.actions == []


def test_outage_drill_reports_not_restored_when_the_embedder_never_gets_healthy() -> None:
    world = FakeWorld()
    world.healthy_after_start = False
    result = drill.run_outage(_config(), world.deps())
    assert world.actions[-1] == "start"
    assert result["restored"] is False


def test_slow_drill_unpauses_every_cycle_and_records_the_evidence() -> None:
    world = FakeWorld()
    result = drill.run_slow(_config(cycles=3), world.deps())
    assert world.actions == ["pause", "unpause"] * 3
    assert world.state == "running"
    assert result["restored"] is True and result["drill"] == "slow"
    assert result["search_statuses"] == [200] * 4  # baseline + three cycles
    assert result["diagnosed"] is True
    assert set(result["prometheus"]) == {"Search · embed stage p95 by outcome", "Search · stage latency p50/p95/p99"}
    assert result["trace"]["embed_ms"] >= 500


def test_slow_drill_unpauses_when_a_step_after_the_pause_fails() -> None:
    world = FakeWorld()
    original = world.handler
    calls = {"search": 0}

    def fail_second_search(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/knowledge/search":
            calls["search"] += 1
            if calls["search"] == 3:  # baseline is 1; cycle 1 is 2; cycle 2 is 3
                raise httpx.ReadTimeout("slow")
        return original(request)

    deps = world.deps()
    deps.client = httpx.Client(transport=httpx.MockTransport(fail_second_search), timeout=5.0)
    result = drill.run_slow(_config(cycles=3), deps)
    assert world.actions.count("pause") == world.actions.count("unpause") == 3
    assert world.actions[-1] == "unpause" and world.state == "running"
    assert result["search_statuses"][2] is None  # the failed cycle is recorded, not hidden


def test_slow_drill_unpauses_when_the_pause_itself_is_followed_by_an_error() -> None:
    world = FakeWorld()
    deps = world.deps()
    sleeps: list[float] = []

    def failing_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if world.state == "paused":
            raise RuntimeError("interrupted")
        world.sleep(seconds)

    deps.sleep = failing_sleep
    result = drill.run_slow(_config(cycles=2), deps)
    assert world.actions.count("unpause") >= 1 and world.state == "running"
    assert result["restored"] is True
    assert result["error"] == "RuntimeError"


def test_slow_drill_requires_a_baseline_before_pausing() -> None:
    world = FakeWorld()
    world.state = "stopped"
    with pytest.raises(drill.SetupError):
        drill.run_slow(_config(), world.deps())
    assert world.actions == []


def test_evaluate_panels_uses_the_dashboard_expressions_verbatim() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.params["query"])
        return httpx.Response(200, json=FakeWorld._vector({"job": "j", "pod": "x"}, "1"))

    client = httpx.Client(transport=httpx.MockTransport(handler))
    dashboard = _dashboard()
    out = drill.evaluate_panels(client, "http://prom", dashboard, [REQUIRED[0]])
    assert seen == drill.panel_exprs(dashboard, REQUIRED[0])
    assert out[REQUIRED[0]][0]["series"][0]["labels"] == {"job": "j"}
