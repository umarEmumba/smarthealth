"""Corpus manifest and verified reads (Phase 5, ING-01, Half A: pure code).

Public names re-exported from `manifest`. No SQLAlchemy, Temporal, asyncpg, pgvector, httpx or
embedder client import anywhere in this package (D-01, A13).
"""

from services.knowledge.corpus.manifest import (
    FIXTURES_DIR,
    MANIFEST_NAME,
    MAX_PAGES,
    MAX_PDF_BYTES,
    CorpusManifest,
    ManifestDocument,
    ManifestError,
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

__all__ = [
    "FIXTURES_DIR",
    "MANIFEST_NAME",
    "MAX_PAGES",
    "MAX_PDF_BYTES",
    "CorpusManifest",
    "ManifestDocument",
    "ManifestError",
    "ManifestHashMismatch",
    "ManifestInvalid",
    "UnmanifestedFile",
    "UnsafeManifestPath",
    "assert_no_unmanifested",
    "find_unmanifested",
    "load_manifest",
    "read_verified_bytes",
    "resolve_document_path",
]
