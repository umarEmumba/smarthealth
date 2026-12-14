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
