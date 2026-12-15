"""Static BOOK-02 guard over every module of the assistant package (Phase 11, 11-01).

BOOK-02, in the owner's amended wording of 2026-12-15: the assistant never creates booking, hold or
appointment state, and a test fails if any assistant or guidance code path makes a non-GET call to a
scheduling, patient or visit route. Part A's idempotent on-demand slot generation behind
`GET /api/slots` is accepted by the owner (OD-11-3); no opt-out parameter exists or is added.

This module is the static half of that guarantee. It scans every `*.py` under
services/knowledge/assistant, present or added later, so a Phase 11 module is covered the moment it
lands. Four scans, each with positive controls so a broken scan cannot pass vacuously:

1. imports: no HTTP client, message bus, task queue, workflow client, document or cache store, mail
   library or other service's package, with `live_reads.py` the single exception (httpx, libs.http);
2. verbs: `live_reads.py` calls only `.get(` on the client and holds no write-verb string;
3. path tokens: every `/api/...` or `/internal/...` token in a non-docstring string constant is on its
   file's allow-list (`PATH_TOKENS_BY_FILE`, the one table later plans amend in the same commit);
4. URLs: a literal `http://` or `https://` appears only in config.py, only as the two service defaults.

The behavioural half (Phase 11, 11-05) is at the end of this module: for every role and every assistant
flow on one recording transport, each request the assistant sends to Part A is a GET to an allow-listed
path on its own service's base, and the refused roles of the OD-11-4 table send nothing.

Out of BOOK-02's scope and not scanned as such: the embedder POST inside the knowledge search service
and the provider SDK's POST. Neither is a scheduling, patient or visit route, and neither is an
import of this package (they live behind `services.knowledge.search` and the provider SDK).
"""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TypedDict

import httpx
import pytest
from langgraph.graph import END, START, StateGraph
from pydantic import SecretStr

from libs.auth.roles import Role
from services.knowledge.assistant import app as app_module
from services.knowledge.assistant.config import settings
from services.knowledge.assistant.live_reads import ALLOWED_PATHS, LiveReader, ReadOnlyViolation
from services.knowledge.assistant.providers import FakeProvider
from tests.asgi_stream import parse_sse
from tests.knowledge.assistant.conftest import (
    RecordingTransport,
    StubSearchService,
    make_hit,
    make_provider_hit,
    make_slot,
    make_user,
)
from tests.knowledge.assistant.test_drafts_api import build_draft_app
from tests.knowledge.assistant.test_reports_api import build_report_app

PACKAGE = Path(app_module.__file__).parent
LIVE_READS = "live_reads.py"

FORBIDDEN_IMPORTS = (
    "httpx", "requests", "aiohttp", "urllib3", "urllib.request", "http.client", "socket",
    "libs.http", "libs.internal_client", "libs.service_client", "services.knowledge.catalog_client",
    "celery", "kombu", "confluent_kafka", "kafka", "aiokafka", "temporalio", "libs.temporal",
    "libs.temporal_policies", "libs.events", "libs.audit", "libs.db", "pymongo", "motor", "redis",
    "smtplib", "aiosmtplib", "email",
)  # fmt: skip
# The single module that may reach Part A, and only through these two imports.
LIVE_READS_IMPORTS = ("httpx", "libs.http")

FORBIDDEN_CALLS = frozenset(
    {"post", "put", "patch", "delete", "request", "send", "stream", "build_request", "head", "options"}
)
WRITE_VERBS = frozenset({"post", "put", "patch", "delete"})

# One table, amended only in the same commit that adds a display token (per file, exact tokens).
PATH_TOKENS_BY_FILE: dict[str, frozenset[str]] = {
    LIVE_READS: frozenset({"/api/slots", "/api/analytics/summary", "/api/analytics/timeseries"}),
    "app.py": frozenset({"/api/assistant"}),
    # Display text for BOOK-01 (the booking steps name the existing endpoint); never a reader path.
    "booking.py": frozenset({"/api/appointments"}),
}
URL_ALLOWED_IN = {"config.py": frozenset({"http://scheduling:8000", "http://analytics:8000"})}

_PATH_TOKEN = re.compile(r"/(?:api|internal)/[A-Za-z0-9_\-/{}]*")
_URL = re.compile(r"https?://", re.IGNORECASE)


# --- shared AST helpers ------------------------------------------------------------------------------------


def _docstring_nodes(tree: ast.AST) -> set[int]:
    """`id()` of every docstring constant (first statement of a module, class or function body)."""
    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            body = node.body
            if body and isinstance(body[0], ast.Expr):
                value = body[0].value
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    found.add(id(value))
    return found


def _string_constants(source: str) -> Iterator[tuple[int, str]]:
    """Every non-docstring string constant (f-string parts included) as `(line, value)`."""
    tree = ast.parse(source)
    docstrings = _docstring_nodes(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            yield node.lineno, node.value


def _package_files() -> list[Path]:
    return sorted(path for path in PACKAGE.rglob("*.py") if "__pycache__" not in path.parts)


def _dotted_package(path: Path) -> str:
    relative = path.relative_to(PACKAGE.parents[2]).with_suffix("")
    return ".".join(relative.parts)


# --- scan 1: imports ---------------------------------------------------------------------------------------


def _imported_names(source: str, module_name: str) -> Iterator[tuple[int, str]]:
    """Every dotted name an import statement can bring in, relative imports resolved against `module_name`."""
    tree = ast.parse(source)
    package_parts = module_name.split(".")[:-1]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base_parts = package_parts[: len(package_parts) - (node.level - 1)]
                base = ".".join([*base_parts, *([node.module] if node.module else [])])
            else:
                base = node.module or ""
            if base:
                yield node.lineno, base
            for alias in node.names:
                yield node.lineno, f"{base}.{alias.name}" if base else alias.name


def _is_forbidden(name: str) -> bool:
    if any(name == bad or name.startswith(bad + ".") for bad in FORBIDDEN_IMPORTS):
        return True
    parts = name.split(".")
    return len(parts) >= 2 and parts[0] == "services" and parts[1] != "knowledge"


def import_violations(source: str, filename: str, module_name: str = "services.knowledge.assistant.snippet") -> list[str]:
    problems: list[str] = []
    for line, name in _imported_names(source, module_name):
        if not _is_forbidden(name):
            continue
        if filename == LIVE_READS and any(name == ok or name.startswith(ok + ".") for ok in LIVE_READS_IMPORTS):
            continue
        problems.append(f"{filename}:{line}: imports {name}")
    return problems


# --- scan 2: verbs -----------------------------------------------------------------------------------------


def verb_violations(source: str, filename: str) -> list[str]:
    tree = ast.parse(source)
    problems: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in FORBIDDEN_CALLS:
            problems.append(f"{filename}:{node.lineno}: calls .{node.func.attr}(")
    for line, value in _string_constants(source):
        if value.strip().lower() in WRITE_VERBS:
            problems.append(f"{filename}:{line}: holds the string {value!r}")
    return problems


def client_get_calls(source: str) -> int:
    """Calls of `<something>.client.get(` or `client.get(`: the reader's one request."""
    count = 0
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
            receiver = node.func.value
            if (isinstance(receiver, ast.Name) and receiver.id == "client") or (
                isinstance(receiver, ast.Attribute) and receiver.attr == "client"
            ):
                count += 1
    return count


# --- scan 3: path tokens -----------------------------------------------------------------------------------


def path_token_violations(source: str, filename: str) -> list[str]:
    allowed = PATH_TOKENS_BY_FILE.get(filename, frozenset())
    problems: list[str] = []
    for line, value in _string_constants(source):
        for token in _PATH_TOKEN.findall(value):
            if token not in allowed:
                problems.append(f"{filename}:{line}: names the route token {token}")
    return problems


# --- scan 4: URLs ------------------------------------------------------------------------------------------


def url_violations(source: str, filename: str) -> list[str]:
    allowed = URL_ALLOWED_IN.get(filename, frozenset())
    return [
        f"{filename}:{line}: holds a URL"
        for line, value in _string_constants(source)
        if _URL.search(value) and value not in allowed
    ]


# --- the scans over the real package -----------------------------------------------------------------------


def test_the_scan_visits_every_module_of_the_package() -> None:
    names = {path.name for path in _package_files()}
    assert len(names) >= 12, names  # the 11 Phase 10 modules plus live_reads.py
    assert LIVE_READS in names


def test_no_module_imports_a_client_bus_store_or_another_service() -> None:
    problems: list[str] = []
    for path in _package_files():
        problems += import_violations(path.read_text(), path.name, _dotted_package(path))
    assert problems == []


def test_live_reads_calls_only_get_and_holds_no_write_verb() -> None:
    source = (PACKAGE / LIVE_READS).read_text()
    assert verb_violations(source, LIVE_READS) == []
    assert client_get_calls(source) >= 1


def test_every_route_token_is_on_its_files_allow_list() -> None:
    problems: list[str] = []
    for path in _package_files():
        problems += path_token_violations(path.read_text(), path.name)
    assert problems == []


def test_a_url_literal_appears_only_as_the_two_service_defaults() -> None:
    problems: list[str] = []
    for path in _package_files():
        problems += url_violations(path.read_text(), path.name)
    assert problems == []


def test_the_allow_list_is_exactly_three_get_paths() -> None:
    assert dict(ALLOWED_PATHS) == {
        "/api/slots": "scheduling",
        "/api/analytics/summary": "analytics",
        "/api/analytics/timeseries": "analytics",
    }
    # And the table the path-token scan trusts agrees with it.
    assert PATH_TOKENS_BY_FILE[LIVE_READS] == frozenset(ALLOWED_PATHS)


# --- positive controls: each scan flags a violation --------------------------------------------------------


def test_the_import_scan_flags_each_forbidden_kind() -> None:
    for snippet in (
        "import httpx",
        "import celery",
        "from kombu import Connection",
        "import confluent_kafka",
        "import temporalio.client",
        "from libs.http import get_internal_http_client",
        "import redis.asyncio",
        "import smtplib",
        "import socket",
        "from services.scheduling import api",
        "from services import visit",
        "import services.patient.app",
        "from services.knowledge.catalog_client import fetch",
    ):
        assert import_violations(snippet, "other.py"), snippet


def test_the_import_scan_resolves_relative_imports() -> None:
    assert import_violations("from . import live_reads", "other.py", "services.knowledge.assistant.other") == []
    assert import_violations("from .. import catalog_client", "other.py", "services.knowledge.assistant.other")
    assert import_violations("from ...scheduling import api", "other.py", "services.knowledge.assistant.other")


def test_the_import_scan_allows_httpx_and_libs_http_only_in_live_reads() -> None:
    snippet = "import httpx\nfrom libs.http import get_internal_http_client\n"
    assert import_violations(snippet, LIVE_READS) == []
    assert import_violations(snippet, "other.py")
    assert import_violations("import celery", LIVE_READS)  # the exception is narrow


def test_the_import_scan_allows_the_knowledge_service_package() -> None:
    assert import_violations("from services.knowledge.search.service import SearchService", "graph.py") == []
    assert import_violations("from libs.observability.logging import get_logger", "graph.py") == []


def test_the_verb_scan_flags_a_write_call_or_string() -> None:
    assert verb_violations("client.post('/x')", LIVE_READS)
    for verb in ("put", "patch", "delete", "request", "send", "stream", "build_request", "head", "options"):
        assert verb_violations(f"client.{verb}('/x')", LIVE_READS), verb
    assert verb_violations("method = 'POST'", LIVE_READS)
    assert verb_violations("method = 'delete'", LIVE_READS)
    assert verb_violations("client.get('/x')", LIVE_READS) == []
    assert client_get_calls("self.client.get('/x')") == 1
    assert client_get_calls("mapping.get('/x')") == 0


def test_the_path_token_scan_flags_an_unlisted_route_and_ignores_docstrings() -> None:
    assert path_token_violations("X = '/api/appointments'", LIVE_READS)
    assert path_token_violations("X = '/internal/x'", "graph.py")
    assert path_token_violations("X = f'/api/slots/{slot_id}/cancel'", LIVE_READS)  # a longer token is not on the list
    assert path_token_violations("X = '/api/slots'", LIVE_READS) == []
    assert path_token_violations("X = '/api/slots'", "graph.py")  # on live_reads' list only
    assert path_token_violations('"""Never calls /api/appointments."""\nX = 1\n', LIVE_READS) == []
    assert path_token_violations("def f():\n    '''/internal/x'''\n    return 1\n", "graph.py") == []


def test_the_url_scan_flags_an_unknown_url_and_allows_the_two_defaults() -> None:
    assert url_violations("X = 'https://example.com/x'", "graph.py")
    assert url_violations("X = 'http://scheduling:8000/api'", "config.py")
    assert url_violations("X = 'http://scheduling:8000'", "graph.py")
    assert url_violations("X = 'http://scheduling:8000'", "config.py") == []
    assert url_violations("X = 'http://analytics:8000'", "config.py") == []
    assert url_violations('"""see http://example.com"""\nX = 1\n', "graph.py") == []


# --- the behavioural half: every route, every role, one recording transport (11-05) -------------------------------

CLINIC_A = "2f6c1c2e-3b9a-4d51-9d3e-0a1b2c3d4e5f"
P1 = "6d4f1b52-7a3e-4c80-9f21-5b8e0c7d9a11"
SLOTS = "/api/slots"
SUMMARY = "/api/analytics/summary"
SERIES = "/api/analytics/timeseries"
# Literal, not derived from the code under test: which host serves which path.
EXPECTED_BASE = {SLOTS: "scheduling", SUMMARY: "analytics", SERIES: "analytics"}
DRAFT_KINDS = ("reminder", "confirmation", "follow_up", "faq_response", "service_recommendation")
DRAFT_ROLES = frozenset({Role.PROVIDER, Role.FRONT_DESK, Role.ADMIN})
REPORT_ROLES = frozenset({Role.FRONT_DESK, Role.ADMIN})
UTILISATION_PATHS = sorted([SUMMARY, SERIES, SERIES])
SERIES_ROWS = {
    "appointments_booked": [{"day": "2026-12-08", "value": 18}],
    "completed_visits": [{"day": "2026-12-08", "value": 15}],
}


def request_violations(requests: list[httpx.Request], token: str) -> list[str]:
    """Everything wrong with the recorded requests: not a GET, off-list path, wrong host, token misplaced, a body."""
    bases = {
        "scheduling": httpx.URL(settings.scheduling_service_url),
        "analytics": httpx.URL(settings.analytics_service_url),
    }
    problems: list[str] = []
    for request in requests:
        where = f"{request.method} {request.url.path}"
        if request.method != "GET":
            problems.append(f"{where}: not a GET")
        owner = EXPECTED_BASE.get(request.url.path)
        if owner is None:
            problems.append(f"{where}: path is not on the allow-list")
            continue
        base = bases[owner]
        if (request.url.scheme, request.url.host, request.url.port) != (base.scheme, base.host, base.port):
            problems.append(f"{where}: sent to {request.url.host} instead of the {owner} base")
        if token in str(request.url):
            problems.append(f"{where}: the token is in the URL")
        if request.headers.get("authorization") != f"Bearer {token}":
            problems.append(f"{where}: the authorization header is not the caller's bearer token")
        for name, value in request.headers.items():
            if name.lower() != "authorization" and token in value:
                problems.append(f"{where}: the token is in the {name} header")
        if request.content:
            problems.append(f"{where}: a read carries a body")
    return problems


def _in_days(days: int, hour: int) -> datetime:
    base = datetime.now(UTC) + timedelta(days=days)
    return base.replace(hour=hour, minute=0, second=0, microsecond=0)


def _every_flow_app(role: Role, token: str) -> tuple[Any, RecordingTransport]:
    """One app holding the chat, draft and report graphs over one recording transport."""
    recording = RecordingTransport(
        slots={P1: [make_slot(P1, _in_days(1, 9)), make_slot(P1, _in_days(2, 14))]}, series=SERIES_ROWS
    )
    search = StubSearchService([make_provider_hit(P1, "Dr Ada Example"), make_hit()])
    user = make_user(role, None if role is Role.ADMIN else CLINIC_A, raw_token=token)
    provider = FakeProvider()
    app = build_draft_app(provider, user=user, search_service=search, http_client=recording.client())
    app.state.report_graph = build_report_app(provider, user=None).state.report_graph
    return app, recording


async def _call(app: Any, path: str, body: dict[str, Any]) -> tuple[int, list[tuple[str, dict[str, Any]]]]:
    headers = {"content-type": "application/json", "authorization": "Bearer ignored-by-override"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://assistant") as client:
        response = await client.post(path, headers=headers, content=json.dumps(body).encode())
    streamed = response.headers.get("content-type", "").startswith("text/event-stream")
    return response.status_code, parse_sse(response.content) if streamed else []


def _flows() -> list[tuple[str, str, dict[str, Any]]]:
    flows: list[tuple[str, str, dict[str, Any]]] = [
        ("availability", "/api/assistant/chat", {"message": "show available appointments this week"}),
        ("preparation", "/api/assistant/chat", {"message": "what preparation do I need"}),
    ]
    for kind in DRAFT_KINDS:
        body: dict[str, Any] = {"kind": kind}
        if kind in ("faq_response", "service_recommendation"):
            body["topic"] = "parking and arrival time"
        flows.append((kind, "/api/assistant/drafts", body))
    flows.append(("daily_summary", "/api/assistant/reports", {"kind": "daily_summary", "day": "2026-12-14"}))
    flows.append(("utilisation", "/api/assistant/reports", {"kind": "utilisation", "start": "2026-12-08", "end": "2026-12-14"}))
    return flows


def expected_for(role: Role, flow: str) -> tuple[int, list[str]]:
    """(HTTP status, sorted Part A paths) the OD-11-4 table and BOOK-02 give for one role and flow."""
    if flow == "availability":
        return 200, [SLOTS]
    if flow == "preparation":
        return 200, []
    if flow in DRAFT_KINDS:
        return (200 if role in DRAFT_ROLES else 403), []
    allowed = role in REPORT_ROLES
    paths = [SUMMARY] if flow == "daily_summary" else UTILISATION_PATHS
    return (200, paths) if allowed else (403, [])


@pytest.mark.parametrize("role", list(Role))
async def test_every_flow_sends_only_allow_listed_gets_and_the_refused_roles_send_nothing(role: Role) -> None:
    token = f"bearer-canary-{role.value}"
    app, recording = _every_flow_app(role, token)

    for flow, path, body in _flows():
        before = len(recording.requests)
        status, events = await _call(app, path, body)
        sent = sorted(request.url.path for request in recording.requests[before:])

        expected_status, expected_paths = expected_for(role, flow)
        assert (status, sent) == (expected_status, expected_paths), (role.value, flow)
        if status == 200:
            names = [name for name, _ in events]
            assert names and names[-1] in ("final", "error") and sum(n in ("final", "error") for n in names) == 1
            assert events[-1][0] == "final", (role.value, flow, events[-1])

    assert recording.requests, "the matrix must reach Part A at least once per role"
    assert request_violations(recording.requests, token) == []
    assert {request.method for request in recording.requests} == {"GET"}


async def test_the_role_by_route_request_matrix_has_the_documented_shape() -> None:
    matrix = {
        role: {flow: expected_for(role, flow) for flow in ("availability", "reminder", "daily_summary", "utilisation")}
        for role in Role
    }
    assert matrix[Role.PATIENT] == {
        "availability": (200, [SLOTS]),
        "reminder": (403, []),
        "daily_summary": (403, []),
        "utilisation": (403, []),
    }
    assert matrix[Role.PROVIDER]["reminder"] == (200, []) and matrix[Role.PROVIDER]["daily_summary"] == (403, [])
    for role in (Role.FRONT_DESK, Role.ADMIN):
        assert matrix[role]["reminder"] == (200, [])
        assert matrix[role]["daily_summary"] == (200, [SUMMARY])
        assert matrix[role]["utilisation"] == (200, UTILISATION_PATHS)


# --- positive controls: the request check and the reader can fail -----------------------------------------------


async def test_the_request_check_flags_a_post_an_off_list_get_a_wrong_host_and_a_misplaced_token() -> None:
    recording = RecordingTransport()
    client = recording.client()
    auth = {"authorization": "Bearer t0k"}
    await client.post("http://scheduling:8000/api/slots", json={"slot_id": "x"}, headers=auth)
    await client.get("http://scheduling:8000/api/appointments", headers=auth)
    await client.get("http://analytics:8000/api/slots", headers=auth)
    await client.get("http://scheduling:8000/api/slots", headers={**auth, "x-forwarded": "Bearer t0k"})
    await client.get("http://scheduling:8000/api/slots?token=t0k", headers=auth)
    await client.get("http://scheduling:8000/api/slots", headers={"authorization": "Bearer other"})

    problems = request_violations(recording.requests, "t0k")

    text = "\n".join(problems)
    for expected in (
        "POST /api/slots: not a GET",
        "/api/appointments: path is not on the allow-list",
        "sent to analytics instead of the scheduling base",
        "the token is in the x-forwarded header",
        "the token is in the URL",
        "the authorization header is not the caller's bearer token",
        "a read carries a body",
    ):
        assert expected in text, expected


async def test_the_request_check_passes_a_clean_get_on_each_base() -> None:
    recording = RecordingTransport(series=SERIES_ROWS)
    client = recording.client()
    headers = {"authorization": "Bearer t0k"}
    await client.get("http://scheduling:8000/api/slots", headers=headers, params={"provider_id": P1})
    await client.get("http://analytics:8000/api/analytics/summary", headers=headers)
    await client.get("http://analytics:8000/api/analytics/timeseries", headers=headers)
    assert request_violations(recording.requests, "t0k") == []


class _NodeState(TypedDict):
    done: bool


async def test_a_graph_node_that_reads_a_booking_route_ends_with_no_request_because_the_reader_refuses() -> None:
    recording = RecordingTransport()
    reader = LiveReader(
        client=recording.client(),
        scheduling_url=settings.scheduling_service_url,
        analytics_url=settings.analytics_service_url,
        timeout_seconds=settings.live_read_timeout_seconds,
        max_bytes=settings.live_read_max_bytes,
        token=SecretStr("t0k"),
    )

    async def reads_a_booking_route(state: _NodeState) -> _NodeState:
        await reader.get_json("/api/appointments", {})
        return {"done": True}

    graph = StateGraph(_NodeState)
    graph.add_node("read", reads_a_booking_route)
    graph.add_edge(START, "read")
    graph.add_edge("read", END)

    with pytest.raises(ReadOnlyViolation):
        await graph.compile().ainvoke({"done": False})

    assert recording.requests == []
