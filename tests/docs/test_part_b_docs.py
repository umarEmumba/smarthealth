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


# --------------------------------------------------------------------------- task 2: flows, names and honesty

import html as html_lib
import inspect

import yaml

from tests.docs.test_phase3_docs import _setting_tokens, source_corpus

SECTION_11_NUMBERS = list(range(1, 11))
PART_B_TABLES = ("generations", "documents", "chunks", "dirty_sources", "processed_events")
PART_B_VIEW_TITLE = "Part B — knowledge service (Phases 4 to 9)"

# The canonical decision titles, identical in every Part B document (plan 09-02 context; 09-07 tests agreement).
PB_DECISIONS = (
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

_NEGATION = re.compile(r"\b(?:not|no|never|neither|without|cannot|nor)\b", re.IGNORECASE)
_COMPLIANCE_TERM = re.compile(
    r"\b(?:HIPAA|HITRUST|ISO(?:/IEC)?\s*27001|SOC\s*2|compliant|compliance|certified|certification)\b|\bin place\b",
    re.IGNORECASE,
)


def plain(text: str) -> str:
    """Visible text of an HTML fragment (tags dropped, entities decoded, whitespace collapsed)."""
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", text))).strip()


def sentences(text: str) -> list[str]:
    flat = re.sub(r"\s+", " ", text)
    return [s.strip() for s in re.split(r"(?<=[.!?:;])\s+", flat) if s.strip()]


def compliance_claims(text: str) -> list[str]:
    """Sentences that name a standard, a certification or a control 'in place' without a negation."""
    return [s for s in sentences(text) if _COMPLIANCE_TERM.search(s) and not _NEGATION.search(s)]


def html_text() -> str:
    return ARCHITECTURE_HTML.read_text(encoding="utf-8")


def html_part_b_view() -> str:
    """The Part B layer of architecture.html: after the event backbone block, before the service breakdown."""
    html = html_text()
    assert PART_B_VIEW_TITLE in html, f"architecture.html has no view headed {PART_B_VIEW_TITLE!r}"
    backbone = html.index("<h2>Event backbone")
    title = html.index(PART_B_VIEW_TITLE)
    breakdown = html.index("<h2>Service breakdown</h2>")
    assert backbone < title < breakdown, "the Part B view must sit after the event backbone and before the service breakdown"
    start = html.rfind('<div class="layer">', 0, title)
    end = html.index("<!-- Service breakdown -->")
    return html[start:end]


def html_part_b_limitation() -> str:
    """The Part B list item of 'Known limitations and unverified items'."""
    html = html_text()
    block = html[html.index("<h2>Known limitations and unverified items</h2>") : html.index("<!-- Decisions -->")]
    items = [item for item in re.findall(r"<li>(.*?)</li>", block, re.DOTALL) if "Part B" in item[:80]]
    assert len(items) == 1, f"expected one Part B limitation item, found {len(items)}"
    return items[0]


def section(text: str, number: int) -> str:
    """Subsection 11.<number> of section 11 (heading to the next `### 11.` heading or the end)."""
    match = re.search(rf"^### 11\.{number} .*$", text, re.MULTILINE)
    assert match, f"section 11 has no subsection 11.{number}"
    following = re.search(r"^### 11\.\d+ ", text[match.end() :], re.MULTILINE)
    return text[match.start() : match.end() + (following.start() if following else len(text))]


def code_elements(fragment: str) -> set[str]:
    return set(re.findall(r"<code>([^<]+)</code>", fragment))


# ---- structure


def test_subsections_11_1_to_11_10_exist_in_numeric_order() -> None:
    numbers = [int(n) for n in re.findall(r"^### 11\.(\d+) ", part_b_markdown(), re.MULTILINE)]
    assert numbers == SECTION_11_NUMBERS, numbers


def test_the_component_diagram_is_one_closed_mermaid_block_naming_the_listed_parts() -> None:
    text = section(part_b_markdown(), 2)
    assert text.count("```mermaid") == 1
    block = text.split("```mermaid", 1)[1]
    assert "```" in block, "the Mermaid block in 11.2 is not closed"
    diagram = block.split("```", 1)[0]
    assert diagram.lstrip().startswith(("flowchart", "graph"))
    for name in (*PART_B_SERVICES, "knowledge_db", "dirty_sources", "smarthealth.provider.events", "knowledge-index", "Prometheus"):
        assert name in diagram, f"the 11.2 diagram does not name {name}"


# ---- routes, settings, Schedules, jobs, dashboard


def _router_routes() -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for path in sorted((REPO_ROOT / "services" / "knowledge" / "api").glob("*.py")):
        source = path.read_text(encoding="utf-8")
        prefix = re.search(r'^router = APIRouter\(prefix="([^"]+)"', source, re.MULTILINE)
        for method, route in re.findall(r'^@router\.(get|post)\("([^"]+)"', source, re.MULTILINE):
            found.add((method.upper(), (prefix.group(1) if prefix else "") + route))
    return found


def test_every_knowledge_route_section_11_names_has_a_router_decorator() -> None:
    named = set(re.findall(r"\b(GET|POST) (/api/knowledge/[a-z/]+)", part_b_markdown()))
    assert {("POST", "/api/knowledge/search"), ("GET", "/api/knowledge/status")} <= named
    routes = _router_routes()
    for method, path in sorted(named):
        assert (method, path) in routes, f"section 11 names {method} {path}; no router decorator defines it"


def test_the_gateway_maps_the_knowledge_prefix_to_the_knowledge_service() -> None:
    from services.gateway.routing import ROUTE_TABLE

    assert ("/api/knowledge", "knowledge") in ROUTE_TABLE
    assert "/api/knowledge" in part_b_markdown()


def test_the_internal_catalog_and_embed_routes_section_11_names_exist() -> None:
    text = part_b_markdown()
    internal = {
        path
        for name in ("organization", "provider")
        for path in re.findall(
            r'@router\.get\("(/catalog/[a-z-]+)"',
            (REPO_ROOT / "services" / name / "api" / "internal.py").read_text(encoding="utf-8"),
        )
    }
    named = set(re.findall(r"/internal(/catalog/[a-z-]+)", text))
    assert named, "section 11 names no /internal/catalog export route"
    for route in sorted(named):
        assert route in internal, f"section 11 names /internal{route}; Organization and Provider define no such route"
    embedder = (REPO_ROOT / "services" / "embedder" / "app.py").read_text(encoding="utf-8")
    assert '@app.post("/embed"' in embedder and "POST /embed" in text


def _config_aliases() -> set[str]:
    aliases: set[str] = set()
    for module in ("services/knowledge/config.py", "services/embedder/config.py"):
        aliases.update(re.findall(r'validation_alias="([A-Z0-9_]+)"', (REPO_ROOT / module).read_text(encoding="utf-8")))
    return aliases


def _knowledge_settings(tokens: set[str]) -> set[str]:
    return {t for t in _setting_tokens(tokens) if t.startswith(("KNOWLEDGE_", "EMBEDDER_"))}


def test_every_knowledge_and_embedder_setting_named_is_a_validation_alias() -> None:
    aliases = _config_aliases()
    for label, tokens in (("architecture.md section 11", backticked(part_b_markdown())), ("architecture.html", backticked(html_text()))):
        named = _knowledge_settings(tokens)
        for token in sorted(named):
            assert token in aliases, f"{label} names the setting {token!r}; it is no validation_alias in the knowledge or embedder config"
    assert "KNOWLEDGE_SEARCH_MODE" in _knowledge_settings(backticked(part_b_markdown()))


def test_the_schedule_ids_named_are_the_ids_the_code_forms() -> None:
    from services.knowledge.schedules import DRAIN_SCHEDULE, FULL_SCHEDULE, ensure_schedules, schedule_definitions

    prefix = inspect.signature(ensure_schedules).parameters["id_prefix"].default
    formed = {schedule_id for schedule_id, _ in schedule_definitions(prefix)}
    assert formed == {f"{prefix}-{DRAIN_SCHEDULE}", f"{prefix}-{FULL_SCHEDULE}"}
    named = {t for t in backticked(part_b_markdown()) if re.fullmatch(r"[a-z]+-catalog-sync-[a-z]+", t)}
    assert named == formed, f"section 11 names {sorted(named)}, the code forms {sorted(formed)}"


def _prometheus_jobs() -> set[str]:
    config = yaml.safe_load((REPO_ROOT / "infra" / "prometheus.yml").read_text(encoding="utf-8"))
    return {job["job_name"] for job in config["scrape_configs"]}


def _dashboard_uids() -> set[str]:
    return {
        re.search(r'"uid":\s*"([^"]+)"', path.read_text(encoding="utf-8")).group(1)  # type: ignore[union-attr]
        for path in (REPO_ROOT / "infra" / "grafana" / "dashboards").glob("*.json")
    }


def test_prometheus_jobs_and_the_dashboard_uid_named_exist() -> None:
    jobs, uids = _prometheus_jobs(), _dashboard_uids()
    expected_jobs = {"smarthealth-knowledge", "smarthealth-embedder", "smarthealth-knowledge-worker", "smarthealth-knowledge-consumer"}
    assert expected_jobs <= jobs
    for label, tokens in (("architecture.md section 11", backticked(part_b_markdown())), ("architecture.html Part B view", backticked(html_part_b_view()))):
        named = {t for t in tokens if re.fullmatch(r"smarthealth-(?:knowledge|embedder)[a-z-]*", t)}
        for token in sorted(named):
            assert token in jobs or token in uids, f"{label} names {token!r}, which is neither a Prometheus job nor a dashboard uid"
    named_md = backticked(part_b_markdown())
    assert expected_jobs <= named_md, f"section 11 does not name every Part B Prometheus job: {sorted(expected_jobs - named_md)}"
    assert "smarthealth-knowledge-retrieval" in named_md and "smarthealth-knowledge-retrieval" in uids


_METRIC_DEFINITION = re.compile(r'(?:Counter|Histogram|Gauge)\(\s*"([a-z_]+)"')


def test_every_knowledge_or_embedder_metric_named_is_defined_in_the_code() -> None:
    defined = {
        name
        for path in (REPO_ROOT / "services").rglob("*.py")
        for name in _METRIC_DEFINITION.findall(path.read_text(encoding="utf-8"))
    }
    named = {t for t in backticked(part_b_markdown()) if re.fullmatch(r"(?:knowledge|embedder)_[a-z_]+", t)} - {"knowledge_db"}
    assert {"knowledge_search_stage_seconds", "knowledge_sync_rounds_total", "embedder_embed_seconds"} <= named
    for token in sorted(named):
        assert token in defined, f"section 11 names the metric {token!r}; no Counter, Histogram or Gauge defines it"


# ---- services and tables, and the HTML mirror


def test_section_11_backticks_every_service_and_table() -> None:
    names = backticked(part_b_markdown())
    for token in (*PART_B_SERVICES, *PART_B_TABLES):
        assert token in names, f"section 11 does not backtick {token}"


def test_the_html_part_b_view_names_the_same_services_and_tables_in_code_elements() -> None:
    codes = code_elements(html_part_b_view())
    for token in (*PART_B_SERVICES, *PART_B_TABLES):
        assert token in codes, f"architecture.html Part B view does not name {token} in a code element"
    md_services = set(service_table_rows(part_b_markdown()))
    assert md_services <= codes


def test_the_html_rbac_rows_equal_role_audiences() -> None:
    view = html_part_b_view()
    rows = re.findall(r"<tr><td><code>(patient|provider|front_desk|admin)</code></td><td>(.*?)</td>", view)
    parsed = {role: frozenset(code_elements(cell)) for role, cell in rows}
    assert parsed == dict(ROLE_AUDIENCES)


def test_the_html_names_only_real_topics_and_groups() -> None:
    codes = code_elements(html_part_b_view())
    assert "smarthealth.provider.events" in codes and "knowledge-index" in codes


# ---- decisions, stack, retention


def test_section_11_and_the_html_view_carry_the_nine_canonical_decisions() -> None:
    text = html_lib.unescape(section(part_b_markdown(), 9))
    view = plain(html_part_b_view())
    for title in PB_DECISIONS:
        assert title in text, f"11.9 lacks the decision {title!r}"
        assert title in view, f"the html Part B view lacks the decision {title!r}"
    assert "docs/knowledge-retrieval-decisions.md" in text


def test_the_stack_additions_match_compose_pyproject_and_the_dockerfile() -> None:
    text = section(part_b_markdown(), 8)
    compose = (REPO_ROOT / "infra" / "docker-compose.yml").read_text(encoding="utf-8")
    pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    for image in set(re.findall(r"`(pgvector/pgvector:[^`]+)`", text)):
        assert f"image: {image}" in compose, f"11.8 names the image {image}; Compose does not use it"
    assert "pgvector/pgvector:0.8.7-pg15-trixie" in text
    pins = set(re.findall(r"`([a-z][a-z0-9-]*==[0-9][0-9.]*)`", text))
    assert {"pgvector==0.5.1", "fastembed==0.9.1", "langchain-core==1.9.4"} <= pins
    for pin in sorted(pins):
        assert f'"{pin}"' in pyproject, f"11.8 names the pin {pin}; pyproject.toml has no such line"
    assert "sentence-transformers/all-MiniLM-L6-v2" in text and "sentence-transformers/all-MiniLM-L6-v2" in compose
    # The pre-04-11 default still sits in the Dockerfile and the embedder config, and the text says so.
    assert "BAAI/bge-small-en-v1.5" in text
    assert "BAAI/bge-small-en-v1.5" in (REPO_ROOT / "services" / "embedder" / "Dockerfile").read_text(encoding="utf-8")
    assert "BAAI/bge-small-en-v1.5" in (REPO_ROOT / "services" / "embedder" / "config.py").read_text(encoding="utf-8")


def test_the_retention_rule_the_ingestion_flow_states_is_the_code_rule() -> None:
    from services.knowledge.repository.generations import RETIRED_KEEP

    assert RETIRED_KEEP == {"document": 1, "catalog": 0}
    text = section(part_b_markdown(), 3)
    assert "`RETIRED_KEEP`" in text
    assert re.search(r"documents? 1\b", text) and re.search(r"catalog 0\b", text)


def test_the_freshness_text_matches_the_event_wiring() -> None:
    from services.knowledge.consumer import GROUP_ID, HANDLED_EVENT_TYPES
    from libs.events.catalog import DLQ_TOPICS

    text = section(part_b_markdown(), 5)
    assert GROUP_ID == "knowledge-index" and f"`{GROUP_ID}`" in text
    assert [str(getattr(t, "value", t)) for t in HANDLED_EVENT_TYPES] == ["provider.schedule_changed"]
    assert "`provider.schedule_changed`" in text
    assert f"`{DLQ_TOPICS[GROUP_ID]}`" in text
    assert "at-least-once delivery with an idempotent effect" in re.sub(r"\s+", " ", text)
    assert re.search(r"not by Scheduling|Scheduling does not consume", re.sub(r"\s+", " ", text))
    assert "OD-7-4" in text and "OD-7-3" in text


# ---- honesty


def _honesty_failures(label: str, text: str) -> list[str]:
    flat = re.sub(r"\s+", " ", text)
    flat_sentences = sentences(flat)
    failures = []
    for requirement in ("KNFR-02", "KNFR-04"):
        hits = [s for s in flat_sentences if requirement in s]
        if not any("not met" in s for s in hits):
            failures.append(f"{label}: no sentence says {requirement} is not met")
        for sentence in hits:
            if re.search(r"\bmet\b", sentence) and "not met" not in sentence and not _NEGATION.search(sentence):
                failures.append(f"{label}: {requirement} sentence reads as met: {sentence}")
    if not any("drill" in s.lower() and "not run" in s.lower() for s in flat_sentences):
        failures.append(f"{label}: no sentence says the drills were not run")
    if not any("Debezium" in s and "unverified" in s for s in flat_sentences):
        failures.append(f"{label}: no sentence says the Debezium leg is unverified")
    if "human_needed" not in flat:
        failures.append(f"{label}: Phase 7 human_needed is not stated")
    return failures


def test_section_11_states_the_unmet_and_unverified_items() -> None:
    assert _honesty_failures("section 11", part_b_markdown()) == []


def test_the_html_part_b_view_and_its_limitation_item_state_the_same_items() -> None:
    assert _honesty_failures("html view", plain(html_part_b_view())) == []
    assert _honesty_failures("html limitation item", plain(html_part_b_limitation())) == []


def test_section_11_10_names_the_remaining_limits() -> None:
    text = section(part_b_markdown(), 10)
    for needle in ("RET-08", "D-15", "OD-9-4", "synthetic", "live HNSW recall", "knowledge-runbook.md", "carried"):
        assert needle in text, f"11.10 does not mention {needle!r}"
    assert re.search(r"no tool re-activates a retired generation", text, re.IGNORECASE)


def test_no_sentence_claims_a_compliance_outcome_without_a_negation() -> None:
    assert compliance_claims(part_b_markdown()) == []
    assert compliance_claims(plain(html_part_b_view())) == []
    assert compliance_claims(plain(html_part_b_limitation())) == []


def test_the_compliance_checker_bites() -> None:
    assert compliance_claims("The service is HIPAA compliant.")
    assert compliance_claims("The control is in place and ISO 27001 certified.")
    assert not compliance_claims("It has not been assessed against HIPAA or ISO 27001.")
    assert not compliance_claims("Search is scoped by role and clinic.")


def test_no_secret_shaped_value_is_written_in_section_11() -> None:
    text = part_b_markdown() + html_part_b_view()
    assert not re.search(r"changeme|password\s*[:=]|secret\s*[:=]|BEGIN [A-Z ]*PRIVATE KEY", text, re.IGNORECASE)
