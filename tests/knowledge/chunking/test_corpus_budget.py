"""Real-tokenizer budget and provenance proof over the committed corpus (Phase 5, ING-03, D-15).

Every document is read through `read_verified_bytes`, parsed by `parse_pdf` and chunked with the
vendored MiniLM `TokenCounter`, so a chunk's `token_count` here is exactly what the embedder
sees (specials and passage prefix included).
"""

from __future__ import annotations

import re
from datetime import date
from functools import lru_cache
from pathlib import Path
from zoneinfo import available_timezones

import pytest

from libs.embedding import SUPPORTED_MODELS
from services.knowledge.chunking import (
    BUDGET_CEILING,
    CHUNKER_VERSION,
    Chunk,
    ChunkContext,
    TokenCounter,
    chunk_blocks,
    is_record_ordinal,
    max_chunk_tokens,
    record_ordinal,
)
from services.knowledge.chunking.chunker import record_chunks, record_fits
from services.knowledge.corpus.manifest import ManifestDocument, load_manifest, read_verified_bytes
from services.knowledge.parsing import parse_pdf
from services.knowledge.phi_guard import find_patient_shaped
from services.knowledge.records import NAME_MAX_CHARS, NAME_MAX_TOKENS, WEEKDAYS, render_catalog

ROOT = Path(__file__).resolve().parents[3] / "data" / "corpus"
MODEL = "sentence-transformers/all-MiniLM-L6-v2"
_MANIFEST = load_manifest(ROOT)


@lru_cache(maxsize=1)
def _counter() -> TokenCounter:
    return TokenCounter()


def _entry(document_id: str) -> ManifestDocument:
    return next(e for e in _MANIFEST.documents if e.document_id == document_id)


def _context(entry: ManifestDocument) -> ChunkContext:
    return ChunkContext(
        document_id=entry.document_id,
        doc_type=entry.doc_type,
        audience=entry.audience,
        clinic_id=None,  # a clinic slug resolves to a catalog id only at ingestion time (05-07)
        model=MODEL,
    )


@lru_cache(maxsize=None)
def _chunks(document_id: str) -> tuple[Chunk, ...]:
    entry = _entry(document_id)
    blocks = parse_pdf(document_id, read_verified_bytes(ROOT, entry))
    return tuple(chunk_blocks(blocks, _context(entry), _counter()))


def _assert_provenance(chunks: tuple[Chunk, ...], entry: ManifestDocument) -> None:
    spec = SUPPORTED_MODELS[MODEL]
    assert chunks
    assert len({c.ordinal for c in chunks}) == len(chunks)
    for chunk in chunks:
        assert chunk.document_id == entry.document_id
        assert isinstance(chunk.page, int) and chunk.page >= 1
        assert chunk.section
        assert chunk.audience == entry.audience
        assert chunk.model == MODEL
        assert chunk.dimension == spec.dim == 384
        assert chunk.chunker_version == CHUNKER_VERSION
        assert re.fullmatch(r"[0-9a-f]{64}", chunk.content_hash)
        assert chunk.text.startswith(chunk.section + "\n")
        # the stored number is the embedder's own count, prefix and specials included
        assert chunk.token_count == _counter()(spec.passage_prefix + chunk.text)
        assert chunk.token_count <= max_chunk_tokens(spec) <= BUDGET_CEILING


def test_network_faq_is_budgeted_and_carries_provenance() -> None:
    entry = _entry("network-faq")
    chunks = _chunks("network-faq")
    _assert_provenance(chunks, entry)

    questions = [c for c in chunks if "/q-" in c.ordinal]
    assert questions
    for chunk in questions:
        heading_line, _, answer = chunk.text.partition("\n")
        assert heading_line == chunk.section
        assert heading_line.endswith("?")
        assert heading_line.count("?") == 1
        assert answer.strip()


def test_network_faq_chunking_is_deterministic() -> None:
    entry = _entry("network-faq")
    blocks = parse_pdf(entry.document_id, read_verified_bytes(ROOT, entry))
    first = chunk_blocks(blocks, _context(entry), _counter())
    second = chunk_blocks(blocks, _context(entry), _counter())
    assert first == second


# --- the whole corpus (A19, A16, D-14, D-15) --------------------------------------------------


@pytest.mark.parametrize("document_id", [e.document_id for e in _MANIFEST.documents])
def test_every_document_is_budgeted_with_provenance_and_no_patient_shaped_text(document_id: str) -> None:
    entry = _entry(document_id)
    chunks = _chunks(document_id)
    _assert_provenance(chunks, entry)

    assert max(c.token_count for c in chunks) <= 200
    assert max(c.token_count for c in chunks) <= SUPPORTED_MODELS[MODEL].max_tokens  # zero would-be truncations
    assert all(c.page is not None and not is_record_ordinal(c.ordinal) for c in chunks)  # A19: documents carry a page
    assert all("/" in c.ordinal for c in chunks)
    assert all(find_patient_shaped(c.text) is None for c in chunks)  # A16: staging never trips on the corpus


def test_catalogue_has_one_chunk_per_table_row() -> None:
    entry = _entry("network-service-catalogue")
    blocks = parse_pdf(entry.document_id, read_verified_bytes(ROOT, entry))
    table_block = next(b for b in blocks if b.kind == "table")
    rows = [c for c in _chunks(entry.document_id) if "/row-" in c.ordinal]

    assert len(rows) == len(table_block.rows) == 70
    assert [c.page for c in rows] == list(table_block.row_pages)  # each row keeps its own page
    for chunk, row in zip(rows, table_block.rows, strict=True):
        for heading, cell in zip(table_block.header, row, strict=True):
            assert f"{heading} is {cell}" in chunk.text


def test_the_long_billing_clause_yields_numbered_parts() -> None:
    parts = [c for c in _chunks("network-billing-cancellation-policy") if "~p" in c.ordinal]
    assert len(parts) >= 2
    base = {c.ordinal.split("~p")[0] for c in parts}
    assert len(base) == 1
    assert [c.ordinal.split("~p")[1] for c in parts] == [str(k) for k in range(1, len(parts) + 1)]
    for chunk in parts:
        assert chunk.text.startswith(chunk.section + "\n")
        assert chunk.text.split("\n", 1)[1].split(" ", 1)[0] in {"3.3"}  # every part repeats the clause marker
        assert chunk.token_count <= 200


def test_corpus_totals_for_the_summary(capsys: pytest.CaptureFixture[str]) -> None:
    per_document = {e.document_id: len(_chunks(e.document_id)) for e in _MANIFEST.documents}
    every = [c for e in _MANIFEST.documents for c in _chunks(e.document_id)]
    split_parts = sum(1 for c in every if "~p" in c.ordinal)
    with capsys.disabled():
        print(f"\nchunks={len(every)} max_tokens={max(c.token_count for c in every)} split_parts={split_parts}")
        print(per_document)
    assert len(every) == sum(per_document.values())


# --- operational records with the real tokenizer (A23) ----------------------------------------

_WORDS = "general medicine and family care services for adults children older patients across the network".split()
AS_OF = date(2026, 12, 9)


def _long_name(label: str, index: int) -> str:
    """A distinct 120-character name of common words (the A9 bound is 120 characters)."""
    words = f"{label} {index}"
    position = 0
    while len(words) < 120:
        words += " " + _WORDS[position % len(_WORDS)]
        position += 1
    cut = words[:120]
    return cut[:-1] + "x" if cut.endswith(" ") else cut


def _minimal_part_name(first_letter: str) -> str:
    """Short letter groups appended until the real counter reports exactly NAME_MAX_TOKENS."""
    counter = _counter()
    name = first_letter
    letters = iter("bcdfghjklmnpqrstvwxz" * 3)
    while counter(name) < NAME_MAX_TOKENS:
        name += " " + next(letters)
    return name


def _windows_for(provider_id: str, per_day: int = 3) -> list[dict[str, object]]:
    spans = [("06:00", "08:00"), ("09:00", "11:00"), ("13:00", "17:00")][:per_day]
    return [
        {
            "id": f"{provider_id}-t{day}{index}",
            "provider_id": provider_id,
            "day_of_week": day,
            "start_time": start,
            "end_time": end,
            "effective_from": None,
            "effective_to": None,
            "is_active": True,
        }
        for day in range(7)
        for index, (start, end) in enumerate(spans)
    ]


def _expected_windows(per_day: int = 3) -> set[tuple[int, str, str]]:
    spans = [("06:00", "08:00"), ("09:00", "11:00"), ("13:00", "17:00")][:per_day]
    return {(day, start, end) for day in range(7) for start, end in spans}


def _parsed_windows(parts: tuple[str, ...]) -> set[tuple[int, str, str]]:
    found: set[tuple[int, str, str]] = set()
    for part in parts:
        for match in re.finditer(r"Weekly hours \(clinic local time, [^)]*\): ([^.]*)\.", part):
            for group in match.group(1).split("; "):
                day_name, _, spans = group.partition(" ")
                for span in spans.split(" and "):
                    start, _, end = span.partition(" to ")
                    found.add((WEEKDAYS.index(day_name), start, end))
    return found


def _catalog_fixture() -> dict[str, list[dict[str, object]]]:
    clinics = [
        {"id": "clinic-big", "name": _long_name("Clinic", 1), "timezone": "Europe/London", "is_active": True},
        {"id": "clinic-small", "name": "Small Clinic", "timezone": "Europe/London", "is_active": True},
    ]
    departments = [
        {"id": f"dept-{i}", "clinic_id": "clinic-big", "name": _long_name("Department", i), "is_active": True}
        for i in range(12)
    ] + [{"id": "dept-small", "clinic_id": "clinic-small", "name": "Cardiology", "is_active": True}]
    providers = [
        {
            "id": f"prov-{i}",
            "department_id": f"dept-{i % 12}",
            "full_name": _long_name("Provider", i),
            "specialties": [_long_name(f"Specialty {i}", j) for j in range(4)],
            "is_active": True,
        }
        for i in range(30)
    ] + [
        {
            "id": "prov-small",
            "department_id": "dept-small",
            "full_name": "Dr Small",
            "specialties": ["Cardiology"],
            "is_active": True,
        }
    ]
    templates = [
        t for p in providers for t in _windows_for(str(p["id"]), per_day=1 if p["id"] == "prov-small" else 3)
    ]
    return {"clinics": clinics, "departments": departments, "providers": providers, "templates": templates}


def test_worst_case_records_split_into_budgeted_parts_and_lose_nothing() -> None:
    counter = _counter()
    fixture = _catalog_fixture()
    for row in (*fixture["clinics"][:1], *fixture["departments"][:12]):
        assert len(str(row["name"])) == 120 and counter(str(row["name"])) <= NAME_MAX_TOKENS
    for row in fixture["providers"][:30]:
        assert len(str(row["full_name"])) == 120 and counter(str(row["full_name"])) <= NAME_MAX_TOKENS
        assert all(len(s) == 120 and counter(s) <= NAME_MAX_TOKENS for s in row["specialties"])  # type: ignore[union-attr]

    spec = SUPPORTED_MODELS[MODEL]
    render = render_catalog(
        fixture["clinics"],
        fixture["departments"],
        fixture["providers"],
        fixture["templates"],
        as_of=AS_OF,
        fits=record_fits(spec, counter),
        count_tokens=counter,
    )
    assert render.failures == ()
    assert len(render.records) == 2 + 13 + 31

    largest = 0
    for record in render.records:
        chunks = record_chunks(
            record,
            ChunkContext(record.entity_id, "record", "public", record.clinic_id, MODEL),
            counter,
        )
        assert [c.ordinal for c in chunks] == [record_ordinal(k) for k in range(1, len(chunks) + 1)]
        assert all(c.token_count <= 200 and c.page is None for c in chunks)
        largest = max(largest, *(c.token_count for c in chunks))
        text = "\n".join(record.parts)
        if record.entity_type == "provider" and record.entity_id != "prov-small":
            row = next(p for p in fixture["providers"] if p["id"] == record.entity_id)
            assert all(name in text for name in row["specialties"])  # type: ignore[union-attr]
            assert row["full_name"] in text
            assert len(record.parts) > 1  # 21 windows and 4 long specialties cannot share one part
            assert _parsed_windows(record.parts) == _expected_windows()
        if record.entity_type == "department":
            members = [p for p in fixture["providers"] if p["department_id"] == record.entity_id]
            assert all(p["full_name"] in text for p in members)
        if record.entity_type == "clinic" and record.entity_id == "clinic-big":
            assert len(record.parts) > 3
            assert all(d["name"] in text for d in fixture["departments"] if d["clinic_id"] == "clinic-big")
            assert all(p["full_name"] in text for p in fixture["providers"] if p["id"] != "prov-small")
        if record.entity_id in {"clinic-small", "dept-small", "prov-small"}:
            assert len(record.parts) == 1 and chunks[0].ordinal == "record"
    assert largest <= 200


def test_minimal_part_fits_at_the_name_bound_under_the_widest_time_zone() -> None:
    counter = _counter()
    names = {key: _minimal_part_name(letter) for key, letter in zip(("clinic", "dept", "prov", "spec"), "aeio", strict=True)}
    for name in names.values():
        assert counter(name) == NAME_MAX_TOKENS and len(name) <= NAME_MAX_CHARS

    def render(zone: str):
        return render_catalog(
            [{"id": "c", "name": names["clinic"], "timezone": zone, "is_active": True}],
            [{"id": "d", "clinic_id": "c", "name": names["dept"], "is_active": True}],
            [{"id": "p", "department_id": "d", "full_name": names["prov"], "specialties": [names["spec"]], "is_active": True}],
            _windows_for("p", per_day=1),
            as_of=AS_OF,
            fits=record_fits(SUPPORTED_MODELS[MODEL], counter),
            count_tokens=counter,
        )

    candidates = sorted(available_timezones(), key=lambda z: (-counter(z), z))
    zone = next(z for z in candidates if not render(z).failures)
    assert counter(zone) <= NAME_MAX_TOKENS

    result = render(zone)
    assert result.failures == ()
    assert {r.entity_type for r in result.records} == {"clinic", "department", "provider"}
    for record in result.records:
        for chunk in record_chunks(record, ChunkContext(record.entity_id, "record", "public", record.clinic_id, MODEL), counter):
            assert chunk.token_count <= 200
