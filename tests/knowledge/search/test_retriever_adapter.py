"""The LangChain retriever adapter over the scoped search (Phase 6, 06-07; RET-07, OD-4).

The adapter is a mapping over `SearchService`: for the same principal, clinic and query it must
return exactly the chunks, order and scores the HTTP route returns. The safety tests pin what
keeps it from becoming a leak: tracing refused, async-only, bounds errors that do not carry the
query, no vectors, and no LangChain in the API process.
"""

from __future__ import annotations

import ast
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from libs.auth.roles import Role
from services.knowledge.config import settings
from services.knowledge.retriever import (
    METADATA_KEYS,
    TRACING_ENV_VARS,
    ScopedKnowledgeRetriever,
    TracingEnabledError,
    assert_tracing_off,
    build_retriever,
)
from services.knowledge.scope import Principal, ScopeDenied
from tests.knowledge.search.conftest import SeededSearch, token_for

REPO_ROOT = Path(__file__).resolve().parents[3]
KNOWLEDGE_DIR = REPO_ROOT / "services" / "knowledge"


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _clear_tracing(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in TRACING_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


# (role, token clinic: "A"/"B"/None, requested clinic: "A"/None, seed row whose text is the query)
CASES = [
    pytest.param("patient", "A", None, "public_a", id="patient-at-A"),
    pytest.param("front_desk", "B", None, "staff_b", id="front_desk-at-B"),
    pytest.param("provider", None, None, "staff_network", id="provider-unbound"),
    pytest.param("admin", None, "A", "admin_a", id="admin-requesting-A"),
    pytest.param("admin", None, None, "public_network", id="admin-unscoped"),
]


@pytest.mark.integration
@pytest.mark.parametrize(("role", "token_clinic", "requested", "row_key"), CASES)
async def test_retriever_returns_the_same_results_as_the_api(
    client: AsyncClient,
    search_app: SeededSearch,
    monkeypatch: pytest.MonkeyPatch,
    role: str,
    token_clinic: str | None,
    requested: str | None,
    row_key: str,
) -> None:
    _clear_tracing(monkeypatch)
    clinics = {"A": search_app.clinic_a, "B": search_app.clinic_b, None: None}
    token_clinic_id = clinics[token_clinic]
    requested_id = clinics[requested]
    query = search_app.rows[row_key].text
    body: dict[str, Any] = {"query": query, "k": 5}
    if requested_id is not None:
        body["clinic_id"] = str(requested_id)

    resp = await client.post(
        "/api/knowledge/search", json=body, headers=_bearer(token_for(role, token_clinic_id))
    )
    assert resp.status_code == 200, resp.text
    api = resp.json()
    assert api["results"], "the case must return something or the comparison is vacuous"

    retriever = build_retriever(
        Principal(role=Role(role), clinic_id=str(token_clinic_id) if token_clinic_id else None),
        k=5,
        clinic_id=requested_id,
        service=search_app.service,
    )
    documents = await retriever.ainvoke(query)

    assert [(d.metadata["document_id"], d.metadata["ordinal"]) for d in documents] == [
        (hit["citation"]["document_id"], hit["ordinal"]) for hit in api["results"]
    ]
    for document, hit in zip(documents, api["results"], strict=True):
        assert abs(document.metadata["score"] - hit["score"]) < 1e-9
        assert set(document.metadata) == METADATA_KEYS
        assert document.page_content == hit["text"]
        assert document.metadata["abstain"] is api["abstain"]
        assert document.metadata["title"] == hit["citation"]["title"]
        assert document.metadata["page"] == hit["citation"]["page"]
        assert document.metadata["section"] == hit["citation"]["section"]
        assert document.id == f"{hit['citation']['document_id']}:{hit['ordinal']}"


@pytest.mark.integration
async def test_the_top_hit_is_the_seeded_chunk(
    search_app: SeededSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_tracing(monkeypatch)
    target = search_app.rows["public_a"]
    retriever = build_retriever(
        Principal(role=Role.ADMIN, clinic_id=None), k=3, service=search_app.service
    )

    documents = await retriever.ainvoke(target.text)

    assert isinstance(retriever, ScopedKnowledgeRetriever)
    assert documents[0].page_content == target.text
    assert documents[0].metadata["document_id"] == target.document_id
    assert documents[0].metadata["score"] > 0.99
