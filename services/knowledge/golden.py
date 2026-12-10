"""Golden-query set schema, loader and corpus-consistency validator (Phase 5, D-35, D-36, A18).

The golden set is the relevance bar Phase 6 scores retrieval against (RET-04). It is written by
hand from the corpus content, never from embedder output, and it carries no score fields: every
model here forbids extra keys, so a retrieval-derived number cannot be smuggled in.

`validate_golden` ties the set to the committed corpus: every expected document must be in the
manifest, every section must be a heading of that document, every exact term must occur in the
expected document's text, and every query must only expect documents its asking role may see.

Pure standard library plus pydantic and PyYAML (`yaml.safe_load` only): no SQLAlchemy, Temporal,
httpx or embedder import (Half A, D-01). Problem strings carry query ids and field names only,
never query text or document text.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from services.knowledge.corpus.manifest import CorpusManifest, ManifestDocument

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN_RELATIVE = Path("data/golden/golden_queries_v0.yaml")
GOLDEN_PATH = REPO_ROOT / GOLDEN_RELATIVE

Bucket = Literal["paraphrase", "exact_term", "cross_document", "out_of_scope", "filtered"]

BUCKET_MINIMUMS: Mapping[str, int] = {
    "paraphrase": 10,
    "exact_term": 8,
    "cross_document": 8,
    "out_of_scope": 6,
    "filtered": 8,
}

BUCKET_ID_PREFIX: Mapping[str, str] = {
    "paraphrase": "para-",
    "exact_term": "exact-",
    "cross_document": "cross-",
    "out_of_scope": "oos-",
    "filtered": "filt-",
}

# Phase 5 stand-in (A18): which document audiences each role may be shown. Its keys are exactly
# the libs.auth.roles.Role values. Phase 6 RET-02 (audience filtering) must confirm or replace
# this table; until then it is the only definition of "outside the asking role's audience".
ROLE_AUDIENCES: Mapping[str, frozenset[str]] = {
    "patient": frozenset({"public"}),
    "provider": frozenset({"public", "staff"}),
    "front_desk": frozenset({"public", "staff"}),
    "admin": frozenset({"public", "staff", "admin"}),
}

# Catalog expectations are public data (D-22): they carry no audience of their own.
EntityType = Literal["clinic", "department", "provider"]


class ExpectedDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    section: str | None = None
    grade: int = Field(ge=1, le=3)


class ExpectedEntity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity_type: EntityType
    entity_name: str
    grade: int = Field(ge=1, le=3)


class GoldenQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    bucket: Bucket
    query: str = Field(min_length=1)
    term: str | None = None
    expected: list[ExpectedDocument | ExpectedEntity]
    # Plain strings, not the Role enum: validate_golden reports an unknown role by query id.
    role: str
    clinic: str | None = None
    notes: str


class GoldenSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[0]
    status: Literal["draft", "reviewed"]
    reviewed_by: str | None = None
    reviewed_at: date | None = None
    corpus_manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    queries: list[GoldenQuery]


def load_golden(path: Path = GOLDEN_PATH) -> GoldenSet:
    """Parse the YAML with `yaml.safe_load` and validate it against the strict schema."""
    with Path(path).open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    return GoldenSet.model_validate(data)


def validate_golden(
    golden: GoldenSet,
    manifest: CorpusManifest,
    headings: Mapping[str, set[str]],
    texts: Mapping[str, str],
    catalog_names: Mapping[str, set[str]],
) -> list[str]:
    """Return problem strings (query ids and field names only); an empty list means consistent."""
    problems: list[str] = []
    documents = {document.document_id: document for document in manifest.documents}

    counts = Counter(q.id for q in golden.queries)
    problems.extend(f"{qid}: duplicate id" for qid, n in sorted(counts.items()) if n > 1)

    bucket_counts = Counter(q.bucket for q in golden.queries)
    for bucket, minimum in BUCKET_MINIMUMS.items():
        if bucket_counts.get(bucket, 0) < minimum:
            problems.append(f"bucket {bucket}: below minimum {minimum}")

    for q in golden.queries:
        _validate_query(q, manifest, documents, headings, texts, catalog_names, problems)
    return problems


def _validate_query(
    q: GoldenQuery,
    manifest: CorpusManifest,
    documents: Mapping[str, ManifestDocument],
    headings: Mapping[str, set[str]],
    texts: Mapping[str, str],
    catalog_names: Mapping[str, set[str]],
    problems: list[str],
) -> None:
    if not q.id.startswith(BUCKET_ID_PREFIX[q.bucket]):
        problems.append(f"{q.id}: id prefix does not match bucket")

    expected_docs = [e for e in q.expected if isinstance(e, ExpectedDocument)]
    if q.bucket == "out_of_scope":
        if q.expected:
            problems.append(f"{q.id}: out_of_scope must have an empty expected list")
    elif not q.expected:
        problems.append(f"{q.id}: expected must not be empty")

    if q.bucket == "cross_document" and len({e.document_id for e in expected_docs}) < 2:
        problems.append(f"{q.id}: cross_document needs at least 2 distinct documents")

    audiences = ROLE_AUDIENCES.get(q.role)
    if not q.role:
        problems.append(f"{q.id}: role is missing")
    elif audiences is None:
        problems.append(f"{q.id}: role is not a key of ROLE_AUDIENCES")

    if q.clinic is not None and q.clinic not in manifest.clinics:
        problems.append(f"{q.id}: clinic is not a manifest clinic")

    for expected in q.expected:
        if isinstance(expected, ExpectedEntity):
            _validate_entity(q, expected, manifest, catalog_names, problems)
            continue
        document = documents.get(expected.document_id)
        if document is None:
            problems.append(f"{q.id}: expected document_id {expected.document_id} is not in the manifest")
            continue
        if expected.section is not None and expected.section not in headings.get(expected.document_id, set()):
            problems.append(f"{q.id}: section is not a heading of {expected.document_id}")
        if audiences is not None and document.audience not in audiences:
            problems.append(
                f"{q.id}: expected document {expected.document_id} is not visible to role {q.role}"
            )
        scope = document.clinic_slug
        if q.clinic is not None and scope is not None and scope != q.clinic:
            problems.append(f"{q.id}: expected document {expected.document_id} is another clinic's")

    if q.bucket == "exact_term":
        if not q.term:
            problems.append(f"{q.id}: exact_term needs a term")
        else:
            needle = q.term.lower()
            known = [texts[e.document_id] for e in expected_docs if e.document_id in texts]
            if not any(needle in text.lower() for text in known):
                problems.append(f"{q.id}: term is absent from every expected document")
    elif q.term is not None:
        problems.append(f"{q.id}: term is only allowed on exact_term")


def _validate_entity(
    q: GoldenQuery,
    expected: ExpectedEntity,
    manifest: CorpusManifest,
    catalog_names: Mapping[str, set[str]],
    problems: list[str],
) -> None:
    if expected.entity_type == "clinic":
        if expected.entity_name not in set(manifest.clinics.values()):
            problems.append(f"{q.id}: clinic entity_name is not a manifest clinic name")
    elif expected.entity_name not in catalog_names.get(expected.entity_type, set()):
        problems.append(f"{q.id}: {expected.entity_type} entity_name is not in the catalog roster")
