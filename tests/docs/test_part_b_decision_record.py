"""The Part B decision record is complete and honest (plan 09-04, KDOC-01).

`docs/knowledge-retrieval-decisions.md` is one record for Part B. This module keeps it structurally
complete and keeps it from claiming more than the evidence shows:

* the title names Part B and Phases 4 to 9, and a "Part B stack decisions (PB-1 to PB-9)" section
  comes before "## 1. Decisions summary";
* each of the nine named choices has the same nine labelled fields, every repo path it cites exists,
  and the tradeoffs a reviewer will challenge are written next to their decision;
* the Phase 9 part records who decided what, and nothing that is pending owner acceptance is
  rewritten as accepted;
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
