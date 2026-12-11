"""Chunking (Phase 5, ING-03 and ING-04, Half A: pure code).

Public names re-exported from `chunker` and `tokens`. No SQLAlchemy, Temporal, asyncpg, pgvector,
httpx or embedder client import anywhere in this package (D-01, A13); the token counter is
injected into the chunker (D-02).
"""

from services.knowledge.chunking.chunker import (
    BUDGET_CEILING,
    CHUNKER_VERSION,
    RECORD_ORDINAL,
    RECORD_ORDINAL_PATTERN,
    Chunk,
    ChunkContext,
    ChunkOverBudget,
    chunk_blocks,
    content_hash,
    is_record_ordinal,
    max_chunk_tokens,
    record_chunks,
    record_fits,
    record_ordinal,
    record_text,
    section_slug,
    slug,
)
from services.knowledge.chunking.tokens import (
    TOKENIZER_MODEL,
    TOKENIZER_PATH,
    TOKENIZER_REVISION,
    TOKENIZER_SHA256,
    TokenCounter,
    TokenizerAssetMismatch,
    load_token_counter,
)

__all__ = [
    "BUDGET_CEILING",
    "CHUNKER_VERSION",
    "RECORD_ORDINAL",
    "RECORD_ORDINAL_PATTERN",
    "TOKENIZER_MODEL",
    "TOKENIZER_PATH",
    "TOKENIZER_REVISION",
    "TOKENIZER_SHA256",
    "Chunk",
    "ChunkContext",
    "ChunkOverBudget",
    "TokenCounter",
    "TokenizerAssetMismatch",
    "chunk_blocks",
    "content_hash",
    "is_record_ordinal",
    "load_token_counter",
    "max_chunk_tokens",
    "record_chunks",
    "record_fits",
    "record_ordinal",
    "record_text",
    "section_slug",
    "slug",
]
