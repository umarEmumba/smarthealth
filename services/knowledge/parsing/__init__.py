"""PDF parsing (Phase 5, ING-02, Half A: pure code).

Public names re-exported from `pdf_parser`. No SQLAlchemy, Temporal, asyncpg, pgvector, httpx or
embedder client import anywhere in this package (D-01, A13).
"""

from services.knowledge.parsing.pdf_parser import (
    Block,
    HiddenTextError,
    OcrRequiredError,
    ParseError,
    PdfStructureError,
    parse_pdf,
)

__all__ = [
    "Block",
    "HiddenTextError",
    "OcrRequiredError",
    "ParseError",
    "PdfStructureError",
    "parse_pdf",
]
