"""POST /api/knowledge/search through the in-process gateway (Phase 6, 06-01; RET-01, RET-02).

Task 1 tracer: one admin search crosses the gateway, the route, the pure scope resolver, the
injected query embedder, the one scoped SQL statement (real Postgres, pgvector) and the cited
response. The fixtures below are the tracer's own three-chunk seed; Task 2 moves them into
`conftest.py` unchanged and grows the seed.
"""

from __future__ import annotations

import hashlib
import math
import random
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, replace
from typing import Any

import pytest
import pytest_asyncio
from httpx import AsyncClient

from services.identity.security.signing import create_access_token
from services.knowledge.api.search import get_search_service
from services.knowledge.config import settings
from services.knowledge.repository.models import Chunk, Document, Generation
from services.knowledge.search.models import CITATION_KEYS, HIT_KEYS, RESPONSE_KEYS
from services.knowledge.search.service import SearchService
from tests.conftest import harness_apps
from tests.knowledge.conftest import KnowledgeTestDB

MODEL = "sentence-transformers/all-MiniLM-L6-v2"


class FakeQueryEmbedder:
    """Deterministic unit vectors from a SHA-256 seed of the text; counts calls, can fail on demand."""

    def __init__(self) -> None:
        self.calls = 0
        self.fail_with: BaseException | None = None

    @staticmethod
    def vector_for(text: str) -> list[float]:
        seed = int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:8], "big")
        rng = random.Random(seed)
        raw = [rng.gauss(0.0, 1.0) for _ in range(384)]
        norm = math.sqrt(sum(x * x for x in raw))
        return [x / norm for x in raw]

    async def embed_query(self, query: str) -> list[float]:
        self.calls += 1
        if self.fail_with is not None:
            raise self.fail_with
        return self.vector_for(query)


@dataclass(frozen=True, slots=True)
class SeedRow:
    key: str
    audience: str
    clinic: str | None  # "A", "B" or None (network-wide)
    source_kind: str
    generation_status: str
    page: int | None
    section: str | None
    text: str
    document_id: str = ""
    ordinal: str = ""


@dataclass(slots=True)
class SeededSearch:
    db: KnowledgeTestDB
    clinic_a: uuid.UUID
    clinic_b: uuid.UUID
    rows: dict[str, SeedRow]
    embedder: FakeQueryEmbedder
    service: SearchService


def token_for(role: str, clinic_id: uuid.UUID | str | None) -> str:
    clinic = str(clinic_id) if isinstance(clinic_id, uuid.UUID) else clinic_id
    return create_access_token(str(uuid.uuid4()), role, clinic)[0]


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


_TRACER_ROWS = (
    SeedRow("public_network", "public", None, "document", "active", 1, "Overview", "Tracer public network chunk"),
    SeedRow("public_a", "public", "A", "document", "active", 2, "Fees", "Tracer public clinic A chunk"),
    SeedRow("staff_b", "staff", "B", "document", "active", 3, "Rota", "Tracer staff clinic B chunk"),
)


@pytest_asyncio.fixture
async def seeded_search(knowledge_schema: KnowledgeTestDB) -> AsyncIterator[SeededSearch]:
    clinic_a, clinic_b = uuid.uuid4(), uuid.uuid4()
    clinics = {"A": clinic_a, "B": clinic_b, None: None}
    embedder = FakeQueryEmbedder()
    rows: dict[str, SeedRow] = {}
    async with knowledge_schema.session_factory() as session:
        async with session.begin():
            for seed in _TRACER_ROWS:
                source_id = f"doc-{seed.key}"
                generation = Generation(
                    source_kind=seed.source_kind, source_id=source_id, status=seed.generation_status
                )
                session.add(generation)
                session.add(
                    Document(
                        source_kind=seed.source_kind,
                        source_id=source_id,
                        title=f"Title {seed.key}",
                        audience=seed.audience,
                        clinic_id=clinics[seed.clinic],
                    )
                )
                await session.flush()
                session.add(
                    Chunk(
                        generation_id=generation.id,
                        document_id=source_id,
                        ordinal="c0001",
                        page=seed.page,
                        section=seed.section,
                        clinic_id=clinics[seed.clinic],
                        audience=seed.audience,
                        model=MODEL,
                        dimension=384,
                        chunker_version="test",
                        content_hash=hashlib.sha256(seed.text.encode()).hexdigest(),
                        text=seed.text,
                        token_count=8,
                        embedding=FakeQueryEmbedder.vector_for(seed.text),
                    )
                )
                rows[seed.key] = replace(seed, document_id=source_id, ordinal="c0001")
    service = SearchService(
        embedder,
        knowledge_schema.session_factory,
        mode=settings.search_mode,
        ef_search=settings.hnsw_ef_search,
        abstain_threshold=settings.abstain_threshold,
    )
    yield SeededSearch(knowledge_schema, clinic_a, clinic_b, rows, embedder, service)


@pytest.fixture
def search_app(seeded_search: SeededSearch) -> Iterator[SeededSearch]:
    app = harness_apps()["knowledge"]
    app.dependency_overrides[get_search_service] = lambda: seeded_search.service
    try:
        yield seeded_search
    finally:
        app.dependency_overrides.pop(get_search_service, None)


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
