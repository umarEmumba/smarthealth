"""The Part B decision record is complete and honest (plan 09-04, KDOC-01).

`docs/knowledge-retrieval-decisions.md` is one record for Part B. This module keeps it structurally
complete and keeps it from claiming more than the evidence shows:

* the title names Part B and Phases 4 to 9, and a "Part B stack decisions (PB-1 to PB-9)" section
  comes before "## 1. Decisions summary";
* each of the nine named choices has the same nine labelled fields, every repo path it cites exists,
  and the tradeoffs a reviewer will challenge are written next to their decision;
* the Phase 9 part records who decided what: OD-9-2, OD-9-3, OD-9-5 and the guard design read accepted by
  the owner on 2026-12-14, while OD-7-2 to OD-7-8 and the P8.6 items stay pending and are not rewritten as accepted;
* the stale "human dashboard check pending" wording is gone from the record and the NFR page, which
  cite the owner resolution recorded in 08-VERIFICATION instead;
* no wire-level exactly-once sentence, no stale Phase 3 claim, no compliance claim without a negation,
  and no new email address.

Whether the code behaves as the record says is the job of the suites that test the code. The Phase 3
helpers are imported, not copied; `tests/docs/test_phase3_docs.py` is not edited by this plan.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.docs.test_phase3_docs import STALE_CLAIMS, exactly_once_claims

REPO_ROOT = Path(__file__).resolve().parents[2]
RECORD = REPO_ROOT / "docs" / "knowledge-retrieval-decisions.md"
NFR_PAGE = REPO_ROOT / "docs" / "knowledge-nfr.md"

PB_SECTION_HEADING = "## Part B stack decisions (PB-1 to PB-9)"
SUMMARY_HEADING = "## 1. Decisions summary"

PB_HEADINGS = (
    "PB-1 pgvector as the vector store",
    "PB-2 Local embedding model",
    "PB-3 Own retrieval code with a LangChain adapter",
    "PB-4 Temporal over Celery for ingestion and sync",
    "PB-5 Separate memory-capped embedder",
    "PB-6 De-identification and the appointment interpretation",
    "PB-7 Availability as templates",
    "PB-8 SQL-level authorization",
    "PB-9 Sync-plus-event freshness",
)

FIELDS = (
    "Decision",
    "Defined stack",
    "Alternatives considered",
    "Why this",
    "Assumptions",
    "Tradeoffs and costs",
    "Evidence",
    "Decided by",
    "Open or unverified",
)

# Tradeoff needles that must sit inside the named entry (case-insensitive).
ENTRY_NEEDLES = {
    "PB-2": ("256", "bge-small", "mixed"),
    "PB-5": ("fallback",),
    "PB-7": ("slot",),
    "PB-8": ("clinic-unbound",),
    "PB-9": ("keep-0", "delta activation", "no event"),
}

_REPO_PATH = re.compile(r"^(?:services|libs|scripts|tests|infra|data|docs|loadtest)/[\w./-]+$")
_BACKTICKED = re.compile(r"`([^`\n]+)`")


def record_text() -> str:
    return RECORD.read_text(encoding="utf-8")


def pb_section() -> str:
    text = record_text()
    start = text.index(PB_SECTION_HEADING)
    end = text.index("\n## ", start + len(PB_SECTION_HEADING))
    return text[start:end]


def pb_entry(heading: str) -> str:
    section = pb_section()
    marker = f"\n### {heading}\n"
    assert marker in section, f"missing entry heading: ### {heading}"
    start = section.index(marker) + len(marker)
    rest = section[start:]
    match = re.search(r"\n#{2,3} ", rest)
    return rest[: match.start()] if match else rest


def field_text(entry: str, label: str) -> str:
    """Text of one bold-labelled field: from its label to the next bold label or the entry end."""
    marker = f"**{label}:**"
    assert marker in entry, f"missing field {marker}"
    rest = entry[entry.index(marker) + len(marker) :]
    match = re.search(r"\n\*\*[A-Z][^*\n]{2,40}:\*\*", rest)
    return rest[: match.start()] if match else rest


def repo_paths(text: str) -> set[str]:
    paths = set()
    for token in _BACKTICKED.findall(text):
        candidate = token.split("::")[0].strip()
        if _REPO_PATH.match(candidate):
            paths.add(candidate)
    return paths


# --------------------------------------------------------------------------- title and structure


def test_the_title_names_part_b_and_phases_4_to_9() -> None:
    first = record_text().splitlines()[0]
    assert first.startswith("# ")
    assert "Part B" in first
    assert "Phase 4" in first and "Phase 9" in first
    assert "(Phase 6 to Phase 8)" not in first


def test_the_part_b_stack_section_comes_before_the_decisions_summary() -> None:
    text = record_text()
    assert PB_SECTION_HEADING in text
    assert SUMMARY_HEADING in text
    assert text.index(PB_SECTION_HEADING) < text.index(SUMMARY_HEADING)


def test_the_section_states_the_defined_stack_the_choices_are_judged_against() -> None:
    section = pb_section().lower()
    assert "defined stack" in section
    for needle in ("langgraph", "langchain", "llm provider", "vector db", "mandated"):
        assert needle in section, f"the stack statement does not mention {needle}"


@pytest.mark.parametrize("heading", PB_HEADINGS)
def test_each_pb_entry_has_its_heading_and_all_nine_fields(heading: str) -> None:
    entry = pb_entry(heading)
    for label in FIELDS:
        text = field_text(entry, label)
        assert len(text.strip()) > 20, f"{heading}: field {label} is empty or a stub"


def test_the_pb_headings_appear_in_order_and_only_once() -> None:
    section = pb_section()
    positions = [section.index(f"### {heading}\n") for heading in PB_HEADINGS]
    assert positions == sorted(positions)
    assert len(re.findall(r"^### PB-\d", section, re.MULTILINE)) == len(PB_HEADINGS)


# --------------------------------------------------------------------------- evidence and tradeoffs


def test_every_repo_path_the_pb_section_cites_exists() -> None:
    missing = sorted(p for p in repo_paths(pb_section()) if not (REPO_ROOT / p).exists())
    assert missing == []


@pytest.mark.parametrize("heading", PB_HEADINGS)
def test_each_evidence_field_names_at_least_one_existing_code_or_test_path(heading: str) -> None:
    evidence = field_text(pb_entry(heading), "Evidence")
    paths = repo_paths(evidence)
    assert paths, f"{heading}: the Evidence field names no repo path"
    assert all((REPO_ROOT / p).exists() for p in paths)


@pytest.mark.parametrize("pb_id", sorted(ENTRY_NEEDLES))
def test_the_tradeoffs_a_reviewer_will_challenge_sit_inside_their_entry(pb_id: str) -> None:
    heading = next(h for h in PB_HEADINGS if h.startswith(pb_id + " "))
    entry = pb_entry(heading).lower()
    for needle in ENTRY_NEEDLES[pb_id]:
        assert needle.lower() in entry, f"{heading}: the entry does not mention {needle!r}"


def test_the_retention_tradeoff_is_written_in_the_freshness_entry() -> None:
    entry = pb_entry(next(h for h in PB_HEADINGS if h.startswith("PB-9 "))).lower()
    assert "retired_keep" in entry or "keep-0" in entry


def test_the_mixed_vector_window_is_named_in_the_model_or_freshness_entry() -> None:
    both = (pb_entry(PB_HEADINGS[1]) + pb_entry(PB_HEADINGS[8])).lower()
    assert "mixed" in both


def test_the_dockerfile_default_model_difference_is_named() -> None:
    entry = pb_entry(PB_HEADINGS[1]).lower()
    assert "dockerfile" in entry and "bge-small" in entry


def test_decided_by_never_reads_as_an_owner_answer_without_a_source() -> None:
    for heading in PB_HEADINGS:
        text = field_text(pb_entry(heading), "Decided by").lower()
        assert "owner" in text or "planner" in text, f"{heading}: Decided by names nobody"
        if "planner" in text and "owner" not in text:
            assert "pending owner acceptance" in text, f"{heading}: a planner call must read pending"


# --------------------------------------------------------------------------- honesty on the whole record


def test_the_record_makes_no_wire_level_exactly_once_claim() -> None:
    assert exactly_once_claims(record_text()) == []


def test_the_record_carries_no_stale_phase_3_claim() -> None:
    flat = re.sub(r"\s+", " ", record_text()).lower()
    hits = [pattern for pattern in STALE_CLAIMS if re.search(pattern, flat)]
    assert hits == []


# --------------------------------------------------------------------------- Phase 9 part (plan 09-04, task 2)

PHASE9_HEADING = "## Phase 9: Part B documentation"
PHASE8_HEADING = "## Phase 8: retrieval observability and measured NFRs"
PENDING = "pending owner acceptance"

# Distinct email addresses in the record at the pre-edit HEAD. Measured on 2026-12-14 with
# `git show b765d6c513d20284671e71a941f058d05ac6945d:docs/knowledge-retrieval-decisions.md` piped through the
# same regular expression as below (PRE_EDIT_SHA of plan 09-04); the one address is the owner's, in P7.4.
# Never re-measure on the working tree: it already holds this plan's edits.
PRE_EDIT_SHA = "b765d6c513d20284671e71a941f058d05ac6945d"
PRE_EDIT_DISTINCT_EMAILS = 1
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

STALE_DASHBOARD_PHRASES = (
    "human dashboard check is pending",
    "human dashboard check pending",
    "the human visual check of the dashboard is still pending",
)


def phase9_part() -> str:
    text = record_text()
    assert PHASE9_HEADING in text, f"missing heading {PHASE9_HEADING!r}"
    assert PHASE8_HEADING in text
    assert text.index(PHASE8_HEADING) < text.index(PHASE9_HEADING), "the Phase 9 part must follow the Phase 8 part"
    return text[text.index(PHASE9_HEADING) :]


def table_row(text: str, row_id: str) -> str:
    lines = [line for line in text.splitlines() if line.startswith(f"| {row_id} ")]
    assert len(lines) == 1, f"expected exactly one table row for {row_id}, found {len(lines)}"
    return lines[0]


def sentences_with(text: str, needle: str) -> list[str]:
    flat = re.sub(r"\s+", " ", text)
    return [s for s in re.split(r"(?<=[.!?;])\s+", flat) if needle in s]


def test_the_phase_9_part_has_its_three_subsections() -> None:
    part = phase9_part()
    for heading in ("### P9.1 Decisions", "### P9.2 Corrections", "### P9.3 Carried forward"):
        assert heading in part, f"missing {heading!r}"


@pytest.mark.parametrize("od", ["OD-9-1", "OD-9-4"])
def test_the_two_owner_decisions_say_owner_and_the_date(od: str) -> None:
    row = table_row(phase9_part(), od)
    assert "owner" in row.lower()
    assert "2026-12-14" in row
    assert PENDING not in row.lower()


ACCEPTED = "accepted by the owner, 2026-12-14"


@pytest.mark.parametrize("od", ["OD-9-2", "OD-9-3", "OD-9-5", "Guard design"])
def test_the_planner_resolutions_read_accepted_by_the_owner_with_the_date(od: str) -> None:
    """The owner accepted these four on 2026-12-14 (OP-2); the row must say so and stop saying pending."""
    row = table_row(phase9_part(), od).lower()
    assert ACCEPTED in row, f"{od} must read {ACCEPTED!r}"
    assert PENDING not in row, f"{od} still reads pending owner acceptance"
    assert "planner" in row, f"{od} must still say the planner proposed it"


def test_the_guard_design_row_still_names_the_phase3_helpers_file() -> None:
    assert "test_phase3_docs.py" in table_row(phase9_part(), "Guard design")


def test_the_check_for_the_accepted_wording_bites() -> None:
    """A row that is still pending, or accepted with no date, must fail the same assertions."""
    still_pending = "| OD-9-2 | q | r | planner, pending owner acceptance |".lower()
    no_date = "| OD-9-2 | q | r | planner; accepted by the owner |".lower()
    assert ACCEPTED not in still_pending and PENDING in still_pending
    assert ACCEPTED not in no_date


def test_od_9_1_says_no_reactivation_tool_exists_and_names_the_roadmap_deviation() -> None:
    row = table_row(phase9_part(), "OD-9-1").lower()
    assert "no re-activat" in row or "no reactivat" in row
    assert "criterion 2" in row and "deviation" in row


def test_od_9_4_says_the_full_regression_was_not_run() -> None:
    row = table_row(phase9_part(), "OD-9-4").lower()
    assert "d-15" in row and "not run" in row


def p74_table() -> str:
    text = record_text()
    return text[text.index("### P7.4 Open decisions") : text.index("#### Pending owner acceptance")]


def p74_pending_list() -> str:
    text = record_text()
    return text[text.index("#### Pending owner acceptance") : text.index("### P7.5 Retention")]


def test_od_7_2_to_od_7_8_still_read_pending_owner_acceptance() -> None:
    text = record_text()
    for number in range(2, 9):
        row = table_row(p74_table(), f"OD-7-{number}")
        assert PENDING in row.lower(), f"OD-7-{number} lost its pending owner acceptance wording"
        assert f"| OD-7-{number} |" in p74_pending_list(), f"OD-7-{number} left the pending list"
    assert "### P8.6 Pending owner acceptance" in text


def test_od_7_1_is_still_the_owners_answer() -> None:
    row = table_row(p74_table(), "OD-7-1")
    assert row.count("owner") >= 1 and "2026-12-13" in row and PENDING not in row.lower()


def test_the_p8_6_list_is_not_rewritten_as_accepted() -> None:
    text = record_text()
    p86 = text[text.index("### P8.6 Pending owner acceptance") : text.index(PHASE9_HEADING)]
    assert "no owner answer on record" in p86
    assert "owner accepted" not in p86.lower()


@pytest.mark.parametrize("path", [RECORD, NFR_PAGE], ids=["record", "nfr page"])
def test_the_stale_dashboard_check_wording_is_gone_and_08_verification_is_cited(path: Path) -> None:
    flat = re.sub(r"\s+", " ", path.read_text(encoding="utf-8")).lower()
    for phrase in STALE_DASHBOARD_PHRASES:
        assert phrase not in flat, f"{path.name} still says {phrase!r}"
    assert "08-verification" in flat
    assert "owner" in flat and "grafana" in flat


def test_the_record_still_says_knfr_02_and_knfr_04_are_not_met() -> None:
    text = record_text()
    for nfr in ("KNFR-02", "KNFR-04"):
        assert any("not met" in s.lower() for s in sentences_with(text, nfr)), f"{nfr}: no sentence says not met"


def test_no_record_sentence_says_knfr_02_or_knfr_04_met_without_a_negation() -> None:
    flat = re.sub(r"\s+", " ", record_text())
    offenders = [
        s
        for s in re.split(r"(?<=[.!?;])\s+", flat)
        if re.search(r"KNFR-0[24][^.]{0,40}\bmet\b", s) and not re.search(r"\bnot\b", s, re.IGNORECASE)
    ]
    assert offenders == []


def test_the_record_still_says_the_drills_were_not_run_or_not_shown() -> None:
    flat = record_text().lower()
    assert "not run" in flat and "not shown" in flat


def test_the_four_knfr_status_cells_on_the_nfr_page_are_unchanged() -> None:
    rows = {line.split("|")[1].strip(): line for line in NFR_PAGE.read_text(encoding="utf-8").splitlines() if line.startswith("| KNFR-0")}
    assert set(rows) == {"KNFR-01", "KNFR-02", "KNFR-03", "KNFR-04"}
    for nfr in ("KNFR-02", "KNFR-04"):
        assert "not met" in rows[nfr].lower()
    for nfr in ("KNFR-01", "KNFR-03"):
        assert "not met" not in rows[nfr].lower()


def test_the_record_adds_no_email_address() -> None:
    found = set(_EMAIL.findall(record_text()))
    assert len(found) <= PRE_EDIT_DISTINCT_EMAILS, f"new address(es) since {PRE_EDIT_SHA}: {sorted(found)}"


def test_the_record_makes_no_compliance_claim_without_a_negation() -> None:
    from tests.docs.test_part_b_docs import compliance_claims

    assert compliance_claims(record_text()) == []
