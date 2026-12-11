"""Tests for scripts/generate_service_secrets.py (plan 04-03, T-04-17).

The script writes one client secret per service for Identity's service-token
mint. `--only-missing` adds the new `knowledge` client on a machine that already
has the other three without rotating them (research Pitfall 7).
"""

from __future__ import annotations

import importlib.util
import stat
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "generate_service_secrets.py"
CLIENTS = ("scheduling", "visit", "billing", "knowledge")
EXISTING = CLIENTS[:3]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("generate_service_secrets", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def script() -> ModuleType:
    return _load()


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def _seed_existing(out: Path) -> dict[str, tuple[bytes, int]]:
    """The three pre-Phase-4 secrets, with a deliberately unusual mode on one."""
    out.mkdir(mode=0o700)
    state: dict[str, tuple[bytes, int]] = {}
    for index, name in enumerate(EXISTING):
        path = out / f"{name}.secret"
        path.write_text(f"existing-secret-{name}")
        path.chmod(0o640 if index == 1 else 0o600)
        state[name] = (path.read_bytes(), _mode(path))
    return state


def test_default_run_writes_four_secrets_mode_0600_in_a_0700_directory(
    script: ModuleType, tmp_path: Path
) -> None:
    out = tmp_path / "clients"

    assert script.main(["--output-dir", str(out)]) == 0

    assert _mode(out) == 0o700
    assert sorted(p.name for p in out.iterdir()) == sorted(f"{c}.secret" for c in CLIENTS)
    for name in CLIENTS:
        assert _mode(out / f"{name}.secret") == 0o600, name
        assert len((out / f"{name}.secret").read_text()) >= 32


def test_default_run_refuses_when_any_file_exists_and_names_only_missing(
    script: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "clients"
    before = _seed_existing(out)

    assert script.main(["--output-dir", str(out)]) == 1

    assert not (out / "knowledge.secret").exists()
    for name, (content, mode) in before.items():
        assert (out / f"{name}.secret").read_bytes() == content
        assert _mode(out / f"{name}.secret") == mode
    assert "--only-missing" in capsys.readouterr().err


def test_only_missing_adds_knowledge_and_leaves_existing_files_identical(
    script: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "clients"
    before = _seed_existing(out)

    assert script.main(["--output-dir", str(out), "--only-missing"]) == 0

    for name, (content, mode) in before.items():
        assert (out / f"{name}.secret").read_bytes() == content, name
        assert _mode(out / f"{name}.secret") == mode, name
    assert (out / "knowledge.secret").is_file()
    assert _mode(out / "knowledge.secret") == 0o600
    printed = capsys.readouterr().out
    assert "Kept existing" in printed
    assert "knowledge.secret" in printed


def test_only_missing_is_a_no_op_when_everything_exists(
    script: ModuleType, tmp_path: Path
) -> None:
    out = tmp_path / "clients"
    assert script.main(["--output-dir", str(out)]) == 0
    before = {name: (out / f"{name}.secret").read_bytes() for name in CLIENTS}

    assert script.main(["--output-dir", str(out), "--only-missing"]) == 0

    assert {name: (out / f"{name}.secret").read_bytes() for name in CLIENTS} == before


def test_force_rewrites_all_four_files(script: ModuleType, tmp_path: Path) -> None:
    out = tmp_path / "clients"
    assert script.main(["--output-dir", str(out)]) == 0
    before = {name: (out / f"{name}.secret").read_bytes() for name in CLIENTS}

    assert script.main(["--output-dir", str(out), "--force"]) == 0

    for name in CLIENTS:
        assert (out / f"{name}.secret").read_bytes() != before[name], name
        assert _mode(out / f"{name}.secret") == 0o600, name


def test_only_missing_with_force_is_a_usage_error(script: ModuleType, tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as excinfo:
        script.main(["--output-dir", str(tmp_path / "clients"), "--only-missing", "--force"])

    assert excinfo.value.code == 2


@pytest.mark.parametrize("extra", [[], ["--only-missing"], ["--force"]])
def test_no_run_prints_a_secret_value(
    script: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    extra: list[str],
) -> None:
    out = tmp_path / "clients"
    _seed_existing(out)

    script.main(["--output-dir", str(out), *extra])

    captured = capsys.readouterr()
    text = captured.out + captured.err
    for name in CLIENTS:
        path = out / f"{name}.secret"
        if path.exists():
            assert path.read_text().strip() not in text, name
