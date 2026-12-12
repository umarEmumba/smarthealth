"""Query-text canary over every sink, every API path and the retriever (Phase 6, 06-07; RET-01, OD-4).

A patient's question is PHI. It must never reach a log line, stdout or stderr, a Prometheus
metric, a span or an error body, on any way a search can end (200, 401, 403, 413, 422, 503) or
through the LangChain retriever (success, refusal and bounds error). The query is a unique
canary, `CANARY-QUERY-<32 hex>`, searched for whole and by its hex tail alone.

Sinks read after every path: `structlog.testing.capture_logs()`, stdout and stderr (`capfd`),
`caplog` at DEBUG, the name, attributes, events and status of every span exported by a local
`TracerProvider` the search service is built with, the default Prometheus registry's text, and
the response text and the raised exception text. Positive controls prove the detector sees a
canary in each sink kind, so a clean result cannot come from a blind harness.

LangChain's callback channel (OD-4): with no callbacks configured and tracing off, the default
callback manager has no handler, so the framework has nowhere to send the query. An explicitly
configured handler DOES receive the query by framework design; that is documented by a test, not
prevented, and the module docstring of `services.knowledge.retriever` forbids such handlers that
persist or ship it.

The module carries no pytest marker on its harness tests; the API and retriever path tests need
the seeded Postgres like the rest of `tests/knowledge/search`.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import uuid
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

import pytest
import structlog
from httpx import AsyncClient
from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.callbacks.manager import AsyncCallbackManager
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import Tracer
from prometheus_client import CollectorRegistry, Counter, generate_latest

from libs.auth.roles import Role
from services.knowledge.api.search import get_search_service
from services.knowledge.config import settings
from services.knowledge.embedder_client import EmbedderUnavailable, TruncatedChunkError
from services.knowledge.retriever import TRACING_ENV_VARS, build_retriever
from services.knowledge.scope import Principal, ScopeDenied
from services.knowledge.search import service as search_service_module
from services.knowledge.search.service import SearchService
from tests.conftest import harness_apps
from tests.knowledge.search.conftest import SeededSearch, token_for

CANARY_PREFIX = "CANARY-QUERY-"


def make_canary() -> str:
    return CANARY_PREFIX + uuid.uuid4().hex


def find_canary(sinks: Mapping[str, str], canary: str) -> list[str]:
    """Names of the sinks holding the canary or its hex tail (names only, never the matched text)."""
    tail = canary.removeprefix(CANARY_PREFIX).lower()
    needles = (canary.lower(), tail)
    return sorted(name for name, text in sinks.items() if any(n in text.lower() for n in needles))


def _span_text(exporter: InMemorySpanExporter) -> str:
    rows = []
    for span in exporter.get_finished_spans():
        rows.append(
            {
                "name": span.name,
                "attributes": {str(k): repr(v) for k, v in (span.attributes or {}).items()},
                "events": [
                    {"name": e.name, "attributes": {str(k): repr(v) for k, v in (e.attributes or {}).items()}}
                    for e in span.events
                ],
                "status": [str(span.status.status_code), span.status.description],
            }
        )
    return json.dumps(rows, sort_keys=True)


@dataclass
class CanarySinks:
    canary: str
    captured: list[dict[str, Any]]
    capfd: pytest.CaptureFixture[str]
    caplog: pytest.LogCaptureFixture
    exporter: InMemorySpanExporter
    tracer: Tracer
    _out: str = field(default="")
    _err: str = field(default="")

    def collect(self, **extra: str) -> dict[str, str]:
        out = self.capfd.readouterr()
        self._out += out.out
        self._err += out.err
        return {
            "structlog": "\n".join(json.dumps(event, default=str, sort_keys=True) for event in self.captured),
            "stdout": self._out,
            "stderr": self._err,
            "caplog": self.caplog.text,
            "spans": _span_text(self.exporter),
            "metrics": generate_latest().decode("utf-8"),
            **extra,
        }

    def assert_clean(self, **extra: str) -> dict[str, str]:
        sinks = self.collect(**extra)
        assert find_canary(sinks, self.canary) == [], "the canary reached a sink"
        return sinks


@pytest.fixture
def canary_sinks(
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> Iterator[CanarySinks]:
    # The provider reads OTEL_SDK_DISABLED when it is built; the tests run with it set to true.
    monkeypatch.delenv("OTEL_SDK_DISABLED", raising=False)
    for name in TRACING_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    caplog.set_level(logging.DEBUG)
    with structlog.testing.capture_logs() as captured:
        capfd.readouterr()  # drop anything written before this test
        yield CanarySinks(
            make_canary(), captured, capfd, caplog, exporter, provider.get_tracer("canary-test")
        )


@pytest.fixture
def canary_app(search_app: SeededSearch, canary_sinks: CanarySinks) -> Iterator[SeededSearch]:
    """The seeded search service rebuilt with the captured tracer, wired into the knowledge app."""
    traced = SearchService(
        search_app.embedder,
        search_app.db.session_factory,
        mode=settings.search_mode,
        ef_search=settings.hnsw_ef_search,
        abstain_threshold=settings.abstain_threshold,
        tracer=canary_sinks.tracer,
    )
    app = harness_apps()["knowledge"]
    app.dependency_overrides[get_search_service] = lambda: traced
    search_app.service = traced
    yield search_app


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# --- positive controls: the detector can fail ------------------------------------------------------


def test_the_detector_finds_a_canary_in_every_sink_kind(canary_sinks: CanarySinks) -> None:
    canary = canary_sinks.canary
    tail = canary.removeprefix(CANARY_PREFIX)

    # a structlog line through the search service's own logger, a print to stdout, a write to
    # stderr, and a stdlib record
    search_service_module.log.info("control", value=canary)
    print(canary)  # noqa: T201
    sys.stderr.write(f"{canary}\n")
    logging.getLogger("canary.control").warning("control %s", canary)
    # a span attribute set through the captured tracer
    with canary_sinks.tracer.start_as_current_span("control") as span:
        span.set_attribute("query", canary)

    sinks = canary_sinks.collect()
    assert find_canary(sinks, canary) == ["caplog", "spans", "stderr", "stdout", "structlog"]
    # the hex tail alone is enough to be found
    assert find_canary({"x": f"prefix {tail} suffix"}, canary) == ["x"]
    assert find_canary({"x": "nothing here"}, canary) == []


def test_the_detector_finds_a_canary_in_metric_text(canary_sinks: CanarySinks) -> None:
    registry = CollectorRegistry()
    Counter("canary_control_total", "control", ["label"], registry=registry).labels(
        label=canary_sinks.canary
    ).inc()

    assert find_canary({"metrics": generate_latest(registry).decode("utf-8")}, canary_sinks.canary) == [
        "metrics"
    ]
    # the real registry is the one read by the sink, and it holds the search metrics
    assert "knowledge_search_requests_total" in canary_sinks.collect()["metrics"]


# --- API paths --------------------------------------------------------------------------------------


@pytest.mark.integration
async def test_200_path_leaves_no_canary(
    client: AsyncClient, canary_app: SeededSearch, canary_sinks: CanarySinks
) -> None:
    resp = await client.post(
        "/api/knowledge/search",
        json={"query": canary_sinks.canary, "k": 3},
        headers=_bearer(token_for("admin", None)),
    )

    assert resp.status_code == 200, resp.text
    sinks = canary_sinks.assert_clean(response=resp.text)
    assert '"name": "knowledge.search"' in sinks["spans"], "the span sink must be live"
    assert "knowledge.search" in sinks["structlog"], "the log sink must be live"


@pytest.mark.integration
async def test_401_path_leaves_no_canary(
    client: AsyncClient, canary_app: SeededSearch, canary_sinks: CanarySinks
) -> None:
    resp = await client.post("/api/knowledge/search", json={"query": canary_sinks.canary, "k": 3})

    assert resp.status_code == 401
    canary_sinks.assert_clean(response=resp.text)


@pytest.mark.integration
async def test_403_path_leaves_no_canary(
    client: AsyncClient, canary_app: SeededSearch, canary_sinks: CanarySinks
) -> None:
    resp = await client.post(
        "/api/knowledge/search",
        json={"query": canary_sinks.canary, "k": 3, "clinic_id": str(canary_app.clinic_b)},
        headers=_bearer(token_for("front_desk", canary_app.clinic_a)),
    )

    assert resp.status_code == 403
    canary_sinks.assert_clean(response=resp.text)


@pytest.mark.integration
async def test_413_path_leaves_no_canary(
    client: AsyncClient, canary_app: SeededSearch, canary_sinks: CanarySinks
) -> None:
    repeated = canary_sinks.canary * (settings.search_max_body_bytes // len(canary_sinks.canary) + 2)
    body = json.dumps({"query": repeated, "k": 3})
    assert len(body.encode()) > settings.search_max_body_bytes

    resp = await client.post(
        "/api/knowledge/search",
        content=body.encode(),
        headers={**_bearer(token_for("patient", canary_app.clinic_a)), "Content-Type": "application/json"},
    )

    assert resp.status_code == 413
    canary_sinks.assert_clean(response=resp.text)


@pytest.mark.integration
async def test_422_bounds_path_leaves_no_canary(
    client: AsyncClient, canary_app: SeededSearch, canary_sinks: CanarySinks
) -> None:
    repeated = canary_sinks.canary * (settings.search_query_max_chars // len(canary_sinks.canary) + 2)
    assert len(repeated) > settings.search_query_max_chars

    resp = await client.post(
        "/api/knowledge/search",
        json={"query": repeated, "k": 3},
        headers=_bearer(token_for("patient", canary_app.clinic_a)),
    )

    assert resp.status_code == 422
    canary_sinks.assert_clean(response=resp.text)


@pytest.mark.integration
async def test_422_query_too_long_path_leaves_no_canary(
    client: AsyncClient, canary_app: SeededSearch, canary_sinks: CanarySinks
) -> None:
    canary_app.embedder.fail_with = TruncatedChunkError(1)

    resp = await client.post(
        "/api/knowledge/search",
        json={"query": canary_sinks.canary, "k": 3},
        headers=_bearer(token_for("patient", canary_app.clinic_a)),
    )

    assert resp.status_code == 422
    assert [e["type"] for e in resp.json()["detail"]] == ["query_too_long"]
    canary_sinks.assert_clean(response=resp.text)


@pytest.mark.integration
async def test_503_path_leaves_no_canary(
    client: AsyncClient, canary_app: SeededSearch, canary_sinks: CanarySinks
) -> None:
    canary_app.embedder.fail_with = EmbedderUnavailable("ConnectError")

    resp = await client.post(
        "/api/knowledge/search",
        json={"query": canary_sinks.canary, "k": 3},
        headers=_bearer(token_for("patient", canary_app.clinic_a)),
    )

    assert resp.status_code == 503
    canary_sinks.assert_clean(response=resp.text)


# --- the retriever ----------------------------------------------------------------------------------


@pytest.mark.integration
async def test_retriever_success_path_leaves_no_canary(
    canary_app: SeededSearch, canary_sinks: CanarySinks
) -> None:
    retriever = build_retriever(Principal(role=Role.ADMIN, clinic_id=None), service=canary_app.service)

    documents = await retriever.ainvoke(canary_sinks.canary)

    assert documents
    sinks = canary_sinks.assert_clean(documents=repr([(d.page_content, d.metadata) for d in documents]))
    assert '"name": "knowledge.search"' in sinks["spans"]


@pytest.mark.integration
async def test_retriever_refusal_paths_leave_no_canary(
    canary_app: SeededSearch, canary_sinks: CanarySinks
) -> None:
    denied = build_retriever(
        Principal(role=Role.FRONT_DESK, clinic_id=str(canary_app.clinic_a)),
        clinic_id=canary_app.clinic_b,
        service=canary_app.service,
    )
    with pytest.raises(ScopeDenied) as scope_error:
        await denied.ainvoke(canary_sinks.canary)

    oversize = canary_sinks.canary * (settings.search_query_max_chars // len(canary_sinks.canary) + 2)
    admin = build_retriever(Principal(role=Role.ADMIN, clinic_id=None), service=canary_app.service)
    with pytest.raises(ValueError) as bounds_error:
        await admin.ainvoke(oversize)

    canary_sinks.assert_clean(
        scope_error=f"{scope_error.value!r} {scope_error.value}",
        bounds_error=f"{bounds_error.value!r} {bounds_error.value}",
    )


# --- LangChain's callback channel (OD-4) ------------------------------------------------------------


def test_the_default_callback_manager_has_no_handler(canary_sinks: CanarySinks) -> None:
    manager = AsyncCallbackManager.configure(None, None, verbose=False)

    assert manager.handlers == []
    assert manager.inheritable_handlers == []


class _RecordingHandler(AsyncCallbackHandler):
    def __init__(self) -> None:
        self.queries: list[str] = []

    async def on_retriever_start(self, serialized: Any, query: str, **kwargs: Any) -> None:
        self.queries.append(query)


@pytest.mark.integration
async def test_an_explicit_callback_handler_receives_the_query_by_framework_design(
    canary_app: SeededSearch, canary_sinks: CanarySinks
) -> None:
    handler = _RecordingHandler()
    retriever = build_retriever(Principal(role=Role.ADMIN, clinic_id=None), service=canary_app.service)

    documents = await retriever.ainvoke(canary_sinks.canary, config={"callbacks": [handler]})

    assert documents
    assert handler.queries == [canary_sinks.canary], "LangChain hands the query to configured handlers"
    # the adapter's own sinks stay clean even when a handler is configured
    canary_sinks.assert_clean(documents=repr([(d.page_content, d.metadata) for d in documents]))


def test_the_test_run_has_no_tracing_variable_set() -> None:
    assert [name for name in TRACING_ENV_VARS if os.environ.get(name, "").lower() in {"1", "true"}] == []
