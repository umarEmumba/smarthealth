"""D-01 purity guard: Half A imports nothing from the database, Temporal or the embedder (Phase 5, A13).

Half A (corpus, parsing, chunking, records, the patient-shaped detector and the corpus generator
scripts) is pure code that must run, and be tested, with no database, no workflow engine and no
embedder. That independence is what keeps the ROADMAP's split of the phase a one-step fallback.
This test reads each source file with `ast` and fails on any forbidden import root. A positive
control proves the scanner can see a violation, and every scanned location must exist and hold at
least one .py file, so a renamed package cannot pass vacuously.

Not scanned: the Provider export and the catalog client (Half B, 05-10), and
`services/knowledge/golden.py`, which carries its own import check (05-05).
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from tests.knowledge.test_no_patient_client import _absolute_imports

REPO = Path(__file__).resolve().parents[2]
KNOWLEDGE = REPO / "services" / "knowledge"

FORBIDDEN_ROOTS = frozenset({"sqlalchemy", "temporalio", "asyncpg", "pgvector", "httpx"})
FORBIDDEN_MODULES = frozenset(
    {
        "services.knowledge.embedder_client",
        "services.knowledge.repository",
        "services.knowledge.activities",
        "services.knowledge.workflows",
        "services.knowledge.catalog_client",
        "services.knowledge.db",
    }
)

SCANNED: tuple[Path, ...] = (
    KNOWLEDGE / "corpus",
    KNOWLEDGE / "parsing",
    KNOWLEDGE / "chunking",
    KNOWLEDGE / "records",
    KNOWLEDGE / "phi_guard.py",
    REPO / "scripts" / "corpus_content.py",
    REPO / "scripts" / "generate_corpus.py",
)


def python_files(target: Path) -> list[Path]:
    """Every .py file of a package directory, or the file itself."""
    return [target] if target.is_file() else sorted(target.rglob("*.py"))


def forbidden_imports(path: Path) -> list[str]:
    """Forbidden module names imported by one file (absolute and relative-free syntax)."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found = []
    for module in sorted(_absolute_imports(tree)):
        root = module.split(".", 1)[0]
        if root in FORBIDDEN_ROOTS or any(module == m or module.startswith(m + ".") for m in FORBIDDEN_MODULES):
            found.append(module)
    return found


def scan(targets: tuple[Path, ...]) -> list[str]:
    findings: list[str] = []
    for target in targets:
        for path in python_files(target):
            label = path.name if not path.is_relative_to(REPO) else str(path.relative_to(REPO))
            findings.extend(f"{label}: imports {module}" for module in forbidden_imports(path))
    return findings


@pytest.mark.parametrize("target", SCANNED, ids=lambda p: str(p.relative_to(REPO)))
def test_scanned_location_exists_and_holds_python(target: Path) -> None:
    assert target.exists(), f"{target.relative_to(REPO)} is missing, so the guard would pass vacuously"
    assert python_files(target), f"{target.relative_to(REPO)} holds no .py file"


def test_phi_guard_is_in_the_scanned_set() -> None:
    assert KNOWLEDGE / "phi_guard.py" in SCANNED


def test_half_a_imports_no_database_temporal_or_embedder_module() -> None:
    assert scan(SCANNED) == []


def test_scanner_positive_control(tmp_path: Path) -> None:
    package = tmp_path / "fake_half_a"
    package.mkdir()
    (package / "bad.py").write_text(
        "import sqlalchemy\nfrom services.knowledge.embedder_client import X\n", encoding="utf-8"
    )
    (package / "worse.py").write_text(
        "from temporalio import workflow\nimport services.knowledge.repository.models\n", encoding="utf-8"
    )
    (package / "clean.py").write_text('"""Mentions sqlalchemy only here."""\nimport json\n', encoding="utf-8")

    found = scan((package,))
    assert any("bad.py: imports sqlalchemy" in f for f in found)
    assert any("bad.py: imports services.knowledge.embedder_client" in f for f in found)
    assert any("worse.py: imports temporalio" in f for f in found)
    assert any("services.knowledge.repository.models" in f for f in found)
    assert not any("clean.py" in f for f in found)
