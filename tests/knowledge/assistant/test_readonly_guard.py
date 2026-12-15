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

Out of BOOK-02's scope and not scanned as such: the embedder POST inside the knowledge search service
and the provider SDK's POST. Neither is a scheduling, patient or visit route, and neither is an
import of this package (they live behind `services.knowledge.search` and the provider SDK).
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from pathlib import Path

from services.knowledge.assistant import app as app_module
from services.knowledge.assistant.live_reads import ALLOWED_PATHS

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
