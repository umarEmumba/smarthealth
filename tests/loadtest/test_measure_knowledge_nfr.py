"""Unit tests for `scripts/measure_knowledge_nfr.py` (plan 08-02): no stack, no network.

The gateway is an `httpx.MockTransport`; Prometheus is a fake `fetch` callable. The tests pin the
nearest-rank percentile, the open-loop request count, the fixed rate and k, the invalid-run rule
for a 429, the fail-closed setup errors, and that no query text, password or token reaches stdout.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

from services.knowledge.golden import load_golden
from services.knowledge.schedules import ROUND_ALLOWANCE_S

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "measure_knowledge_nfr.py"

PASSWORD = "pw-never-printed-9137"
TOKEN = "tok-never-printed-4482"

TARGETS = {
    "ingest_embed_chunks_per_s_min": 10,
    "search_duration_s": 1,
    "search_error_rate_max": 0.01,
    "search_k": 7,
    "search_p95_ms": 200,
    "search_p99_ms": 500,
    "search_rate_rps": 4,
    "search_runs": 3,
}


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("measure_knowledge_nfr", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["measure_knowledge_nfr"] = module
    spec.loader.exec_module(module)
    return module


measure = _load()


@pytest.fixture
def registry(tmp_path: Path) -> Path:
    path = tmp_path / "knowledge_nfr.json"
    path.write_text(json.dumps({"targets": TARGETS}), encoding="utf-8")
    return path


@pytest.fixture
def credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SMARTHEALTH_E2E_ADMIN_EMAIL", "admin@example.test")
    monkeypatch.setenv("SMARTHEALTH_E2E_ADMIN_PASSWORD", PASSWORD)


def _gateway(search_status: int = 200, seen: list[httpx.Request] | None = None) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={"access_token": TOKEN})
        if request.url.path == "/api/knowledge/search":
            body = {"results": [], "abstain": False} if search_status == 200 else {"detail": "x"}
            return httpx.Response(search_status, json=body)
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def _last_json(capsys: pytest.CaptureFixture[str]) -> tuple[dict[str, Any], str]:
    out = capsys.readouterr().out
    lines = [line for line in out.splitlines() if line.strip()]
    assert len(lines) == 1, "exactly one JSON line on stdout"
    return json.loads(lines[0]), out


# --- percentile -----------------------------------------------------------------------------


def test_nearest_rank_on_one_to_hundred() -> None:
    values = [float(n) for n in range(1, 101)]
    assert measure.nearest_rank(values, 50) == 50
    assert measure.nearest_rank(values, 95) == 95
    assert measure.nearest_rank(values, 99) == 99
    assert measure.nearest_rank(values, 100) == 100


def test_nearest_rank_ignores_input_order_and_single_value() -> None:
    assert measure.nearest_rank([9.0, 1.0, 5.0], 50) == 5.0
    assert measure.nearest_rank([42.0], 99) == 42.0


def test_nearest_rank_empty_raises() -> None:
    with pytest.raises(ValueError):
        measure.nearest_rank([], 95)


# --- search ---------------------------------------------------------------------------------


def test_search_sends_the_registry_count_with_registry_k(
    registry: Path, credentials: None, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[httpx.Request] = []
    code = measure.main(
        ["search", "--label", "quiet", "--nfr", str(registry), "--gateway", "http://gw.test"],
        transport=_gateway(seen=seen),
    )
    payload, out = _last_json(capsys)
    searches = [r for r in seen if r.url.path == "/api/knowledge/search"]
    assert code == 0
    assert len(searches) == 4  # rate 4 x duration 1
    assert {json.loads(r.content)["k"] for r in searches} == {7}
    assert all(r.headers["authorization"] == f"Bearer {TOKEN}" for r in searches)
    expected_keys = {
        "status", "label", "path", "rate_rps", "duration_s", "k", "requests", "status_counts",
        "error_rate", "p50_ms", "p95_ms", "p99_ms", "max_ms", "percentile_method", "started_at",
        "ended_at", "targets", "met",
    }  # fmt: skip
    assert expected_keys <= set(payload)
    assert payload["status"] == "ok"
    assert payload["label"] == "quiet"
    assert payload["requests"] == 4
    assert payload["status_counts"] == {"200": 4}
    assert payload["error_rate"] == 0
    assert payload["k"] == 7 and payload["rate_rps"] == 4
    assert payload["percentile_method"] == "nearest-rank"
    assert set(payload["met"]) == {"p95", "p99", "error_rate"}
    assert payload["met"]["error_rate"] is True
    assert PASSWORD not in out and TOKEN not in out


def test_search_output_carries_no_golden_query_text(
    registry: Path, credentials: None, capsys: pytest.CaptureFixture[str]
) -> None:
    measure.main(["search", "--label", "during-sync", "--nfr", str(registry)], transport=_gateway())
    _, out = _last_json(capsys)
    assert not any(query.query in out for query in load_golden().queries)


def test_a_429_marks_the_run_invalid_and_exits_3(
    registry: Path, credentials: None, capsys: pytest.CaptureFixture[str]
) -> None:
    code = measure.main(["search", "--label", "quiet", "--nfr", str(registry)], transport=_gateway(429))
    payload, out = _last_json(capsys)
    assert code == 3
    assert payload["status"] == "invalid"
    assert payload["reason"] == "rate_limited"
    assert payload["status_counts"] == {"429": 4}
    assert PASSWORD not in out and TOKEN not in out


def test_a_server_error_is_an_error_not_an_invalid_run(
    registry: Path, credentials: None, capsys: pytest.CaptureFixture[str]
) -> None:
    code = measure.main(["search", "--label", "quiet", "--nfr", str(registry)], transport=_gateway(503))
    payload, _ = _last_json(capsys)
    assert code == 0
    assert payload["status"] == "ok"
    assert payload["error_rate"] == 1
    assert payload["met"]["error_rate"] is False


@pytest.mark.parametrize("missing", ["SMARTHEALTH_E2E_ADMIN_EMAIL", "SMARTHEALTH_E2E_ADMIN_PASSWORD"])
def test_missing_credentials_exit_2_naming_no_value(
    registry: Path,
    credentials: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    missing: str,
) -> None:
    monkeypatch.delenv(missing)
    seen: list[httpx.Request] = []
    code = measure.main(["search", "--label", "quiet", "--nfr", str(registry)], transport=_gateway(seen=seen))
    payload, out = _last_json(capsys)
    assert code == 2
    assert payload["status"] == "error"
    assert seen == []  # fail closed before any request
    assert PASSWORD not in out


def test_login_failure_exits_2(registry: Path, credentials: None, capsys: pytest.CaptureFixture[str]) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(401))
    code = measure.main(["search", "--label", "quiet", "--nfr", str(registry)], transport=transport)
    payload, out = _last_json(capsys)
    assert code == 2
    assert payload["status"] == "error"
    assert PASSWORD not in out


def test_duration_cannot_exceed_the_registry(
    registry: Path, credentials: None, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[httpx.Request] = []
    code = measure.main(
        ["search", "--label", "quiet", "--duration", "2", "--nfr", str(registry)], transport=_gateway(seen=seen)
    )
    payload, _ = _last_json(capsys)
    assert code == 2
    assert payload["status"] == "error"
    assert seen == []


def test_rate_and_k_have_no_option() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    assert "--rate" not in source
    assert '"--k"' not in source
    with pytest.raises(SystemExit) as exit_info:
        measure.parse_args(["search", "--label", "quiet", "--rate", "50"])
    assert exit_info.value.code == 2


def test_missing_registry_exits_2_before_any_request(
    credentials: None, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    seen: list[httpx.Request] = []
    code = measure.main(
        ["search", "--label", "quiet", "--nfr", str(tmp_path / "absent.json")], transport=_gateway(seen=seen)
    )
    payload, _ = _last_json(capsys)
    assert code == 2 and payload["status"] == "error" and seen == []


def test_registry_missing_a_key_exits_2(
    tmp_path: Path, credentials: None, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "partial.json"
    path.write_text(json.dumps({"targets": {"search_rate_rps": 4}}), encoding="utf-8")
    code = measure.main(["search", "--label", "quiet", "--nfr", str(path)], transport=_gateway())
    payload, _ = _last_json(capsys)
    assert code == 2 and payload["status"] == "error"


def test_label_is_required_and_restricted() -> None:
    with pytest.raises(SystemExit):
        measure.parse_args(["search"])
    with pytest.raises(SystemExit):
        measure.parse_args(["search", "--label", "other"])


# --- prom -----------------------------------------------------------------------------------


def _vector(*pairs: tuple[dict[str, str], str]) -> list[dict[str, Any]]:
    return [{"metric": labels, "value": [0, value]} for labels, value in pairs]


def _fake_fetch(le_label: str = "60", embed_seconds: str = "100") -> Any:
    def fetch(query: str) -> list[dict[str, Any]]:
        if "knowledge_ingest_chunks_embedded_total" in query:
            return _vector(({}, "5000"))
        if "knowledge_ingest_stage_seconds_sum" in query:
            return _vector(({}, embed_seconds))
        if "knowledge_ingest_stage_seconds_count" in query:
            return _vector(({}, "40"))
        if "knowledge_sync_round_seconds_bucket" in query:
            if "histogram_quantile" in query:
                return _vector(({}, "42.5"))
            return _vector(
                ({"le": "30"}, "10"),
                ({"le": le_label}, "19"),
                ({"le": "120"}, "20"),
                ({"le": "+Inf"}, "20"),
            )
        if "knowledge_sync_round_seconds_count" in query:
            return _vector(({}, "20"))
        if "knowledge_sync_round_seconds_sum" in query:
            return _vector(({}, "400"))
        if "knowledge_sync_rounds_total" in query:
            return _vector(({"outcome": "ok"}, "18"), ({"outcome": "failed"}, "1"))
        return []

    return fetch


@pytest.mark.parametrize("label", ["60", "60.0"])
def test_prom_reads_the_allowance_bucket_whatever_the_label(
    registry: Path, capsys: pytest.CaptureFixture[str], label: str
) -> None:
    assert ROUND_ALLOWANCE_S == 60
    code = measure.main(["prom", "--nfr", str(registry)], fetch=_fake_fetch(label))
    payload, _ = _last_json(capsys)
    assert code == 0
    assert payload["chunks_embedded"] == 5000
    assert payload["embed_seconds"] == 100
    assert payload["chunks_per_embed_second"] == 50
    assert payload["met"]["embed_throughput"] is True
    for mode in ("full", "drain"):
        entry = payload["modes"][mode]
        assert entry["rounds"] == 20
        assert entry["share_within_allowance"] == pytest.approx(0.95)
        assert entry["p95_s"] == 42.5
        assert entry["outcomes_1d"] == {"failed": 1, "ok": 18}
    assert payload["met"]["full_round"] is True
    assert payload["window"] == "7d"


def test_prom_throughput_below_the_floor_is_not_met(registry: Path, capsys: pytest.CaptureFixture[str]) -> None:
    measure.main(["prom", "--nfr", str(registry)], fetch=_fake_fetch(embed_seconds="1000"))
    payload, _ = _last_json(capsys)
    assert payload["chunks_per_embed_second"] == 5
    assert payload["met"]["embed_throughput"] is False


def test_prom_with_no_embed_seconds_reports_null_not_a_division(
    registry: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    measure.main(["prom", "--nfr", str(registry)], fetch=_fake_fetch(embed_seconds="0"))
    payload, _ = _last_json(capsys)
    assert payload["chunks_per_embed_second"] is None
    assert payload["met"]["embed_throughput"] is None


def test_prom_with_no_rounds_reports_null_shares(registry: Path, capsys: pytest.CaptureFixture[str]) -> None:
    measure.main(["prom", "--nfr", str(registry)], fetch=lambda query: [])
    payload, _ = _last_json(capsys)
    assert payload["chunks_per_embed_second"] is None
    assert payload["modes"]["full"]["share_within_allowance"] is None
    assert payload["met"]["full_round"] is None


def test_prom_only_issues_instant_read_queries(registry: Path) -> None:
    queries: list[str] = []

    def fetch(query: str) -> list[dict[str, Any]]:
        queries.append(query)
        return []

    measure.main(["prom", "--window", "3d", "--nfr", str(registry)], fetch=fetch)
    assert queries and all("[3d]" in q or "[1d]" in q for q in queries)
    assert not any(token in q.lower() for q in queries for token in ("delete", "admin"))


def test_prom_unreachable_exits_2(registry: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def fetch(query: str) -> list[dict[str, Any]]:
        raise httpx.ConnectError("down")

    code = measure.main(["prom", "--nfr", str(registry)], fetch=fetch)
    payload, _ = _last_json(capsys)
    assert code == 2 and payload["status"] == "error"
