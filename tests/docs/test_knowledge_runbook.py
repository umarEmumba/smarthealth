"""The knowledge runbook names only things that exist (plan 09-05, KDOC-02).

`docs/knowledge-runbook.md` explains how to re-embed the corpus after an embedding model change and how
to roll back. An operator will run what it says against the stack that holds the index, so every
command, flag, module, setting, Compose build argument, script, Schedule id and retention value it
names is tied to the code here, and the destructive steps keep their guard words. The tests read files
and parse source with `ast`; nothing is imported from the knowledge service, nothing touches a
database, and nothing is run.

Whether the runbook was rehearsed is not something a test can show: it was not (OD-9-1, owner decision
of 2026-12-14), and the runbook says so; one test pins that sentence.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import yaml

from tests.docs.test_part_b_docs import compliance_claims, sentences
from tests.docs.test_phase3_docs import (
    COMPOSE,
    STALE_CLAIMS,
    _topic_like_names,
    backticked,
    exactly_once_claims,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNBOOK = REPO_ROOT / "docs" / "knowledge-runbook.md"
KNOWLEDGE = REPO_ROOT / "services" / "knowledge"
INGEST_CLI = KNOWLEDGE / "ingest_cli.py"
MAINTENANCE = KNOWLEDGE / "maintenance.py"
SCHEDULES = KNOWLEDGE / "schedules.py"
GENERATIONS = KNOWLEDGE / "repository" / "generations.py"
MODELS = KNOWLEDGE / "repository" / "models.py"
KNOWLEDGE_CONFIG = KNOWLEDGE / "config.py"
EMBEDDER_CONFIG = REPO_ROOT / "services" / "embedder" / "config.py"
PG_BACKUP = REPO_ROOT / "scripts" / "pg_backup.sh"
REPLAY_DLQ = REPO_ROOT / "scripts" / "replay_dlq.py"

REEMBED_HEADING = "## Re-embed after a model change"
BUILD_ARGS = ("MODEL_NAME", "MODEL_REPO", "MODEL_REVISION", "MODEL_FILES")
_FLAG = re.compile(r"(?<![\w-])(--[a-z][a-z-]+)")


def runbook() -> str:
    assert RUNBOOK.is_file(), "docs/knowledge-runbook.md does not exist"
    return RUNBOOK.read_text(encoding="utf-8")


def section(text: str, heading: str) -> str:
    """`heading` to the next `## ` heading (or the end of the file)."""
    match = re.search(rf"^{re.escape(heading)}\s*$", text, re.MULTILINE)
    assert match, f"the runbook has no section {heading!r}"
    following = re.search(r"^## ", text[match.end() :], re.MULTILINE)
    return text[match.start() : match.end() + (following.start() if following else len(text))]


def add_argument_flags(path: Path) -> set[str]:
    """Option strings of every `add_argument(...)` call in `path`, read with `ast` (no import)."""
    flags: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add_argument":
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and arg.value.startswith("--"):
                    flags.add(arg.value)
    return flags


def add_parser_names(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add_parser":
            if node.args and isinstance(node.args[0], ast.Constant):
                names.add(str(node.args[0].value))
    return names


def script_flags(path: Path) -> set[str]:
    return set(_FLAG.findall(path.read_text(encoding="utf-8")))


def validation_aliases() -> set[str]:
    aliases: set[str] = set()
    for path in (KNOWLEDGE_CONFIG, EMBEDDER_CONFIG):
        aliases.update(re.findall(r'validation_alias="([A-Z0-9_]+)"', path.read_text(encoding="utf-8")))
    return aliases


def embedder_build_args() -> set[str]:
    services = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]
    return set(services["embedder"]["build"]["args"])


def vector_dimension() -> int:
    found = re.findall(r"Vector\((\d+)\)", MODELS.read_text(encoding="utf-8"))
    assert len(set(found)) == 1, f"models.py declares several Vector dimensions: {found}"
    return int(found[0])


# ---- re-embed section: what it names exists


def test_the_runbook_and_its_reembed_section_exist() -> None:
    assert REEMBED_HEADING in runbook()
    assert runbook().lstrip().startswith("# Knowledge service runbook")


def test_every_services_knowledge_module_the_runbook_names_is_a_file() -> None:
    named = set(re.findall(r"python -m services\.knowledge\.([a-z_]+)", runbook()))
    assert {"ingest_cli"} <= named, f"expected ingest_cli, found {sorted(named)}"
    for module in sorted(named):
        assert (KNOWLEDGE / f"{module}.py").is_file(), f"the runbook names services.knowledge.{module}; no such file"


def test_every_flag_on_an_ingest_cli_line_has_an_add_argument_call() -> None:
    allowed = add_argument_flags(INGEST_CLI)
    assert {"--document", "--catalog-only", "--catalog", "--include-image-only"} <= allowed
    checked = 0
    for line in runbook().splitlines():
        if "ingest_cli" not in line:
            continue
        for flag in _FLAG.findall(line):
            checked += 1
            assert flag in allowed, f"the runbook gives ingest_cli the flag {flag}; ingest_cli.py has no such argument"
    assert checked >= 1, "no ingest_cli line carries a flag, so nothing was checked"


def test_every_ingest_cli_flag_named_anywhere_is_a_real_flag() -> None:
    """A flag named in prose next to the word ingest_cli's own flags, e.g. `--catalog-only`."""
    known = (
        add_argument_flags(INGEST_CLI)
        | add_argument_flags(MAINTENANCE)
        | add_argument_flags(REPLAY_DLQ)
        | script_flags(PG_BACKUP)
    )
    for flag in sorted(set(_FLAG.findall(runbook()))):
        assert flag in known, f"the runbook names the flag {flag}, which no command it documents accepts"


def test_every_setting_the_runbook_names_is_a_validation_alias() -> None:
    aliases = validation_aliases()
    tokens = {t for t in backticked(runbook()) if re.fullmatch(r"(?:KNOWLEDGE|EMBEDDER)_[A-Z0-9_]+", t)}
    assert "KNOWLEDGE_EMBEDDING_MODEL" in tokens
    for token in sorted(tokens):
        assert token in aliases, f"the runbook names {token}; it is not a validation_alias in a config file"


def test_every_build_arg_the_runbook_names_is_under_the_embedder_build_args() -> None:
    declared = embedder_build_args()
    assert set(BUILD_ARGS) <= declared
    tokens = {t for t in backticked(runbook()) if re.fullmatch(r"MODEL_[A-Z]+", t)}
    assert set(BUILD_ARGS) <= tokens, "the runbook must name all four embedder build arguments"
    for token in sorted(tokens):
        assert token in declared, f"the runbook names the build argument {token}; Compose does not set it for the embedder"


# ---- re-embed section: what it claims


def test_the_reembed_section_states_the_mixed_vector_window() -> None:
    assert "mixed" in section(runbook(), REEMBED_HEADING).lower()


def test_the_time_estimate_is_labelled_derived_and_not_measured() -> None:
    text = section(runbook(), REEMBED_HEADING)
    flagged = [s for s in sentences(text) if "696" in s]
    assert flagged, "the re-embed section does not give the 696 s estimate"
    for sentence in flagged:
        assert "derived" in sentence.lower() and "not measured" in sentence.lower(), sentence


def test_the_stated_vector_dimension_equals_the_model_dimension() -> None:
    text = runbook()
    stated = set(re.findall(r"vector\((\d+)\)", text))
    assert stated == {str(vector_dimension())}, f"the runbook states {stated}; models.py declares {vector_dimension()}"
    assert "one-way" in section(text, REEMBED_HEADING).lower()


def test_the_knowledge_api_must_carry_the_same_model_as_the_worker() -> None:
    text = section(runbook(), REEMBED_HEADING)
    assert "expected_model" in text
    assert "knowledge-worker" in text
    assert "consumer" in text and "never calls the embedder" in text


def test_the_reembed_section_cites_the_hash_test_that_backs_its_claim() -> None:
    assert "tests/knowledge/chunking/test_model_change_hash.py" in section(runbook(), REEMBED_HEADING)
    assert (REPO_ROOT / "tests/knowledge/chunking/test_model_change_hash.py").is_file()
