"""A model change changes every content hash and every document hash (plan 09-05, KDOC-02).

`docs/knowledge-runbook.md` says that after the embedding model changes, the next ingestion run
re-embeds everything, because `diff_chunks` treats a chunk whose hash differs as new or changed and
the model is one of the hashed fields. This module proves the claim with the two pure hash functions
and the two supported models. No database and no network.
"""

from __future__ import annotations

import pytest

from libs.embedding import SUPPORTED_MODELS
from services.knowledge.activities.ingest import _document_hash
from services.knowledge.chunking.chunker import CHUNKER_VERSION, content_hash
from services.knowledge.corpus.manifest import ManifestDocument

MODELS = tuple(SUPPORTED_MODELS)
TEXT = "Opening hours are 08:00 to 17:00 on weekdays."
CLINIC = "11111111-1111-1111-1111-111111111111"


def _entry(audience: str = "public") -> ManifestDocument:
    return ManifestDocument(
        document_id="clinic-hours",
        title="Clinic hours",
        path="clinic-hours.pdf",
        sha256="a" * 64,
        doc_type="faq",
        audience=audience,
        clinic_slug=None,
        size_bytes=1024,
        pages=1,
    )


def test_two_supported_models_exist_to_compare() -> None:
    assert len(MODELS) >= 2, "the test needs at least two SUPPORTED_MODELS keys"


@pytest.mark.parametrize("clinic_id", [CLINIC, None])
@pytest.mark.parametrize("page", [3, None])
def test_the_model_is_part_of_every_content_hash(clinic_id: str | None, page: int | None) -> None:
    hashes = {
        model: content_hash(TEXT, CHUNKER_VERSION, model, "public", clinic_id, page) for model in MODELS
    }
    assert len(set(hashes.values())) == len(MODELS), "two models produced the same chunk content hash"


def test_the_content_hash_is_stable_for_the_same_model() -> None:
    model = MODELS[0]
    first = content_hash(TEXT, CHUNKER_VERSION, model, "staff", CLINIC, 2)
    second = content_hash(TEXT, CHUNKER_VERSION, model, "staff", CLINIC, 2)
    assert first == second


@pytest.mark.parametrize("clinic_id", [CLINIC, None])
def test_the_model_is_part_of_the_document_hash(clinic_id: str | None) -> None:
    entry = _entry()
    hashes = {model: _document_hash(entry, clinic_id, model) for model in MODELS}
    assert len(set(hashes.values())) == len(MODELS), "two models produced the same document hash"


def test_the_document_hash_is_stable_for_the_same_model() -> None:
    entry = _entry()
    model = MODELS[0]
    assert _document_hash(entry, CLINIC, model) == _document_hash(entry, CLINIC, model)


def test_the_hashes_differ_only_because_of_the_model() -> None:
    """Same text, version, audience, clinic and page, same model: equal. Change one field: different."""
    base = content_hash(TEXT, CHUNKER_VERSION, MODELS[0], "public", CLINIC, 1)
    assert base != content_hash(TEXT, CHUNKER_VERSION, MODELS[1], "public", CLINIC, 1)
    assert base == content_hash(TEXT, CHUNKER_VERSION, MODELS[0], "public", CLINIC, 1)
