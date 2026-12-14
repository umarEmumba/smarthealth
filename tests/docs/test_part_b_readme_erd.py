"""The README and the ERD name only Part B things that exist (plan 09-03, KDOC-01).

`docs/erd.md` and `docs/erd.html` each get a `knowledge_db` section, and `README.md` gets Part B content.
This module ties the names in them to the models, the migrations and the configuration:

* the knowledge section of each ERD file names the five tables, the three migrations, the vector
  dimension and every check constraint, index and key name it prints, and each exists in
  `services/knowledge`; the md and html sections name the same set;
* the README Part B settings table names every `KNOWLEDGE_` and `EMBEDDER_` alias the two config files
  define, and nothing else;
* the README names the two knowledge routes, the provisioned dashboards, the Part B limits and the
  sibling documents, and no longer states the two stale counts.

Whether the code behaves as described is the job of the suites that test the code. This module only
keeps the text and the code from drifting apart. The README and ERD helpers of
`tests.docs.test_phase3_docs` are imported, not copied; that module is not edited by this plan.
"""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path

from tests.docs.test_phase3_docs import ERD_HTML, ERD_MD, README, backticked, source_corpus

REPO_ROOT = Path(__file__).resolve().parents[2]
KNOWLEDGE = REPO_ROOT / "services" / "knowledge"
MODELS = KNOWLEDGE / "repository" / "models.py"
MIGRATIONS = KNOWLEDGE / "migrations" / "versions"

KNOWLEDGE_TABLES = ("generations", "documents", "chunks", "dirty_sources", "processed_events")
KNOWLEDGE_REVISIONS = ("knowledge_0001_baseline", "knowledge_0002_chunks", "knowledge_0003_freshness")

# check, partial-unique and plain indexes, unique and primary-key constraints by the names the code gives them
_CONSTRAINT_NAME = re.compile(r"\b(?:ck|ix|uq|ux|pk)_[a-z0-9_]+\b|\bprocessed_events_pkey\b")
_REVISION_NAME = re.compile(r"\bknowledge_\d{4}_[a-z0-9_]+\b")


# --------------------------------------------------------------------------- ERD helpers


@cache
def knowledge_code() -> str:
    """Text of the knowledge models and migrations (what the ERD names must exist in)."""
    parts = [MODELS.read_text(encoding="utf-8")]
    parts.extend(path.read_text(encoding="utf-8") for path in sorted(MIGRATIONS.glob("*.py")))
    return "\n".join(parts)


def model_tables() -> set[str]:
    return set(re.findall(r'__tablename__\s*=\s*"([a-z_]+)"', MODELS.read_text(encoding="utf-8")))


def model_vector_dimension() -> int:
    dims = set(re.findall(r"Vector\((\d+)\)", MODELS.read_text(encoding="utf-8")))
    assert len(dims) == 1, f"models.py declares more than one vector dimension: {dims}"
    return int(dims.pop())


def erd_md_section() -> str:
    """The `## knowledge_db` section of erd.md: from its heading to the next `## ` heading."""
    text = ERD_MD.read_text(encoding="utf-8")
    match = re.search(r"^## knowledge_db\b.*$", text, re.MULTILINE)
    assert match, "docs/erd.md has no '## knowledge_db' section"
    assert len(re.findall(r"^## knowledge_db\b", text, re.MULTILINE)) == 1, "erd.md: one knowledge_db heading only"
    rest = text[match.end() :]
    following = re.search(r"^## ", rest, re.MULTILINE)
    return match.group(0) + (rest[: following.start()] if following else rest)


def erd_html_section() -> str:
    """The knowledge_db schema block of erd.html: from its `<h2>` to the next `<h2>`."""
    text = ERD_HTML.read_text(encoding="utf-8")
    match = re.search(r"<h2>[^<]*knowledge_db\b", text)
    assert match, "docs/erd.html has no <h2> naming knowledge_db"
    assert len(re.findall(r"<h2>[^<]*knowledge_db\b", text)) == 1, "erd.html: one knowledge_db heading only"
    rest = text[match.end() :]
    following = re.search(r"<h2>", rest)
    return text[match.start() : match.end()] + (rest[: following.start()] if following else rest)


def _named_tables(section: str, *, html: bool) -> set[str]:
    """Knowledge tables the section presents as an entity: a backticked name (md) or an `<h3>` (html)."""
    if html:
        return set(re.findall(r"<h3>([a-z_]+)\b", section)) & set(KNOWLEDGE_TABLES)
    return set(re.findall(r"`([a-z_]+)`", section)) & set(KNOWLEDGE_TABLES)


def _names(section: str) -> tuple[set[str], set[str]]:
    return set(_CONSTRAINT_NAME.findall(section)), set(_REVISION_NAME.findall(section))


# --------------------------------------------------------------------------- ERD checks


def test_the_models_declare_exactly_the_five_knowledge_tables() -> None:
    assert model_tables() == set(KNOWLEDGE_TABLES)


def test_both_erd_files_have_one_knowledge_db_section() -> None:
    assert erd_md_section().startswith("## knowledge_db")
    assert "knowledge_db" in erd_html_section()


def test_each_knowledge_section_presents_the_five_tables_and_each_is_a_model() -> None:
    tables = model_tables()
    for label, section, html in (("erd.md", erd_md_section(), False), ("erd.html", erd_html_section(), True)):
        named = _named_tables(section, html=html)
        assert named == set(KNOWLEDGE_TABLES), f"{label}: knowledge section presents {sorted(named)}, expected the five tables"
        assert named <= tables, f"{label}: {sorted(named - tables)} is not a __tablename__ in models.py"


def test_each_knowledge_section_names_the_three_migrations_and_each_is_a_file() -> None:
    files = {path.stem for path in MIGRATIONS.glob("*.py")}
    for label, section in (("erd.md", erd_md_section()), ("erd.html", erd_html_section())):
        _, revisions = _names(section)
        for revision in KNOWLEDGE_REVISIONS:
            assert revision in revisions, f"{label}: the knowledge section does not name {revision}"
            assert revision in files, f"{revision} is not a file under services/knowledge/migrations/versions"
        assert revisions <= files, f"{label}: names a knowledge revision that is not a file: {sorted(revisions - files)}"


def test_every_constraint_and_index_name_in_a_knowledge_section_exists_in_the_code() -> None:
    code = knowledge_code()
    for label, section in (("erd.md", erd_md_section()), ("erd.html", erd_html_section())):
        constraints, _ = _names(section)
        assert constraints, f"{label}: the knowledge section names no constraint or index"
        for name in sorted(constraints):
            assert name in code, f"{label}: {name!r} is not a constraint or index in services/knowledge"
            assert name.lower() in source_corpus(), f"{label}: {name!r} is not in the code corpus"


def test_the_hnsw_index_and_the_cosine_operator_class_are_named_in_both_sections() -> None:
    for label, section in (("erd.md", erd_md_section()), ("erd.html", erd_html_section())):
        assert "ix_chunks_embedding_hnsw" in section, f"{label}: the HNSW index is not named"
        assert "hnsw" in section.lower() and "vector_cosine_ops" in section, f"{label}: the access method or operator class is missing"
        for parameter in ("m = 16", "ef_construction = 64"):
            assert parameter in section, f"{label}: the HNSW build parameter {parameter!r} is missing"
    code = knowledge_code()
    assert '"m": 16' in code and '"ef_construction": 64' in code and "vector_cosine_ops" in code


def test_the_stated_embedding_dimension_equals_the_vector_dimension_in_the_models() -> None:
    dimension = model_vector_dimension()
    for label, section in (("erd.md", erd_md_section()), ("erd.html", erd_html_section())):
        stated = set(re.findall(r"vector\((\d+)\)", section))
        assert stated == {str(dimension)}, f"{label}: states vector({stated}), models.py declares Vector({dimension})"
        assert f"dimension = {dimension}" in section, f"{label}: the ck_chunks_dimension rule is not stated"


def test_the_md_and_html_knowledge_sections_name_the_same_constraints_indexes_and_revisions() -> None:
    md_constraints, md_revisions = _names(erd_md_section())
    html_constraints, html_revisions = _names(erd_html_section())
    assert md_constraints == html_constraints, (
        f"constraint or index names differ: md only {sorted(md_constraints - html_constraints)}, "
        f"html only {sorted(html_constraints - md_constraints)}"
    )
    assert md_revisions == html_revisions
    assert _named_tables(erd_md_section(), html=False) == _named_tables(erd_html_section(), html=True)


def test_every_constraint_the_models_declare_is_named_in_the_knowledge_section() -> None:
    """The reverse direction: a constraint added to the models without an ERD line fails here."""
    declared = set(re.findall(r'name="((?:ck|uq|pk)_[a-z0-9_]+)"', MODELS.read_text(encoding="utf-8")))
    declared |= set(re.findall(r'Index\(\s*"((?:ix|uq)_[a-z0-9_]+)"', MODELS.read_text(encoding="utf-8")))
    assert declared, "no constraint names parsed from models.py"
    md_constraints, _ = _names(erd_md_section())
    for name in sorted(declared):
        assert name in md_constraints, f"models.py declares {name}; the erd.md knowledge section does not name it"


def test_the_knowledge_section_makes_no_patient_or_appointment_claim_it_cannot_back() -> None:
    """No appointment, slot or patient-linked column exists in knowledge_db; the ERD must not show one."""
    models = MODELS.read_text(encoding="utf-8").lower()
    for column in ("patient_id", "appointment_id", "slot_id"):
        assert column not in models, f"models.py gained {column}; the ERD statement 'no patient-linked field' must be revisited"
    md = erd_md_section().lower()
    assert "no appointment" in md or "no patient" in md, "erd.md does not state that no patient-linked field is stored"


def test_the_bootstrap_creates_the_vector_extension_and_the_migration_only_verifies_it() -> None:
    bootstrap = (REPO_ROOT / "infra" / "postgres-init" / "create-service-databases.sh").read_text(encoding="utf-8")
    assert "CREATE EXTENSION IF NOT EXISTS vector" in bootstrap
    baseline = (MIGRATIONS / "knowledge_0001_baseline.py").read_text(encoding="utf-8")
    assert "CREATE EXTENSION" not in baseline.upper().replace("`", "").replace("NEVER CREATES", "")
    for label, section in (("erd.md", erd_md_section()), ("erd.html", erd_html_section())):
        assert "create-service-databases.sh" in section, f"{label}: the bootstrap script is not named"


# --------------------------------------------------------------------------- README


KNOWLEDGE_CONFIG = KNOWLEDGE / "config.py"
EMBEDDER_CONFIG = REPO_ROOT / "services" / "embedder" / "config.py"
SETTINGS_HEADING = "### Part B (knowledge) settings"
PHASE3_SETTINGS_END = "Retired in Phase 1.1"
LIMITS_LABEL = "Part B (knowledge service)"
LIMITS_END = "Carried from Phase 1.1"
TEST_SUBSECTION = "### Part B: ingest and test"
RBAC_LABEL = "**Knowledge search scope (Part B)"
SIBLING_DOCS = (
    "docs/part-b-prd.md",
    "docs/knowledge-runbook.md",
    "docs/knowledge-retrieval-decisions.md",
    "docs/knowledge-nfr.md",
)


def readme() -> str:
    return README.read_text(encoding="utf-8")


def _plain(text: str) -> str:
    """Backticks dropped and whitespace collapsed, so a phrase may wrap or sit in code font."""
    return re.sub(r"\s+", " ", text.replace("`", ""))


def _config_aliases() -> set[str]:
    found: set[str] = set()
    for path in (KNOWLEDGE_CONFIG, EMBEDDER_CONFIG):
        found.update(re.findall(r'validation_alias="((?:KNOWLEDGE|EMBEDDER)_[A-Z0-9_]+)"', path.read_text(encoding="utf-8")))
    return found


def _field_defaults() -> dict[str, object]:
    """alias -> the default the settings class declares (the field default, never an instance value)."""
    from services.embedder.config import EmbedderSettings
    from services.knowledge.config import KnowledgeSettings

    defaults: dict[str, object] = {}
    for cls in (KnowledgeSettings, EmbedderSettings):
        for field in cls.model_fields.values():
            alias = field.validation_alias
            if isinstance(alias, str) and re.fullmatch(r"(?:KNOWLEDGE|EMBEDDER)_[A-Z0-9_]+", alias):
                defaults[alias] = field.default
    return defaults


def settings_slice(text: str) -> str:
    """The Part B settings section: heading to the next line that starts with '## '."""
    assert SETTINGS_HEADING in text, f"README has no {SETTINGS_HEADING!r}"
    assert text.count(SETTINGS_HEADING) == 1
    section = text[text.index(SETTINGS_HEADING) :]
    following = re.search(r"^## ", section, re.MULTILINE)
    return section[: following.start()] if following else section


def settings_rows(section: str) -> list[tuple[list[str], list[str]]]:
    """(variable tokens, default tokens) of each row of the settings table."""
    rows = []
    for line in section.splitlines():
        if not line.startswith("| `"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        assert len(cells) == 4, f"a Part B settings row must have four cells (Variable, Service, Default, Purpose): {line[:80]!r}"
        rows.append((re.findall(r"`([^`]+)`", cells[0]), re.findall(r"`([^`]+)`", cells[2])))
    return rows


def _render_default(value: object) -> str:
    return str(value).lower() if isinstance(value, bool) else str(value)


def test_the_part_b_settings_section_sits_outside_the_phase_3_settings_slice() -> None:
    text = readme()
    assert text.index(PHASE3_SETTINGS_END) < text.index(SETTINGS_HEADING) < text.index("## Technology stack")
    section = settings_slice(text)
    assert "### Phase 3 settings" not in section
    assert not section.rstrip().endswith("## Technology stack")


def test_every_knowledge_and_embedder_alias_the_config_files_define_is_in_the_settings_table() -> None:
    aliases = _config_aliases()
    assert aliases, "no KNOWLEDGE_ or EMBEDDER_ alias parsed from the config files"
    table_names = {name for names, _ in settings_rows(settings_slice(readme())) for name in names}
    for alias in sorted(aliases):
        assert alias in table_names, f"the README Part B settings table does not name {alias}"


def test_every_knowledge_or_embedder_name_in_the_settings_section_is_a_real_alias() -> None:
    aliases = _config_aliases()
    section = settings_slice(readme())
    named = {token for token in re.findall(r"`([^`\n]+)`", section) if re.match(r"(?:KNOWLEDGE|EMBEDDER)_", token)}
    for token in sorted(named):
        assert token in aliases, f"README Part B settings names {token!r}, which no validation_alias defines"
    for names, _ in settings_rows(section):
        for name in names:
            assert name in aliases, f"README Part B settings row names {name!r}, which no validation_alias defines"
            assert name.lower() in source_corpus(), f"README Part B settings: {name!r} is not used by the code"


def test_every_default_in_the_settings_table_is_in_the_code_and_equals_the_declared_default() -> None:
    declared = _field_defaults()
    assert set(declared) == _config_aliases(), "a settings field has no string validation_alias or a default could not be read"
    for names, defaults in settings_rows(settings_slice(readme())):
        assert len(names) == len(defaults), f"{names}: one default token per variable is required, got {defaults}"
        for name, default in zip(names, defaults):
            if "<" in default:  # a placeholder in angle brackets (a password, a repository path)
                continue
            assert default == _render_default(declared[name]), (
                f"README default {default!r} for {name}, the settings class declares {declared[name]!r}"
            )
            if isinstance(declared[name], str):  # a written default must also be literally in the code
                assert default.lower() in source_corpus(), f"README default {default!r} for {name} is not in the code"


def test_the_default_check_bites_when_a_default_is_wrong() -> None:
    declared = _field_defaults()
    assert _render_default(declared["KNOWLEDGE_SEARCH_K_MAX"]) == "20"
    assert _render_default(declared["KNOWLEDGE_SEARCH_K_MAX"]) != "21"
    assert _render_default(declared["EMBEDDER_MAX_BODY_BYTES"]) == "1048576"


def test_the_settings_table_states_the_shipped_embedder_model_and_the_stale_code_default() -> None:
    section = settings_slice(readme())
    assert "all-MiniLM-L6-v2" in section and "MODEL_NAME" in section, "the Compose build args are not mentioned"
    assert "BAAI/bge-small-en-v1.5" in section, "the stale code default is not stated"
    assert _field_defaults()["EMBEDDER_MODEL_NAME"] == "BAAI/bge-small-en-v1.5"
    compose = (REPO_ROOT / "infra" / "docker-compose.yml").read_text(encoding="utf-8")
    assert "MODEL_NAME: sentence-transformers/all-MiniLM-L6-v2" in compose


def test_the_settings_table_bites_when_a_name_is_invented() -> None:
    fabricated = "| `KNOWLEDGE_NOT_A_SETTING` | knowledge | `1` | x |"
    names = {name for names, _ in settings_rows(fabricated) for name in names}
    assert names and not names <= _config_aliases()


def test_the_readme_names_both_knowledge_routes_and_each_exists() -> None:
    from services.gateway.routing import ROUTE_TABLE
    from tests.docs.test_part_b_docs import _router_routes

    text = readme()
    named = set(re.findall(r"\b(GET|POST) (/api/knowledge/[a-z/]+)", text))
    assert {("POST", "/api/knowledge/search"), ("GET", "/api/knowledge/status")} <= named
    routes = _router_routes()
    for method, path in sorted(named):
        assert (method, path) in routes, f"README names {method} {path}; no router decorator defines it"
    assert ("/api/knowledge", "knowledge") in ROUTE_TABLE


def test_the_readme_no_longer_states_the_two_stale_counts() -> None:
    flat = re.sub(r"\s+", " ", readme().lower())
    assert "20 targets" not in flat
    assert "four grafana dashboards" not in flat


_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}


def _dashboard_uids() -> dict[str, str]:
    uids = {}
    for path in sorted((REPO_ROOT / "infra" / "grafana" / "dashboards").glob("*.json")):
        match = re.search(r'"uid":\s*"([^"]+)"', path.read_text(encoding="utf-8"))
        assert match, f"{path.name} has no uid"
        uids[match.group(1)] = path.name
    return uids


def test_the_readme_names_every_provisioned_dashboard_and_any_count_it_states_is_derived() -> None:
    text = readme()
    uids = _dashboard_uids()
    assert "smarthealth-knowledge-retrieval" in uids
    for uid in sorted(uids):
        assert f"`{uid}`" in text, f"README does not name the provisioned dashboard {uid}"
    for token in set(re.findall(r"`(smarthealth-[a-z-]+)`", text)):
        if token in {"smarthealth-knowledge", "smarthealth-embedder", "smarthealth-knowledge-worker", "smarthealth-knowledge-consumer"}:
            continue  # Prometheus job names, not dashboards
        if re.search(rf"`{re.escape(token)}`[^|]*dashboard|dashboard[^|]*`{re.escape(token)}`", text):
            assert token in uids, f"README names the dashboard {token!r}, which is not provisioned"
    for stated in re.findall(r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:provisioned\s+)?Grafana dashboards", text, re.IGNORECASE):
        number = int(stated) if stated.isdigit() else _NUMBER_WORDS[stated.lower()]
        assert number == len(uids), f"README states {stated} Grafana dashboards; {len(uids)} are provisioned"


def _limits_block() -> str:
    text = readme()
    assert LIMITS_LABEL in text, f"README has no Part B limitations label {LIMITS_LABEL!r}"
    start = text.index(LIMITS_LABEL, text.index("## Known limitations"))
    return text[start : text.index(LIMITS_END, start)]


def test_the_part_b_limitations_state_the_unmet_and_unrun_items() -> None:
    block = re.sub(r"\s+", " ", _limits_block())
    lowered = block.lower()
    for requirement in ("KNFR-02", "KNFR-04"):
        index = block.index(requirement)
        assert "not met" in block[index : index + 240].lower(), f"{requirement} is not stated as not met beside its name"
    assert "not run" in lowered and "drill" in lowered
    for needle in ("debezium", "unverified", "human_needed", "no tool re-activates", "d-15", "synthetic"):
        assert needle in lowered, f"the Part B limitations do not mention {needle!r}"
    assert not re.search(r"KNFR-0[24][^.]{0,40}\bmet\b", block.replace("not met", "NOT-M"))


def test_the_readme_links_the_four_sibling_documents() -> None:
    text = readme()
    for relative in SIBLING_DOCS:
        assert relative in text, f"README does not name {relative}"
    assert "docs/architecture.md section 11" in _plain(text)
    for relative in ("docs/knowledge-retrieval-decisions.md", "docs/knowledge-nfr.md", "docs/architecture.md"):
        assert (REPO_ROOT / relative).is_file(), f"README names {relative}; the file does not exist"


def _test_subsection() -> str:
    text = readme()
    assert TEST_SUBSECTION in text, f"README has no {TEST_SUBSECTION!r}"
    section = text[text.index(TEST_SUBSECTION) :]
    following = re.search(r"^## |^### (?!Part B)", section[len(TEST_SUBSECTION) :], re.MULTILINE)
    return section[: len(TEST_SUBSECTION) + following.start()] if following else section


def test_the_ingest_and_test_subsection_names_only_real_modules_flags_and_files() -> None:
    section = _test_subsection()
    ingest_source = (KNOWLEDGE / "ingest_cli.py").read_text(encoding="utf-8")
    assert "services.knowledge.ingest_cli" in section
    for module in set(re.findall(r"python -m (services\.[a-z_.]+)", section)):
        assert (REPO_ROOT / (module.replace(".", "/") + ".py")).is_file(), f"README runs python -m {module}; no such module"
    for flag in set(re.findall(r"(?<![\w-])(--[a-z][a-z-]+)", section)):
        if flag in {"--build", "--network"}:
            continue
        assert flag in ingest_source or flag in {"--format", "--live-diagnostic"}, f"README names the flag {flag}; ingest_cli does not define it"
    for relative in set(re.findall(r"\b(tests/[A-Za-z0-9_/.*-]+\.py)", section)):
        if "*" in relative:
            assert list(REPO_ROOT.glob(relative)), f"README names {relative}; it matches no file"
        else:
            assert (REPO_ROOT / relative).is_file(), f"README names {relative}; the file does not exist"
    assert "tests/knowledge/relevance/test_real_model_bar.py" in section
    assert "tests/e2e/test_knowledge_*.py" in section
    for exit_code in ("0", "1", "2", "3", "4"):
        assert re.search(rf"\b{exit_code}\b", section), f"the exit code {exit_code} is not described"


def test_the_readme_rbac_summary_equals_role_audiences() -> None:
    from services.knowledge.scope import ROLE_AUDIENCES

    text = readme()
    assert RBAC_LABEL in text, f"README has no {RBAC_LABEL!r} paragraph"
    start = text.index(RBAC_LABEL)
    block = text[start : text.index("Not routed by the gateway", start)]
    parsed: dict[str, frozenset[str]] = {}
    for line in block.splitlines():
        match = re.match(r"- ((?:`[a-z_]+`(?:, | and )?)+):\s*((?:`[a-z]+`(?:, | and )?)+)\s*$", line)
        if match:
            audiences = frozenset(re.findall(r"`([a-z]+)`", match.group(2)))
            for role in re.findall(r"`([a-z_]+)`", match.group(1)):
                parsed[role] = audiences
    assert parsed == {role: frozenset(audiences) for role, audiences in ROLE_AUDIENCES.items()}
    assert "docs/architecture.md section 11" in _plain(block)


def _part_b_readme_text() -> str:
    text = readme()
    return "\n".join(
        (settings_slice(text), _limits_block(), _test_subsection(), text[text.index(RBAC_LABEL) : text.index(RBAC_LABEL) + 1500])
    )


def test_no_part_b_readme_sentence_claims_a_compliance_outcome_without_a_negation() -> None:
    from tests.docs.test_part_b_docs import compliance_claims

    assert compliance_claims(_part_b_readme_text()) == []


def test_no_secret_shaped_value_is_written_in_the_readme() -> None:
    text = readme()
    assert not re.search(r"BEGIN [A-Z ]*PRIVATE KEY", text)
    for url in re.findall(r"[a-z+]+://[A-Za-z0-9_]+:([^@\s/]+)@", text):
        assert url.startswith("<") or url == "...", f"the README prints a database URL with a non-placeholder password: {url[:4]}..."
    part_b = _part_b_readme_text()
    assert not re.search(r"changeme|password\s*[:=]\s*[^<\s]|secret\s*[:=]\s*[^<\s]", part_b, re.IGNORECASE)
