"""RET-03 proofs: a filtered vector search returns k rows on 3,000 seeded vectors (Phase 6, 06-05).

`filtered_table` seeds one `knowledge_schema` with 3,000 chunks of random unit vectors: 45 are
`public` rows of clinic A (the only rows a patient at clinic A may see), 2,952 are `staff` rows
of clinic B and 3 are `admin` network-wide rows. A filtered HNSW scan without iteration visits
about `ef_search` candidates, so it finds well under 10 of the 45 in-scope rows; the iterative
scan keeps going until k are found. That contrast is what makes the proofs sensitive.
"""

from __future__ import annotations

import json
import math
import random
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from typing import Any
from unittest.mock import patch

import pytest
import pytest_asyncio
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from prometheus_client import REGISTRY
from sqlalchemy import Boolean, Integer, Text, bindparam, event, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from libs.auth.roles import Role
from services.knowledge.config import settings as knowledge_settings
from services.knowledge.repository.models import Generation
from services.knowledge.scope import Principal, ScopeDenied, SearchScope, resolve_scope
from services.knowledge.embedder_client import EmbedderUnavailable
from services.knowledge.search import repository
from services.knowledge.search import service as service_module
from services.knowledge.search.metrics import observe_stage, record_outcome
from services.knowledge.search.models import SearchRequest
from services.knowledge.search.repository import (
    scoped_search,
    search_params,
    search_statement,
)
from services.knowledge.search.service import SearchService, SearchUnavailable
from tests.knowledge.conftest import KnowledgeTestDB

MODEL = "sentence-transformers/all-MiniLM-L6-v2"
TOTAL_ROWS = 3000
IN_SCOPE_ROWS = 45
ADMIN_ROWS = 3
DIMENSION = 384


def _unit_vector(rng: random.Random) -> list[float]:
    raw = [rng.gauss(0.0, 1.0) for _ in range(DIMENSION)]
    norm = math.sqrt(sum(x * x for x in raw))
    return [round(x / norm, 6) for x in raw]


def _literal(vector: list[float]) -> str:
    return "[" + ",".join(repr(x) for x in vector) + "]"


def _cosine_distance(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    return 1.0 - dot / (norm_a * norm_b)


@dataclass(slots=True)
class FilteredTable:
    db: KnowledgeTestDB
    clinic_a: uuid.UUID
    clinic_b: uuid.UUID
    query: list[float]
    # (document_id, ordinal) -> (audience, clinic, vector), every one of the 3,000 rows
    rows: dict[tuple[str, str], tuple[str, str | None, list[float]]]

    @property
    def patient_scope(self) -> SearchScope:
        return resolve_scope(Principal(Role.PATIENT, str(self.clinic_a)), None)

    @property
    def admin_only_scope(self) -> SearchScope:
        return SearchScope(frozenset({"admin"}), clinic_all=True, clinic_id=None)

    def in_scope_ranking(self) -> list[tuple[str, str]]:
        """A Python brute-force cosine ranking of the 45 rows a patient at clinic A may see."""
        scored = [
            (_cosine_distance(self.query, vector), key)
            for key, (audience, clinic, vector) in self.rows.items()
            if audience == "public" and clinic == "A"
        ]
        scored.sort()
        return [key for _, key in scored]


@pytest_asyncio.fixture
async def filtered_table(knowledge_schema: KnowledgeTestDB) -> AsyncIterator[FilteredTable]:
    rng = random.Random(20261211)
    clinic_a, clinic_b = uuid.uuid4(), uuid.uuid4()
    layout: list[tuple[str, str | None]] = (
        [("public", "A")] * IN_SCOPE_ROWS
        + [("admin", None)] * ADMIN_ROWS
        + [("staff", "B")] * (TOTAL_ROWS - IN_SCOPE_ROWS - ADMIN_ROWS)
    )
    clinic_ids: dict[str | None, uuid.UUID | None] = {"A": clinic_a, "B": clinic_b, None: None}
    rows: dict[tuple[str, str], tuple[str, str | None, list[float]]] = {}
    batch: list[dict[str, Any]] = []
    async with knowledge_schema.session_factory() as session:
        async with session.begin():
            generation = Generation(source_kind="document", source_id="bulk", status="active")
            session.add(generation)
            await session.flush()
            for index, (audience, clinic) in enumerate(layout):
                vector = _unit_vector(rng)
                key = (f"doc-{index:04d}", "c0001")
                rows[key] = (audience, clinic, vector)
                batch.append(
                    {
                        "generation_id": generation.id,
                        "document_id": key[0],
                        "ordinal": key[1],
                        "clinic_id": clinic_ids[clinic],
                        "audience": audience,
                        "hash": f"{index:064x}",
                        "text": f"bulk chunk {index}",
                        "embedding": _literal(vector),
                    }
                )
            await session.execute(
                text(
                    "INSERT INTO chunks (generation_id, document_id, ordinal, page, section, clinic_id, "
                    "audience, model, dimension, chunker_version, content_hash, text, token_count, embedding) "
                    "VALUES (:generation_id, :document_id, :ordinal, 1, 'Bulk', :clinic_id, :audience, "
                    f"'{MODEL}', 384, 'test', :hash, :text, 4, CAST(:embedding AS vector))"
                ).bindparams(bindparam("clinic_id", type_=PG_UUID(as_uuid=True))),
                batch,
            )
            count = (await session.execute(text("SELECT count(*) FROM chunks"))).scalar_one()
            assert count == TOTAL_ROWS
            await session.execute(text("ANALYZE chunks"))
    yield FilteredTable(knowledge_schema, clinic_a, clinic_b, _unit_vector(random.Random(777)), rows)


async def force_hnsw(session: Any) -> None:
    """Make the HNSW index the only ordered path, transaction-locally.

    At 3,000 rows the planner prefers a seqscan or generation_id index plus a top-N sort even
    with `enable_seqscan` off (its row estimate for the filter is 1), so the plain statement
    would never touch HNSW and the proofs would pass for the wrong reason. Disabling the sort
    leaves the index-ordered path as the only one, as the planner picks naturally at 32k rows
    (research). Production code never sets these.
    """
    await session.execute(text("SELECT set_config('enable_seqscan', 'off', true)"))
    await session.execute(text("SELECT set_config('enable_sort', 'off', true)"))


def _keys(found: Any) -> list[tuple[str, str]]:
    return [(row.document_id, row.ordinal) for row in found.rows]


@pytest.mark.integration
async def test_iterative_scan_returns_k_when_k_match(
    filtered_table: FilteredTable, monkeypatch: pytest.MonkeyPatch
) -> None:
    scope = filtered_table.patient_scope
    allowed = {key for key, (aud, clinic, _) in filtered_table.rows.items() if aud == "public" and clinic == "A"}

    async with filtered_table.db.session_factory() as session:
        async with session.begin():
            await force_hnsw(session)
            found = await scoped_search(
                session, scope, filtered_table.query, 10, ef_search=40, mode="ann", allow_fallback=False
            )
    assert len(found.rows) == 10
    assert not found.fallback_used
    assert set(_keys(found)) <= allowed

    # Sensitivity: without the iterative scan the same call is short, so the proof above is real.
    monkeypatch.setattr(repository, "ITERATIVE_SCAN_MODE", "off")
    async with filtered_table.db.session_factory() as session:
        async with session.begin():
            await force_hnsw(session)
            short = await scoped_search(
                session, scope, filtered_table.query, 10, ef_search=40, mode="ann", allow_fallback=False
            )
    assert len(short.rows) < 10


def _index_names(node: Any) -> Iterator[str]:
    if isinstance(node, dict):
        name = node.get("Index Name")
        if isinstance(name, str):
            yield name
        for value in node.values():
            yield from _index_names(value)
    elif isinstance(node, list):
        for value in node:
            yield from _index_names(value)


@pytest.mark.integration
async def test_explain_shows_the_hnsw_index_with_seqscan_off(filtered_table: FilteredTable) -> None:
    statement = search_statement()
    explain = text("EXPLAIN (FORMAT JSON) " + statement.text).bindparams(
        bindparam("q", type_=Text),
        bindparam("audiences", type_=ARRAY(Text)),
        bindparam("clinic_all", type_=Boolean),
        bindparam("clinic_id", type_=PG_UUID(as_uuid=True)),
        bindparam("k", type_=Integer),
    )
    params = search_params(filtered_table.patient_scope, filtered_table.query, 10)

    async with filtered_table.db.session_factory() as session:
        async with session.begin():
            await force_hnsw(session)
            raw = (await session.execute(explain, params)).scalar_one()
    plan = json.loads(raw) if isinstance(raw, str) else raw

    assert "ix_chunks_embedding_hnsw" in set(_index_names(plan))


async def _search(
    table: FilteredTable,
    scope: SearchScope,
    *,
    mode: str,
    k: int = 10,
    force: bool = False,
    allow_fallback: bool = True,
) -> Any:
    # `force_hnsw` is a test-only planner nudge; restore the production planner state before the
    # fallback's exact scan (seqscan and sort back on), or the "exact" re-run would still be
    # drawn to the HNSW index by the nudge and return the same short answer.
    exact_settings = (*repository.EXACT_SETTINGS, ("enable_seqscan", "on"), ("enable_sort", "on"))
    async with table.db.session_factory() as session:
        async with session.begin():
            if not force:
                return await scoped_search(
                    session,
                    scope,
                    table.query,
                    k,
                    ef_search=40,
                    mode=mode,  # type: ignore[arg-type]
                    allow_fallback=allow_fallback,
                )
            await force_hnsw(session)
            with patch.object(repository, "EXACT_SETTINGS", exact_settings):
                return await scoped_search(
                    session,
                    scope,
                    table.query,
                    k,
                    ef_search=40,
                    mode=mode,  # type: ignore[arg-type]
                    allow_fallback=allow_fallback,
                )


@pytest.mark.integration
async def test_short_ann_result_falls_back_to_exact(
    filtered_table: FilteredTable, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(repository, "ITERATIVE_SCAN_MODE", "off")
    scope = filtered_table.patient_scope

    short = await _search(filtered_table, scope, mode="ann", force=True, allow_fallback=False)
    assert len(short.rows) < 10  # the ANN statement alone is short, so the fallback has work to do

    fell_back = await _search(filtered_table, scope, mode="ann", force=True)
    exact = await _search(filtered_table, scope, mode="exact")

    assert len(fell_back.rows) == 10
    assert fell_back.fallback_used is True
    assert exact.fallback_used is False
    assert _keys(fell_back) == _keys(exact)


@pytest.mark.integration
async def test_exact_mode_matches_brute_force(filtered_table: FilteredTable) -> None:
    exact = await _search(filtered_table, filtered_table.patient_scope, mode="exact")

    assert exact.mode == "exact"
    assert _keys(exact) == filtered_table.in_scope_ranking()[:10]


@pytest.mark.integration
async def test_fewer_than_k_matches_returns_all_of_them(filtered_table: FilteredTable) -> None:
    found = await _search(filtered_table, filtered_table.admin_only_scope, mode="ann", force=True)

    assert len(found.rows) == ADMIN_ROWS
    assert found.fallback_used is True
    admin_keys = {key for key, (aud, _, _) in filtered_table.rows.items() if aud == "admin"}
    assert set(_keys(found)) == admin_keys


@pytest.mark.integration
async def test_results_are_ordered_by_distance(
    filtered_table: FilteredTable, monkeypatch: pytest.MonkeyPatch
) -> None:
    results = [
        await _search(filtered_table, filtered_table.patient_scope, mode="exact"),
        await _search(filtered_table, filtered_table.patient_scope, mode="ann", force=True),
        await _search(filtered_table, filtered_table.admin_only_scope, mode="ann", force=True),
    ]
    monkeypatch.setattr(repository, "ITERATIVE_SCAN_MODE", "off")
    results.append(await _search(filtered_table, filtered_table.patient_scope, mode="ann", force=True))

    for found in results:
        distances = [row.distance for row in found.rows]
        assert distances == sorted(distances)


@pytest.mark.integration
async def test_hnsw_settings_revert_after_the_transaction(
    filtered_table: FilteredTable, monkeypatch: pytest.MonkeyPatch
) -> None:
    # One physical connection: any setting that outlived its transaction shows up on the next use.
    engine = create_async_engine(
        knowledge_settings.database_url,
        pool_size=1,
        max_overflow=0,
        hide_parameters=True,
        connect_args={"server_settings": {"search_path": f"{filtered_table.db.schema},public"}},
    )
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    async def show(name: str) -> tuple[int, str]:
        async with factory() as session:
            pid = (await session.execute(text("SELECT pg_backend_pid()"))).scalar_one()
            # A fresh backend knows `hnsw.*` only once pgvector is loaded: touch the type first.
            await session.execute(text("SELECT CAST('[1]' AS vector)"))
            value = (await session.execute(text(f"SHOW {name}"))).scalar_one()
            return pid, value

    try:
        pid_before, ef_before = await show("hnsw.ef_search")
        monkeypatch.setattr(repository, "ITERATIVE_SCAN_MODE", "relaxed_order")
        async with factory() as session:
            async with session.begin():
                await scoped_search(
                    session, filtered_table.patient_scope, filtered_table.query, 10, ef_search=77, mode="ann"
                )
                inside = (await session.execute(text("SHOW hnsw.ef_search"))).scalar_one()
        assert inside == "77"  # the value was in force inside the transaction

        async with factory() as session:
            async with session.begin():
                await scoped_search(
                    session, filtered_table.patient_scope, filtered_table.query, 10, ef_search=77, mode="exact"
                )

        pid_after, iterative = await show("hnsw.iterative_scan")
        _, ef_after = await show("hnsw.ef_search")
        _, indexscan = await show("enable_indexscan")
        _, bitmapscan = await show("enable_bitmapscan")
    finally:
        await engine.dispose()

    assert pid_after == pid_before
    assert iterative == "off"
    assert ef_after == ef_before
    assert indexscan == "on"
    assert bitmapscan == "on"


# --- Task 3: metrics and spans (06-05) -----------------------------------------------------------

ALLOWED_SPAN_KEYS = {
    "search.k",
    "search.result_count",
    "search.mode",
    "search.fallback",
    "search.role",
    "search.outcome",
    "error.type",
}


class _TableEmbedder:
    """Returns the fixture's query vector, or raises on demand."""

    def __init__(self, vector: list[float], fail_with: BaseException | None = None) -> None:
        self._vector = vector
        self._fail_with = fail_with

    async def embed_query(self, query: str) -> list[float]:
        if self._fail_with is not None:
            raise self._fail_with
        return self._vector


def _service(
    table: FilteredTable,
    *,
    mode: str = "ann",
    tracer: Any = None,
    fail_with: BaseException | None = None,
) -> SearchService:
    return SearchService(
        _TableEmbedder(table.query, fail_with),
        table.db.session_factory,
        mode=mode,  # type: ignore[arg-type]
        ef_search=40,
        abstain_threshold=0.55,
        tracer=tracer,
    )


def _sample(name: str, **labels: str) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0.0


def _stage_count(stage: str, outcome: str) -> float:
    return _sample("knowledge_search_stage_seconds_count", stage=stage, outcome=outcome)


def _force_ann_through_service(monkeypatch: pytest.MonkeyPatch) -> None:
    """Route the service's ANN statement through the HNSW index (see `force_hnsw`)."""
    real = service_module.scoped_search
    exact_settings = (*repository.EXACT_SETTINGS, ("enable_seqscan", "on"), ("enable_sort", "on"))

    async def forced(session: Any, scope: SearchScope, vector: Any, k: int, **kwargs: Any) -> Any:
        await force_hnsw(session)
        with patch.object(repository, "EXACT_SETTINGS", exact_settings):
            return await real(session, scope, vector, k, **kwargs)

    monkeypatch.setattr(service_module, "scoped_search", forced)


@pytest.mark.integration
async def test_fallback_search_records_fallback_and_stage_metrics(
    filtered_table: FilteredTable, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(repository, "ITERATIVE_SCAN_MODE", "off")
    _force_ann_through_service(monkeypatch)
    fallback_before = _sample("knowledge_search_fallback_total")
    stages_before = {s: _stage_count(s, "ok") for s in ("embed", "db", "total")}
    requests_before = _sample("knowledge_search_requests_total", outcome="ok", role="patient")
    top_before = _sample("knowledge_search_top_score_count")

    response = await _service(filtered_table).search(
        Principal(Role.PATIENT, str(filtered_table.clinic_a)), SearchRequest(query="any query", k=10)
    )

    assert len(response.results) == 10
    assert _sample("knowledge_search_fallback_total") == fallback_before + 1
    for stage, before in stages_before.items():
        assert _stage_count(stage, "ok") == before + 1, stage
    assert _sample("knowledge_search_requests_total", outcome="ok", role="patient") == requests_before + 1
    assert _sample("knowledge_search_top_score_count") == top_before + 1


@pytest.mark.integration
async def test_empty_scope_search_counts_an_empty_outcome_for_the_role(
    filtered_table: FilteredTable,
) -> None:
    empty_before = _sample("knowledge_search_empty_total")
    requests_before = _sample("knowledge_search_requests_total", outcome="empty", role="patient")
    total_before = _stage_count("total", "empty")

    response = await _service(filtered_table, mode="exact").search(
        Principal(Role.PATIENT, str(uuid.uuid4())), SearchRequest(query="any query", k=10)
    )

    assert response.results == []
    assert response.abstain is True
    assert _sample("knowledge_search_empty_total") == empty_before + 1
    assert _sample("knowledge_search_requests_total", outcome="empty", role="patient") == requests_before + 1
    assert _stage_count("total", "empty") == total_before + 1


def test_metric_labels_outside_the_fixed_sets_are_refused() -> None:
    with pytest.raises(ValueError):
        record_outcome("leaked", "patient")
    with pytest.raises(ValueError):
        record_outcome("ok", "someone-else")
    with pytest.raises(ValueError):
        observe_stage("parse", "ok", 0.1)
    with pytest.raises(ValueError):
        observe_stage("db", "leaked", 0.1)


@pytest.mark.integration
async def test_spans_carry_only_allowed_attributes_and_no_query(
    filtered_table: FilteredTable, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OTEL_SDK_DISABLED", raising=False)  # the SDK provider reads it at construction
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("test.knowledge.search")
    monkeypatch.setattr(repository, "ITERATIVE_SCAN_MODE", "off")
    _force_ann_through_service(monkeypatch)
    canary = "CANARY-QUERY-" + uuid.uuid4().hex
    patient = Principal(Role.PATIENT, str(filtered_table.clinic_a))
    request = SearchRequest(query=canary, k=10)

    await _service(filtered_table, tracer=tracer).search(patient, request)
    with pytest.raises(SearchUnavailable):
        await _service(
            filtered_table, tracer=tracer, fail_with=EmbedderUnavailable("transport")
        ).search(patient, request)
    with pytest.raises(ScopeDenied):
        await _service(filtered_table, tracer=tracer).search(
            patient, SearchRequest(query=canary, k=10, clinic_id=uuid.uuid4())
        )

    spans = exporter.get_finished_spans()
    names = {span.name for span in spans}
    assert {"knowledge.search", "knowledge.search.embed", "knowledge.search.db"} <= names
    for span in spans:
        assert set(span.attributes or {}) <= ALLOWED_SPAN_KEYS, span.name
        assert canary not in repr(dict(span.attributes or {}))
        assert not span.events  # exception events would carry messages
    roots = [span for span in spans if span.name == "knowledge.search"]
    assert [dict(span.attributes or {})["search.outcome"] for span in roots] == ["ok", "unavailable", "denied"]
    ok = dict(roots[0].attributes or {})
    assert ok["search.result_count"] == 10
    assert ok["search.fallback"] is True
    assert ok["search.mode"] == "ann"
    assert ok["search.role"] == "patient"
    assert dict(roots[1].attributes or {})["error.type"] == "SearchUnavailable"
    assert dict(roots[2].attributes or {})["error.type"] == "ScopeDenied"
    provider.shutdown()


@pytest.mark.integration
async def test_exact_service_never_runs_the_ann_statement(filtered_table: FilteredTable) -> None:
    captured: list[str] = []

    def capture(conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, executemany: Any) -> None:
        captured.append(f"{statement} {parameters!r}")

    engine = filtered_table.db.engine.sync_engine
    event.listen(engine, "before_cursor_execute", capture)
    try:
        principal = Principal(Role.PATIENT, str(filtered_table.clinic_a))
        await _service(filtered_table, mode="exact").search(principal, SearchRequest(query="q", k=10))
        exact_calls = list(captured)
        captured.clear()
        await _service(filtered_table, mode="ann").search(principal, SearchRequest(query="q", k=10))
    finally:
        event.remove(engine, "before_cursor_execute", capture)

    assert exact_calls
    assert not any("hnsw.iterative_scan" in call for call in exact_calls)
    assert any("enable_indexscan" in call for call in exact_calls)
    # positive control: the capture does see the ANN settings in ann mode
    assert any("hnsw.iterative_scan" in call for call in captured)
