"""Hard-case tests for the PDF parser on the 05-01 fixtures (Phase 5, ING-02).

Every test loads a named fixture through the verified manifest reader and compares the result with
the generator's own specification (`build_corpus()`), so the expectation is never re-typed here.
"""

from __future__ import annotations

import io
import re
from functools import lru_cache
from pathlib import Path

import pdfplumber
import pytest

from scripts.corpus_content import (
    FOOTER_LABEL,
    DocumentSpec,
    Heading,
    HiddenText,
    InvisibleText,
    Para,
    Table,
    TwoColumn,
    build_corpus,
)
from services.knowledge.corpus.manifest import FIXTURES_DIR, load_manifest, read_verified_bytes
from services.knowledge.parsing import (
    HiddenTextError,
    OcrRequiredError,
    ParseError,
    PdfStructureError,
    parse_pdf,
)
from services.knowledge.parsing import pdf_parser

ROOT = Path(__file__).resolve().parents[3] / "data" / "corpus"
FIXTURE_ROOT = ROOT / FIXTURES_DIR


@lru_cache(maxsize=1)
def _specs() -> dict[str, DocumentSpec]:
    return {spec.document_id: spec for spec in build_corpus().fixtures}


@lru_cache(maxsize=1)
def _entries() -> dict[str, object]:
    return {entry.document_id: entry for entry in load_manifest(FIXTURE_ROOT).documents}


def fixture_bytes(document_id: str) -> bytes:
    return read_verified_bytes(FIXTURE_ROOT, _entries()[document_id])


def parse_fixture(document_id: str):
    return parse_pdf(document_id, fixture_bytes(document_id))


def _flat(text: str) -> str:
    return " ".join(text.split())


def _all_block_text(blocks) -> str:
    return "\n".join(_flat(b.text) for b in blocks)


# --- Task 1: tables and furniture ----------------------------------------------------------


def test_table_spanning_pages_is_one_block_with_header_once() -> None:
    spec = _specs()["fixture-table-span"]
    expected = next(e for e in spec.elements if isinstance(e, Table))
    blocks = parse_fixture("fixture-table-span")
    tables = [b for b in blocks if b.kind == "table"]

    assert len(tables) == 1
    table = tables[0]
    assert table.header == expected.header
    assert table.rows == expected.rows
    assert table.header not in table.rows  # the repeated header row is dropped
    assert table.row_pages is not None and len(table.row_pages) == len(table.rows)
    assert {1, 2} <= set(table.row_pages)
    assert list(table.row_pages) == sorted(table.row_pages)
    assert table.page == 1 and table.doc_id == "fixture-table-span"


def test_ruled_table_page_is_not_flagged_two_column() -> None:
    with pdfplumber.open(io.BytesIO(fixture_bytes("fixture-table-span"))) as pdf:
        page = pdf.pages[0]
        boxes = [t.bbox for t in page.find_tables()]
        words = page.extract_words()
        assert boxes
        assert pdf_parser._is_two_column(words, page.width / 2, boxes, page.height) is False


@pytest.mark.parametrize("document_id", ["fixture-furniture", "fixture-furniture-two-page"])
def test_furniture_removed_on_three_and_two_page_documents(document_id: str) -> None:
    spec = _specs()[document_id]
    blocks = parse_fixture(document_id)
    text = _all_block_text(blocks)

    assert spec.header_text not in text
    assert spec.footer_label not in text and FOOTER_LABEL not in text
    assert not re.search(r"Page \d+ of \d+", text)

    headings = [e for e in spec.elements if isinstance(e, Heading)]
    parsed = [b for b in blocks if b.kind == "heading"]
    assert [(h.level, h.text) for h in headings] == [(b.level, b.text) for b in parsed]


def test_headings_keep_levels_and_section_paths() -> None:
    blocks = parse_fixture("fixture-furniture")
    by_text = {b.text: b for b in blocks if b.kind == "heading"}

    assert by_text["Furniture Fixture"].section_path == ("Furniture Fixture",)
    assert by_text["Part one"].section_path == ("Furniture Fixture", "Part one")
    assert by_text["Section three"].section_path == ("Chapter Three", "Section three")
    paragraphs = [b for b in blocks if b.kind == "paragraph"]
    assert paragraphs
    assert all(p.section_path and p.doc_id == "fixture-furniture" and p.page >= 1 for p in paragraphs)
    assert paragraphs[-1].section_path == ("Chapter Three", "Section three")
    assert paragraphs[-1].page == 3


def test_parse_is_pure_and_deterministic() -> None:
    data = fixture_bytes("fixture-furniture")
    assert parse_pdf("fixture-furniture", data) == parse_pdf("fixture-furniture", data)
