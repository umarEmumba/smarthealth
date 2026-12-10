"""Golden-query set v0: schema, minimums, manifest pin, corpus consistency, roles (05-05, D-35, A18).

The committed YAML is validated against the committed manifest and the corpus content spec.
Negative tests feed modified copies of the loaded set and assert each defect is reported.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from pathlib import Path

import pytest
from pydantic import ValidationError

from libs.auth.roles import Role
from scripts.corpus_content import CATALOG_SEED, Heading, TwoColumn, all_text, build_corpus
from services.knowledge.corpus.manifest import CorpusManifest, load_manifest
from services.knowledge.golden import (
    BUCKET_MINIMUMS,
    ROLE_AUDIENCES,
    ExpectedEntity,
    GoldenSet,
    load_golden,
    validate_golden,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
CORPUS = REPO_ROOT / "data" / "corpus"
GOLDEN = load_golden()
AUDIENCES = ("public", "staff", "admin")


def _headings() -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}
    for spec in build_corpus().documents:
        titles = {e.text for e in spec.elements if isinstance(e, Heading)}
        titles |= {e.title for e in spec.elements if isinstance(e, TwoColumn) and e.title}
        result[spec.document_id] = titles
    return result


def _catalog_names() -> dict[str, set[str]]:
    departments: set[str] = set()
    providers: set[str] = set()
    for clinic in CATALOG_SEED.values():
        for department in clinic.departments:
            departments.add(department.name)
            providers.update(p.full_name for p in department.providers)
    return {"department": departments, "provider": providers}


@pytest.fixture(scope="module")
def manifest() -> CorpusManifest:
    return load_manifest(CORPUS)


def _problems(golden: GoldenSet, manifest: CorpusManifest) -> list[str]:
    texts = {spec.document_id: all_text(spec) for spec in build_corpus().documents}
    return validate_golden(golden, manifest, _headings(), texts, _catalog_names())


def _with(change) -> GoldenSet:
    data = GOLDEN.model_dump(mode="json")
    change(data)
    return GoldenSet.model_validate(data)


def _query(data: dict, query_id: str) -> dict:
    return next(q for q in data["queries"] if q["id"] == query_id)


# --- the committed set -----------------------------------------------------------------


def test_committed_set_is_consistent_with_the_corpus(manifest: CorpusManifest) -> None:
    assert _problems(GOLDEN, manifest) == []


def test_manifest_pin_matches_the_committed_manifest() -> None:
    actual = hashlib.sha256((CORPUS / "manifest.json").read_bytes()).hexdigest()
    assert GOLDEN.corpus_manifest_sha256 == actual, "corpus_manifest_sha256 differs: re-review the set"


def test_review_fields_are_coherent() -> None:
    assert GOLDEN.status in {"draft", "reviewed"}
    if GOLDEN.status == "reviewed":
        assert GOLDEN.reviewed_by and GOLDEN.reviewed_at
    else:
        assert GOLDEN.reviewed_by is None and GOLDEN.reviewed_at is None


def test_bucket_minimums_and_size() -> None:
    counts = Counter(q.bucket for q in GOLDEN.queries)
    for bucket, minimum in BUCKET_MINIMUMS.items():
        assert counts[bucket] >= minimum, bucket
    assert 40 <= len(GOLDEN.queries) <= 50


def test_catalog_expectations_present() -> None:
    entities = [e for q in GOLDEN.queries for e in q.expected if isinstance(e, ExpectedEntity)]
    assert 2 <= len(entities) <= 6


def test_role_audiences_match_the_role_enum() -> None:
    assert set(ROLE_AUDIENCES) == {r.value for r in Role}


def test_committed_file_has_a_query_for_each_role() -> None:
    assert {q.role for q in GOLDEN.queries} == {r.value for r in Role}


# --- role and audience (A18) -----------------------------------------------------------


@pytest.mark.parametrize("role", sorted({q.role for q in GOLDEN.queries}))
def test_every_role_in_the_file_is_checked(role: str, manifest: CorpusManifest) -> None:
    picked = {}
    for audience in AUDIENCES:
        picked[audience] = next(
            d.document_id for d in manifest.documents if d.audience == audience and d.clinic_slug is None
        )

    def edit(data: dict) -> None:
        template = dict(_query(data, "para-001"))
        data["queries"] = [
            {
                **template,
                "id": f"para-9{index}",
                "role": role,
                "clinic": None,
                "expected": [{"document_id": picked[audience], "grade": 3}],
            }
            for index, audience in enumerate(AUDIENCES)
        ]

    problems = _problems(_with(edit), manifest)
    flagged = {
        audience
        for index, audience in enumerate(AUDIENCES)
        if any(p.startswith(f"para-9{index}:") and "not visible to role" in p for p in problems)
    }
    assert flagged == set(AUDIENCES) - ROLE_AUDIENCES[role]


# --- negative cases --------------------------------------------------------------------


def test_duplicate_id_is_reported(manifest: CorpusManifest) -> None:
    golden = _with(lambda d: d["queries"].append(dict(_query(d, "para-001"))))
    assert any("para-001: duplicate id" in p for p in _problems(golden, manifest))


def test_unknown_document_is_reported(manifest: CorpusManifest) -> None:
    def edit(data: dict) -> None:
        _query(data, "para-001")["expected"][0]["document_id"] = "no-such-document"

    assert any("para-001" in p and "not in the manifest" in p for p in _problems(_with(edit), manifest))


def test_unknown_section_is_reported(manifest: CorpusManifest) -> None:
    def edit(data: dict) -> None:
        _query(data, "para-001")["expected"][0]["section"] = "99. Not a heading"

    assert any("para-001" in p and "not a heading" in p for p in _problems(_with(edit), manifest))


def test_cross_clinic_expectation_is_reported(manifest: CorpusManifest) -> None:
    def edit(data: dict) -> None:
        _query(data, "filt-001")["expected"][0]["document_id"] = "clinic-b-billing-cancellation-override"
        _query(data, "filt-001")["expected"][0]["section"] = None

    assert any("filt-001" in p and "another clinic" in p for p in _problems(_with(edit), manifest))


def test_unknown_role_is_reported(manifest: CorpusManifest) -> None:
    def edit(data: dict) -> None:
        _query(data, "para-001")["role"] = "superuser"

    assert any("para-001" in p and "ROLE_AUDIENCES" in p for p in _problems(_with(edit), manifest))


def test_bucket_under_minimum_is_reported(manifest: CorpusManifest) -> None:
    golden = _with(lambda d: d.update(queries=[q for q in d["queries"] if q["bucket"] != "out_of_scope"]))
    assert any("bucket out_of_scope" in p for p in _problems(golden, manifest))


def test_exact_term_absent_from_document_is_reported(manifest: CorpusManifest) -> None:
    def edit(data: dict) -> None:
        _query(data, "exact-001")["term"] = "Zebra crossing"

    assert any("exact-001" in p and "term is absent" in p for p in _problems(_with(edit), manifest))


def test_out_of_scope_with_expected_is_reported(manifest: CorpusManifest) -> None:
    def edit(data: dict) -> None:
        _query(data, "oos-001")["expected"] = [{"document_id": "network-faq", "grade": 1}]

    assert any("oos-001" in p and "empty expected" in p for p in _problems(_with(edit), manifest))


def test_unknown_catalog_entity_is_reported(manifest: CorpusManifest) -> None:
    def edit(data: dict) -> None:
        _query(data, "cross-003")["expected"][2]["entity_name"] = "Dentistry"

    assert any("cross-003" in p and "catalog roster" in p for p in _problems(_with(edit), manifest))


def test_extra_score_key_is_rejected_by_the_schema() -> None:
    data = GOLDEN.model_dump(mode="json")
    data["queries"][0]["score"] = 0.9
    with pytest.raises(ValidationError):
        GoldenSet.model_validate(data)
