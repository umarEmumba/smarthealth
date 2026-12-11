"""Corpus coverage, hard cases, content scan and manifest refusal paths (05-01, ING-01).

Each refusal case works on a copy under tmp_path, never on data/corpus. The content scan copies
the patient-shaped detector of services/knowledge/phi_guard.py (A16); since the 05 review (WR-05)
it runs the full detector rather than a copy, so a pattern added there is applied to the corpus here.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from zoneinfo import ZoneInfo

import pdfplumber
import pytest

from scripts.corpus_content import (
    CATALOG_SEED,
    CLINIC_NAMES,
    Heading,
    HiddenText,
    ImagePage,
    PageBreak,
    Para,
    Table,
    TwoColumn,
    all_text,
    build_corpus,
)
from services.knowledge.corpus.manifest import (
    FIXTURES_DIR,
    MAX_PAGES,
    MAX_PDF_BYTES,
    CorpusManifest,
    ManifestHashMismatch,
    ManifestInvalid,
    UnmanifestedFile,
    UnsafeManifestPath,
    assert_no_unmanifested,
    find_unmanifested,
    load_manifest,
    read_verified_bytes,
    resolve_document_path,
)
from services.knowledge.phi_guard import PHONE_PATTERN, find_patient_shaped

REPO_ROOT = Path(__file__).resolve().parents[3]
CORPUS = REPO_ROOT / "data" / "corpus"
FIXTURES = CORPUS / FIXTURES_DIR

EXPECTED_DOCUMENTS = {
    "network-service-catalogue": ("catalogue", "public", None),
    "network-appointment-policy": ("policy", "public", None),
    "network-billing-cancellation-policy": ("policy", "public", None),
    "network-faq": ("faq", "public", None),
    "clinic-a-policies": ("policy", "public", "clinic-a"),
    "clinic-a-provider-bios": ("bios", "public", "clinic-a"),
    "clinic-a-faq": ("faq", "public", "clinic-a"),
    "clinic-b-policies": ("policy", "public", "clinic-b"),
    "clinic-b-provider-bios": ("bios", "public", "clinic-b"),
    "clinic-b-billing-cancellation-override": ("policy", "public", "clinic-b"),
    "clinic-b-front-desk-procedures": ("policy", "staff", "clinic-b"),
    "staff-escalation-refund-procedure": ("policy", "staff", None),
    "admin-records-access-review": ("policy", "admin", None),
}
EXPECTED_FIXTURES = {
    "fixture-two-column",
    "fixture-table-span",
    "fixture-furniture",
    "fixture-furniture-two-page",
    "fixture-image-only",
    "fixture-hidden-text",
    "fixture-render-mode-3",
}

# The three original patterns, kept as named aliases; the full detector is also run over every text.
DIGIT_RUN = re.compile(r"\d{6,}")
AT_SIGN = re.compile(r"@")
PHONE = PHONE_PATTERN  # relaxed by the 05 review (WR-05); the detector itself is the single source
FORBIDDEN_WORDS = ("mrn", "date of birth", "appointment id")


@pytest.fixture(scope="module")
def manifest() -> CorpusManifest:
    return load_manifest(CORPUS)


@pytest.fixture(scope="module")
def fixtures_manifest() -> CorpusManifest:
    return load_manifest(FIXTURES)


@pytest.fixture(scope="module")
def spec():
    return build_corpus()


@pytest.fixture
def corpus_copy(tmp_path: Path) -> Path:
    target = tmp_path / "corpus"
    shutil.copytree(CORPUS, target)
    return target


def _documents(spec) -> dict:
    return {document.document_id: document for document in spec.documents}


def _fixtures(spec) -> dict:
    return {document.document_id: document for document in spec.fixtures}


# --- membership, coverage and page counts -------------------------------------------------


def test_the_default_manifest_lists_exactly_the_thirteen_documents(manifest: CorpusManifest) -> None:
    assert 10 <= len(manifest.documents) <= 14
    actual = {d.document_id: (d.doc_type, d.audience, d.clinic_slug) for d in manifest.documents}
    assert actual == EXPECTED_DOCUMENTS
    assert manifest.clinics == CLINIC_NAMES == {
        "clinic-a": "Northbridge Family Clinic",
        "clinic-b": "Riverside Diagnostic Centre",
    }


def test_coverage_spans_clinics_audiences_and_document_types(manifest: CorpusManifest) -> None:
    documents = manifest.documents
    assert any(d.clinic_slug == "clinic-a" for d in documents)
    assert any(d.clinic_slug == "clinic-b" for d in documents)
    assert any(d.clinic_slug is None for d in documents)
    assert any(d.audience == "staff" for d in documents)
    assert any(d.audience == "admin" for d in documents)
    assert {d.doc_type for d in documents} == {"catalogue", "policy", "faq", "bios"}


def test_every_corpus_document_has_at_least_two_pages(manifest: CorpusManifest) -> None:
    assert [d.document_id for d in manifest.documents if d.pages < 2] == []


def test_the_fixtures_manifest_lists_exactly_the_seven_fixtures(
    manifest: CorpusManifest, fixtures_manifest: CorpusManifest
) -> None:
    assert {d.document_id for d in fixtures_manifest.documents} == EXPECTED_FIXTURES
    assert not EXPECTED_FIXTURES & {d.document_id for d in manifest.documents}
    assert not any(d.path.startswith(FIXTURES_DIR) for d in manifest.documents)


def test_committed_files_match_the_generator_listing(manifest: CorpusManifest, fixtures_manifest: CorpusManifest) -> None:
    assert sorted(p.name for p in CORPUS.glob("*.pdf")) == sorted(d.path for d in manifest.documents)
    assert sorted(p.name for p in FIXTURES.glob("*.pdf")) == sorted(d.path for d in fixtures_manifest.documents)
    assert find_unmanifested(CORPUS, manifest) == []
    assert find_unmanifested(FIXTURES, fixtures_manifest) == []
    for root, loaded in ((CORPUS, manifest), (FIXTURES, fixtures_manifest)):
        for entry in loaded.documents:
            assert read_verified_bytes(root, entry)


def test_manifest_pages_match_the_pdf_and_every_page_has_the_running_header_and_footer(
    manifest: CorpusManifest, spec
) -> None:
    documents = _documents(spec)
    for entry in manifest.documents:
        header = documents[entry.document_id].header_text
        with pdfplumber.open(CORPUS / entry.path) as pdf:
            assert len(pdf.pages) == entry.pages, entry.document_id
            for number, page in enumerate(pdf.pages, start=1):
                text = page.extract_text() or ""
                assert header in text, (entry.document_id, number)
                assert f"Synthetic demo content | Page {number} of {entry.pages}" in text, (
                    entry.document_id,
                    number,
                )


# --- hard cases in the specification and in the bytes -------------------------------------


def test_the_catalogue_holds_a_four_column_table_that_spans_two_pages_with_a_repeated_header(
    spec, manifest: CorpusManifest
) -> None:
    catalogue = _documents(spec)["network-service-catalogue"]
    tables = [element for element in catalogue.elements if isinstance(element, Table)]
    assert len(tables) == 1
    assert tables[0].header == ("Service", "Department", "Duration (min)", "Fee (USD)")
    assert 60 <= len(tables[0].rows) <= 70
    entry = next(d for d in manifest.documents if d.document_id == "network-service-catalogue")
    with pdfplumber.open(CORPUS / entry.path) as pdf:
        found = [page.extract_tables() for page in pdf.pages]
    assert all(found), "the ruled table must be found on every page of the catalogue"
    first_rows = [tables_on_page[0][0] for tables_on_page in found]
    assert all(row == list(tables[0].header) for row in first_rows), first_rows


def test_clinic_a_policies_holds_a_two_column_element_and_a_two_sided_page(spec, manifest: CorpusManifest) -> None:
    clinic_a = _documents(spec)["clinic-a-policies"]
    assert sum(isinstance(element, TwoColumn) for element in clinic_a.elements) == 1
    entry = next(d for d in manifest.documents if d.document_id == "clinic-a-policies")
    middle = 612 / 2
    two_column_pages = []
    with pdfplumber.open(CORPUS / entry.path) as pdf:
        for number, page in enumerate(pdf.pages, start=1):
            words = [w for w in page.extract_words() if 64 < w["top"] < 728]  # outside the margin bands
            straddling = [w for w in words if w["x0"] < middle - 6 and w["x1"] > middle + 6]
            lines: dict[int, list[dict]] = {}
            for word in words:
                lines.setdefault(round(word["top"] / 3), []).append(word)
            two_sided = [
                line
                for line in lines.values()
                if any(w["x1"] < middle - 6 for w in line) and any(w["x0"] > middle + 6 for w in line)
            ]
            if len(two_sided) >= 5 and not straddling:
                two_column_pages.append(number)
    assert two_column_pages == [2]


def test_the_fixture_specifications_carry_their_hard_cases(spec) -> None:
    fixtures = _fixtures(spec)
    assert set(fixtures) == EXPECTED_FIXTURES
    hidden = [e for e in fixtures["fixture-hidden-text"].elements if isinstance(e, HiddenText)]
    assert sorted(e.kind for e in hidden) == ["near_white", "off_page", "tiny", "white"]
    assert len({e.text for e in hidden}) == 4
    image_elements = fixtures["fixture-image-only"].elements
    assert sum(isinstance(e, ImagePage) for e in image_elements) == 1
    assert isinstance(image_elements[-1], ImagePage) and isinstance(image_elements[-2], PageBreak)
    columns = [e for e in fixtures["fixture-two-column"].elements if isinstance(e, TwoColumn)]
    assert len(columns) == 1 and len(columns[0].left) == 12 and len(columns[0].right) == 12
    table = [e for e in fixtures["fixture-table-span"].elements if isinstance(e, Table)][0]
    assert len(table.rows) == 70
    assert fixtures["fixture-furniture"].elements.count(PageBreak()) == 2
    assert fixtures["fixture-furniture-two-page"].elements.count(PageBreak()) == 1
    assert any(
        type(e).__name__ == "InvisibleText" for e in fixtures["fixture-render-mode-3"].elements
    )


def test_fixture_page_counts(fixtures_manifest: CorpusManifest) -> None:
    pages = {d.document_id: d.pages for d in fixtures_manifest.documents}
    assert pages["fixture-two-column"] == 1
    assert pages["fixture-table-span"] == 2
    assert pages["fixture-furniture"] == 3
    assert pages["fixture-furniture-two-page"] == 2
    assert pages["fixture-image-only"] == 2


def test_the_image_only_page_exists_only_as_the_named_fixture(manifest: CorpusManifest, spec) -> None:
    assert not any(isinstance(e, ImagePage) for d in spec.documents for e in d.elements)
    for entry in manifest.documents:
        with pdfplumber.open(CORPUS / entry.path) as pdf:
            assert not any(page.images for page in pdf.pages), entry.document_id
    with pdfplumber.open(FIXTURES / "fixture-image-only.pdf") as pdf:
        assert not pdf.pages[0].images and pdf.pages[1].images


def test_the_billing_policy_has_one_clause_longer_than_the_prose_budget(spec) -> None:
    document = _documents(spec)["network-billing-cancellation-policy"]
    long = [e for e in document.elements if isinstance(e, Para) and len(e.text.split()) > 260]
    assert len(long) == 1


def test_the_override_document_names_its_clinic_scope(spec) -> None:
    override = _documents(spec)["clinic-b-billing-cancellation-override"]
    assert override.clinic_slug == "clinic-b"
    assert CLINIC_NAMES["clinic-b"] in override.header_text


# --- D-06: no patient-shaped data ----------------------------------------------------------


def test_no_corpus_text_is_patient_shaped(spec) -> None:
    for document in (*spec.documents, *spec.fixtures):
        text = all_text(document)
        assert not DIGIT_RUN.search(text), document.document_id
        assert not AT_SIGN.search(text), document.document_id
        assert not PHONE.search(text), document.document_id
        assert find_patient_shaped(text) is None, document.document_id  # every kind, incl. WR-05's
        assert text.isascii(), document.document_id
        lowered = text.lower()
        for word in FORBIDDEN_WORDS:
            assert word not in lowered, (document.document_id, word)


def test_the_pdf_text_is_not_patient_shaped(manifest: CorpusManifest) -> None:
    for entry in manifest.documents:
        with pdfplumber.open(CORPUS / entry.path) as pdf:
            text = "\n".join((page.extract_text() or "") for page in pdf.pages)
        assert not DIGIT_RUN.search(text), entry.document_id
        assert not AT_SIGN.search(text), entry.document_id
        assert not PHONE.search(text), entry.document_id
        assert find_patient_shaped(text) is None, entry.document_id


def test_the_pdf_text_does_not_state_the_audience(manifest: CorpusManifest) -> None:
    # Audience and clinic scope travel in the sidecar, not in the PDF text (D-05).
    for entry in manifest.documents:
        with pdfplumber.open(CORPUS / entry.path) as pdf:
            text = "\n".join((page.extract_text() or "") for page in pdf.pages).lower()
        assert "audience" not in text, entry.document_id


# --- the fictional roster ------------------------------------------------------------------


def test_catalog_seed_is_a_valid_fictional_roster() -> None:
    assert set(CATALOG_SEED) == set(CLINIC_NAMES)
    for slug, clinic in CATALOG_SEED.items():
        ZoneInfo(clinic.timezone)
        assert 2 <= len(clinic.departments) <= 4, slug
        for department in clinic.departments:
            assert 1 <= len(department.providers) <= 3, (slug, department.name)
            for provider in department.providers:
                assert provider.specialties and provider.weekly, provider.full_name
                for day, start, end in provider.weekly:
                    assert 0 <= day <= 6
                    assert re.fullmatch(r"\d\d:\d\d", start) and re.fullmatch(r"\d\d:\d\d", end)
                    assert start < end
                for value in (provider.full_name, department.name, *provider.specialties):
                    assert not DIGIT_RUN.search(value) and "@" not in value


def test_each_bios_document_describes_exactly_its_clinics_roster(spec) -> None:
    documents = _documents(spec)
    for slug, bios_id in (("clinic-a", "clinic-a-provider-bios"), ("clinic-b", "clinic-b-provider-bios")):
        roster = {
            provider.full_name for department in CATALOG_SEED[slug].departments for provider in department.providers
        }
        other = {
            provider.full_name
            for other_slug, clinic in CATALOG_SEED.items()
            if other_slug != slug
            for department in clinic.departments
            for provider in department.providers
        }
        headings = {e.text for e in documents[bios_id].elements if isinstance(e, Heading) and e.level == 2}
        assert headings == roster, bios_id
        text = all_text(documents[bios_id])
        assert not any(name in text for name in other), bios_id


# --- refusal paths (A9, D-34) --------------------------------------------------------------


def _rewrite(root: Path, mutate) -> None:
    path = root / "manifest.json"
    data = json.loads(path.read_text())
    mutate(data)
    path.write_text(json.dumps(data, indent=2))


def test_an_extra_key_in_a_manifest_entry_is_rejected_without_echoing_the_value(corpus_copy: Path) -> None:
    _rewrite(corpus_copy, lambda data: data["documents"][0].update({"patient_id": "DECOY-VALUE-XYZ"}))
    with pytest.raises(ManifestInvalid) as caught:
        load_manifest(corpus_copy)
    assert "DECOY-VALUE-XYZ" not in str(caught.value)
    assert "patient_id" in str(caught.value)


def test_an_extra_top_level_key_is_rejected(corpus_copy: Path) -> None:
    _rewrite(corpus_copy, lambda data: data.update({"notes": "DECOY-NOTE"}))
    with pytest.raises(ManifestInvalid) as caught:
        load_manifest(corpus_copy)
    assert "DECOY-NOTE" not in str(caught.value)


def test_a_clinic_slug_that_is_not_a_known_clinic_is_rejected(corpus_copy: Path) -> None:
    def mutate(data: dict) -> None:
        data["documents"][0]["clinic_slug"] = "clinic-zzz"

    _rewrite(corpus_copy, mutate)
    with pytest.raises(ManifestInvalid) as caught:
        load_manifest(corpus_copy)
    assert "clinic-zzz" not in str(caught.value)


@pytest.mark.parametrize(
    "field,value",
    [
        ("sha256", "NOT-A-HASH"),
        ("pages", MAX_PAGES + 1),
        ("size_bytes", MAX_PDF_BYTES + 1),
        ("audience", "everyone"),
        ("document_id", "Bad Id"),
    ],
)
def test_out_of_range_manifest_fields_are_rejected(corpus_copy: Path, field: str, value: object) -> None:
    _rewrite(corpus_copy, lambda data: data["documents"][0].update({field: value}))
    with pytest.raises(ManifestInvalid) as caught:
        load_manifest(corpus_copy)
    assert str(value) not in str(caught.value)


def test_an_empty_manifest_is_rejected(corpus_copy: Path) -> None:
    """05 review WR-03: `documents: []` is schema-valid otherwise and would retire every source."""
    _rewrite(corpus_copy, lambda data: data.update({"documents": []}))
    with pytest.raises(ManifestInvalid) as caught:
        load_manifest(corpus_copy)
    assert "documents" in str(caught.value)


def test_duplicate_ids_and_a_missing_or_malformed_manifest_are_rejected(corpus_copy: Path) -> None:
    _rewrite(corpus_copy, lambda data: data["documents"].append(dict(data["documents"][0])))
    with pytest.raises(ManifestInvalid):
        load_manifest(corpus_copy)
    (corpus_copy / "manifest.json").write_text("{not json")
    with pytest.raises(ManifestInvalid):
        load_manifest(corpus_copy)
    (corpus_copy / "manifest.json").unlink()
    with pytest.raises(ManifestInvalid):
        load_manifest(corpus_copy)


def test_a_changed_byte_is_refused_with_the_document_id_only(corpus_copy: Path) -> None:
    loaded = load_manifest(corpus_copy)
    entry = loaded.documents[0]
    target = corpus_copy / entry.path
    data = bytearray(target.read_bytes())
    data[len(data) // 2] ^= 0x01
    target.write_bytes(bytes(data))
    with pytest.raises(ManifestHashMismatch) as caught:
        read_verified_bytes(corpus_copy, entry)
    assert caught.value.document_id == entry.document_id
    assert entry.sha256 not in str(caught.value)
    assert "MediNova" not in str(caught.value)


def test_a_truncated_or_oversized_file_is_refused_before_it_is_read(corpus_copy: Path) -> None:
    loaded = load_manifest(corpus_copy)
    entry = loaded.documents[0]
    (corpus_copy / entry.path).write_bytes(b"%PDF-1.4\n")
    with pytest.raises(ManifestHashMismatch):
        read_verified_bytes(corpus_copy, entry)


def test_a_missing_document_file_is_refused_by_id(corpus_copy: Path) -> None:
    loaded = load_manifest(corpus_copy)
    entry = loaded.documents[0]
    (corpus_copy / entry.path).unlink()
    with pytest.raises(ManifestInvalid) as caught:
        read_verified_bytes(corpus_copy, entry)
    assert entry.document_id in str(caught.value)


@pytest.mark.parametrize("bad_path", ["../x.pdf", "/etc/x.pdf", "a/../../x.pdf", "..\\x.pdf"])
def test_paths_that_escape_the_corpus_root_are_refused(corpus_copy: Path, bad_path: str) -> None:
    _rewrite(corpus_copy, lambda data: data["documents"][0].update({"path": bad_path}))
    loaded = load_manifest(corpus_copy)
    entry = loaded.documents[0]
    with pytest.raises(UnsafeManifestPath) as caught:
        resolve_document_path(corpus_copy, entry)
    assert caught.value.document_id == entry.document_id
    assert bad_path not in str(caught.value)
    with pytest.raises(UnsafeManifestPath):
        read_verified_bytes(corpus_copy, entry)


def test_a_symlink_that_leaves_the_corpus_root_is_refused(corpus_copy: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(b"%PDF-1.4 outside")
    (corpus_copy / "escape.pdf").symlink_to(outside)
    _rewrite(corpus_copy, lambda data: data["documents"][0].update({"path": "escape.pdf"}))
    entry = load_manifest(corpus_copy).documents[0]
    with pytest.raises(UnsafeManifestPath):
        resolve_document_path(corpus_copy, entry)


def test_a_stray_pdf_makes_the_corpus_refuse_with_a_count_only(corpus_copy: Path) -> None:
    loaded = load_manifest(corpus_copy)
    assert_no_unmanifested(corpus_copy, loaded)
    (corpus_copy / "stray-secret-name.pdf").write_bytes(b"%PDF-1.4 stray")
    assert find_unmanifested(corpus_copy, loaded) == ["stray-secret-name.pdf"]
    with pytest.raises(UnmanifestedFile) as caught:
        assert_no_unmanifested(corpus_copy, loaded)
    assert caught.value.count == 1
    assert "stray-secret-name" not in str(caught.value)


def test_the_fixtures_directory_is_never_scanned_from_the_corpus_root(corpus_copy: Path) -> None:
    loaded = load_manifest(corpus_copy)
    (corpus_copy / FIXTURES_DIR / "extra-fixture.pdf").write_bytes(b"%PDF-1.4 extra")
    assert find_unmanifested(corpus_copy, loaded) == []
    assert find_unmanifested(corpus_copy / FIXTURES_DIR, load_manifest(corpus_copy / FIXTURES_DIR)) == [
        "extra-fixture.pdf"
    ]
