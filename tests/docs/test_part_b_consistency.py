"""The Part B documents agree with each other and with the measured verdicts (plan 09-07, KDOC-01 to KDOC-03).

Each Part B doc was written by a different plan. This module reads them side by side and checks four
things, and nothing more:

* the nine decisions carry the same ids and canonical titles in the PRD, the decision record, section 11
  of `docs/architecture.md` and the dashboard;
* every `docs/` path the Part B docs name exists, and the entry points link the PRD and the runbook;
* the KNFR verdicts stated anywhere agree with `docs/knowledge-nfr.md` (KNFR-02 and KNFR-04 are not met);
* the KDOC rows of the PRD name the artifacts of this phase and never read as a plain Complete (OD-9-5),
  and no PEM header, placeholder password or email address sits in the new docs.

It proves that the text agrees. It does not prove that any mapped test passes, and it claims nothing about
which controls Emumba operates.
"""

from __future__ import annotations

import html as html_lib
import re
from pathlib import Path

import pytest

from tests.docs.test_part_b_docs import part_b_markdown
from tests.docs.test_part_b_traceability import prd_rows

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS = REPO_ROOT / "docs"
PRD = DOCS / "part-b-prd.md"
RECORD = DOCS / "knowledge-retrieval-decisions.md"
RUNBOOK = DOCS / "knowledge-runbook.md"
NFR = DOCS / "knowledge-nfr.md"
DASHBOARD = DOCS / "architecture-dashboard.html"
README = REPO_ROOT / "README.md"

# The canonical Part B decision list (the PRD, the decision record, section 11 and the dashboard use it).
PB_DECISIONS = {
    "PB-1": "pgvector as the vector store",
    "PB-2": "Local embedding model",
    "PB-3": "Own retrieval code with a LangChain adapter",
    "PB-4": "Temporal over Celery for ingestion and sync",
    "PB-5": "Separate memory-capped embedder",
    "PB-6": "De-identification and the appointment interpretation",
    "PB-7": "Availability as templates",
    "PB-8": "SQL-level authorization",
    "PB-9": "Sync-plus-event freshness",
}

KNFR_IDS = ("KNFR-01", "KNFR-02", "KNFR-03", "KNFR-04")


# --------------------------------------------------------------------------- helpers


def _flat(text: str) -> str:
    """Lower-cased text with runs of whitespace collapsed to one space."""
    return re.sub(r"\s+", " ", text).strip().lower()


def dashboard_text() -> str:
    """Dashboard text with comments, scripts, styles and tags removed and entities unescaped."""
    raw = DASHBOARD.read_text(encoding="utf-8")
    raw = re.sub(r"<!--.*?-->", " ", raw, flags=re.DOTALL)
    raw = re.sub(r"<(script|style)\b.*?</\1>", " ", raw, flags=re.DOTALL | re.IGNORECASE)
    return html_lib.unescape(re.sub(r"<[^>]+>", " ", raw))


def part_b_texts() -> dict[str, str]:
    """The five places the nine decisions are stated, by label."""
    return {
        "docs/part-b-prd.md": PRD.read_text(encoding="utf-8"),
        "docs/knowledge-retrieval-decisions.md": RECORD.read_text(encoding="utf-8"),
        "docs/architecture.md section 11": part_b_markdown(),
        "docs/architecture-dashboard.html": dashboard_text(),
    }


def verdict_texts() -> dict[str, str]:
    """Every Part B document that may state a KNFR verdict, by label (the NFR page itself excluded)."""
    texts = part_b_texts()
    texts["README.md"] = README.read_text(encoding="utf-8")
    return texts


def backticked_docs_paths(text: str) -> set[str]:
    """`docs/...` paths in backticks or in markdown link targets, without an anchor."""
    found: set[str] = set()
    for token in re.findall(r"`([^`\n]+)`", text) + re.findall(r"\]\(([^)\s]+)\)", text):
        token = token.split("#", 1)[0].strip()
        if re.fullmatch(r"docs/[A-Za-z0-9_./-]+", token) and not token.endswith("/"):
            found.add(token)
    return found


def dashboard_hrefs() -> set[str]:
    """Relative non-anchor hrefs of the dashboard, resolved against docs/."""
    raw = DASHBOARD.read_text(encoding="utf-8")
    hrefs: set[str] = set()
    for href in re.findall(r'href="([^"]*)"', raw):
        href = href.split("#", 1)[0]
        if not href or re.match(r"[a-z][a-z0-9+.-]*:", href, re.IGNORECASE) or href.startswith("//"):
            continue
        hrefs.add(href)
    return hrefs


def _nfr_verdicts() -> dict[str, bool]:
    """KNFR id -> True when docs/knowledge-nfr.md measured it as met (False: not met), from its table."""
    verdicts: dict[str, bool] = {}
    for line in NFR.read_text(encoding="utf-8").splitlines():
        match = re.match(r"\|\s*(KNFR-0\d)\s*\|", line)
        if not match:
            continue
        measured = re.search(r"\*\*Measured [^*]*?,\s*(not met|met)\*\*", line)
        assert measured, f"{match.group(1)}: no '**Measured <date>, met|not met**' verdict in the NFR table row"
        verdicts[match.group(1)] = measured.group(1) == "met"
    assert set(verdicts) == set(KNFR_IDS), f"the NFR table holds {sorted(verdicts)}, expected {KNFR_IDS}"
    return verdicts


def _clauses(text: str) -> list[str]:
    """Sentence and semicolon clauses, so that 'KNFR-01 ... met; KNFR-02 ... not met' is read per clause."""
    flat = re.sub(r"\s+", " ", text)
    return [c.strip() for c in re.split(r"(?<=[.!?])\s+|;\s+|\s+\|\s+", flat) if c.strip()]


_NOT_MET = re.compile(r"\bnot met\b|\bunmet\b|\bmissed\b|\bnot shown\b", re.IGNORECASE)
_MET = re.compile(r"\bmet\b", re.IGNORECASE)
_DEFINITION = re.compile(r"\bmet (?:only )?(?:if|when)\b", re.IGNORECASE)


def verdict_claims(text: str) -> list[tuple[str, str, str]]:
    """(KNFR id, 'met' | 'not met', clause) for each clause that names exactly the ids it gives a verdict to.

    A clause that names several ids ('KNFR-02 and KNFR-04 are not met') gives the verdict to all of them.
    A clause carrying both 'met' and 'not met' is split at the first 'not met' word so each id takes the
    nearest verdict to its right; the NFR page style is one verdict word per clause, which is what this reads.
    """
    claims: list[tuple[str, str, str]] = []
    for clause in _clauses(text):
        ids = re.findall(r"KNFR-0\d", clause)
        if not ids or _DEFINITION.search(clause):
            # a clause that defines when a verdict would hold ('met only if its rule holds') states no verdict
            continue
        has_not_met = bool(_NOT_MET.search(clause))
        without_not = _NOT_MET.sub(" ", clause)
        has_met = bool(_MET.search(without_not))
        if has_met and has_not_met:
            # mixed clause: read id by id, each takes the first verdict word that follows it
            for match in re.finditer(r"(KNFR-0\d)(.*?)(?=KNFR-0\d|$)", clause):
                tail = match.group(2)
                if _NOT_MET.search(tail):
                    claims.append((match.group(1), "not met", clause))
                elif _MET.search(tail):
                    claims.append((match.group(1), "met", clause))
        elif has_not_met:
            claims.extend((i, "not met", clause) for i in dict.fromkeys(ids))
        elif has_met:
            claims.extend((i, "met", clause) for i in dict.fromkeys(ids))
    return claims


# --------------------------------------------------------------------------- the nine decisions


@pytest.mark.parametrize("pb_id", sorted(PB_DECISIONS))
def test_each_decision_has_the_same_id_and_title_everywhere(pb_id: str) -> None:
    title = PB_DECISIONS[pb_id].lower()
    missing = [label for label, text in part_b_texts().items() if f"{pb_id.lower()} {title}" not in _flat(text)]
    assert not missing, f"{pb_id} '{PB_DECISIONS[pb_id]}' is missing (id and canonical title together) from: {missing}"


def test_no_other_pb_id_appears_in_the_decision_lists() -> None:
    """The four places list PB-1 to PB-9 and no tenth id."""
    for label, text in part_b_texts().items():
        ids = set(re.findall(r"\bPB-\d+\b", text))
        extra = ids - set(PB_DECISIONS)
        assert not extra, f"{label} names decision ids outside PB-1 to PB-9: {sorted(extra)}"


# --------------------------------------------------------------------------- the cross-links


def _doc_paths_exist(paths: set[str], label: str) -> None:
    missing = sorted(p for p in paths if not (REPO_ROOT / p).exists())
    assert not missing, f"{label} names docs paths that do not exist: {missing}"


def test_docs_paths_named_in_the_part_b_docs_exist() -> None:
    sources = {
        "docs/part-b-prd.md": PRD.read_text(encoding="utf-8"),
        "docs/knowledge-runbook.md": RUNBOOK.read_text(encoding="utf-8"),
        "docs/architecture.md section 11": part_b_markdown(),
        "README.md": README.read_text(encoding="utf-8"),
    }
    for label, text in sources.items():
        paths = backticked_docs_paths(text)
        assert paths, f"{label} names no docs/ path at all, which looks like a broken extraction"
        _doc_paths_exist(paths, label)


def test_dashboard_hrefs_resolve_and_link_the_three_part_b_docs() -> None:
    hrefs = dashboard_hrefs()
    missing = sorted(h for h in hrefs if not (DOCS / h).exists())
    assert not missing, f"dashboard hrefs that do not resolve against docs/: {missing}"
    for required in ("part-b-prd.md", "knowledge-runbook.md", "knowledge-retrieval-decisions.md"):
        assert required in hrefs, f"the dashboard does not link {required}"


def test_section_11_and_readme_name_the_prd_and_the_runbook() -> None:
    for label, text in (("docs/architecture.md section 11", part_b_markdown()), ("README.md", README.read_text("utf-8"))):
        paths = backticked_docs_paths(text)
        for required in ("docs/part-b-prd.md", "docs/knowledge-runbook.md"):
            assert required in paths, f"{label} does not name {required}"


def test_the_runbook_exists_and_is_linked_from_the_decision_record_or_the_prd() -> None:
    assert RUNBOOK.is_file() and RUNBOOK.stat().st_size > 0
    linked = "docs/knowledge-runbook.md" in backticked_docs_paths(PRD.read_text(encoding="utf-8")) or (
        "knowledge-runbook.md" in RECORD.read_text(encoding="utf-8")
    )
    assert linked, "neither the PRD nor the decision record names the runbook"


# --------------------------------------------------------------------------- the verdicts


def test_the_nfr_page_states_knfr_02_and_04_not_met() -> None:
    verdicts = _nfr_verdicts()
    assert verdicts["KNFR-02"] is False and verdicts["KNFR-04"] is False, verdicts


def test_the_claim_reader_reads_mixed_and_plain_clauses() -> None:
    sample = "KNFR-01 and KNFR-03 were measured as met; KNFR-02 and KNFR-04 are not met. KNFR-04 is not met on cadence."
    got = {(i, v) for i, v, _ in verdict_claims(sample)}
    assert got == {("KNFR-01", "met"), ("KNFR-03", "met"), ("KNFR-02", "not met"), ("KNFR-04", "not met")}
    assert verdict_claims("KNFR-02 is met on the live index.") == [("KNFR-02", "met", "KNFR-02 is met on the live index.")]
    assert verdict_claims("Each NFR is met only if its rule holds (for example KNFR-04: both samples within 120 s).") == []
    mixed = verdict_claims("KNFR-01 met, KNFR-02 not met")
    assert {(i, v) for i, v, _ in mixed} == {("KNFR-01", "met"), ("KNFR-02", "not met")}


def test_every_stated_knfr_verdict_agrees_with_the_nfr_page() -> None:
    expected = _nfr_verdicts()
    disagreements: list[str] = []
    for label, text in verdict_texts().items():
        for knfr_id, verdict, clause in verdict_claims(text):
            if (verdict == "met") != expected[knfr_id]:
                disagreements.append(f"{label}: {knfr_id} stated '{verdict}', the NFR page says "
                                     f"'{'met' if expected[knfr_id] else 'not met'}': {clause[:160]}")
    assert not disagreements, "\n".join(disagreements)


def test_the_part_b_docs_state_knfr_02_and_04_not_met_somewhere() -> None:
    for label in ("docs/part-b-prd.md", "docs/architecture.md section 11", "docs/architecture-dashboard.html"):
        claims = {(i, v) for i, v, _ in verdict_claims(part_b_texts()[label])}
        assert ("KNFR-02", "not met") in claims, f"{label} does not state KNFR-02 not met"
        assert ("KNFR-04", "not met") in claims, f"{label} does not state KNFR-04 not met"


# --------------------------------------------------------------------------- the KDOC rows


def _kdoc_rows() -> dict[str, tuple[str, ...]]:
    rows = {row.id: row.cells for row in prd_rows() if row.id.startswith("KDOC-")}
    assert set(rows) == {"KDOC-01", "KDOC-02", "KDOC-03"}, sorted(rows)
    return rows


KDOC_NEEDED = {
    "KDOC-01": (
        "tests/docs/test_part_b_docs.py",
        "tests/docs/test_part_b_readme_erd.py",
        "tests/docs/test_part_b_decision_record.py",
        "tests/docs/test_part_b_consistency.py",
    ),
    "KDOC-02": (
        "docs/knowledge-runbook.md",
        "tests/docs/test_knowledge_runbook.py",
        "tests/knowledge/chunking/test_model_change_hash.py",
        "tests/docs/test_dashboard.py",
    ),
    "KDOC-03": ("docs/part-b-prd.md", "tests/docs/test_part_b_traceability.py"),
}


@pytest.mark.parametrize("req_id", sorted(KDOC_NEEDED))
def test_kdoc_rows_name_every_artifact_of_this_phase(req_id: str) -> None:
    cells = _kdoc_rows()[req_id]
    row_text = " ".join(cells)
    for path in KDOC_NEEDED[req_id]:
        assert f"`{path}`" in row_text, f"{req_id} row does not name {path}"
        assert (REPO_ROOT / path).is_file(), f"{path} named by {req_id} does not exist"


def kdoc_status_problems(req_id: str, status: str) -> list[str]:
    """What is wrong with a KDOC status cell. Phase 9 closed on 2026-12-14 after the owner's answers.

    A KDOC row must say it was verified on that date, must keep saying D-15 was not run, and must never read as
    a plain Complete. KDOC-02 must also keep the accepted criterion 2 deviation: no re-activation tool and no
    live rehearsal. The old "not yet verified" and "verification pending" wording must be gone.
    """
    low = status.strip().lower()
    problems: list[str] = []
    if low == "complete" or low.startswith("complete"):
        problems.append("reads as a plain Complete")
    if "verified 2026-12-14" not in low:
        problems.append("does not say 'verified 2026-12-14'")
    for stale in ("not yet verified", "verification pending"):
        if stale in low:
            problems.append(f"still says {stale!r}")
    if "d-15 not run" not in low:
        problems.append("does not say 'D-15 not run'")
    if req_id == "KDOC-02":
        for needle in ("accepted as a documented deviation", "no re-activation tool", "no live rehearsal"):
            if needle not in low:
                problems.append(f"KDOC-02 does not say {needle!r}")
    return problems


@pytest.mark.parametrize("req_id", sorted(KDOC_NEEDED))
def test_kdoc_status_is_never_a_plain_complete(req_id: str) -> None:
    status = _kdoc_rows()[req_id][0]
    assert not kdoc_status_problems(req_id, status), (req_id, status, kdoc_status_problems(req_id, status))


def test_the_kdoc_status_check_bites() -> None:
    """The check the real rows go through must refuse a plain Complete, or the guard passes vacuously."""
    good = (
        "Phase 9: verified 2026-12-14; criterion 2 rollback half accepted as a documented deviation (OD-9-1): "
        "no re-activation tool, no live rehearsal; D-15 not run (OD-9-4)"
    )
    assert kdoc_status_problems("KDOC-02", good) == []
    assert kdoc_status_problems("KDOC-02", "Complete")
    assert kdoc_status_problems("KDOC-02", "Complete: verified 2026-12-14; D-15 not run")
    assert kdoc_status_problems("KDOC-02", "Phase 9: verified 2026-12-14; D-15 not run (OD-9-4)")
    assert kdoc_status_problems("KDOC-02", good.replace("no live rehearsal", "rehearsed"))
    assert kdoc_status_problems("KDOC-03", "Phase 9: not yet verified; verification pending")
    assert kdoc_status_problems("KDOC-01", "Phase 9: verified 2026-12-14; accepted")


# --------------------------------------------------------------------------- hygiene


_PEM = re.compile(r"-----BEGIN [A-Z ]*(?:PRIVATE KEY|CERTIFICATE)-----")
_PASSWORD = re.compile(r"\b(?:password|passwd|secret)\b\s*[:=]\s*[\"']?[^\s\"'<>{}$`]{4,}", re.IGNORECASE)
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z]{2,}")


def test_no_key_material_placeholder_password_or_email_in_the_new_docs() -> None:
    sources = {
        "docs/part-b-prd.md": PRD.read_text(encoding="utf-8"),
        "docs/knowledge-runbook.md": RUNBOOK.read_text(encoding="utf-8"),
        "docs/architecture.md section 11": part_b_markdown(),
        "docs/architecture-dashboard.html": DASHBOARD.read_text(encoding="utf-8"),
    }
    problems: list[str] = []
    for label, text in sources.items():
        for name, pattern in (("PEM header", _PEM), ("password-like assignment", _PASSWORD), ("email address", _EMAIL)):
            for match in pattern.finditer(text):
                problems.append(f"{label}: {name}: {match.group(0)[:60]!r}")
    assert not problems, "\n".join(problems)
