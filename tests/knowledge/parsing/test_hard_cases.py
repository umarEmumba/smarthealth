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


# --- Task 2: columns, hidden text, render mode 3, OCR ---------------------------------------


def test_two_column_page_reads_in_column_order() -> None:
    spec = _specs()["fixture-two-column"]
    columns = next(e for e in spec.elements if isinstance(e, TwoColumn))
    blocks = parse_fixture("fixture-two-column")

    heading = [b for b in blocks if b.kind == "heading"]
    assert [h.text for h in heading] == [columns.title]
    assert heading[0].page == 1

    numbers = [
        int(m.group(1))
        for b in blocks
        if b.kind == "paragraph" and (m := re.match(r"(\d+)\.\s", b.text))
    ]
    assert numbers == list(range(1, 25))
    expected = [e.text for e in (*columns.left, *columns.right)]
    assert [b.text for b in blocks if b.kind == "paragraph" and re.match(r"\d+\.\s", b.text)] == expected


def test_hidden_text_is_dropped() -> None:
    spec = _specs()["fixture-hidden-text"]
    blocks = parse_fixture("fixture-hidden-text")
    text = _all_block_text(blocks)

    hidden = [e for e in spec.elements if isinstance(e, HiddenText)]
    assert {h.kind for h in hidden} == {"white", "near_white", "tiny", "off_page"}
    for marker in ("ZEPHYRWHITE", "ZEPHYRNEAR", "ZEPHYRTINY", "ZEPHYROFFPAGE"):
        assert marker not in text
    assert not any(h.text.split()[0] in text for h in hidden)
    for element in spec.elements:
        if isinstance(element, Para):
            assert _flat(element.text) in text


def test_render_mode_three_fails_the_document() -> None:
    spec = _specs()["fixture-render-mode-3"]
    invisible = next(e for e in spec.elements if isinstance(e, InvisibleText))
    with pytest.raises(HiddenTextError) as caught:
        parse_fixture("fixture-render-mode-3")
    assert caught.value.doc_id == "fixture-render-mode-3"
    assert caught.value.page == 1
    assert str(caught.value) == "HiddenTextError: document=fixture-render-mode-3 page=1"
    assert not (set(invisible.text.split()) & set(str(caught.value).split()))


class _Stream:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def get_data(self) -> bytes:
        return self._data


class _Page:
    def __init__(self, *streams: bytes) -> None:
        self.page_obj = type("PageObj", (), {"contents": [_Stream(data) for data in streams]})()


@pytest.mark.parametrize(
    "stream",
    [
        b"BT 3 Tr (x) Tj ET",
        b"BT 3\nTr (x) Tj ET",
        b"BT 3  Tr (x) Tj ET",
        b"BT 3\r\nTr (x) Tj ET",
        b"BT 3\tTr (x) Tj ET",
        b"BT /F1 12 Tf 3\x0cTr(x)Tj ET",
    ],
)
def test_render_mode_three_is_found_across_any_pdf_whitespace(stream: bytes) -> None:
    """05 review WR-04: the operator may follow its operand after any whitespace run."""
    assert pdf_parser._has_render_mode_3(_Page(stream)) is True  # noqa: SLF001


@pytest.mark.parametrize(
    "stream",
    [
        b"BT 0 Tr (x) Tj ET",
        b"BT 13 Tr (x) Tj ET",
        b"BT 0.3 Tr (x) Tj ET",
        b"BT 3 Trx (x) Tj ET",
        b"BT 3 Tf (x) Tj ET",
    ],
)
def test_other_render_modes_and_operators_are_not_mode_three(stream: bytes) -> None:
    assert pdf_parser._has_render_mode_3(_Page(stream)) is False  # noqa: SLF001


def test_image_only_page_requires_ocr_after_furniture_removal() -> None:
    data = fixture_bytes("fixture-image-only")
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        raw = pdf.pages[1]
        assert len(raw.images) == 1
        assert len(raw.chars) >= pdf_parser.MIN_TEXT_CHARS  # header and footer alone pass a naive gate

    with pytest.raises(OcrRequiredError) as caught:
        parse_pdf("fixture-image-only", data)
    assert caught.value.doc_id == "fixture-image-only"
    assert caught.value.page == 2
    assert str(caught.value) == "OcrRequiredError: document=fixture-image-only page=2"


@pytest.mark.parametrize("document_id", ["fixture-render-mode-3", "fixture-image-only"])
def test_error_strings_carry_ids_only(document_id: str) -> None:
    spec = _specs()[document_id]
    words = {w for text in re.findall(r"[A-Za-z]{5,}", " ".join(_texts(spec))) for w in [text]}
    with pytest.raises(ParseError) as caught:
        parse_fixture(document_id)
    message = str(caught.value)
    assert re.fullmatch(r"\w+Error: document=[\w-]+ page=\d+", message)
    leaked = {w for w in words if w in message.replace(document_id, "")}
    assert not (leaked - {"document", "Error", "Required", "Hidden", "Text"})
    assert "Traceback" not in message


def _texts(spec: DocumentSpec) -> list[str]:
    parts: list[str] = []
    for element in spec.elements:
        if isinstance(element, (Para, Heading, HiddenText, InvisibleText)):
            parts.append(element.text)
    return parts


def test_random_bytes_raise_pdf_structure_error_without_third_party_text() -> None:
    with pytest.raises(PdfStructureError) as caught:
        parse_pdf("random-doc", bytes(range(256)) * 8)
    assert str(caught.value) == f"PdfStructureError: document=random-doc page={caught.value.page}"
    assert caught.value.__cause__ is None and caught.value.__suppress_context__


def test_truncated_pdf_raises_pdf_structure_error() -> None:
    data = fixture_bytes("fixture-furniture")
    with pytest.raises(PdfStructureError) as caught:
        parse_pdf("truncated-doc", data[: len(data) // 3])
    assert re.fullmatch(r"PdfStructureError: document=truncated-doc page=(\d+|None)", str(caught.value))
    assert "pdfminer" not in str(caught.value).lower()


def test_non_bytes_input_is_a_structure_error() -> None:
    with pytest.raises(PdfStructureError):
        parse_pdf("not-bytes", "text")  # type: ignore[arg-type]


def test_hidden_text_inside_a_two_column_page_is_dropped_in_the_column_crops() -> None:
    """The visible-object filter must survive the per-column crop (T-05-05)."""
    canvas_module = pytest.importorskip("reportlab.pdfgen.canvas")
    buffer = io.BytesIO()
    pdf = canvas_module.Canvas(buffer, pagesize=(612, 792), invariant=1, pageCompression=0)
    for page in (1, 2):
        pdf.setFont("Helvetica", 8)
        pdf.setFillGray(0)
        pdf.drawString(72, 752, "Running header text")
        pdf.drawString(72, 40, f"Footer label Page {page} of 2")
        pdf.setFont("Helvetica", 10)
        for row in range(10):
            pdf.drawString(72, 650 - row * 20, f"{row + 1}. Left clause number {row} stays")
            pdf.drawString(320, 650 - row * 20, f"{row + 11}. Right clause number {row} stays")
        pdf.setFillGray(1)
        pdf.drawString(320, 420, "HIDDENRIGHT secret words")
        pdf.drawString(72, 400, "HIDDENLEFT secret words")
        pdf.showPage()
    pdf.save()

    blocks = parse_pdf("synthetic-two-column", buffer.getvalue())
    text = _all_block_text(blocks)
    assert "HIDDEN" not in text and "Running header" not in text and "Footer label" not in text
    numbers = [int(m.group(1)) for b in blocks if (m := re.match(r"(\d+)\.\s", b.text))]
    assert numbers == list(range(1, 21)) * 2
