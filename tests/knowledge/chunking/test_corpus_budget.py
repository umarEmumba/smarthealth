"""Real-tokenizer budget and provenance proof over the committed corpus (Phase 5, ING-03, D-15).

Every document is read through `read_verified_bytes`, parsed by `parse_pdf` and chunked with the
vendored MiniLM `TokenCounter`, so a chunk's `token_count` here is exactly what the embedder
sees (specials and passage prefix included).
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from libs.embedding import SUPPORTED_MODELS
from services.knowledge.chunking import (
    BUDGET_CEILING,
    CHUNKER_VERSION,
    Chunk,
    ChunkContext,
    TokenCounter,
    chunk_blocks,
    max_chunk_tokens,
)
from services.knowledge.corpus.manifest import ManifestDocument, load_manifest, read_verified_bytes
from services.knowledge.parsing import parse_pdf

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
