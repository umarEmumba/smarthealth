"""The knowledge service's catalog client (plan 04-08, KNW-04; edge: ordering).

Two groups. Plain unit tests drive `CatalogClient` over an `httpx.MockTransport` so the keyset
walk, the paging guards and the per-owner token audience are pinned without any service. The
mesh tests (marked integration) mint a real service token from the in-process Identity for the
knowledge client and read back rows the test just created through the gateway.
"""

from __future__ import annotations

import json
import logging
import sys
import uuid
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from httpx import AsyncClient

from libs.auth.service_tokens import ServiceTokenProvider, ServiceTokenUnavailable, load_client_secret
from libs.internal_client import UpstreamServiceUnavailable
from services.knowledge import catalog_client
from services.knowledge.catalog_client import CATALOG_ROUTES, CatalogClient, CatalogPagingError
from tests.conftest import bootstrap_admin_and_login, service_base_url
from tests.knowledge_client_helpers import knowledge_secret_path

BASES = {"organization": "http://organization:8000", "provider": "http://provider:8000"}


class RecordingTokens:
    """A fake token source that records the audience of every request."""

    def __init__(self) -> None:
        self.audiences: list[str] = []

    async def get(self, audience: str) -> str:
        self.audiences.append(audience)
        return f"token-for-{audience}"


def _client(
    handler: Any, *, tokens: RecordingTokens | None = None, page_size: int = 100, max_pages: int = 10_000
) -> tuple[CatalogClient, RecordingTokens]:
    tokens = tokens or RecordingTokens()
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return CatalogClient(tokens, http, BASES, page_size=page_size, max_pages=max_pages), tokens


def _page(items: list[dict[str, Any]], next_after: str | None) -> httpx.Response:
    return httpx.Response(200, json={"items": items, "next_after": next_after})


def _chain(requests: list[httpx.Request]) -> Any:
    """Handler serving three pages: (no cursor) -> a, a -> b, b -> null."""

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        after = request.url.params.get("after")
        return {
            None: _page([{"id": "1"}], "a"),
            "a": _page([{"id": "2"}], "b"),
            "b": _page([{"id": "3"}], None),
        }[after]

    return handler


async def test_a_three_page_walk_yields_three_pages_and_stops() -> None:
    requests: list[httpx.Request] = []
    client, _ = _client(_chain(requests), page_size=7)

    pages = [page async for page in client.iter_pages("clinics")]

    assert pages == [[{"id": "1"}], [{"id": "2"}], [{"id": "3"}]]
    assert len(requests) == 3
    assert [r.url.params.get("after") for r in requests] == [None, "a", "b"]
    for request in requests:
        assert request.url.params["limit"] == "7"
        assert request.url.params["include_inactive"] == "true"
        assert request.url.path == "/internal/catalog/clinics"


async def test_fetch_all_concatenates_the_pages_in_order() -> None:
    client, _ = _client(_chain([]))

    assert await client.fetch_all("departments") == [{"id": "1"}, {"id": "2"}, {"id": "3"}]


async def test_include_inactive_false_is_sent_as_the_query_flag() -> None:
    requests: list[httpx.Request] = []
    client, _ = _client(lambda r: (requests.append(r), _page([], None))[1])

    assert await client.fetch_all("providers", include_inactive=False) == []
    assert requests[0].url.params["include_inactive"] == "false"


async def test_a_cursor_that_does_not_advance_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _page([{"id": "x"}], "a")  # always the same cursor, whatever was asked

    client, _ = _client(handler)

    with pytest.raises(CatalogPagingError, match="did not advance"):
        await client.fetch_all("clinics")


async def test_a_cursor_that_cycles_back_raises() -> None:
    answers = {None: "a", "a": "b", "b": "a"}

    def handler(request: httpx.Request) -> httpx.Response:
        return _page([{"id": "x"}], answers[request.url.params.get("after")])

    client, _ = _client(handler)

    with pytest.raises(CatalogPagingError, match="did not advance"):
        await client.fetch_all("clinics")


@pytest.mark.parametrize(
    "body",
    [
        {"next_after": None},
        {"items": "nope", "next_after": None},
        {"items": ["not an object"], "next_after": None},
        {"items": [], "next_after": 12},
    ],
    ids=["no-items", "items-not-a-list", "item-not-an-object", "cursor-not-a-string"],
)
async def test_a_malformed_page_raises(body: dict[str, Any]) -> None:
    client, _ = _client(lambda request: httpx.Response(200, json=body))

    with pytest.raises(CatalogPagingError):
        await client.fetch_all("clinics")


async def test_reaching_max_pages_raises_while_the_owner_reports_more() -> None:
    counter = iter(range(1000))

    def handler(request: httpx.Request) -> httpx.Response:
        return _page([{"id": "x"}], f"cursor-{next(counter)}")

    client, _ = _client(handler, max_pages=3)

    with pytest.raises(CatalogPagingError, match="after 3"):
        await client.fetch_all("clinics")


async def test_a_walk_that_ends_exactly_at_max_pages_succeeds() -> None:
    client, _ = _client(_chain([]), max_pages=3)

    assert len(await client.fetch_all("clinics")) == 3


async def test_each_entity_asks_for_a_token_for_its_owners_audience() -> None:
    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.host, request.headers["authorization"]))
        return _page([], None)

    client, tokens = _client(handler)
    for entity in ("clinics", "departments", "providers"):
        await client.fetch_all(entity)

    assert tokens.audiences == ["organization", "organization", "provider"]
    assert seen == [
        ("organization", "Bearer token-for-organization"),
        ("organization", "Bearer token-for-organization"),
        ("provider", "Bearer token-for-provider"),
    ]
    assert {entity: owner for entity, (owner, _) in CATALOG_ROUTES.items()} == {
        "clinics": "organization",
        "departments": "organization",
        "providers": "provider",
        "availability_templates": "provider",
    }


async def test_an_upstream_refusal_is_not_mistaken_for_an_empty_catalog() -> None:
    client, _ = _client(lambda request: httpx.Response(403, json={"detail": "no"}))

    with pytest.raises(UpstreamServiceUnavailable):
        await client.fetch_all("clinics")


# --- the command line: counts only -------------------------------------------------------


def _patch_main(monkeypatch: pytest.MonkeyPatch, client: CatalogClient | Exception) -> None:
    def build(settings: object, http: object) -> CatalogClient:
        if isinstance(client, Exception):
            raise client
        return client

    monkeypatch.setattr(catalog_client, "build_catalog_client", build)


async def test_main_prints_integer_counts_and_nothing_else(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    canary = "Canary Clinic Name"

    def handler(request: httpx.Request) -> httpx.Response:
        items = [{"id": "1", "name": canary, "is_active": True}, {"id": "2", "name": canary, "is_active": False}]
        return _page(items, None)

    client, _ = _client(handler)
    _patch_main(monkeypatch, client)

    code = await catalog_client._main()

    out = capsys.readouterr().out
    assert code == 0
    result = json.loads(out)  # stdout is exactly one JSON object
    assert result == {
        "clinics": 2,
        "departments": 2,
        "providers": 2,
        "availability_templates": 2,
        "inactive": {"clinics": 1, "departments": 1, "providers": 1, "availability_templates": 1},
    }
    assert canary not in out


async def test_main_stdout_stays_pure_json_when_a_stdlib_handler_writes_to_stdout(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The deployed process has a root handler bound to stdout (libs.observability.logging); httpx logs
    one INFO line per request through it, which must not reach the counts the command prints."""
    handler = logging.StreamHandler(sys.stdout)
    root = logging.getLogger()
    previous_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    try:
        client, _ = _client(lambda request: _page([{"id": "1", "is_active": True}], None))
        _patch_main(monkeypatch, client)
        code = await catalog_client._main()
    finally:
        root.removeHandler(handler)
        root.setLevel(previous_level)

    assert code == 0
    assert json.loads(capsys.readouterr().out)["clinics"] == 1


@pytest.mark.parametrize(
    "failure",
    [ServiceTokenUnavailable("organization"), UpstreamServiceUnavailable("provider"), CatalogPagingError("x")],
    ids=lambda failure: type(failure).__name__,
)
async def test_main_reports_only_the_exception_class_and_exits_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], failure: Exception
) -> None:
    _patch_main(monkeypatch, failure)

    code = await catalog_client._main()

    assert code == 1
    assert json.loads(capsys.readouterr().out) == {"error": type(failure).__name__}


async def test_build_catalog_client_reads_its_own_secret_and_both_owners(tmp_path: Any) -> None:
    secret = tmp_path / "knowledge.secret"
    secret.write_text("s3cret-value\n")
    settings = SimpleNamespace(
        client_secret_path=str(secret),
        identity_service_url="http://identity:8000",
        organization_service_url="http://organization:8000",
        provider_service_url="http://provider:8000",
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500))) as http:
        client = catalog_client.build_catalog_client(settings, http)
    assert isinstance(client, CatalogClient)

    missing = SimpleNamespace(**{**settings.__dict__, "client_secret_path": str(tmp_path / "absent")})
    with pytest.raises(ServiceTokenUnavailable):
        catalog_client.build_catalog_client(missing, http)


# --- the in-process mesh: a real Identity mint and the real export routes ---------------

PASSWORD = "correct-horse-battery"


def _auth(tokens: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def _mesh_client(mesh: httpx.AsyncClient, page_size: int) -> CatalogClient:
    tokens = ServiceTokenProvider(
        "knowledge",
        load_client_secret(str(knowledge_secret_path())),
        service_base_url("identity"),
        http=mesh,
    )
    bases = {"organization": service_base_url("organization"), "provider": service_base_url("provider")}
    return CatalogClient(tokens, mesh, bases, page_size=page_size)


@pytest.mark.integration
async def test_the_mesh_walk_contains_rows_created_through_the_gateway(
    client: AsyncClient, mesh: httpx.AsyncClient
) -> None:
    admin = await bootstrap_admin_and_login(client)
    suffix = uuid.uuid4().hex[:8]
    clinic = await client.post(
        "/api/clinics", json={"name": f"Walk Clinic {suffix}", "timezone": "UTC"}, headers=_auth(admin)
    )
    assert clinic.status_code == 201, clinic.text
    clinic_id = clinic.json()["id"]
    department = await client.post(
        f"/api/clinics/{clinic_id}/departments", json={"name": f"Walk Dept {suffix}"}, headers=_auth(admin)
    )
    assert department.status_code == 201, department.text
    department_id = department.json()["id"]
    provider = await client.post(
        "/api/providers",
        json={"department_id": department_id, "full_name": f"Dr. Walk {suffix}", "specialties": ["Walk Medicine"]},
        headers=_auth(admin),
    )
    assert provider.status_code == 201, provider.text
    provider_id = provider.json()["id"]

    walker = _mesh_client(mesh, page_size=500)
    clinics = await walker.fetch_all("clinics")
    departments = await walker.fetch_all("departments")
    providers = await walker.fetch_all("providers")

    assert clinic_id in {row["id"] for row in clinics}
    assert department_id in {row["id"] for row in departments}
    assert provider_id in {row["id"] for row in providers}
    for rows in (clinics, departments, providers):
        ids = [row["id"] for row in rows]
        assert ids == sorted(ids), "keyset order is by id"
        assert len(ids) == len(set(ids)), "no row is seen twice"
    mine = next(row for row in providers if row["id"] == provider_id)
    assert mine["specialties"] == ["Walk Medicine"]
    assert "user_id" not in mine


@pytest.mark.integration
async def test_the_mesh_walk_pages_with_a_small_page_size(client: AsyncClient, mesh: httpx.AsyncClient) -> None:
    admin = await bootstrap_admin_and_login(client)
    for index in range(3):
        resp = await client.post(
            "/api/clinics", json={"name": f"Paging Clinic {index}", "timezone": "UTC"}, headers=_auth(admin)
        )
        assert resp.status_code == 201, resp.text

    pages = [page async for page in _mesh_client(mesh, page_size=2).iter_pages("clinics")]

    assert len(pages) >= 2
    assert all(len(page) <= 2 for page in pages)
    assert all(len(page) == 2 for page in pages[:-1])
