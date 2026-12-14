"""The Part B PRD maps every v2.0 requirement to code and tests, and this gate parses that table (plan 09-01).

`docs/part-b-prd.md` carries one table under `## Feature traceability`. This module parses the
table itself, so there is no second copy of the map in the test (the v1.0 gate kept a dict here).

What the gate proves, and nothing more:

* the ids in the table are exactly the 26 requirement ids of the `## v2.0 Requirements` section of
  `.planning/REQUIREMENTS.md` (or of `.planning/milestones/v2.0-REQUIREMENTS.md` once archived);
  RET-09 and RET-10 are bold ids under "Future Requirements" and are not part of the set;
* every mapped path is a plain repo-relative path, exists, and a test file defines a test function;
* offline and live-stack tests are not mixed, and no code path sits under `tests/`.

It does NOT prove that any mapped test passes. Whether they pass is the job of the suites
themselves, and the full regression was not run in Phase 9 (OD-9-4). This module never edits or
ticks anything in `.planning/REQUIREMENTS.md` (OD-9-5): the verifier and the owner own that file.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
PRD = REPO_ROOT / "docs" / "part-b-prd.md"
REQUIREMENTS = REPO_ROOT / ".planning" / "REQUIREMENTS.md"
REQUIREMENTS_ARCHIVE = REPO_ROOT / ".planning" / "milestones" / "v2.0-REQUIREMENTS.md"

V2_HEADING = "## v2.0 Requirements"
FUTURE_HEADING = "## Future Requirements"
TRACE_HEADING = "## Feature traceability"
TABLE_HEADER = "| ID | Status | Code | Tests (offline) | Tests (live stack) |"
REAL_MODEL_GATE = "tests/knowledge/relevance/test_real_model_bar.py"
EXISTENCE_SENTENCE = (
    "The traceability gate checks that each mapped path exists and that each test file "
    "defines tests; it does not prove that any test passes."
)

# The v1.0 gate's rule, reused verbatim: a test file defines at least one test function.
TEST_FUNCTION = re.compile(r"^\s*(async\s+)?def test_", re.MULTILINE)
ROW = re.compile(r"^\|\s*(?P<id>[A-Z]+-\d{2})\s*\|(?P<rest>.*)\|\s*$", re.MULTILINE)
TOKEN = re.compile(r"`([^`]*)`")
NONE_CELL = re.compile(r"none(?: \([^`|]*\))?")
PLAIN_PATH = re.compile(r"[A-Za-z0-9_./-]+")
PLAIN_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


# --------------------------------------------------------------------------- helpers


def requirements_text() -> str:
    """REQUIREMENTS.md while it holds the v2.0 section, else the archived copy."""
    for path in (REQUIREMENTS, REQUIREMENTS_ARCHIVE):
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            if V2_HEADING in text:
                return text
    raise AssertionError(f"no requirements file holds {V2_HEADING!r}: {REQUIREMENTS}, {REQUIREMENTS_ARCHIVE}")


def parse_v2_ids(text: str) -> set[str]:
    """Bold ids between the v2.0 heading and the Future heading (excludes RET-09 and RET-10)."""
    section = text.split(V2_HEADING, 1)[1].split(FUTURE_HEADING, 1)[0]
    return set(re.findall(r"\*\*([A-Z]+-\d{2})\*\*", section))


def trace_section(prd_text: str) -> str:
    assert TRACE_HEADING in prd_text, f"the PRD has no {TRACE_HEADING!r} section"
    section = prd_text.split(TRACE_HEADING, 1)[1]
    return re.split(r"^## ", section, maxsplit=1, flags=re.MULTILINE)[0]


@dataclass(frozen=True)
class Row:
    id: str
    cells: tuple[str, ...]


def parse_table(section: str) -> list[Row]:
    return [Row(m["id"], tuple(c.strip() for c in m["rest"].split("|"))) for m in ROW.finditer(section)]


def cell_tokens(cell: str) -> tuple[list[str], list[str]]:
    """Backticked tokens of a cell, and the problems with its shape.

    A cell is backticked paths separated by commas, or the word none optionally followed by a short
    parenthesised reason with no backticks.
    """
    cell = cell.strip()
    if NONE_CELL.fullmatch(cell):
        return [], []
    tokens = TOKEN.findall(cell)
    errors: list[str] = []
    if not tokens:
        errors.append("the cell holds no backticked path and is not 'none'")
    leftover = TOKEN.sub("", cell).replace(",", "").strip()
    if leftover:
        errors.append(f"text outside backticks: {leftover!r}")
    return tokens, errors


def validate_token(token: str) -> list[str]:
    """Problems with one `path` or `path::test_name` token (empty list when it is sound)."""
    path, _, node = token.partition("::")
    if not path or not PLAIN_PATH.fullmatch(path):
        return [f"{token!r}: not a plain repo-relative path (no spaces, parentheses or annotation)"]
    if path.startswith("/"):
        return [f"{token!r}: absolute path"]
    if any(part in ("..", ".") for part in path.split("/")):
        return [f"{token!r}: parent-relative or dot path"]
    if "::" in token and not PLAIN_NAME.fullmatch(node):
        return [f"{token!r}: the part after '::' is not a test function name"]
    full = REPO_ROOT / path
    if not full.is_file():
        return [f"{token!r}: {path} does not exist"]
    if node and not re.search(rf"^\s*(async\s+)?def {re.escape(node)}\b", full.read_text(encoding="utf-8"), re.MULTILINE):
        return [f"{token!r}: {path} defines no function {node}"]
    return []


def token_path(token: str) -> str:
    return token.partition("::")[0]


def defines_tests(path: str) -> bool:
    return bool(TEST_FUNCTION.search((REPO_ROOT / path).read_text(encoding="utf-8")))


def is_live(path: str) -> bool:
    return path.startswith("tests/e2e/") or path == REAL_MODEL_GATE


def validate_row(row: Row) -> list[str]:
    """Every problem with one table row; an empty list means the row is sound."""
    if len(row.cells) != 4:
        return [f"{row.id}: expected 4 cells (Status, Code, Tests offline, Tests live), found {len(row.cells)}"]
    status, code_cell, offline_cell, live_cell = row.cells
    errors: list[str] = []
    if not status or "`" in status:
        errors.append(f"{row.id}: the status cell is empty or holds backticks")

    cells: dict[str, list[str]] = {}
    for name, cell in (("Code", code_cell), ("Tests (offline)", offline_cell), ("Tests (live stack)", live_cell)):
        tokens, shape = cell_tokens(cell)
        errors.extend(f"{row.id} {name}: {problem}" for problem in shape)
        for token in tokens:
            errors.extend(f"{row.id} {name}: {problem}" for problem in validate_token(token))
        cells[name] = tokens

    if not cells["Code"]:
        errors.append(f"{row.id}: no code path")
    for token in cells["Code"]:
        if token_path(token).startswith("tests/"):
            errors.append(f"{row.id} Code: {token!r} is under tests/")
    if not cells["Tests (offline)"] and not cells["Tests (live stack)"]:
        errors.append(f"{row.id}: no test path")
    for token in cells["Tests (offline)"]:
        path = token_path(token)
        if is_live(path):
            errors.append(f"{row.id} Tests (offline): {token!r} needs the live stack")
        elif not path.startswith("tests/"):
            errors.append(f"{row.id} Tests (offline): {token!r} is not under tests/")
    for token in cells["Tests (live stack)"]:
        if not is_live(token_path(token)):
            errors.append(f"{row.id} Tests (live stack): {token!r} is neither under tests/e2e/ nor the real-model gate")
    for token in cells["Tests (offline)"] + cells["Tests (live stack)"]:
        path = token_path(token)
        if (REPO_ROOT / path).is_file() and not defines_tests(path):
            errors.append(f"{row.id}: {path} defines no test function")
    return errors


def prd_text() -> str:
    assert PRD.is_file(), f"{PRD} does not exist"
    return PRD.read_text(encoding="utf-8")


def prd_rows() -> list[Row]:
    return parse_table(trace_section(prd_text()))


# --------------------------------------------------------------------------- the id set


def test_the_v2_id_parser_returns_26_ids_and_excludes_the_future_ones() -> None:
    ids = parse_v2_ids(requirements_text())
    assert len(ids) == 26
    assert "RET-09" not in ids and "RET-10" not in ids
    assert {"KNW-01", "RET-08", "KDOC-03"} <= ids


def test_the_v2_id_parser_ignores_ids_under_future_requirements() -> None:
    text = f"{V2_HEADING}\n- [x] **AAA-01**: one\n- [ ] **AAA-02**: two\n\n{FUTURE_HEADING}\n- **AAA-03**: later\n"
    assert parse_v2_ids(text) == {"AAA-01", "AAA-02"}


def test_the_prd_table_has_the_exact_header_and_exactly_the_v2_ids() -> None:
    text = prd_text()
    assert TABLE_HEADER in trace_section(text), f"the PRD table header must be exactly {TABLE_HEADER!r}"
    rows = prd_rows()
    ids = [row.id for row in rows]
    assert len(ids) == len(set(ids)), f"duplicate ids in the table: {sorted(i for i in ids if ids.count(i) > 1)}"
    assert len(rows) == 26, f"the gate parsed {len(rows)} rows, expected 26"
    expected = parse_v2_ids(requirements_text())
    assert set(ids) == expected, (
        f"missing from the PRD: {sorted(expected - set(ids))}; extra in the PRD: {sorted(set(ids) - expected)}"
    )


# --------------------------------------------------------------------------- the paths


def test_every_prd_row_is_sound() -> None:
    problems: list[str] = []
    for row in prd_rows():
        problems.extend(validate_row(row))
    assert not problems, "\n".join(problems)


def test_the_prd_says_the_gate_proves_existence_and_not_pass_or_fail() -> None:
    flat = re.sub(r"\s+", " ", prd_text())
    assert EXISTENCE_SENTENCE in flat


# Rows whose status must carry a caveat and never read as a plain Complete (T-09-01).
CAVEATS = {
    "KNW-05": "no worse than baseline",
    "FRESH-01": "human_needed",
    "FRESH-02": "Debezium",
    "RET-06": "not met",
    "RET-08": "one live run",
    "KOBS-01": "not run",
    "KOBS-02": "owner checked",
    "KDOC-01": "not yet verified",
    "KDOC-02": "not yet verified",
    "KDOC-03": "not yet verified",
}


def test_caveated_requirements_are_never_a_plain_complete() -> None:
    status = {row.id: row.cells[0] for row in prd_rows()}
    for req_id, needle in CAVEATS.items():
        assert status[req_id].strip().lower() != "complete", f"{req_id} reads as a plain Complete"
        assert needle in status[req_id], f"{req_id}: the status cell must say {needle!r}, found {status[req_id]!r}"


def test_the_live_stack_rows_use_the_agreed_artifacts() -> None:
    rows = {row.id: row for row in prd_rows()}
    assert REAL_MODEL_GATE in rows["RET-04"].cells[3]
    assert (
        "tests/e2e/test_knowledge_ingest.py::test_staff_and_public_users_get_cited_correctly_scoped_answers_through_the_gateway"
        in rows["RET-08"].cells[3]
    )
    assert rows["RET-08"].cells[2].startswith("none")


# --------------------------------------------------------------------------- the gate bites


def _row(code: str, offline: str, live: str = "none", status: str = "Complete") -> Row:
    return Row("TST-01", (status, code, offline, live))


GOOD_CODE = "`services/knowledge/scope.py`"
GOOD_TEST = "`tests/knowledge/test_scope.py`"


def test_the_helpers_accept_a_sound_synthetic_row() -> None:
    assert validate_row(_row(GOOD_CODE, GOOD_TEST)) == []
    assert validate_row(_row(GOOD_CODE, "none (reason)", "`tests/e2e/test_knowledge_ingest.py`")) == []
    assert validate_row(_row(GOOD_CODE, GOOD_TEST, f"`{REAL_MODEL_GATE}`")) == []


def test_the_helpers_reject_every_kind_of_bad_token() -> None:
    """The same helpers the real table goes through must refuse bad input, or the gate passes vacuously."""
    bad_rows = {
        "a missing path": _row(GOOD_CODE, "`tests/knowledge/test_no_such_file_zz.py`"),
        "a parent-relative path": _row("`../outside.py`", GOOD_TEST),
        "an annotated token": _row(GOOD_CODE, "`tests/knowledge/test_scope.py (the scope matrix)`"),
        "an absolute path": _row("`/etc/passwd`", GOOD_TEST),
        "text outside backticks": _row(GOOD_CODE, "`tests/knowledge/test_scope.py` (and more)"),
        "a node id naming a missing function": _row(GOOD_CODE, "`tests/knowledge/test_scope.py::test_no_such_function_zz`"),
        "a test cell file with no test function": _row(GOOD_CODE, "`services/knowledge/scope.py`"),
        "a code path under tests/": _row("`tests/knowledge/test_scope.py`", GOOD_TEST),
        "no code path": _row("none", GOOD_TEST),
        "no test path": _row(GOOD_CODE, "none"),
        "a live-stack test in the offline cell": _row(GOOD_CODE, "`tests/e2e/test_knowledge_ingest.py`"),
        "an offline test in the live cell": _row(GOOD_CODE, "none", GOOD_TEST),
        "the wrong number of cells": Row("TST-01", ("Complete", GOOD_CODE, GOOD_TEST)),
    }
    for label, row in bad_rows.items():
        assert validate_row(row), f"the gate accepted {label}"


def test_the_table_parser_finds_rows_only_in_the_traceability_section() -> None:
    text = (
        "## Functional requirements\n| KNW-01 | not in the trace |\n\n"
        f"{TRACE_HEADING}\n{TABLE_HEADER}\n|----|\n| KNW-02 | Complete | `a.py` | `tests/b.py` | none |\n\n## Next\n| KNW-03 | x |\n"
    )
    assert [row.id for row in parse_table(trace_section(text))] == ["KNW-02"]
