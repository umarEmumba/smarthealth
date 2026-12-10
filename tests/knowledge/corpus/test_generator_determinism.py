"""Corpus generator determinism and committed pins (Phase 5, 05-01, ING-01, D-07, A5).

Two subprocess runs of scripts/generate_corpus.py with different PYTHONHASHSEED and TZ must
produce byte-identical files (equal SHA-256 per path, manifests included). The test never
skips: if reportlab is missing the subprocess fails and so does the test.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

from services.knowledge.corpus.manifest import load_manifest, read_verified_bytes

REPO_ROOT = Path(__file__).resolve().parents[3]
GENERATOR = REPO_ROOT / "scripts" / "generate_corpus.py"
COMMITTED_CORPUS = REPO_ROOT / "data" / "corpus"


def _run_generator(out: Path, *, hash_seed: str, tz: str) -> None:
    env = {**os.environ, "PYTHONHASHSEED": hash_seed, "TZ": tz}
    result = subprocess.run(
        [sys.executable, str(GENERATOR), "--out", str(out)],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, result.stderr[-2000:]


def _digests(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_two_processes_with_different_hash_seed_and_timezone_write_identical_bytes(tmp_path: Path) -> None:
    first, second = tmp_path / "first", tmp_path / "second"
    _run_generator(first, hash_seed="1", tz="UTC")
    _run_generator(second, hash_seed="2", tz="Asia/Karachi")
    digests_first, digests_second = _digests(first), _digests(second)
    assert "manifest.json" in digests_first
    assert any(name.endswith(".pdf") for name in digests_first)
    assert digests_first == digests_second


def test_the_check_mode_reports_no_difference_against_a_fresh_run(tmp_path: Path) -> None:
    _run_generator(tmp_path, hash_seed="3", tz="UTC")
    result = subprocess.run(
        [sys.executable, str(GENERATOR), "--check", "--out", str(tmp_path)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_the_check_mode_exits_one_when_a_file_differs(tmp_path: Path) -> None:
    _run_generator(tmp_path, hash_seed="4", tz="UTC")
    victim = next(tmp_path.glob("*.pdf"))
    victim.write_bytes(victim.read_bytes() + b"\n%tampered")
    result = subprocess.run(
        [sys.executable, str(GENERATOR), "--check", "--out", str(tmp_path)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 1
    assert victim.name in result.stdout


def test_invalid_arguments_exit_two() -> None:
    result = subprocess.run(
        [sys.executable, str(GENERATOR), "--seed", "not-a-number"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 2


def test_committed_pins_match_committed_bytes() -> None:
    manifest = load_manifest(COMMITTED_CORPUS)
    assert manifest.documents, "the committed manifest lists no document"
    for entry in manifest.documents:
        assert read_verified_bytes(COMMITTED_CORPUS, entry)


@pytest.mark.parametrize("name", ["network-faq.pdf"])
def test_the_pdf_carries_invariant_dates_and_no_wall_clock_timestamp(name: str) -> None:
    data = (COMMITTED_CORPUS / name).read_bytes()
    assert data.count(b"CreationDate (D:20000101000000") == 1
