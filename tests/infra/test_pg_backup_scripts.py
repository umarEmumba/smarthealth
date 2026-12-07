"""Tests for scripts/pg_backup.sh and scripts/pg_restore_volume.sh (plan 04-01, D-01, D-05).

Static checks read the script text. Behaviour checks run the scripts with a fake
`docker` executable first on PATH: it appends its argv to a log file and answers
`inspect` with the value of FAKE_PG_RUNNING, so the real volume is never touched.
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BACKUP = ROOT / "scripts" / "pg_backup.sh"
RESTORE = ROOT / "scripts" / "pg_restore_volume.sh"

FAKE_DOCKER = """#!/usr/bin/env bash
echo "$*" >> "$FAKE_DOCKER_LOG"
case "$1" in
  inspect) echo "${FAKE_PG_RUNNING:-false}"; exit 0 ;;
  volume) exit 0 ;;
  run)
    case "$*" in
      *"--entrypoint du"*) echo "1000 /v"; exit 0 ;;
    esac
    # Emulate `tar -czpf /b/NAME`: create NAME in the host directory mounted at /b.
    host=""; name=""; prev=""
    for a in "$@"; do
      case "$a" in *:/b|*:/b:ro) host="${a%%:/b*}" ;; esac
      [ "$prev" = "-czpf" ] && name="${a#/b/}"
      prev="$a"
    done
    if [ -n "$host" ] && [ -n "$name" ]; then : > "$host/$name"; fi
    exit 0 ;;
  exec)
    case "$*" in
      *pg_dumpall*) echo "-- globals"; exit 0 ;;
      *pg_dump*) echo "PGDMP-fake"; exit 0 ;;
      *pg_restore*)
        cat > /dev/null
        # A real archive always lists a header; FAKE_PG_EMPTY_DB=1 models a database
        # with no objects (header only), FAKE_PG_BAD_ARCHIVE=1 an unreadable archive.
        [ "${FAKE_PG_BAD_ARCHIVE:-0}" = "1" ] && exit 1
        echo "; Archive created at 2026-01-01 00:00:00 UTC"
        [ "${FAKE_PG_EMPTY_DB:-0}" = "1" ] || echo "1; 2615 2200 SCHEMA - public x"
        exit 0 ;;
      *psql*) printf 'alpha_db\\nbeta_db\\n'; exit 0 ;;
    esac ;;
esac
exit 0
"""


@pytest.fixture
def fake(tmp_path: Path) -> dict[str, object]:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    docker = bindir / "docker"
    docker.write_text(FAKE_DOCKER)
    docker.chmod(0o755)
    log = tmp_path / "docker.log"
    log.write_text("")
    return {"bindir": bindir, "log": log}


def _run(
    script: Path, args: list[str], fake: dict[str, object], *, running: str = "false"
) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PATH"] = f"{fake['bindir']}{os.pathsep}{env['PATH']}"
    env["FAKE_DOCKER_LOG"] = str(fake["log"])
    env["FAKE_PG_RUNNING"] = running
    return subprocess.run(
        ["bash", str(script), *args], capture_output=True, text=True, env=env, check=False
    )


def _docker_calls(fake: dict[str, object]) -> list[str]:
    return [ln for ln in Path(str(fake["log"])).read_text().splitlines() if ln]


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


# ------------------------------------------------------------------ static


@pytest.mark.parametrize("script", [BACKUP, RESTORE], ids=["backup", "restore"])
def test_static_header_and_safety(script: Path) -> None:
    text = script.read_text()
    lines = text.splitlines()
    assert lines[0] == "#!/usr/bin/env bash"
    assert "set -euo pipefail" in lines
    assert "umask 077" in lines
    code = [ln for ln in lines if not ln.lstrip().startswith("#")]
    for ln in code:
        assert not re.search(r"\bset\s+-\w*x", ln), ln
        assert not re.search(r"\bdocker\s+volume\s+(rm|prune)\b", ln), ln
        assert not re.search(r"\bdocker\s+(compose\s+)?(down|rm)\b.*(-v\b|--volumes)", ln), ln
        assert not re.search(r"\bdown\b.*--volumes|\bdown\s+-v\b", ln), ln


def test_backup_uses_dump_tools_and_read_only_mount() -> None:
    text = BACKUP.read_text()
    assert "pg_dump" in text and "--globals-only" in text
    assert '"$PG_VOLUME":/v:ro' in text
    assert 'POSTGRES_USER' in text


def test_restore_has_dry_run_marker() -> None:
    assert "DRY RUN" in RESTORE.read_text()


# --------------------------------------------------------------- pg_backup


def test_backup_refuses_destination_inside_repository(fake: dict[str, object]) -> None:
    result = _run(BACKUP, ["--logical", str(ROOT / "backup-should-not-exist")], fake)
    assert result.returncode != 0
    assert "outside the repository" in result.stderr
    assert _docker_calls(fake) == []
    assert not (ROOT / "backup-should-not-exist").exists()


def test_backup_check_refuses_repository_destination(fake: dict[str, object]) -> None:
    result = _run(BACKUP, ["--check", "--dest", str(ROOT / "scripts")], fake)
    assert result.returncode == 2
    assert _docker_calls(fake) == []


def test_backup_cold_refuses_while_postgres_runs(
    fake: dict[str, object], tmp_path: Path
) -> None:
    dest = tmp_path / "cold"
    result = _run(BACKUP, ["--cold", str(dest)], fake, running="true")
    assert result.returncode == 3
    assert "postgres must be stopped" in result.stderr
    assert not dest.exists()
    assert not any(c.startswith("run ") for c in _docker_calls(fake))


def test_backup_cold_mounts_volume_read_only(fake: dict[str, object], tmp_path: Path) -> None:
    dest = tmp_path / "cold"
    result = _run(BACKUP, ["--cold", str(dest)], fake, running="false")
    assert result.returncode == 0, result.stderr
    runs = [c for c in _docker_calls(fake) if c.startswith("run ")]
    assert len(runs) == 1
    assert "smarthealth_postgres_data:/v:ro" in runs[0]
    assert _mode(dest) == 0o700


def test_backup_logical_modes(fake: dict[str, object], tmp_path: Path) -> None:
    dest = tmp_path / "backups" / "logical"
    result = _run(BACKUP, ["--logical", str(dest)], fake)
    assert result.returncode == 0, result.stderr
    assert _mode(dest) == 0o700
    for name in ("alpha_db.dump", "beta_db.dump", "globals.sql", "SHA256SUMS"):
        assert (dest / name).is_file(), name
        assert _mode(dest / name) == 0o600, name
    assert "alpha_db.dump" in (dest / "SHA256SUMS").read_text()
    # File contents are never printed.
    assert "PGDMP-fake" not in result.stdout
    assert "-- globals" not in result.stdout


def test_backup_logical_accepts_a_database_with_no_objects(
    fake: dict[str, object], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The legacy `smarthealth` database holds no tables: its archive lists only a header."""
    monkeypatch.setenv("FAKE_PG_EMPTY_DB", "1")
    dest = tmp_path / "backups" / "logical"
    result = _run(BACKUP, ["--logical", str(dest)], fake)
    assert result.returncode == 0, result.stderr
    assert "0 entries" in result.stdout


def test_backup_logical_rejects_an_unreadable_archive(
    fake: dict[str, object], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_PG_BAD_ARCHIVE", "1")
    result = _run(BACKUP, ["--logical", str(tmp_path / "backups" / "logical")], fake)
    assert result.returncode == 1
    assert "unreadable" in result.stderr


def test_backup_check_is_read_only(fake: dict[str, object], tmp_path: Path) -> None:
    dest = tmp_path / "not-created"
    result = _run(BACKUP, ["--check", "--dest", str(dest)], fake)
    assert result.returncode == 0, result.stderr
    assert "volume smarthealth_postgres_data size: 1000 bytes" in result.stdout
    assert "free space" in result.stdout
    assert not dest.exists()


# --------------------------------------------------------- pg_restore_volume


def test_restore_default_is_dry_run_with_no_docker_call(fake: dict[str, object]) -> None:
    result = _run(RESTORE, [], fake)
    assert result.returncode == 0
    assert "DRY RUN" in result.stdout
    assert _docker_calls(fake) == []


def test_restore_apply_without_confirmation_refuses(
    fake: dict[str, object], tmp_path: Path
) -> None:
    tarball = tmp_path / "pgdata.tgz"
    tarball.write_text("x")
    result = _run(RESTORE, ["--apply", "--from", str(tarball)], fake)
    assert result.returncode != 0
    assert _docker_calls(fake) == []


def test_restore_apply_with_wrong_confirmation_refuses(
    fake: dict[str, object], tmp_path: Path
) -> None:
    tarball = tmp_path / "pgdata.tgz"
    tarball.write_text("x")
    result = _run(
        RESTORE, ["--apply", "--from", str(tarball), "--confirm-volume", "some_other_volume"], fake
    )
    assert result.returncode == 2
    assert _docker_calls(fake) == []


def test_restore_apply_refuses_while_postgres_runs(
    fake: dict[str, object], tmp_path: Path
) -> None:
    tarball = tmp_path / "pgdata.tgz"
    tarball.write_text("x")
    result = _run(
        RESTORE,
        ["--apply", "--from", str(tarball), "--confirm-volume", "smarthealth_postgres_data"],
        fake,
        running="true",
    )
    assert result.returncode == 3
    assert not any(c.startswith("run ") for c in _docker_calls(fake))


def test_restore_apply_saves_current_contents_then_restores(
    fake: dict[str, object], tmp_path: Path
) -> None:
    tarball = tmp_path / "pgdata.tgz"
    tarball.write_text("x")
    result = _run(
        RESTORE,
        ["--apply", "--from", str(tarball), "--confirm-volume", "smarthealth_postgres_data"],
        fake,
    )
    assert result.returncode == 0, result.stderr
    runs = [c for c in _docker_calls(fake) if c.startswith("run ")]
    assert len(runs) == 2
    assert "pre-restore-" in runs[0] and ":/v:ro" in runs[0]  # save first, read-only
    assert "find /v -mindepth 1 -delete" in runs[1]
    assert not any("volume rm" in c or "volume create" in c for c in _docker_calls(fake))
