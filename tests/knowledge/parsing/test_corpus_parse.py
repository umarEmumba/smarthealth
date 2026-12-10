"""Corpus-wide parser tests (Phase 5, ING-02): every committed document parses, no furniture
survives, the catalogue table spans pages, the two-column policy page reads in order and parsing
is deterministic. Expectations come from `build_corpus()` and the verified manifest."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import pytest

from scripts.corpus_content import FOOTER_LABEL, DocumentSpec, Heading, ListItem, Para, Table, TwoColumn, build_corpus
from services.knowledge.corpus.manifest import load_manifest, read_verified_bytes
from services.knowledge.parsing import parse_pdf

ROOT = Path(__file__).resolve().parents[3] / "data" / "corpus"
_MANIFEST = load_manifest(ROOT)


@lru_cache(maxsize=1)
def _specs() -> dict[str, DocumentSpec]:
    return {spec.document_id: spec for spec in build_corpus().documents}


@lru_cache(maxsize=None)
def _parsed(document_id: str):
    entry = next(e for e in _MANIFEST.documents if e.document_id == document_id)
    return parse_pdf(document_id, read_verified_bytes(ROOT, entry))


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_manifest_has_thirteen_documents() -> None:
    assert len(_MANIFEST.documents) == 13
    assert {e.document_id for e in _MANIFEST.documents} == set(_specs())


@pytest.mark.parametrize("document_id", [e.document_id for e in _MANIFEST.documents])
def test_document_parses_without_furniture(document_id: str) -> None:
    spec = _specs()[document_id]
    blocks = _parsed(document_id)

    assert blocks
    assert all(b.doc_id == document_id and b.page >= 1 for b in blocks)
    assert any(b.kind == "heading" for b in blocks)
    text = "\n".join(_flat(b.text) for b in blocks)
    assert spec.header_text not in text
    assert spec.footer_label not in text and FOOTER_LABEL not in text
    assert not re.search(r"Page \d+ of \d+", text)
    for block in blocks:
        assert block.section_path or block.kind == "heading" or block.page >= 1
        if block.kind == "table":
            assert block.rows is not None and block.row_pages is not None
            assert len(block.row_pages) == len(block.rows)


def test_catalogue_table_spans_pages_as_one_block() -> None:
    spec = _specs()["network-service-catalogue"]
    expected = next(e for e in spec.elements if isinstance(e, Table))
    tables = [b for b in _parsed("network-service-catalogue") if b.kind == "table"]

    assert len(tables) == 1
    assert tables[0].header == expected.header
    assert tables[0].rows == expected.rows
    assert len(set(tables[0].row_pages)) == 2


def test_two_column_policy_page_reads_in_clause_order() -> None:
    spec = _specs()["clinic-a-policies"]
    columns = next(e for e in spec.elements if isinstance(e, TwoColumn))
    expected = [_flat(e.text) for e in (*columns.left, *columns.right)]
    two_column_page = {b.page for b in _parsed("clinic-a-policies") if b.text.startswith(expected[0][:12])}
    assert len(two_column_page) == 1
    page = two_column_page.pop()

    numbers = [
        tuple(int(part) for part in m.group(1).split("."))
        for b in _parsed("clinic-a-policies")
        if b.page == page and b.kind == "paragraph" and (m := re.match(r"(\d+(?:\.\d+)+)\s", b.text))
    ]
    assert len(numbers) == len(expected)
    assert numbers == sorted(numbers)
    assert [b.text for b in _parsed("clinic-a-policies") if b.page == page and b.kind == "paragraph"] == expected


@pytest.mark.parametrize("document_id", [e.document_id for e in _MANIFEST.documents])
def test_parse_is_deterministic(document_id: str) -> None:
    entry = next(e for e in _MANIFEST.documents if e.document_id == document_id)
    data = read_verified_bytes(ROOT, entry)
    assert parse_pdf(document_id, data) == _parsed(document_id)


def _text_elements(elements):
    for element in elements:
        if isinstance(element, TwoColumn):
            yield from _text_elements((*element.left, *element.right))
        elif isinstance(element, (Para, ListItem, Heading)):
            yield element


@pytest.mark.parametrize("document_id", [e.document_id for e in _MANIFEST.documents])
def test_every_authored_paragraph_and_heading_comes_back_whole(document_id: str) -> None:
    """Nothing authored is lost, split or merged by the parser (clause, list and heading text)."""
    blocks = {_flat(b.text) for b in _parsed(document_id)}
    missing = [e.text[:40] for e in _text_elements(_specs()[document_id].elements) if _flat(e.text) not in blocks]
    assert not missing
