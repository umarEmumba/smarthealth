"""Unit tests for the Phase 4 baseline tooling (plan 04-01).

Covers scripts/db_integrity_snapshot.py (compare), scripts/docker_stats_snapshot.py
(parse_size, parse_stats, d08_projection) and scripts/compare_test_outcomes.py
(sections, new_failures, main). Pure functions only: no Docker, no database.
"""

from __future__ import annotations

import copy
import importlib.util
import json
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


snap = _load("db_integrity_snapshot")
stats_mod = _load("docker_stats_snapshot")
cmp_mod = _load("compare_test_outcomes")


def _base() -> dict[str, Any]:
    return {
        "captured_at": "2026-12-07T00:00:00+00:00",
        "server_version": "15.19",
        "databases": {
            "db": {"tables": {"public.t": 5, "public.u": 0}, "extensions": {"plpgsql": "1.0"}},
            "other": {"tables": {}, "extensions": {"plpgsql": "1.0"}},
        },
        "roles": ["alice", "bob"],
        "replication_slots": [{"slot_name": "dbz_a", "active": "f", "wal_status": "lost"}],
        "connectors": {"unreachable": "not-running"},
    }


# ---------------------------------------------------------------- compare


def test_identical_snapshots_are_intact() -> None:
    assert snap.compare(_base(), copy.deepcopy(_base())) == []


def test_changed_count_names_the_table() -> None:
    after = _base()
    after["databases"]["db"]["tables"]["public.t"] = 4
    diffs = snap.compare(_base(), after)
    assert len(diffs) == 1
    assert "db.public.t" in diffs[0]


def test_undeclared_new_database_fails() -> None:
    after = _base()
    after["databases"]["knowledge_db"] = {"tables": {}, "extensions": {}}
    assert any("knowledge_db" in d for d in snap.compare(_base(), after))


def test_declared_new_database_present_passes() -> None:
    after = _base()
    after["databases"]["knowledge_db"] = {"tables": {}, "extensions": {"vector": "0.8.7"}}
    assert snap.compare(_base(), after, expect_new_dbs=["knowledge_db"]) == []


def test_declared_new_database_missing_fails() -> None:
    diffs = snap.compare(_base(), _base(), expect_new_dbs=["knowledge_db"])
    assert any("knowledge_db" in d for d in diffs)


def test_dropped_database_fails() -> None:
    after = _base()
    del after["databases"]["other"]
    assert any("other" in d for d in snap.compare(_base(), after))


def test_minor_version_change_passes(capsys: pytest.CaptureFixture[str]) -> None:
    before, after = _base(), _base()
    before["server_version"], after["server_version"] = "15.19", "15.20"
    assert snap.compare(before, after) == []
    assert "minor version" in capsys.readouterr().out


def test_major_version_change_fails() -> None:
    before, after = _base(), _base()
    before["server_version"], after["server_version"] = "15.19", "16.1"
    assert any("major version" in d for d in snap.compare(before, after))


def test_slot_wal_status_change_fails() -> None:
    after = _base()
    after["replication_slots"][0]["wal_status"] = "reserved"
    assert any("replication slots differ" in d for d in snap.compare(_base(), after))


def test_lost_slot_equal_to_baseline_is_intact() -> None:
    # The baseline slot is already `lost`; equality is the criterion, not "reserved".
    assert snap.compare(_base(), _base()) == []


def test_same_unreachable_token_compares_equal() -> None:
    before, after = _base(), _base()
    before["connectors"] = {"unreachable": "not-running"}
    after["connectors"] = {"unreachable": "not-running"}
    assert snap.compare(before, after) == []


def test_different_unreachable_token_differs() -> None:
    after = _base()
    after["connectors"] = {"unreachable": "request-failed"}
    assert any("connector states differ" in d for d in snap.compare(_base(), after))


def test_cdc_only_ignores_counts_but_catches_connector_state() -> None:
    before, after = _base(), _base()
    before["connectors"] = {"c": {"connector": "RUNNING", "tasks": ["RUNNING"]}}
    after["connectors"] = {"c": {"connector": "RUNNING", "tasks": ["RUNNING"]}}
    after["databases"]["db"]["tables"]["public.t"] = 999
    assert snap.compare(before, after, cdc_only=True) == []
    after["connectors"]["c"]["tasks"] = ["FAILED"]
    assert any("connector states differ" in d for d in snap.compare(before, after, cdc_only=True))


def test_undeclared_new_role_fails_and_declared_passes() -> None:
    after = _base()
    after["roles"] = ["alice", "bob", "knowledge"]
    assert any("knowledge" in d for d in snap.compare(_base(), after))
    assert snap.compare(_base(), after, expect_new_roles=["knowledge"]) == []


def test_extension_change_fails() -> None:
    after = _base()
    after["databases"]["db"]["extensions"]["vector"] = "0.8.7"
    assert any("extensions changed" in d for d in snap.compare(_base(), after))


def test_diff_main_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text(json.dumps(_base()))
    b.write_text(json.dumps(_base()))
    assert snap.main(["diff", str(a), str(b)]) == 0
    changed = _base()
    changed["databases"]["db"]["tables"]["public.t"] = 1
    b.write_text(json.dumps(changed))
    assert snap.main(["diff", str(a), str(b)]) == 1
    assert "public.t" in capsys.readouterr().out
    assert snap.main(["diff", str(a), str(tmp_path / "missing.json")]) == 2


# ------------------------------------------------------ docker stats / D-08


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("980B", 980),
        ("512KiB", 512 * 1024),
        ("123.4MiB", round(123.4 * 1024**2)),
        ("1.2GiB", round(1.2 * 1024**3)),
        ("12kB", 12_000),
        ("300MB", 300_000_000),
        ("1.5GB", 1_500_000_000),
    ],
)
def test_parse_size_units(text: str, expected: int) -> None:
    assert stats_mod.parse_size(text) == expected


def test_parse_size_rejects_garbage() -> None:
    with pytest.raises(ValueError):
        stats_mod.parse_size("lots")
    with pytest.raises(ValueError):
        stats_mod.parse_size("12XB")


def test_parse_stats_totals_and_percent() -> None:
    lines = [
        json.dumps({"Name": "a", "MemUsage": "100MiB / 7.6GiB", "CPUPerc": "1.50%"}),
        json.dumps({"Name": "b", "MemUsage": "300MiB / 512MiB", "CPUPerc": "0.50%"}),
        "",
    ]
    vm = 8 * 1024**3
    parsed = stats_mod.parse_stats(lines, vm)
    assert parsed["container_count"] == 2
    assert parsed["total_mem_usage_bytes"] == 400 * 1024**2
    assert parsed["vm_mem_total_bytes"] == vm
    assert parsed["percent_of_vm"] == round(400 * 1024**2 / vm * 100, 2)
    assert parsed["total_cpu_percent"] == 2.0
    assert parsed["containers"]["b"]["mem_limit_bytes"] == 512 * 1024**2


@pytest.mark.parametrize(
    ("projected_pct", "outcome"),
    [
        (82.99, "separate-container"),
        (83.0, "separate-container"),
        (83.01, "borderline"),
        (87.0, "borderline"),
        (87.01, "in-process-fallback"),
    ],
)
def test_d08_projection_band_edges(projected_pct: float, outcome: str) -> None:
    vm = 10_000_000
    idle = 4_000_000
    added = int(round(vm * projected_pct / 100)) - idle
    result = stats_mod.d08_projection(
        {"vm_mem_total_bytes": vm, "total_mem_usage_bytes": idle}, {"knowledge": added}
    )
    assert result["projected_pct"] == projected_pct
    assert result["outcome"] == outcome
    assert result["projected_bytes"] == idle + added
    assert result["added_bytes"] == added


def test_d08_constants_are_the_amended_bands() -> None:
    assert stats_mod.D08_SEPARATE_MAX_PCT == 83.0
    assert stats_mod.D08_FALLBACK_ABOVE_PCT == 87.0


def test_d08_main_writes_inputs_and_rule(tmp_path: Path) -> None:
    stats = tmp_path / "s.json"
    stats.write_text(
        json.dumps(
            {
                "vm_mem_total_bytes": 1000,
                "total_mem_usage_bytes": 500,
                "captured_at": "2026-12-07T00:00:00+00:00",
            }
        )
    )
    out = tmp_path / "d08.json"
    assert stats_mod.main(["d08", "--stats", str(stats), "--add", "knowledge=100", "--add", "embedder=50", "--out", str(out)]) == 0
    data = json.loads(out.read_text())
    assert data["added_limits"] == {"knowledge": 100, "embedder": 50}
    assert data["projected_pct"] == 65.0
    assert data["outcome"] == "separate-container"
    assert data["rule"].startswith("rule: D-08 as amended")
    assert data["snapshot_captured_at"] == "2026-12-07T00:00:00+00:00"
    assert stats_mod.main(["d08", "--stats", str(stats), "--add", "bad", "--out", str(out)]) == 1


# ------------------------------------------------------ compare_test_outcomes

BASELINE = """\
# section non-e2e: pytest tests/ -m "not e2e"
FAILED tests/a.py::test_one - boom
ERROR tests/b.py::test_two
SUMMARY non-e2e: 2 failed, 100 passed in 10.00s
# section e2e: pytest tests/e2e
FAILED tests/e2e/test_x.py::test_gateway - nope
SUMMARY e2e: 1 failed, 5 passed in 2.00s
"""


def test_sections_splits_on_headers() -> None:
    parsed = cmp_mod.sections(BASELINE)
    assert set(parsed) == {"non-e2e", "e2e"}
    assert "tests/e2e/test_x.py" in parsed["e2e"]
    assert "tests/e2e/test_x.py" not in parsed["non-e2e"]


def test_failed_ids_collects_failed_and_error() -> None:
    assert cmp_mod.failed_ids(BASELINE) == {
        "tests/a.py::test_one",
        "tests/b.py::test_two",
        "tests/e2e/test_x.py::test_gateway",
    }


def test_new_failures_with_overlap_returns_only_new() -> None:
    current = BASELINE.replace(
        "SUMMARY non-e2e", "FAILED tests/c.py::test_new - x\nSUMMARY non-e2e"
    )
    assert cmp_mod.new_failures(BASELINE, current) == ["tests/c.py::test_new"]
    assert cmp_mod.new_failures(BASELINE, BASELINE) == []


def _files(tmp_path: Path, current: str) -> tuple[str, str]:
    base = tmp_path / "base.txt"
    cur = tmp_path / "cur.txt"
    base.write_text(BASELINE)
    cur.write_text(current)
    return str(base), str(cur)


def test_main_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cmp_mod.main(list(_files(tmp_path, BASELINE))) == 0
    worse = BASELINE.replace("SUMMARY e2e", "FAILED tests/e2e/test_y.py::t - x\nSUMMARY e2e")
    assert cmp_mod.main(list(_files(tmp_path, worse))) == 1
    assert "tests/e2e/test_y.py::t" in capsys.readouterr().out


def test_missing_section_is_incomplete(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    only_non_e2e = BASELINE.split("# section e2e:")[0]
    assert cmp_mod.main(list(_files(tmp_path, only_non_e2e))) == 2
    assert "missing section e2e" in capsys.readouterr().out


def test_missing_summary_is_incomplete(tmp_path: Path) -> None:
    broken = BASELINE.replace("SUMMARY e2e: 1 failed, 5 passed in 2.00s\n", "")
    assert cmp_mod.main(list(_files(tmp_path, broken))) == 2


def test_no_tests_ran_is_incomplete(tmp_path: Path) -> None:
    empty = BASELINE.replace("SUMMARY e2e: 1 failed, 5 passed in 2.00s", "SUMMARY e2e: no tests ran in 0.01s")
    assert cmp_mod.main(list(_files(tmp_path, empty))) == 2
