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

import json
import re
from dataclasses import dataclass
from pathlib import Path

import pytest

from libs.events.catalog import AGGREGATE_TOPICS, DLQ_TOPICS, EVENT_CATALOG
from tests.docs.test_phase3_docs import (
    ALLOWED_CAPS,
    STALE_CLAIMS,
    _setting_tokens,
    _topic_like_names,
    backticked,
    exactly_once_claims,
    source_corpus,
)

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
    "KDOC-01": "verified 2026-12-14",
    "KDOC-02": "accepted as a documented deviation",
    "KDOC-03": "verified 2026-12-14",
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


# =========================================================================== the PRD body (Task 2)
#
# The sections above the traceability table state what was built, what was measured and what was
# missed. Each guard below ties a sentence or a number to the file that owns it, so the PRD cannot
# drift from `docs/knowledge-nfr.md`, the ROADMAP or the Phase 3 document rules.

NFR_PAGE = REPO_ROOT / "docs" / "knowledge-nfr.md"
NFR_REGISTRY = REPO_ROOT / "loadtest" / "knowledge_nfr.json"
PART_B_SOURCE = REPO_ROOT / "docs" / "smarthealth_part_b.md"
ROADMAP = REPO_ROOT / ".planning" / "ROADMAP.md"
ROADMAP_ARCHIVE = REPO_ROOT / ".planning" / "milestones" / "v2.0-ROADMAP.md"

SECTIONS = [
    "Summary",
    "AI use cases",
    "Functional requirements",
    "Non-functional requirements",
    "Delivery milestones",
    "Part B decisions",
    "Feature traceability",
    "Limits of this document",
]

# Identical wording in the PRD, the decision record, architecture.md section 11 and the dashboard
# (plan 09-07 tests that all four agree).
CANONICAL_DECISIONS = [
    "PB-1 pgvector as the vector store",
    "PB-2 Local embedding model",
    "PB-3 Own retrieval code with a LangChain adapter",
    "PB-4 Temporal over Celery for ingestion and sync",
    "PB-5 Separate memory-capped embedder",
    "PB-6 De-identification and the appointment interpretation",
    "PB-7 Availability as templates",
    "PB-8 SQL-level authorization",
    "PB-9 Sync-plus-event freshness",
]


def flat_text(text: str | None = None) -> str:
    return re.sub(r"\s+", " ", text if text is not None else prd_text())


def sentences(text: str) -> list[str]:
    """Sentences and table rows: split on sentence ends and on line breaks."""
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n", text) if s.strip()]


def section(name: str, text: str | None = None) -> str:
    """The body of the `## <name>` section (the heading may carry a parenthesised suffix)."""
    body = text if text is not None else prd_text()
    match = re.search(rf"^## {re.escape(name)}(?: \([^)\n]*\))?\s*$", body, re.MULTILINE)
    assert match, f"the PRD has no '## {name}' section"
    rest = body[match.end() :]
    return re.split(r"^## ", rest, maxsplit=1, flags=re.MULTILINE)[0]


def test_the_prd_sections_are_present_and_in_order() -> None:
    headings = re.findall(r"^## (.+?)\s*$", prd_text(), re.MULTILINE)
    assert [re.sub(r"\s*\(.*\)$", "", h) for h in headings] == SECTIONS


# --------------------------------------------------------------------------- AI use cases


USE_CASES = {
    "Content / Data Preparation Workflow": "built in week 4",
    "Contextual Patient Q&A": "not built",
    "Engagement & Recommendation Support": "not built",
    "Report & Summary Generation": "not built",
    "Smooth Real-Time Interactions": "not built",
}


def test_the_five_ai_use_cases_each_carry_a_built_or_not_built_status() -> None:
    body = section("AI use cases")
    rows = {
        cells[0].strip("* "): cells
        for line in body.splitlines()
        if line.startswith("|") and not set(line) <= set("|- ")
        for cells in [[c.strip() for c in line.strip().strip("|").split("|")]]
        if len(cells) == 4
    }
    source = PART_B_SOURCE.read_text(encoding="utf-8")
    for use_case, needle in USE_CASES.items():
        matching = [cells for name, cells in rows.items() if use_case.lower() in name.lower()]
        assert len(matching) == 1, f"the use case {use_case!r} must appear in one row"
        _, heading, status, requirements = matching[0]
        assert needle in status.lower(), f"{use_case}: status {status!r} must say {needle!r}"
        assert heading in source, f"{use_case}: source heading {heading!r} is not in docs/smarthealth_part_b.md"
        assert requirements, f"{use_case}: the requirements cell is empty"
    qa = next(cells for name, cells in rows.items() if "Contextual Patient Q&A" in name)
    assert "LangChain adapter" in qa[2] and "Week 5" in qa[2]


# --------------------------------------------------------------------------- non-functional requirements


MEASURED_VERDICT = re.compile(r"^\*\*Measured \d{4}-\d{2}-\d{2}, (met|not met)\*\*")
DECIMAL = re.compile(r"\d+\.\d+")


def _rows_by_id(body: str, prefix: str) -> dict[str, list[str]]:
    rows: dict[str, list[str]] = {}
    for line in body.splitlines():
        match = re.match(rf"^\|\s*({prefix}-\d{{2}})\s*\|", line)
        if match:
            rows[match.group(1)] = [c.strip() for c in line.strip().strip("|").split("|")]
    return rows


def _nfr_page_rows() -> dict[str, list[str]]:
    return _rows_by_id(NFR_PAGE.read_text(encoding="utf-8"), "KNFR")


def test_each_nfr_row_has_the_verdict_of_the_nfr_page_and_only_its_numbers() -> None:
    registry_ids = sorted(json.loads(NFR_REGISTRY.read_text(encoding="utf-8"))["nfr_ids"])
    prd_rows_by_id = _rows_by_id(section("Non-functional requirements"), "KNFR")
    page_rows = _nfr_page_rows()
    assert sorted(prd_rows_by_id) == registry_ids
    for knfr_id in registry_ids:
        cells = prd_rows_by_id[knfr_id]
        assert len(cells) == 5, f"{knfr_id}: expected KNFR id, Requirement, Target, Measured, Verdict"
        page_status = MEASURED_VERDICT.match(page_rows[knfr_id][4])
        assert page_status, f"{knfr_id}: the NFR page status cell is not a dated verdict"
        verdict = cells[4].strip("* ")
        assert verdict in ("met", "not met"), f"{knfr_id}: verdict {cells[4]!r} must be 'met' or 'not met'"
        assert verdict == page_status.group(1), f"{knfr_id}: PRD says {verdict!r}, docs/knowledge-nfr.md says {page_status.group(1)!r}"
        page_row = " | ".join(page_rows[knfr_id])
        for number in DECIMAL.findall(" | ".join(cells)):
            assert number in page_row, f"{knfr_id}: the number {number} is not in the same row of docs/knowledge-nfr.md"


def test_the_known_nfr_verdicts() -> None:
    verdicts = {k: v[4].strip("* ") for k, v in _rows_by_id(section("Non-functional requirements"), "KNFR").items()}
    assert verdicts == {"KNFR-01": "met", "KNFR-02": "not met", "KNFR-03": "met", "KNFR-04": "not met"}


NFR_MET_CLAIM = re.compile(r"KNFR-0[24][^.]{0,40}\bmet\b")


def met_claims_without_negation(text: str) -> list[str]:
    return [m.group(0) for m in NFR_MET_CLAIM.finditer(flat_text(text)) if "not" not in m.group(0).lower()]


def test_no_sentence_says_knfr_02_or_knfr_04_is_met() -> None:
    assert met_claims_without_negation(prd_text()) == []


def test_the_met_claim_checker_bites() -> None:
    assert met_claims_without_negation("KNFR-02 is met on the live index.")
    assert met_claims_without_negation("KNFR-04 | Freshness delay | met")
    assert not met_claims_without_negation("KNFR-04 is not met on the cadence rule.")
    assert not met_claims_without_negation("KNFR-01 and KNFR-03 are met.")


def test_the_prd_names_the_single_source_of_the_nfr_numbers_and_the_host() -> None:
    body = flat_text(section("Non-functional requirements"))
    assert "loadtest/knowledge_nfr.json" in body
    assert "one developer host" in body


# --------------------------------------------------------------------------- honesty sentences


def _sentence_with(*needles: str) -> str | None:
    for sentence in sentences(prd_text()):
        low = sentence.lower()
        if all(n.lower() in low for n in needles):
            return sentence
    return None


def test_the_prd_states_what_was_not_run_and_what_is_unverified() -> None:
    assert _sentence_with("D-15", "not run", "OD-9-4"), "the D-15 full regression sentence is missing"
    assert "drills were not run" in flat_text().lower()
    assert _sentence_with("Debezium", "unverified"), "the Debezium leg must be called unverified in one sentence"
    assert _sentence_with("Phase 7", "human_needed"), "Phase 7 must be stated as human_needed"


def test_the_prd_states_the_pending_acceptances_and_the_unproven_cause() -> None:
    text = flat_text()
    assert "OD-7-2" in text and "pending owner acceptance" in text
    assert _sentence_with("KNFR-02", "unproven") or _sentence_with("cause", "unproven")
    assert "test_deactivated_clinic_leaves_search" in text
    assert "ISO/IEC 27001:2022 Annex A" in text and "HIPAA" in text


# --------------------------------------------------------------------------- milestones


def _roadmap_dates() -> dict[int, str]:
    for path in (ROADMAP, ROADMAP_ARCHIVE):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        if "## Progress" not in text:
            continue
        rows = re.findall(
            r"^\|\s*(\d+)\.\s[^|]*\|[^|]*\|[^|]*\|[^|]*\|\s*(\d{4}-\d{2}-\d{2})\s*\|\s*$", text, re.MULTILINE
        )
        return {int(phase): date for phase, date in rows}
    raise AssertionError(f"no ROADMAP with a Progress table: {ROADMAP}, {ROADMAP_ARCHIVE}")


def _milestone_rows() -> dict[int, list[str]]:
    rows: dict[int, list[str]] = {}
    for line in section("Delivery milestones").splitlines():
        match = re.match(r"^\|\s*([4-9])\s*\|", line)
        if match:
            rows[int(match.group(1))] = [c.strip() for c in line.strip().strip("|").split("|")]
    return rows


def test_every_part_b_phase_is_in_the_milestones_table_with_the_roadmap_date() -> None:
    rows = _milestone_rows()
    assert sorted(rows) == [4, 5, 6, 7, 8, 9]
    dates = _roadmap_dates()
    assert dates, "the ROADMAP Progress table has no dated phase"
    for phase, cells in rows.items():
        assert len(cells) == 5, f"Phase {phase}: expected Phase, Scope, Requirements, Status, Completed"
        if phase in dates:
            assert dates[phase] in cells[4], f"Phase {phase}: the ROADMAP says {dates[phase]}, the PRD says {cells[4]!r}"
        else:
            assert not re.search(r"\d{4}-\d{2}-\d{2}", cells[4]), f"Phase {phase} has a date the ROADMAP does not"
    assert "human_needed" in rows[7][3] and "complete" not in rows[7][3].lower()
    # Phase 9 closed on 2026-12-14 with an accepted deviation; it never reads as a plain Complete.
    assert rows[9][3].strip().lower() != "complete"
    assert "accepted deviation" in rows[9][3].lower() and "d-15 not run" in rows[9][3].lower()
    assert "in progress" not in rows[9][3].lower()


# --------------------------------------------------------------------------- decisions


def test_the_nine_part_b_decisions_use_the_canonical_titles_and_point_to_the_record() -> None:
    body = flat_text(section("Part B decisions"))
    for title in CANONICAL_DECISIONS:
        assert title in body, f"missing the decision line {title!r}"
    assert len(re.findall(r"PB-\d", body)) >= 9
    assert "docs/knowledge-retrieval-decisions.md" in body
    assert (REPO_ROOT / "docs" / "knowledge-retrieval-decisions.md").is_file()


# --------------------------------------------------------------------------- document-wide rules


def topic_problems(text: str) -> list[str]:
    topics, dlqs = set(AGGREGATE_TOPICS.values()), set(DLQ_TOPICS.values())
    problems = []
    for token in sorted(_topic_like_names(text)):
        if token.startswith("smarthealth.dlq."):
            ok = token in dlqs
        elif token.endswith(".events"):
            ok = token in topics
        else:
            ok = token == "smarthealth.dlx" and "smarthealth.dlx" in source_corpus()
        if not ok:
            problems.append(token)
    return problems


def test_no_wire_level_exactly_once_sentence_and_no_stale_claim() -> None:
    text = prd_text()
    assert exactly_once_claims(text) == []
    assert not re.search(r"exactly[- ]once", text, re.IGNORECASE), "do not use the phrase exactly once in the PRD"
    lowered = flat_text(text.lower())
    for claim in STALE_CLAIMS:
        assert not re.search(claim, lowered), f"the PRD still claims {claim!r}"


def test_every_topic_setting_and_event_type_the_prd_names_exists() -> None:
    text = prd_text()
    assert topic_problems(text) == []
    for token in sorted(_setting_tokens(backticked(text)) - ALLOWED_CAPS):
        assert token.lower() in source_corpus(), f"the PRD names the setting {token!r}; nothing in the code uses it"
    for token in sorted(backticked(text)):
        if re.fullmatch(r"(?:appointment|visit|provider|patient)\.[a-z_]+", token):
            assert token in EVENT_CATALOG, f"the PRD names the event type {token!r}, which is not in the catalog"


STANDARD = re.compile(r"\b(?:HIPAA|ISO(?:/IEC)? ?27001|SOC ?2)\b", re.IGNORECASE)
CLAIM_WORD = re.compile(r"\b(?:compliant|compliance|certified|certification|conforms?|conformant)\b", re.IGNORECASE)
CONTROL_CLAIM = re.compile(r"\bcontrols?\b[^.]{0,40}\b(?:in place|implemented)\b|\b(?:in place|implemented)\b[^.]{0,20}\bcontrols?\b", re.IGNORECASE)
NEGATION = re.compile(r"\b(?:not|never|no|cannot|neither|without|nor)\b", re.IGNORECASE)


def compliance_claims(text: str) -> list[str]:
    offenders = []
    for sentence in sentences(text):
        claims = (STANDARD.search(sentence) and CLAIM_WORD.search(sentence)) or CONTROL_CLAIM.search(sentence)
        if claims and not NEGATION.search(sentence):
            offenders.append(sentence)
    return offenders


def test_no_compliance_or_control_in_place_claim() -> None:
    assert compliance_claims(prd_text()) == []


def test_the_compliance_checker_bites() -> None:
    assert compliance_claims("The platform is HIPAA compliant.")
    assert compliance_claims("Every ISO 27001 control is implemented.")
    assert compliance_claims("The access control is in place.")
    assert not compliance_claims("Design intent only, not assessed against HIPAA or ISO/IEC 27001:2022 Annex A.")


SECRET_PATTERNS = {
    "an email address": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    "a PEM header": re.compile(r"-----BEGIN [A-Z ]+-----"),
    "a placeholder password": re.compile(r"changeme", re.IGNORECASE),
    "an IPv4 address": re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"),
    "an internal hostname": re.compile(r"\b[a-z0-9-]+\.(?:internal|local|corp|lan|emumba\.com)\b", re.IGNORECASE),
}


def test_the_prd_holds_no_secret_email_or_internal_host() -> None:
    text = prd_text()
    for label, pattern in SECRET_PATTERNS.items():
        assert not pattern.search(text), f"the PRD holds {label}: {pattern.search(text).group(0)!r}"  # type: ignore[union-attr]


def test_the_secret_sweep_bites() -> None:
    assert SECRET_PATTERNS["an email address"].search("owner@example.com")
    assert not SECRET_PATTERNS["an email address"].search("hit@3 0.6389, hit@5 0.6944")
    assert SECRET_PATTERNS["an IPv4 address"].search("host 10.0.0.12")
    assert not SECRET_PATTERNS["an IPv4 address"].search("MRR 0.5542")
