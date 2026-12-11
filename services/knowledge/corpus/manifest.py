"""Strict, hash-pinned corpus manifest (Phase 5, ING-01, D-04, D-05, A2, A9, D-32).

The manifest is the first half of the ingestion source allow-list: a PDF that the manifest
does not list, or whose bytes differ from the pinned SHA-256, is refused before any byte is
parsed. Audience and clinic scope live here, in the sidecar, never in the PDF text.

Rules this module enforces:

* the schema is strict (`extra="forbid"`): a decoy key such as `patient_id` is rejected, not
  ignored (A9);
* every path is relative and must resolve inside the corpus root (no absolute path, no `..`,
  no symlink escape; T-05-02);
* `read_verified_bytes` checks the size against the pin and `MAX_PDF_BYTES` BEFORE reading the
  file, then recomputes SHA-256 before returning a single byte (T-05-01, T-05-04);
* `find_unmanifested` lists `*.pdf` files directly under the root that no entry names; the
  `fixtures/` subdirectory carries its own manifest and is never scanned from the root.

Every error message carries ids and counts only: never an input value, a path outside the
corpus, a hash or any PDF text (D-34). Pydantic's default message echoes the offending input,
so `ManifestInvalid` is built from each error's `loc` and `type` alone.

Pure standard library plus pydantic: no I/O beyond reading the named files, no clock, no
network, no SQLAlchemy/Temporal/httpx (Half A, D-01).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

MANIFEST_NAME = "manifest.json"
FIXTURES_DIR = "fixtures"
MAX_PDF_BYTES = 5_242_880
MAX_PAGES = 40
_MAX_MANIFEST_BYTES = 1_048_576
_MAX_PATH_CHARS = 200


class ManifestError(Exception):
    """Base class; messages carry ids and counts only (D-34)."""


class ManifestInvalid(ManifestError):
    """The manifest file does not satisfy the strict schema (field locations only)."""


class ManifestHashMismatch(ManifestError):
    """A PDF's bytes differ from the manifest pin (size or SHA-256)."""

    def __init__(self, document_id: str) -> None:
        self.document_id = document_id
        super().__init__(f"document {document_id}: bytes differ from the manifest pin")


class UnsafeManifestPath(ManifestError):
    """A manifest path is absolute, uses `..` or resolves outside the corpus root."""

    def __init__(self, document_id: str) -> None:
        self.document_id = document_id
        super().__init__(f"document {document_id}: path is not inside the corpus root")


class UnmanifestedFile(ManifestError):
    """PDF files sit under the corpus root that the manifest does not list."""

    def __init__(self, count: int) -> None:
        self.count = count
        super().__init__(f"{count} PDF file(s) under the corpus root are not listed in the manifest")


class ManifestDocument(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    document_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,63}$")
    title: str = Field(min_length=1, max_length=120)
    # A relative POSIX path ending ".pdf". Traversal is refused by `resolve_document_path`
    # (UnsafeManifestPath) rather than here, so the refusal carries the document id.
    path: str = Field(min_length=5, max_length=_MAX_PATH_CHARS)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    doc_type: Literal["catalogue", "policy", "faq", "bios"]
    audience: Literal["public", "staff", "admin"]
    clinic_slug: str | None = None
    size_bytes: int = Field(ge=1, le=MAX_PDF_BYTES)
    pages: int = Field(ge=1, le=MAX_PAGES)

    @field_validator("path")
    @classmethod
    def _path_is_a_pdf(cls, value: str) -> str:
        if not value.endswith(".pdf"):
            raise ValueError("path must end with .pdf")
        return value


class CorpusManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal[1]
    seed: int
    generator: str = Field(min_length=1, max_length=200)
    clinics: dict[str, str]
    documents: list[ManifestDocument] = Field(min_length=1)  # an empty list would retire every source (WR-03)

    @model_validator(mode="after")
    def _cross_checks(self) -> CorpusManifest:
        for slug, name in self.clinics.items():
            if not 1 <= len(name) <= 120 or not slug:
                raise ValueError("clinic names must be 1..120 characters")
        ids = [d.document_id for d in self.documents]
        if len(set(ids)) != len(ids):
            raise ValueError("document_id values must be unique")
        paths = [d.path for d in self.documents]
        if len(set(paths)) != len(paths):
            raise ValueError("path values must be unique")
        for document in self.documents:
            if document.clinic_slug is not None and document.clinic_slug not in self.clinics:
                raise ValueError("clinic_slug must be a key of clinics")
        return self


def _describe(error: ValidationError) -> str:
    """Field locations and error types only; pydantic's own message would echo the input."""
    parts = []
    for item in error.errors(include_input=False, include_url=False):
        location = ".".join(str(part) for part in item["loc"]) or "manifest"
        parts.append(f"{location}: {item['type']}")
    return "; ".join(parts[:10])


def load_manifest(root: Path, name: str = MANIFEST_NAME) -> CorpusManifest:
    """Read and strictly validate `root/name`. Raises `ManifestInvalid` naming fields only."""
    path = Path(root) / name
    try:
        if path.stat().st_size > _MAX_MANIFEST_BYTES:
            raise ManifestInvalid("manifest is larger than the allowed size")
        raw = path.read_bytes()
    except OSError:
        raise ManifestInvalid("manifest file is missing or unreadable") from None
    try:
        data = json.loads(raw)
    except ValueError:
        raise ManifestInvalid("manifest is not valid JSON") from None
    try:
        return CorpusManifest.model_validate(data)
    except ValidationError as exc:
        raise ManifestInvalid(_describe(exc)) from None


def resolve_document_path(root: Path, entry: ManifestDocument) -> Path:
    """Resolve `entry.path` under `root`; refuse absolute paths, `..` and symlink escapes."""
    relative = PurePosixPath(entry.path)
    if relative.is_absolute() or ".." in relative.parts or "\\" in entry.path or "\x00" in entry.path:
        raise UnsafeManifestPath(entry.document_id)
    root_resolved = Path(root).resolve()
    resolved = (root_resolved / relative).resolve()
    if not resolved.is_relative_to(root_resolved) or resolved == root_resolved:
        raise UnsafeManifestPath(entry.document_id)
    return resolved


def read_verified_bytes(root: Path, entry: ManifestDocument) -> bytes:
    """Return the PDF bytes only after the size and SHA-256 match the manifest pin."""
    path = resolve_document_path(root, entry)
    try:
        size = path.stat().st_size
    except OSError:
        raise ManifestInvalid(f"document {entry.document_id}: file is missing or unreadable") from None
    if size > MAX_PDF_BYTES or size != entry.size_bytes:
        raise ManifestHashMismatch(entry.document_id)
    try:
        with path.open("rb") as handle:
            data = handle.read(MAX_PDF_BYTES + 1)
    except OSError:
        raise ManifestInvalid(f"document {entry.document_id}: file is missing or unreadable") from None
    if len(data) != entry.size_bytes or hashlib.sha256(data).hexdigest() != entry.sha256:
        raise ManifestHashMismatch(entry.document_id)
    return data


def find_unmanifested(root: Path, manifest: CorpusManifest) -> list[str]:
    """Names of `*.pdf` files directly under `root` that no manifest entry lists (sorted)."""
    listed = {PurePosixPath(document.path).as_posix() for document in manifest.documents}
    stray = [
        child.name
        for child in Path(root).iterdir()
        if child.is_file() and child.suffix.lower() == ".pdf" and child.name not in listed
    ]
    return sorted(stray)


def assert_no_unmanifested(root: Path, manifest: CorpusManifest) -> None:
    """Raise `UnmanifestedFile(count)` when a stray PDF sits under the corpus root."""
    stray = find_unmanifested(root, manifest)
    if stray:
        raise UnmanifestedFile(len(stray))
