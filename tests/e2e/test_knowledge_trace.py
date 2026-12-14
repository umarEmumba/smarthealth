"""One search is ONE connected trace across gateway, knowledge and embedder (plan 08-03, KOBS-01; D-03, D-04).

A search is sent to the published gateway (`POST /api/knowledge/search`) with a W3C `traceparent`
of the test's own trace id T. The gateway replaces a client traceparent with its own span context,
so T continues through the gateway server span (the pattern proven by `test_phase3_trace.py`).
Every process on the path exports its spans over OTLP to Jaeger (published on localhost:16686), so
the Jaeger query API must return trace T with spans from `smarthealth-gateway`,
`smarthealth-knowledge` and `smarthealth-embedder`, and with the operations `knowledge.search`,
`knowledge.search.embed` and `knowledge.search.db`.

Asserted:

* every span carries trace id T and, except the gateway's entry span, has a `CHILD_OF` reference to
  a span of T (a `FOLLOWS_FROM` link would not count);
* walking `CHILD_OF` parents up from every embedder span reaches `knowledge.search.embed`, so the
  embedder hop sits under the embed stage;
* the `search.*` tag keys on knowledge spans are inside the allow-list copied from
  `tests/knowledge/search/test_filtered_hnsw.py::ALLOWED_SPAN_KEYS`;
* no tag value and no log field value on any span contains the query text (T-08-08). The query is
  compared in memory and never printed.

Needs Jaeger up (plan 08-05). Under `SMARTHEALTH_E2E_REQUIRE_STACK=1` an unreachable Jaeger FAILS
the test; otherwise it skips. Nothing here claims trace proof without Jaeger (D-04).

Run (stack up):
    SMARTHEALTH_E2E_REQUIRE_STACK=1 OTEL_SDK_DISABLED=true pytest tests/e2e/test_knowledge_trace.py -m e2e -s

The query is the first golden-set query that is not out of scope; it is never printed. The test
prints only the trace id, the span count and the sorted service names.

Admin token. When SMARTHEALTH_E2E_ADMIN_EMAIL and SMARTHEALTH_E2E_ADMIN_PASSWORD are set the test
uses that account and creates and deletes nothing. Otherwise it creates ONE throwaway admin in
identity_db (email prefix `knowledge-trace-throwaway`, random password held in memory only) and
deletes it in teardown, recording the row (id, role, created_at) just before the delete and
asserting 0 rows remain. Rollback of that delete: it is a throwaway, so normally nothing is
restored; to recreate one, call `tests.conftest.insert_admin_user` or `POST /api/auth/admin/users`.
Neither the password nor a token is ever printed.
"""

from __future__ import annotations

import os
import secrets
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import create_async_engine

from services.knowledge.golden import load_golden
from tests.conftest import insert_admin_user
from tests.e2e.phase2_stack import gateway_url, poll, require_stack

pytestmark = pytest.mark.e2e

JAEGER_URL = os.environ.get("SMARTHEALTH_JAEGER_URL", "http://localhost:16686").rstrip("/")
TRACE_DEADLINE_SECONDS = 120
ADMIN_EMAIL_ENV = "SMARTHEALTH_E2E_ADMIN_EMAIL"
ADMIN_PASSWORD_ENV = "SMARTHEALTH_E2E_ADMIN_PASSWORD"

GATEWAY_SERVICE = "smarthealth-gateway"
KNOWLEDGE_SERVICE = "smarthealth-knowledge"
EMBEDDER_SERVICE = "smarthealth-embedder"
REQUIRED_SERVICES = (GATEWAY_SERVICE, KNOWLEDGE_SERVICE, EMBEDDER_SERVICE)
SEARCH_SPAN = "knowledge.search"
EMBED_SPAN = "knowledge.search.embed"
DB_SPAN = "knowledge.search.db"
REQUIRED_OPERATIONS = (SEARCH_SPAN, EMBED_SPAN, DB_SPAN)

# Copied from tests/knowledge/search/test_filtered_hnsw.py::ALLOWED_SPAN_KEYS (not imported).
ALLOWED_SPAN_KEYS = frozenset(
    {
        "search.k",
        "search.result_count",
        "search.mode",
        "search.fallback",
        "search.role",
        "search.outcome",
        "error.type",
    }
)


# --- throwaway admin (local helper; the freshness module is not imported) ---------------------


async def _delete_admin(email: str) -> int:
    """Record the throwaway row, delete it by email and return how many rows with that email remain."""
    from services.identity.config import settings as identity_settings  # noqa: PLC0415
    from services.identity.repository.models import User  # noqa: PLC0415

    engine = create_async_engine(identity_settings.database_url)
    try:
        async with engine.begin() as conn:
            rows = (
                await conn.execute(select(User.id, User.role, User.created_at).where(User.email == email))
            ).all()
            for row in rows:
                print(  # noqa: T201 - evidence of exactly what is deleted (no secret)
                    f"trace_admin_predelete id={row.id} role={row.role} created_at={row.created_at}"
                )
            await conn.execute(delete(User).where(User.email == email))
        async with engine.connect() as conn:
            result = await conn.execute(select(func.count()).select_from(User).where(User.email == email))
            return int(result.scalar_one())
    finally:
        await engine.dispose()


# --- fixtures ---------------------------------------------------------------------------------


@pytest_asyncio.fixture
async def gateway() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(base_url=gateway_url(), timeout=30.0) as http:
        await require_stack(http)
        yield http


@pytest_asyncio.fixture
async def jaeger() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(base_url=JAEGER_URL, timeout=20.0) as http:
        try:
            await http.get("/api/services")
        except httpx.TransportError as exc:
            message = f"Jaeger not reachable at {JAEGER_URL} ({type(exc).__name__})"
            if os.environ.get("SMARTHEALTH_E2E_REQUIRE_STACK") == "1":
                pytest.fail(message)
            pytest.skip(message)
        yield http


@pytest_asyncio.fixture
async def admin_headers(gateway: httpx.AsyncClient) -> AsyncIterator[dict[str, str]]:
    """Authorization headers of an admin: caller-supplied credentials, else one throwaway admin."""
    supplied_email, supplied_password = os.environ.get(ADMIN_EMAIL_ENV), os.environ.get(ADMIN_PASSWORD_ENV)
    throwaway: str | None = None
    if supplied_email and supplied_password:
        email, password = supplied_email, supplied_password
    else:
        throwaway = f"knowledge-trace-throwaway-{secrets.token_hex(4)}@example.com"
        email, password = throwaway, secrets.token_urlsafe(24)
        await insert_admin_user(email, password)
    try:
        login = await gateway.post("/api/auth/login", json={"email": email, "password": password})
        assert login.status_code == 200, f"admin login failed: {login.status_code}"
        yield {"Authorization": f"Bearer {login.json()['access_token']}"}
    finally:
        if throwaway is not None:
            remaining = await _delete_admin(throwaway)
            print(f"trace_admin_deleted email={throwaway} remaining_rows={remaining}")  # noqa: T201
            assert remaining == 0, f"throwaway admin {throwaway} still exists after deletion"


# --- Jaeger helpers (the shapes of test_phase3_trace.py; they are private there) ---------------


def _service_of(trace: dict[str, Any], span: dict[str, Any]) -> str:
    return trace["processes"][span["processID"]]["serviceName"]


def _references(span: dict[str, Any]) -> list[dict[str, str]]:
    return list(span.get("references") or [])


def _has_parent_in(span: dict[str, Any], trace_id: str, span_ids: set[str]) -> bool:
    """A CHILD_OF reference to a span of this very trace (a FOLLOWS_FROM link does not count)."""
    return any(
        ref.get("refType") == "CHILD_OF" and ref.get("traceID") == trace_id and ref.get("spanID") in span_ids
        for ref in _references(span)
    )


def _child_of_parent_ids(span: dict[str, Any]) -> list[str]:
    return [ref["spanID"] for ref in _references(span) if ref.get("refType") == "CHILD_OF"]


def _reaches(span: dict[str, Any], by_id: dict[str, dict[str, Any]], operation: str) -> bool:
    """Walk CHILD_OF parents upward from `span`; true when a span named `operation` is an ancestor."""
    seen: set[str] = set()
    frontier = list(_child_of_parent_ids(span))
    while frontier:
        parent_id = frontier.pop()
        if parent_id in seen or parent_id not in by_id:
            continue
        seen.add(parent_id)
        parent = by_id[parent_id]
        if parent["operationName"] == operation:
            return True
        frontier.extend(_child_of_parent_ids(parent))
    return False


async def _fetch_trace(jaeger: httpx.AsyncClient, trace_id: str) -> dict[str, Any] | None:
    resp = await jaeger.get(f"/api/traces/{trace_id}")
    if resp.status_code == 404:
        return None
    assert resp.status_code == 200, resp.text
    data = resp.json().get("data") or []
    return data[0] if data else None


async def _complete_trace(jaeger: httpx.AsyncClient, trace_id: str) -> dict[str, Any]:
    """Poll Jaeger until every required service and operation has exported its part of the trace."""
    last_services: set[str] = set()

    async def check() -> dict[str, Any] | None:
        nonlocal last_services
        trace = await _fetch_trace(jaeger, trace_id)
        if trace is None:
            return None
        spans = trace["spans"]
        last_services = {_service_of(trace, span) for span in spans}
        operations = {span["operationName"] for span in spans}
        if set(REQUIRED_SERVICES) <= last_services and set(REQUIRED_OPERATIONS) <= operations:
            return trace
        return None

    try:
        return await poll(check, timeout=TRACE_DEADLINE_SECONDS, interval=3.0)
    except pytest.fail.Exception:
        pytest.fail(
            f"trace {trace_id} in Jaeger never had all of {sorted(REQUIRED_SERVICES)} and "
            f"{sorted(REQUIRED_OPERATIONS)} (services seen: {sorted(last_services)})"
        )


def _golden_query() -> str:
    for item in load_golden().queries:
        if item.bucket != "out_of_scope":
            return item.query
    pytest.fail("the golden set has no in-scope query")


def _all_string_values(span: dict[str, Any]) -> list[str]:
    values = [str(tag.get("value")) for tag in span.get("tags") or []]
    for log in span.get("logs") or []:
        values.extend(str(field.get("value")) for field in log.get("fields") or [])
    return values


# --- the test ---------------------------------------------------------------------------------


async def test_one_search_is_one_connected_trace_across_gateway_knowledge_and_embedder(
    gateway: httpx.AsyncClient, jaeger: httpx.AsyncClient, admin_headers: dict[str, str]
) -> None:
    query = _golden_query()
    trace_id = secrets.token_hex(16)
    parent_span = secrets.token_hex(8)

    resp = await gateway.post(
        "/api/knowledge/search",
        json={"query": query, "k": 5},
        headers={**admin_headers, "traceparent": f"00-{trace_id}-{parent_span}-01"},
    )
    assert resp.status_code == 200, f"search answered {resp.status_code}"

    trace = await _complete_trace(jaeger, trace_id)
    spans: list[dict[str, Any]] = trace["spans"]
    span_ids = {span["spanID"] for span in spans}
    by_id = {span["spanID"]: span for span in spans}
    assert {span["traceID"] for span in spans} == {trace_id}

    services = {_service_of(trace, span) for span in spans}
    assert set(REQUIRED_SERVICES) <= services, sorted(services)

    # Every span except the gateway's entry span is a child of a span of this trace.
    orphans = [span for span in spans if not _has_parent_in(span, trace_id, span_ids)]
    assert orphans, "no entry span: the trace id was not continued from the test's traceparent"
    for span in orphans:
        assert _service_of(trace, span) == GATEWAY_SERVICE, (
            f"{_service_of(trace, span)} span {span['operationName']} is not a CHILD_OF a span of "
            f"trace {trace_id}: references={_references(span)}"
        )

    # The embedder hop sits under the embed stage.
    embedder_spans = [span for span in spans if _service_of(trace, span) == EMBEDDER_SERVICE]
    assert embedder_spans, "no embedder span in the trace"
    for span in embedder_spans:
        assert _reaches(span, by_id, EMBED_SPAN), (
            f"embedder span {span['operationName']} does not descend from {EMBED_SPAN}"
        )

    # Span tags on knowledge spans stay inside the allow-list.
    for span in spans:
        if _service_of(trace, span) != KNOWLEDGE_SERVICE:
            continue
        search_keys = {tag["key"] for tag in span.get("tags") or [] if str(tag["key"]).startswith("search.")}
        assert search_keys <= ALLOWED_SPAN_KEYS, (span["operationName"], sorted(search_keys - ALLOWED_SPAN_KEYS))

    # No tag value and no log field value carries the query text (compared in memory, never printed).
    needle = query.lower()
    for span in spans:
        for value in _all_string_values(span):
            assert needle not in value.lower(), (
                f"{_service_of(trace, span)} span {span['operationName']} carries the query text"
            )

    print(  # noqa: T201 - evidence for the SUMMARY
        f"\nknowledge_trace_id={trace_id} spans={len(spans)} services={sorted(services)}"
    )
