"""Unit tests for `scripts/live_golden_score.py` (plan 08-02, KNFR-02, D-11): no database, no embedder.

The scorer is driven with a fake `search` callable returning crafted results, so ranks, metrics and
floor verdicts are pinned against the Phase 6 helpers (`first_relevant_rank`, `aggregate`) without
touching the live store. The one in-container read-only smoke is run by hand in the plan verify.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import os
import subprocess
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import structlog

from services.knowledge.embedder_client import EmbedderUnavailable
from services.knowledge.evaluation.metrics import QueryScore, aggregate
from services.knowledge.evaluation.runner import GoldenPinMismatch
from services.knowledge.evaluation.store import EvalStoreUnavailable
from services.knowledge.golden import ExpectedEntity, GoldenQuery, load_golden
from services.knowledge.search.service import SearchUnavailable

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "scripts" / "live_golden_score.py"

REPORT_KEYS = {
    "mode", "embedder", "search_mode", "ef_search", "golden_version", "active_chunks", "measured_at",
    "metrics", "floors", "floor_check", "all_floors_met", "in_scope_abstained", "queries",
}  # fmt: skip


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("live_golden_score", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["live_golden_score"] = module
    spec.loader.exec_module(module)
    return module


live = _load()


@pytest.fixture(autouse=True)
def _restore_logging_after_in_process_main() -> Iterator[None]:
    """`main()` repoints structlog at pytest's capture stderr; restore it so later tests can log."""
    structlog_config = structlog.get_config()
    httpx_levels = {name: logging.getLogger(name).level for name in ("httpx", "httpcore")}
    yield
    structlog.configure(**structlog_config)
    for name, level in httpx_levels.items():
        logging.getLogger(name).setLevel(level)


CLINIC_IDS = {"clinic-a": uuid.uuid4(), "clinic-b": uuid.uuid4()}
FLOORS = {"hit_at_3": 0.85, "hit_at_5": 0.9, "mrr": 0.75}


def _relevant_hit(query: GoldenQuery) -> SimpleNamespace:
    expected = query.expected[0]
    if isinstance(expected, ExpectedEntity):
        text = f"{expected.entity_type.capitalize()}: {expected.entity_name}, about the entity."
        return _hit("catalog", expected.entity_type, text)
    return _hit(expected.document_id, expected.section or "Overview", "relevant text")


def _hit(document_id: str, section: str | None, text: str, score: float = 0.8) -> SimpleNamespace:
    return SimpleNamespace(
        text=text,
        score=score,
        ordinal="0",
        citation=SimpleNamespace(document_id=document_id, section=section),
    )


def _filler(position: int) -> SimpleNamespace:
    return _hit(f"filler-doc-{position}", "Unrelated", f"filler {position}", score=0.5)


def _fake_search(rank_by_query: dict[str, int | None], abstain_ids: frozenset[str] = frozenset()) -> Any:
    """Return results with the relevant hit at the wanted 1-based rank (None: no relevant hit)."""
    by_text = {query.query: query for query in load_golden().queries}

    async def search(principal: Any, request: Any) -> SimpleNamespace:
        query = by_text[request.query]
        assert request.k == 10
        wanted = rank_by_query[query.id]
        results = [_filler(position) for position in range(1, 11)]
        if wanted is not None:
            results[wanted - 1] = _relevant_hit(query)
        return SimpleNamespace(results=results, abstain=query.id in abstain_ids)

    return search


def _ranks(pattern: list[int | None]) -> dict[str, int | None]:
    queries = load_golden().queries
    return {  # an out-of-scope query has no expected item, so nothing relevant can be placed
        query.id: None if not query.expected else pattern[index % len(pattern)]
        for index, query in enumerate(queries)
    }


def test_score_live_ranks_metrics_and_floors_match_the_phase_6_helpers() -> None:
    queries = load_golden().queries
    wanted = _ranks([1, 2, 4, 6, None, 1, 3])
    report = asyncio.run(live.score_live(queries, _fake_search(wanted), CLINIC_IDS, FLOORS))

    assert [record["id"] for record in report["queries"]] == [query.id for query in queries]
    assert {record["id"]: record["rank"] for record in report["queries"]} == wanted

    expected = aggregate([QueryScore(q.id, q.bucket, wanted[q.id], None) for q in queries])
    assert report["metrics"] == expected
    overall = expected["overall"]
    for name, key in (("hit_at_3", "hit@3"), ("hit_at_5", "hit@5"), ("mrr", "mrr")):
        check = report["floor_check"][name]
        assert check == {"value": overall[key], "floor": FLOORS[name], "met": overall[key] >= FLOORS[name]}
    assert report["floors"] == FLOORS
    assert report["all_floors_met"] is all(check["met"] for check in report["floor_check"].values())


def test_all_floors_met_is_the_conjunction() -> None:
    queries = load_golden().queries
    perfect = asyncio.run(live.score_live(queries, _fake_search(_ranks([1])), CLINIC_IDS, FLOORS))
    assert perfect["all_floors_met"] is True
    assert all(check["met"] for check in perfect["floor_check"].values())

    one_floor_high = {**FLOORS, "mrr": 1.0}
    mixed = asyncio.run(live.score_live(queries, _fake_search(_ranks([1, 2])), CLINIC_IDS, one_floor_high))
    assert mixed["floor_check"]["mrr"]["met"] is False
    assert mixed["all_floors_met"] is False


def test_report_has_every_query_id_and_no_query_text() -> None:
    queries = load_golden().queries
    report = asyncio.run(live.score_live(queries, _fake_search(_ranks([1, None])), CLINIC_IDS, FLOORS))
    raw = json.dumps(report, sort_keys=True)
    assert not any(query.query in raw for query in queries)
    assert {record["id"] for record in report["queries"]} == {query.id for query in queries}
    assert set(report["queries"][0]) == {"id", "bucket", "role", "clinic", "rank", "top1", "abstain"}


def test_in_scope_abstained_counts_scored_buckets_only() -> None:
    queries = load_golden().queries
    abstaining = frozenset(query.id for query in queries)  # every query abstains
    report = asyncio.run(
        live.score_live(queries, _fake_search(_ranks([1]), abstain_ids=abstaining), CLINIC_IDS, FLOORS)
    )
    scored = [query for query in queries if query.bucket != "out_of_scope"]
    assert report["in_scope_abstained"] == len(scored)


def test_principal_uses_the_golden_clinic_as_token_clinic() -> None:
    seen: list[Any] = []
    wanted = _ranks([1])
    inner = _fake_search(wanted)

    async def spy(principal: Any, request: Any) -> Any:
        seen.append(principal)
        return await inner(principal, request)

    queries = load_golden().queries
    asyncio.run(live.score_live(queries, spy, CLINIC_IDS, FLOORS))
    for query, principal in zip(queries, seen, strict=True):
        assert principal.role.value == query.role
        assert principal.clinic_id == (str(CLINIC_IDS[query.clinic]) if query.clinic else None)


# --- main: exit codes -----------------------------------------------------------------------


def _patch_run(monkeypatch: pytest.MonkeyPatch, outcome: Any) -> None:
    async def fake_run(args: Any) -> dict[str, Any]:
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    monkeypatch.setattr(live, "run", fake_run)


def _report(met: bool) -> dict[str, Any]:
    return {key: None for key in REPORT_KEYS} | {"all_floors_met": met}


def _main(capsys: pytest.CaptureFixture[str], argv: list[str] | None = None) -> tuple[int, dict[str, Any]]:
    code = live.main(argv or ["--embedder", "hash"])
    lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
    assert len(lines) == 1
    return code, json.loads(lines[0])


def test_main_exit_0_when_every_floor_is_met(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    monkeypatch.delenv("PROMETHEUS_MULTIPROC_DIR", raising=False)
    _patch_run(monkeypatch, _report(True))
    code, payload = _main(capsys)
    assert code == 0 and payload["all_floors_met"] is True


def test_main_exit_1_when_a_floor_is_missed(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    monkeypatch.delenv("PROMETHEUS_MULTIPROC_DIR", raising=False)
    _patch_run(monkeypatch, _report(False))
    code, _ = _main(capsys)
    assert code == 1


@pytest.mark.parametrize(
    ("error", "error_type"),
    [(GoldenPinMismatch(), "GoldenPinMismatch"), (EvalStoreUnavailable("a corpus clinic is missing"), "EvalStoreUnavailable")],
)
def test_main_exit_2_on_pin_or_store(
    monkeypatch: pytest.MonkeyPatch, capsys: Any, error: Exception, error_type: str
) -> None:
    monkeypatch.delenv("PROMETHEUS_MULTIPROC_DIR", raising=False)
    _patch_run(monkeypatch, error)
    code, payload = _main(capsys)
    assert code == 2
    assert payload["status"] == "error" and payload["error_type"] == error_type


@pytest.mark.parametrize(
    "error",
    [EmbedderUnavailable("down"), SearchUnavailable("embedder")],
)
def test_main_exit_3_when_the_embedder_is_unavailable(
    monkeypatch: pytest.MonkeyPatch, capsys: Any, error: Exception
) -> None:
    monkeypatch.delenv("PROMETHEUS_MULTIPROC_DIR", raising=False)
    _patch_run(monkeypatch, error)
    code, payload = _main(capsys)
    assert code == 3 and payload["status"] == "error"


def test_main_exit_2_when_the_search_database_is_unavailable(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    monkeypatch.delenv("PROMETHEUS_MULTIPROC_DIR", raising=False)
    _patch_run(monkeypatch, SearchUnavailable("database"))
    code, payload = _main(capsys)
    assert code == 2 and payload["reason"] == "database"


def test_main_refuses_when_the_multiprocess_dir_is_set(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    monkeypatch.setenv("PROMETHEUS_MULTIPROC_DIR", "/tmp/should-not-be-touched")
    called: list[bool] = []

    async def fake_run(args: Any) -> dict[str, Any]:
        called.append(True)
        return _report(True)

    monkeypatch.setattr(live, "run", fake_run)
    code, payload = _main(capsys)
    assert code == 2
    assert payload["error_type"] == "MultiprocessMetricsDirSet"
    assert called == []


def test_running_the_file_with_the_multiprocess_dir_set_writes_nothing(tmp_path: Path) -> None:
    env = {**os.environ, "PROMETHEUS_MULTIPROC_DIR": str(tmp_path)}
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--embedder", "hash"],
        capture_output=True,
        text=True,
        env=env,
        cwd=REPO_ROOT,
        check=False,
    )
    assert done.returncode == 2
    assert json.loads(done.stdout.strip().splitlines()[-1])["error_type"] == "MultiprocessMetricsDirSet"
    assert list(tmp_path.iterdir()) == []


# --- read-only engine and module shape ------------------------------------------------------


def test_the_engine_is_built_read_only_with_no_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    real = live.create_async_engine

    def recorder(url: str, **kwargs: Any) -> Any:
        captured["url"] = url
        captured["kwargs"] = kwargs
        return real(url, **kwargs)

    monkeypatch.setattr(live, "create_async_engine", recorder)
    engine, factory = live.build_read_only_session_factory("postgresql+asyncpg://u:p@localhost:5432/db")
    assert captured["kwargs"]["connect_args"] == {"server_settings": {"default_transaction_read_only": "on"}}
    assert captured["kwargs"]["poolclass"].__name__ == "NullPool"
    assert callable(factory)
    asyncio.run(engine.dispose())


def test_the_module_imports_nothing_from_scripts_or_tests() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    for line in source.splitlines():
        stripped = line.strip()
        assert not stripped.startswith(("from scripts", "import scripts", "from tests", "import tests")), line
    assert "__file__" not in source  # it is piped through stdin into the container


def test_the_report_keys_are_exactly_the_documented_set() -> None:
    queries = load_golden().queries
    scored = asyncio.run(live.score_live(queries, _fake_search(_ranks([1])), CLINIC_IDS, FLOORS))
    full = live.assemble_report(
        scored,
        embedder="hash",
        search_mode="ann",
        ef_search=40,
        golden_version=0,
        active_chunks=123,
    )
    assert set(full) == REPORT_KEYS
    assert full["mode"] == "live" and full["active_chunks"] == 123
    assert full["measured_at"].endswith("+00:00")
