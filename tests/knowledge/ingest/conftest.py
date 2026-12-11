"""Ingestion test fixtures (05-07): a fake embedder, a mutable fake catalog, a corpus copy and the
activity environment.

`FakeEmbedder` implements `POST /embed` over `httpx.MockTransport` with deterministic unit
vectors, flags `truncated` from the REAL MiniLM token counter over the 256-id window, logs call
sizes only (never texts) and can answer 503 on demand. `FakeCatalog` implements the
`CatalogSource` protocol over rows derived from `scripts.corpus_content.CATALOG_SEED` (the two
corpus clinics), is mutable, pages by a configurable size, calls `on_page` per page and counts
fetches per export.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import random
import shutil
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text
from temporalio.client import Client
from temporalio.testing import ActivityEnvironment, WorkflowEnvironment
from temporalio.worker import Worker

from libs.temporal_policies import KNOWLEDGE_TASK_QUEUE
from scripts.corpus_content import (
    CATALOG_SEED,
    CLINIC_NAMES,
    DEFAULT_SEED,
    DocumentSpec,
    Heading,
    Para,
    build_corpus,
)
from scripts.generate_corpus import render_pdf
from services.knowledge.activities.ingest import IngestActivities, build_parse_pool
from services.knowledge.chunking import load_token_counter
from services.knowledge.embedder_client import EmbedderClient
from services.knowledge.catalog_client import CatalogPagingError
from services.knowledge.workflows.ingest import WORKFLOWS

MODEL = "sentence-transformers/all-MiniLM-L6-v2"
REPO_ROOT = Path(__file__).resolve().parents[3]
CORPUS = REPO_ROOT / "data" / "corpus"
_NAMESPACE = uuid.UUID("5d2b0c6e-6f5b-4b53-9d3c-3d1f0e6a7a10")


def _unit_vector(value: str) -> list[float]:
    rng = random.Random(value)
    raw = [rng.gauss(0.0, 1.0) for _ in range(384)]
    norm = math.sqrt(sum(x * x for x in raw))
    return [x / norm for x in raw]


class FakeEmbedder:
    """The embedder's `/embed` contract over a mock transport."""

    def __init__(self) -> None:
        self._count_tokens = load_token_counter()
        self.calls: list[int] = []  # texts per call, never the texts themselves
        self.fail_next = 0  # answer 503 this many times first
        self.model = MODEL
        self.dim = 384
        self.force_truncated = False

    @property
    def texts_embedded(self) -> int:
        return sum(self.calls)

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.fail_next > 0:
            self.fail_next -= 1
            return httpx.Response(503, json={"detail": "busy"})
        body = json.loads(request.content)
        texts: list[str] = body["texts"]
        self.calls.append(len(texts))
        return httpx.Response(
            200,
            json={
                "model": self.model,
                "revision": "test",
                "dim": self.dim,
                "mode": body["mode"],
                "vectors": [_unit_vector(item) for item in texts],
                "truncated": [self.force_truncated or self._count_tokens(item) > 256 for item in texts],
            },
        )

    def client(self) -> EmbedderClient:
        http = httpx.AsyncClient(transport=httpx.MockTransport(self.handler))
        return EmbedderClient("http://embedder.test", http, expected_model=MODEL)


@dataclass
class FakeCatalog:
    """Mutable rows for the catalog exports; implements `CatalogSource`."""

    clinics: list[dict[str, Any]] = field(default_factory=list)
    departments: list[dict[str, Any]] = field(default_factory=list)
    providers: list[dict[str, Any]] = field(default_factory=list)
    templates: list[dict[str, Any]] = field(default_factory=list)
    page_size: int | None = None
    fetches: dict[str, int] = field(default_factory=dict)
    paging_error: str | None = None  # an entity whose walk raises CatalogPagingError

    # --- building rows ---------------------------------------------------------------

    @staticmethod
    def _id(*parts: str) -> str:
        return str(uuid.uuid5(_NAMESPACE, "/".join(parts)))

    def add_clinic(self, name: str, timezone: str = "UTC", *, key: str | None = None, active: bool = True) -> str:
        clinic_id = self._id("clinic", key or name)
        self.clinics.append({"id": clinic_id, "name": name, "timezone": timezone, "is_active": active})
        return clinic_id

    def add_department(self, clinic_id: str, name: str, *, key: str | None = None, active: bool = True) -> str:
        department_id = self._id("department", clinic_id, key or name)
        self.departments.append({"id": department_id, "clinic_id": clinic_id, "name": name, "is_active": active})
        return department_id

    def add_provider(
        self,
        department_id: str,
        full_name: str,
        specialties: list[str],
        windows: list[tuple[int, str, str]] = (),
        *,
        key: str | None = None,
        active: bool = True,
    ) -> str:
        provider_id = self._id("provider", department_id, key or full_name)
        self.providers.append(
            {
                "id": provider_id,
                "department_id": department_id,
                "full_name": full_name,
                "specialties": list(specialties),
                "is_active": active,
            }
        )
        for day, start, end in windows:
            self.templates.append(
                {
                    "id": self._id("template", provider_id, str(day), start, end),
                    "provider_id": provider_id,
                    "day_of_week": day,
                    "start_time": start,
                    "end_time": end,
                    "effective_from": None,
                    "effective_to": None,
                    "is_active": True,
                }
            )
        return provider_id

    def provider(self, provider_id: str) -> dict[str, Any]:
        return next(row for row in self.providers if row["id"] == provider_id)

    def clinic_id_of(self, name: str) -> str:
        return next(row["id"] for row in self.clinics if row["name"] == name)

    def remove_clinic(self, name: str) -> None:
        self.clinics = [row for row in self.clinics if row["name"] != name]

    @classmethod
    def seeded(cls) -> FakeCatalog:
        """Both corpus clinics with the CATALOG_SEED roster."""
        catalog = cls()
        for slug, seed in CATALOG_SEED.items():
            clinic_id = catalog.add_clinic(CLINIC_NAMES[slug], seed.timezone, key=slug)
            for department in seed.departments:
                department_id = catalog.add_department(clinic_id, department.name)
                for provider in department.providers:
                    catalog.add_provider(
                        department_id, provider.full_name, list(provider.specialties), list(provider.weekly)
                    )
        return catalog

    # --- CatalogSource ----------------------------------------------------------------

    async def fetch_all(self, entity: str, *, on_page: Callable[[int], None] | None = None) -> list[dict]:
        self.fetches[entity] = self.fetches.get(entity, 0) + 1
        if self.paging_error == entity:
            raise CatalogPagingError(f"{entity}: cursor did not advance")
        rows = {
            "clinics": self.clinics,
            "departments": self.departments,
            "providers": self.providers,
            "availability_templates": self.templates,
        }[entity]
        copy = [dict(row) for row in rows]
        size = self.page_size or max(len(copy), 1)
        done = 0
        for start in range(0, max(len(copy), 1), size):
            done = min(len(copy), start + size)
            if on_page is not None:
                on_page(done)
        return copy


@dataclass
class ActivitiesEnv:
    activities: IngestActivities
    env: ActivityEnvironment
    embedder: FakeEmbedder
    catalog: FakeCatalog
    session_factory: Any
    corpus_root: Path
    pool: Any
    heartbeats: list[tuple[Any, ...]]


@pytest.fixture
def corpus_copy(tmp_path: Path) -> Path:
    destination = tmp_path / "corpus"
    shutil.copytree(CORPUS, destination)
    return destination


@pytest_asyncio.fixture
async def activities_env(knowledge_schema, corpus_copy: Path) -> AsyncIterator[ActivitiesEnv]:
    embedder = FakeEmbedder()
    catalog = FakeCatalog.seeded()
    pool = build_parse_pool(2)
    activities = IngestActivities(
        knowledge_schema.session_factory,
        embedder.client(),
        catalog,
        load_token_counter(),
        corpus_copy,
        pool,
        MODEL,
        embed_batch_size=32,
    )
    env = ActivityEnvironment()
    heartbeats: list[tuple[Any, ...]] = []
    env.on_heartbeat = lambda *details: heartbeats.append(details)
    try:
        yield ActivitiesEnv(
            activities, env, embedder, catalog, knowledge_schema.session_factory, corpus_copy, pool, heartbeats
        )
    finally:
        pool.shutdown(wait=True)


async def snapshot(session_factory: Any, table: str) -> list[tuple[Any, ...]]:
    """Row identity snapshot (id, xmin, generation) used to prove nothing was rewritten."""
    columns = {
        "chunks": "id::text, xmin::text, generation_id::text",
        "generations": "id::text, xmin::text, status",
        "documents": "id::text, xmin::text, last_status",
    }[table]
    async with session_factory() as session:
        rows = await session.execute(text(f"SELECT {columns} FROM {table} ORDER BY id"))  # noqa: S608
        return [tuple(row) for row in rows]


def write_pinned_pdf(root: Path, spec: DocumentSpec) -> tuple[bytes, int]:
    """Render `spec`, write it over its document's PDF and update that manifest entry's pin
    (sha256, size, pages) so the hash check still passes."""
    data, pages = render_pdf(spec, DEFAULT_SEED)
    (root / f"{spec.document_id}.pdf").write_bytes(data)
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    for entry in manifest["documents"]:
        if entry["document_id"] == spec.document_id:
            entry.update(sha256=hashlib.sha256(data).hexdigest(), size_bytes=len(data), pages=pages)
    manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
    return data, pages


def pin_patient_shaped_pdf(root: Path, document_id: str = "clinic-a-faq") -> None:
    """A pinned document holding a record number and a phone number (A16)."""
    write_pinned_pdf(
        root,
        DocumentSpec(
            document_id=document_id,
            title="Clinic FAQ",
            doc_type="faq",
            audience="public",
            clinic_slug="clinic-a",
            header_text="Northbridge Family Clinic | Clinic FAQ",
            footer_label="Synthetic demo content",
            elements=(
                Heading(1, "Clinic FAQ"),
                Heading(2, "Records"),
                Para("The record is filed under MRN 83920417 for the front desk."),
                Para("Call the clinic on +1 555 014 7293 to ask about a record."),
            ),
        ),
    )


def edit_clause(root: Path, document_id: str, old: str, new: str) -> None:
    """Change one word of one paragraph of a corpus document, re-render it and re-pin it."""
    spec = next(doc for doc in build_corpus().documents if doc.document_id == document_id)
    elements = list(spec.elements)
    for index, element in enumerate(elements):
        if isinstance(element, Para) and old in element.text:
            elements[index] = Para(element.text.replace(old, new, 1))
            break
    else:
        raise AssertionError("clause not found")
    write_pinned_pdf(root, dataclasses.replace(spec, elements=tuple(elements)))


def words(seed: str, length: int = 118) -> str:
    """Plain lowercase words, `length` characters or fewer, no digits (a safe name within the A9
    bounds: at most 120 characters and 42 tokens)."""
    vocabulary = ["clinic", "care", "health", "ward", "nurse", "lab", "scan", "heart", "child", "skin", "bone", "eye"]
    rng = random.Random(seed)
    out: list[str] = []
    while True:
        word = rng.choice(vocabulary)
        if len(" ".join([*out, word])) > length:
            return " ".join(out)
        out.append(word)


def add_oversized_entities(catalog: FakeCatalog, label: str = "big") -> tuple[str, str, str]:
    """A clinic, a department and a provider with maximum-length names and 21 weekly windows:
    the provider cannot fit one chunk, so it is stored as several parts (A23)."""
    clinic = catalog.add_clinic(words(f"{label}-clinic"), "Europe/London", key=f"{label}-clinic")
    department = catalog.add_department(clinic, words(f"{label}-department"))
    windows = [(day, f"{8 + slot * 3:02d}:00", f"{10 + slot * 3:02d}:00") for day in range(7) for slot in range(3)]
    provider = catalog.add_provider(
        department,
        words(f"{label}-provider"),
        [words(f"{label}-specialty-{n}") for n in range(3)],
        windows,
    )
    return clinic, department, provider


async def decoded_activity_results(client: Client, workflow_id: str, name: str) -> list[Any]:
    """The results of every completed activity called `name` in a workflow's history."""
    history = await client.get_workflow_handle(workflow_id).fetch_history()
    scheduled: dict[int, str] = {}
    results: list[Any] = []
    for event in history.events:
        if event.HasField("activity_task_scheduled_event_attributes"):
            scheduled[event.event_id] = event.activity_task_scheduled_event_attributes.activity_type.name
        elif event.HasField("activity_task_completed_event_attributes"):
            attrs = event.activity_task_completed_event_attributes
            if scheduled.get(attrs.scheduled_event_id) == name:
                decoded = await client.data_converter.decode(list(attrs.result.payloads))
                results.append(decoded[0] if decoded else None)
    return results


@dataclass
class IngestEnv:
    """A running worker on `knowledge-tq` over the activities environment."""

    a: ActivitiesEnv
    client: Client
    temporal: WorkflowEnvironment


@pytest_asyncio.fixture
async def ingest_env(temporal_env: WorkflowEnvironment, activities_env: ActivitiesEnv) -> AsyncIterator[IngestEnv]:
    async with Worker(
        temporal_env.client,
        task_queue=KNOWLEDGE_TASK_QUEUE,
        workflows=WORKFLOWS,
        activities=activities_env.activities.all(),
        activity_executor=activities_env.pool,
        max_concurrent_activities=2,
    ):
        yield IngestEnv(activities_env, temporal_env.client, temporal_env)
