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


# ---- plan 09-05 Task 2: header, rollback, other operations, honesty and safety

FIRST_HEADINGS = ("Purpose", "Objectives", "Scope")
ROLLBACK_HEADING = "## Roll back"
OTHER_HEADING = "## Other operations"
DEVIATION_HEADING = "## Known deviation from ROADMAP Phase 9 criterion 2"
LIMITS_HEADING = "## Evidence and limits"
RETENTION_HEADER = "| Source kind | Retired generations kept |"
SCRIPT_PATH = re.compile(r"scripts/[A-Za-z0-9_.-]+")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_NEGATION = re.compile(r"\b(?:not|no|never|neither|without|cannot|nor)\b", re.IGNORECASE)


def retired_keep() -> dict[str, int]:
    """`RETIRED_KEEP` read from generations.py with `ast`, so the check imports nothing."""
    for node in ast.walk(ast.parse(GENERATIONS.read_text(encoding="utf-8"))):
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "RETIRED_KEEP":
            return ast.literal_eval(node.value)
    raise AssertionError("RETIRED_KEEP is not declared in generations.py")


def maintenance_flags_by_command() -> dict[str, set[str]]:
    tree = ast.parse(MAINTENANCE.read_text(encoding="utf-8"))
    variables: dict[str, str] = {}
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Attribute)
            and node.value.func.attr == "add_parser"
            and node.value.args
            and isinstance(node.value.args[0], ast.Constant)
        ):
            variables[node.targets[0].id] = str(node.value.args[0].value)
    flags: dict[str, set[str]] = {name: set() for name in variables.values()}
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "add_argument"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id in variables
        ):
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and arg.value.startswith("--"):
                    flags[variables[node.func.value.id]].add(arg.value)
    return flags


def schedule_ids() -> set[str]:
    """`{id_prefix}-{DRAIN_SCHEDULE}` and `{id_prefix}-{FULL_SCHEDULE}` as schedules.py forms them."""
    tree = ast.parse(SCHEDULES.read_text(encoding="utf-8"))
    names: dict[str, str] = {}
    prefix = ""
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id in {
            "DRAIN_SCHEDULE",
            "FULL_SCHEDULE",
        }:
            names[node.targets[0].id] = ast.literal_eval(node.value)
        if isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef) and node.name == "ensure_schedules":
            for arg, default in zip(node.args.kwonlyargs, node.args.kw_defaults, strict=True):
                if arg.arg == "id_prefix" and default is not None:
                    prefix = ast.literal_eval(default)
    assert prefix and len(names) == 2, "could not read the Schedule id parts from schedules.py"
    return {f"{prefix}-{names['DRAIN_SCHEDULE']}", f"{prefix}-{names['FULL_SCHEDULE']}"}


def numbered_headings(text: str) -> list[str]:
    return re.findall(r"^## (.+?)\s*$", text, re.MULTILINE)


# ---- header

def test_the_first_three_headings_are_purpose_objectives_scope() -> None:
    assert tuple(numbered_headings(runbook())[:3]) == FIRST_HEADINGS


def test_scope_lists_the_four_functions_and_the_services_and_database() -> None:
    scope = section(runbook(), "## Scope")
    for name in ("HR", "Admin", "Finance", "IT & Cyber Security"):
        assert name in scope, f"Scope does not list {name}"
    for name in ("knowledge", "knowledge-worker", "knowledge-consumer", "embedder", "knowledge_db"):
        assert f"`{name}`" in scope, f"Scope does not name {name}"
    assert re.search(r"only IT & Cyber Security has steps", re.sub(r"\s+", " ", scope), re.IGNORECASE)


def test_the_runbook_is_a_draft_and_not_an_approved_sop() -> None:
    text = runbook()
    assert re.search(r"draft engineering runbook", text, re.IGNORECASE)
    for sentence in sentences(text):
        if re.search(r"\bapproved\b", sentence, re.IGNORECASE) and re.search(r"\bSOP\b", sentence):
            assert _NEGATION.search(sentence), f"a sentence calls the runbook an approved SOP: {sentence}"


# ---- maintenance, scripts, Schedules

def test_the_runbook_names_the_maintenance_module_and_every_subcommand_it_names_exists() -> None:
    assert "services.knowledge.maintenance" in runbook()
    parsers = add_parser_names(MAINTENANCE)
    named = set(re.findall(r"\b[a-z]+-[a-z]+-catalog\b", runbook()))
    assert {"restore-purged-catalog", "archive-retired-catalog"} <= named
    for token in sorted(named):
        assert token in parsers, f"the runbook names the subcommand {token}; maintenance.py has no such add_parser"


def test_every_flag_on_a_maintenance_subcommand_line_belongs_to_that_subcommand() -> None:
    by_command = maintenance_flags_by_command()
    assert set(by_command) == add_parser_names(MAINTENANCE)
    checked = 0
    for line in runbook().splitlines():
        in_line = [name for name in by_command if name in line]
        if not in_line:
            continue
        allowed = set().union(*(by_command[name] for name in in_line))
        for flag in _FLAG.findall(line):
            checked += 1
            assert flag in allowed, f"{flag} is named next to {in_line}; maintenance.py gives them no such argument"
    assert checked >= 1


def test_every_flag_on_a_replay_dlq_or_pg_backup_line_exists_in_that_tool() -> None:
    replay, backup = add_argument_flags(REPLAY_DLQ), script_flags(PG_BACKUP)
    assert {"--group", "--apply", "--event-id", "--error-type"} <= replay
    assert "--logical" in backup
    seen = {"replay": 0, "backup": 0}
    for line in runbook().splitlines():
        if "replay_dlq" in line:
            for flag in _FLAG.findall(line):
                seen["replay"] += 1
                assert flag in replay, f"{flag} is named next to replay_dlq.py; it has no such argument"
        if "pg_backup.sh" in line:
            for flag in _FLAG.findall(line):
                seen["backup"] += 1
                assert flag in backup, f"{flag} is named next to pg_backup.sh; the script does not define it"
    assert seen["replay"] >= 1 and seen["backup"] >= 1, seen


def test_every_scripts_path_the_runbook_names_is_a_file() -> None:
    named = set(SCRIPT_PATH.findall(runbook()))
    assert {"scripts/pg_backup.sh", "scripts/replay_dlq.py"} <= named
    for path in sorted(named):
        assert (REPO_ROOT / path).is_file(), f"the runbook names {path}; no such file"


def test_every_schedule_id_the_runbook_names_is_the_id_schedules_py_forms() -> None:
    expected = schedule_ids()
    named = set(re.findall(r"knowledge-catalog-sync-[a-z]+", runbook()))
    assert named == expected, f"the runbook names {sorted(named)}; schedules.py forms {sorted(expected)}"


def test_the_retention_table_equals_retired_keep() -> None:
    text = runbook()
    assert RETENTION_HEADER in text, "the runbook has no retention table"
    rows: dict[str, int] = {}
    for line in text[text.index(RETENTION_HEADER) :].splitlines()[2:]:
        match = re.fullmatch(r"\|\s*`?([a-z]+)`?\s*\|\s*(\d+)\s*\|", line.strip())
        if not match:
            break
        rows[match.group(1)] = int(match.group(2))
    assert rows == retired_keep(), f"the runbook table {rows} differs from RETIRED_KEEP {retired_keep()}"
    assert "RETIRED_KEEP" in text


# ---- honesty

def test_the_runbook_says_it_was_not_rehearsed_and_no_tool_re_activates() -> None:
    text = runbook()
    assert re.search(r"not rehearsed", text, re.IGNORECASE)
    assert any(re.search(r"\bno tool\b[^.]*re-activat", s, re.IGNORECASE) for s in sentences(text))
    assert any("unverified" in s.lower() and "knowledge_db" in s for s in sentences(text))
    assert any("dry run" in s.lower() and "restore-purged-catalog" in s for s in sentences(text))
    assert "OD-9-1" in text


def test_the_roll_back_section_says_what_rolls_back_and_what_does_not() -> None:
    text = re.sub(r"\s+", " ", section(runbook(), ROLLBACK_HEADING))
    for needle in ("test_kill_recovery", "revert", "re-ingest", "RETIRED_KEEP", "catalog-only", "unverified"):
        assert needle in text, f"the roll back section does not mention {needle}"


def test_the_known_deviation_section_has_its_required_phrases() -> None:
    text = re.sub(r"\s+", " ", section(runbook(), DEVIATION_HEADING).lower())
    for needle in (
        "rolls back to the previous generation",
        "revert",
        "re-ingest",
        "failed",
        "no tool",
        "not rehearsed",
        "od-9-1",
        "owner",
    ):
        assert needle in text, f"the known deviation section does not contain {needle!r}"


def test_the_evidence_and_limits_section_closes_the_runbook() -> None:
    text = runbook()
    assert numbered_headings(text)[-1] == LIMITS_HEADING.removeprefix("## ")
    assert re.search(r"not rehearsed", re.sub(r"\s+", " ", section(text, LIMITS_HEADING)), re.IGNORECASE)


# ---- safety guards on destructive steps

def test_every_down_v_line_says_never() -> None:
    lines = [line for line in runbook().splitlines() if "down -v" in line]
    assert lines, "the runbook never warns about the volume-removing command"
    for line in lines:
        assert re.search(r"\bnever\b", line, re.IGNORECASE), f"a line names down -v without never: {line}"


def test_every_apply_line_names_a_dry_run_an_archive_or_a_filter() -> None:
    for line in runbook().splitlines():
        if "--apply" in line:
            assert re.search(r"dry run|--archive|--event-id|--error-type", line, re.IGNORECASE), (
                f"a line names --apply without a dry run, an archive or a filter: {line}"
            )


def test_the_guard_checks_bite() -> None:
    assert re.search(r"\bnever\b", "Never run docker compose down -v.", re.IGNORECASE)
    assert not re.search(r"\bnever\b", "Run docker compose down -v to reset.", re.IGNORECASE)
    assert not re.search(r"dry run|--archive|--event-id|--error-type", "Run replay_dlq.py --apply now.", re.IGNORECASE)


def test_the_stack_cautions_are_present() -> None:
    text = runbook()
    assert "bookworm" in text and re.search(r"never[^.\n]*bookworm", text, re.IGNORECASE)
    assert "outside the repository" in text


# ---- document-wide honesty checks

def test_no_wire_level_exactly_once_claim() -> None:
    assert exactly_once_claims(runbook()) == []


def test_no_stale_phase_3_claim() -> None:
    flat = re.sub(r"\s+", " ", runbook().lower())
    for claim in STALE_CLAIMS:
        assert not re.search(claim, flat), f"the runbook still claims {claim!r}"


def test_every_topic_the_runbook_names_is_real() -> None:
    from libs.events.catalog import AGGREGATE_TOPICS, DLQ_TOPICS

    real = set(AGGREGATE_TOPICS.values()) | set(DLQ_TOPICS.values())
    for token in sorted(_topic_like_names(runbook())):
        assert token in real, f"the runbook names {token}, which is not a topic or DLQ in the catalog"


def test_no_compliance_claim_without_a_negation() -> None:
    assert compliance_claims(runbook()) == []


def test_no_email_pem_header_or_placeholder_password() -> None:
    text = runbook()
    assert not _EMAIL.search(text), "the runbook carries an email address"
    assert "-----BEGIN" not in text
    assert not re.search(r"password\s*[:=]\s*\S+", text, re.IGNORECASE)
    assert "changeme" not in text.lower()
    assert not re.search(r"\b(?:secret|token|api[_-]?key)\s*[:=]\s*\S+", text, re.IGNORECASE)
