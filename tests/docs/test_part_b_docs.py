"""The Part B architecture text names only things that exist (plan 09-02, KDOC-01).

`docs/architecture.md` gets a `## 11. Part B: knowledge service` section appended after section 10, and
`docs/architecture.html` gets a Part B view. Section 11 sits inside the slice that
`tests.docs.test_phase3_docs.phase3_markdown()` returns (the heading of section 10 to the end of the
file), so the Phase 3 topic, consumer-group, event-type, setting, metric, script, exactly-once and
stale-claim checks already apply to it. This module adds the checks that are specific to Part B:

* the Part B service table lists exactly the four knowledge services, each a Compose service;
* the RBAC table equals `services.knowledge.scope.ROLE_AUDIENCES` (imported, not copied);
* the routes, settings, Schedule ids, Prometheus jobs, dashboard uid, services and tables the text
  names exist in the code or the configuration;
* the HTML view names the same services and tables;
* the honesty items sit in the text (KNFR-02 and KNFR-04 not met, drills not run, Debezium leg
  unverified, Phase 7 human_needed) and no sentence claims a compliance outcome.

Whether the code behaves as described is the job of the suites that test the code. This module
only keeps the text and the code from drifting apart.
"""

from __future__ import annotations

import re
from pathlib import Path

from services.knowledge.scope import ROLE_AUDIENCES
from tests.docs.test_phase3_docs import (
    ARCHITECTURE_HTML,
    ARCHITECTURE_MD,
    PHASE3_HEADING,
    backticked,
    compose_services,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

PART_B_HEADING = "## 11. Part B: knowledge service"
PART_B_SERVICES = ("knowledge", "knowledge-worker", "knowledge-consumer", "embedder")
SERVICE_TABLE_HEADER = "Part B service"
RBAC_HEADER = "| Role | Audiences visible | Clinic scope |"


# --------------------------------------------------------------------------- helpers


def part_b_markdown() -> str:
    """Section 11 of architecture.md: from its heading to the end of the file."""
    text = ARCHITECTURE_MD.read_text(encoding="utf-8")
    assert PART_B_HEADING in text, f"architecture.md has no section {PART_B_HEADING!r}"
    assert text.count(PART_B_HEADING) == 1, "the Part B heading must occur exactly once"
    assert text.count(PHASE3_HEADING) == 1, f"the section 10 heading {PHASE3_HEADING!r} must occur exactly once"
    assert text.index(PHASE3_HEADING) < text.index(PART_B_HEADING), "section 11 must come after section 10"
    return text[text.index(PART_B_HEADING) :]


def _table_after(text: str, header_pattern: str) -> list[list[str]]:
    """Cells of each data row of the first table whose header line matches `header_pattern`."""
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if re.match(header_pattern, line):
            rows: list[list[str]] = []
            for row in lines[index + 2 :]:
                if not row.startswith("|"):
                    break
                rows.append([cell.strip() for cell in row.strip().strip("|").split("|")])
            return rows
    raise AssertionError(f"no table whose header matches {header_pattern!r}")


def service_table_rows(text: str) -> list[str]:
    """Backticked first cells of the table whose header cell is 'Part B service'."""
    rows = _table_after(text, rf"\|\s*{SERVICE_TABLE_HEADER}\s*\|")
    names = []
    for cells in rows:
        match = re.fullmatch(r"`([^`]+)`", cells[0])
        assert match, f"a Part B service row must start with a backticked service name, got {cells[0]!r}"
        names.append(match.group(1))
    return names


def rbac_table(text: str) -> dict[str, frozenset[str]]:
    """Role to audience set, parsed from the `| Role | Audiences visible | Clinic scope |` table."""
    rows = _table_after(text, re.escape(RBAC_HEADER))
    table: dict[str, frozenset[str]] = {}
    for cells in rows:
        role = cells[0].strip("`")
        assert role not in table, f"role {role!r} appears twice in the RBAC table"
        table[role] = frozenset(re.findall(r"`([^`]+)`", cells[1]))
    return table


# --------------------------------------------------------------------------- task 1: section 11, services, RBAC


def test_section_11_follows_section_10_and_leaves_its_heading_alone() -> None:
    part_b_markdown()  # asserts the order and that both headings occur exactly once
    text = ARCHITECTURE_MD.read_text(encoding="utf-8")
    heading_line = next(line for line in text.splitlines() if line.startswith(PHASE3_HEADING))
    assert heading_line == "## 10. Phase 3: event backbone, notifications, analytics and observability"


def test_the_title_covers_part_a_and_part_b() -> None:
    first = ARCHITECTURE_MD.read_text(encoding="utf-8").splitlines()[0]
    assert first.startswith("# SmartHealth")
    assert "Part A" in first and "Part B" in first


def test_the_part_b_service_table_is_exactly_the_four_knowledge_services() -> None:
    names = service_table_rows(part_b_markdown())
    assert sorted(names) == sorted(PART_B_SERVICES), names


def test_every_part_b_service_is_a_compose_service() -> None:
    services = compose_services()
    for name in service_table_rows(part_b_markdown()):
        assert name in services, f"the Part B service table names {name!r}, which Compose does not define"


def test_the_part_b_service_table_does_not_reuse_the_phase_3_header() -> None:
    """`_compose_table_rows` takes the first table headed 'Compose service'; this one must not be it."""
    assert not re.search(r"^\|\s*Compose service\s*\|", part_b_markdown(), re.MULTILINE)


def test_the_rbac_table_equals_role_audiences() -> None:
    assert rbac_table(part_b_markdown()) == dict(ROLE_AUDIENCES)


def test_the_rbac_table_check_bites() -> None:
    """A wrong audience in the table is a difference, so the equality above cannot pass vacuously."""
    wrong = part_b_markdown().replace("| `patient` | `public` |", "| `patient` | `public`, `staff` |")
    assert wrong != part_b_markdown()
    assert rbac_table(wrong) != dict(ROLE_AUDIENCES)


def test_the_rbac_section_names_the_statement_parts_and_the_403() -> None:
    text = part_b_markdown()
    section = text[text.index("### 11.6 RBAC and clinic scope") :]
    for token in ("ACTIVE_JOIN", "SCOPE_PREDICATE"):
        assert f"`{token}`" in section, f"11.6 does not name {token}"
    assert "403" in section
    assert "OD-2" in section
    assert "verified token" in section


def test_the_scope_names_section_11_uses_exist_in_the_code() -> None:
    source = (REPO_ROOT / "services" / "knowledge" / "search" / "repository.py").read_text(encoding="utf-8")
    for token in ("ACTIVE_JOIN", "SCOPE_PREDICATE"):
        assert re.search(rf"^{token}\s*=", source, re.MULTILINE), f"{token} is not defined in search/repository.py"
    assert "ACTIVE_JOIN" in backticked(part_b_markdown())
