"""Shared search test seam for Phase 6 (06-01 onwards).

`seeded_search` seeds one `knowledge_schema` with the matrix every search plan reuses: each
audience (public, staff, admin) against network-wide rows and both clinics, one catalog
record, and a retired and a building generation whose rows HNSW still indexes but search must
never return. Every embedding is `FakeQueryEmbedder.vector_for(text)`, so a query equal to a
chunk's text scores that chunk at 1.0 and the ordering is deterministic without a model.

Rows are looked up by `(document_id, ordinal)` through `SeededSearch.rows[key]`; the response
carries no clinic UUID and no audience (A15).
"""

from __future__ import annotations

import hashlib
import math
import random
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, replace

import pytest
import pytest_asyncio

from services.identity.security.signing import create_access_token
from services.knowledge.api.search import get_search_service
from services.knowledge.config import settings
from services.knowledge.repository.models import Chunk, Document, Generation
from services.knowledge.search.service import SearchService
from tests.conftest import harness_apps
from tests.knowledge.conftest import KnowledgeTestDB

MODEL = "sentence-transformers/all-MiniLM-L6-v2"
CATALOG_ENTITY_ID = "7f1c2d3e-4b5a-4c6d-8e9f-0a1b2c3d4e5f"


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
    """An access token for `role`; a UUID is passed as its string, a plain string unchanged."""
    clinic = str(clinic_id) if isinstance(clinic_id, uuid.UUID) else clinic_id
    return create_access_token(str(uuid.uuid4()), role, clinic)[0]


def _doc(key: str, audience: str, clinic: str | None, page: int, section: str) -> SeedRow:
    return SeedRow(key, audience, clinic, "document", "active", page, section, f"Seed {key} chunk text")


SEED_ROWS: tuple[SeedRow, ...] = (
    _doc("public_network", "public", None, 1, "Overview"),
    _doc("public_a", "public", "A", 2, "Fees"),
    _doc("public_b", "public", "B", 3, "Hours"),
    _doc("staff_network", "staff", None, 4, "Procedures"),
    _doc("staff_a", "staff", "A", 5, "Rota"),
    _doc("staff_b", "staff", "B", 6, "Escalation"),
    _doc("admin_network", "admin", None, 7, "Policy"),
    _doc("admin_a", "admin", "A", 8, "Budget"),
    SeedRow(
        "catalog_provider_a",
        "public",
        "A",
        "catalog",
        "active",
        None,
        "provider",
        "Seed catalog provider record for clinic A",
    ),
    SeedRow("retired", "public", None, "document", "retired", 9, "Old", "RETIRED- seed chunk text"),
    SeedRow("building", "public", None, "document", "building", 10, "Draft", "BUILDING- seed chunk text"),
)


@pytest_asyncio.fixture
async def seeded_search(knowledge_schema: KnowledgeTestDB) -> AsyncIterator[SeededSearch]:
    clinic_a, clinic_b = uuid.uuid4(), uuid.uuid4()
    clinics: dict[str | None, uuid.UUID | None] = {"A": clinic_a, "B": clinic_b, None: None}
    embedder = FakeQueryEmbedder()
    rows: dict[str, SeedRow] = {}
    catalog_generation: Generation | None = None
    async with knowledge_schema.session_factory() as session:
        async with session.begin():
            if any(seed.source_kind == "catalog" for seed in SEED_ROWS):
                catalog_generation = Generation(
                    source_kind="catalog", source_id="providers", status="active"
                )
                session.add(catalog_generation)
                session.add(
                    Document(
                        source_kind="catalog",
                        source_id="providers",
                        title="Catalog: providers",
                        audience="public",
                        clinic_id=None,
                    )
                )
            for seed in SEED_ROWS:
                if seed.source_kind == "catalog":
                    assert catalog_generation is not None
                    generation = catalog_generation
                    document_id, ordinal = CATALOG_ENTITY_ID, "record"
                else:
                    document_id, ordinal = f"doc-{seed.key}", "c0001"
                    generation = Generation(
                        source_kind="document", source_id=document_id, status=seed.generation_status
                    )
                    session.add(generation)
                    session.add(
                        Document(
                            source_kind="document",
                            source_id=document_id,
                            title=f"Title {seed.key}",
                            audience=seed.audience,
                            clinic_id=clinics[seed.clinic],
                        )
                    )
                await session.flush()
                session.add(
                    Chunk(
                        generation_id=generation.id,
                        document_id=document_id,
                        ordinal=ordinal,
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
                rows[seed.key] = replace(seed, document_id=document_id, ordinal=ordinal)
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
    """Overrides `get_search_service` on the knowledge app with the seeded service; removed at teardown."""
    app = harness_apps()["knowledge"]
    app.dependency_overrides[get_search_service] = lambda: seeded_search.service
    try:
        yield seeded_search
    finally:
        app.dependency_overrides.pop(get_search_service, None)
