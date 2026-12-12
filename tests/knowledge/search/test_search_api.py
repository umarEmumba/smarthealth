"""POST /api/knowledge/search through the in-process gateway (Phase 6, 06-01; RET-01, RET-02).

Task 1 tracer: one admin search crosses the gateway, the route, the pure scope resolver, the
injected query embedder, the one scoped SQL statement (real Postgres, pgvector) and the cited
response. The shared fixtures and the seed matrix live in `conftest.py`.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from services.knowledge.config import settings
from services.knowledge.search.models import CITATION_KEYS, HIT_KEYS, RESPONSE_KEYS
from tests.knowledge.search.conftest import FakeQueryEmbedder, SeededSearch, token_for


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _walk(node: Any) -> Iterator[Any]:
    yield node
    if isinstance(node, dict):
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)


@pytest.mark.integration
async def test_admin_search_returns_cited_chunks_without_vectors(
    client: AsyncClient, search_app: SeededSearch
) -> None:
    target = search_app.rows["public_a"]

    resp = await client.post(
        "/api/knowledge/search",
        json={"query": target.text, "k": 3},
        headers=_bearer(token_for("admin", None)),
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert set(body) == RESPONSE_KEYS
    assert body["results"], body
    for hit in body["results"]:
        assert set(hit) == HIT_KEYS
        assert set(hit["citation"]) == CITATION_KEYS
    first = body["results"][0]
    assert (first["citation"]["document_id"], first["ordinal"]) == (target.document_id, target.ordinal)
    assert first["score"] > 0.99
    assert first["citation"]["title"] == "Title public_a"
    assert first["citation"]["page"] == 2

    for node in _walk(body):
        if isinstance(node, dict):
            assert not {"embedding", "vector"} & set(node), node
        if isinstance(node, list) and node:
            assert not all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in node)


@pytest.mark.integration
async def test_search_requires_authentication(client: AsyncClient, search_app: SeededSearch) -> None:
    resp = await client.post("/api/knowledge/search", json={"query": "anything", "k": 3})

    assert resp.status_code == 401


EXPECTED_MATRIX = {
    ("public_network", "public", None, "document", "active"),
    ("public_a", "public", "A", "document", "active"),
    ("public_b", "public", "B", "document", "active"),
    ("staff_network", "staff", None, "document", "active"),
    ("staff_a", "staff", "A", "document", "active"),
    ("staff_b", "staff", "B", "document", "active"),
    ("admin_network", "admin", None, "document", "active"),
    ("admin_a", "admin", "A", "document", "active"),
    ("catalog_provider_a", "public", "A", "catalog", "active"),
    ("retired", "public", None, "document", "retired"),
    ("building", "public", None, "document", "building"),
}


@pytest.mark.integration
async def test_seed_matrix_is_complete(seeded_search: SeededSearch) -> None:
    seeded = {
        (row.key, row.audience, row.clinic, row.source_kind, row.generation_status)
        for row in seeded_search.rows.values()
    }
    assert seeded == EXPECTED_MATRIX

    async with seeded_search.db.session_factory() as session:
        stored = (
            await session.execute(
                text(
                    "SELECT c.text, c.embedding::text AS embedding, g.status, c.audience "
                    "FROM chunks c JOIN generations g ON g.id = c.generation_id"
                )
            )
        ).all()
    assert len(stored) == len(EXPECTED_MATRIX)
    by_text = {row.text: row for row in seeded_search.rows.values()}
    for chunk_text, embedding, status, audience in stored:
        seed = by_text[chunk_text]
        assert (status, audience) == (seed.generation_status, seed.audience)
        vector = [float(value) for value in embedding.strip("[]").split(",")]
        expected = FakeQueryEmbedder.vector_for(chunk_text)
        assert len(vector) == len(expected) == 384
        assert max(abs(a - b) for a, b in zip(vector, expected, strict=True)) < 1e-6


@pytest.mark.integration
async def test_admin_search_never_returns_inactive_generations(
    client: AsyncClient, search_app: SeededSearch
) -> None:
    retired = search_app.rows["retired"]

    resp = await client.post(
        "/api/knowledge/search",
        json={"query": retired.text, "k": 20},
        headers=_bearer(token_for("admin", None)),
    )

    assert resp.status_code == 200, resp.text
    texts = {hit["text"] for hit in resp.json()["results"]}
    active = {row.text for row in search_app.rows.values() if row.generation_status == "active"}
    assert texts == active
    assert not any(value.startswith(("RETIRED-", "BUILDING-")) for value in texts)


async def _front_desk_search(client: AsyncClient, search_app: SeededSearch, query: str) -> dict[str, Any]:
    resp = await client.post(
        "/api/knowledge/search",
        json={"query": query, "k": 5},
        headers=_bearer(token_for("front_desk", search_app.clinic_a)),
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.mark.integration
async def test_catalog_hit_cites_the_entity_without_a_page(
    client: AsyncClient, search_app: SeededSearch
) -> None:
    target = search_app.rows["catalog_provider_a"]

    body = await _front_desk_search(client, search_app, target.text)

    first = body["results"][0]
    assert first["text"] == target.text
    assert first["citation"] == {
        "document_id": target.document_id,
        "title": "Catalog: providers",
        "page": None,
        "section": "provider",
    }
    assert uuid.UUID(first["citation"]["document_id"])


@pytest.mark.integration
async def test_document_hit_cites_title_page_and_section(
    client: AsyncClient, search_app: SeededSearch
) -> None:
    target = search_app.rows["public_a"]

    body = await _front_desk_search(client, search_app, target.text)

    first = body["results"][0]
    assert first["citation"]["document_id"] == target.document_id
    assert first["ordinal"] == target.ordinal
    assert first["citation"]["title"] == "Title public_a"
    assert isinstance(first["citation"]["page"], int) and first["citation"]["page"] == target.page
    assert first["citation"]["section"] == target.section


@pytest.mark.integration
async def test_abstain_flag_follows_the_threshold(client: AsyncClient, search_app: SeededSearch) -> None:
    matched = await _front_desk_search(client, search_app, search_app.rows["public_a"].text)
    unmatched = await _front_desk_search(client, search_app, "a query that matches no seeded chunk at all")

    assert matched["results"][0]["score"] >= settings.abstain_threshold
    assert matched["abstain"] is False
    assert unmatched["results"], "results are always returned; abstain is advisory"
    assert unmatched["results"][0]["score"] < settings.abstain_threshold
    assert unmatched["abstain"] is True
