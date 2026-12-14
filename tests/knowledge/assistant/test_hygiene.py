"""Hygiene proofs for the assistant (Phase 10, 10-06; ASST-05, C-2, C-3).

The question, the history, the retrieved text and the answer are PHI-bearing. They must never reach a
log event, stdout or stderr, a span, a metric or an error body, on any way a chat can end. Each end
state below runs the real app, graph and gate with a unique canary (`CANARY-QUERY-<32 hex>`) placed
in the question, in a history turn, in the retrieved chunk and in the model output, then every sink
is read for the canary and for its hex tail. Positive controls prove the detector sees a canary in
each sink kind and in a deliberately leaky variant of the real code, so a clean result cannot come
from a blind harness. The sink machinery is imported from the Phase 6 search canary test, not copied.

Also here: an AST allowlist for every log call in the package, the span attribute allowlist, the
callback and tracing-variable checks, the fixed-text checks and the no-server-side-storage scan.
"""

from __future__ import annotations

import ast
import asyncio
import json
import logging
import sys
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from langchain_core.callbacks import AsyncCallbackHandler
from prometheus_client import CollectorRegistry, Counter, generate_latest

from libs.auth.roles import Role
from services.knowledge.assistant import app as app_module
from services.knowledge.assistant import graph as graph_module
from services.knowledge.assistant.answers import (
    CLARIFY_TEXT,
    DISCLAIMER,
    REFUSAL_EMERGENCY,
    REFUSAL_MEDICAL,
    REFUSAL_UNANSWERABLE,
)
from services.knowledge.assistant.config import settings
from services.knowledge.assistant.providers import (
    FakeProvider,
    ProviderUnavailable,
    StreamEnd,
    TextDelta,
    Usage,
)
from services.knowledge.assistant.resilience import Bulkhead
from services.knowledge.retriever import TRACING_ENV_VARS, build_retriever
from services.knowledge.scope import Principal
from tests.asgi_stream import open_asgi_stream, parse_sse
from tests.knowledge.assistant.conftest import (
    StubSearchService,
    build_test_app,
    build_test_graph,
    make_hit,
    make_user,
    run_graph,
    terminal_of,
)
from tests.knowledge.search.test_query_canary import (  # noqa: F401  (canary_sinks is a fixture)
    CANARY_PREFIX,
    CanarySinks,
    canary_sinks,
    find_canary,
    make_canary,
)

PACKAGE = Path(app_module.__file__).parent
CLINIC_A = "2f6c1c2e-3b9a-4d51-9d3e-0a1b2c3d4e5f"
CLINIC_B = "9c8b7a6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d"
AUTH = {"content-type": "application/json", "authorization": "Bearer ignored-by-override"}
WAIT = 5

LOG_KEYWORD_ALLOWLIST = frozenset(
    {
        "role", "kind", "reason", "error", "code", "retrieved", "included", "released", "dropped",
        "blocked", "cited", "input_tokens", "output_tokens", "duration_ms", "attempt", "emitted",
        "resource", "sdk_error",
    }
)  # fmt: skip
SPAN_ATTRIBUTE_ALLOWLIST = frozenset(f"assistant.{name}" for name in LOG_KEYWORD_ALLOWLIST)
CAPTURE_ADDED_KEYS = frozenset({"event", "log_level", "level", "timestamp"})
LOG_METHODS = frozenset({"debug", "info", "warning", "warn", "error", "exception", "critical", "fatal", "log"})


def _hits(canary: str) -> list:
    return [
        make_hit(text=f"Opening hours are 9 to 5. Note {canary}", document_id="doc-hours", ordinal="c1"),
        make_hit(text="Parking is free for patients.", document_id="doc-parking", ordinal="c2", score=0.7),
    ]


def _history(canary: str, *, with_user_turn: bool = True) -> list[dict[str, str]]:
    turns = [{"role": "assistant", "content": f"Earlier answer mentioning {canary}"}]
    if with_user_turn:
        turns.insert(0, {"role": "user", "content": f"Earlier question about {canary}"})
    return turns


def _body(message: str, history: list | None = None, **extra: Any) -> bytes:
    return json.dumps({"message": message, "history": history or [], **extra}).encode()


async def _post(app: Any, content: bytes, headers: dict[str, str] | None = None) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://assistant") as client:
        return await client.post("/api/assistant/chat", headers=headers or AUTH, content=content)


def _app(sinks: CanarySinks, provider: Any, search: StubSearchService, *, user: Any = "patient", **kwargs: Any) -> Any:
    if user == "patient":
        user = make_user(Role.PATIENT, CLINIC_A)
    app = build_test_app(provider, user=user, search_service=search, **kwargs)
    app.state.tracer = sinks.tracer  # the seam: spans of the code under test land in the in-memory exporter
    return app


class StallingProvider:
    """Releases one clean sentence, buffers one canary sentence, then never answers."""

    def __init__(self, canary: str) -> None:
        self.canary = canary
        self.closed = asyncio.Event()

    async def stream(self, request: Any) -> AsyncIterator[Any]:
        try:
            yield TextDelta("First clean fact [1]. ")
            yield TextDelta(f"Second {self.canary} ")
            await asyncio.Event().wait()
            yield StreamEnd("end_turn")  # pragma: no cover
        finally:
            self.closed.set()


# --- one runner per end state; each returns the extra sinks to read ------------------------------------------


async def _answer(canary: str, sinks: CanarySinks, mp: pytest.MonkeyPatch) -> dict[str, str]:
    provider = FakeProvider(chunks=(f"Hours are nine to five [1]. {canary} was noted [1]. ", "Closing remark [1]."))
    app = _app(sinks, provider, StubSearchService(_hits(canary)))
    response = await _post(app, _body(f"What are the visiting hours? {canary}", _history(canary)))
    events = parse_sse(response.content)
    assert events[-1][0] == "final" and events[-1][1]["kind"] == "answer"
    return {}  # the body legitimately carries the answer


async def _unanswerable(canary: str, sinks: CanarySinks, mp: pytest.MonkeyPatch) -> dict[str, str]:
    app = _app(sinks, FakeProvider(), StubSearchService(_hits(canary), abstain=True))
    response = await _post(app, _body(f"What is the parking policy for visitors {canary}", _history(canary)))
    assert parse_sse(response.content)[-1][1]["reason"] == "unanswerable"
    return {"body": response.text}


async def _clarify(canary: str, sinks: CanarySinks, mp: pytest.MonkeyPatch) -> dict[str, str]:
    search = StubSearchService(_hits(canary))
    app = _app(sinks, FakeProvider(), search)
    # One word (the canary's hex tail, which the detector also looks for) is a vague message.
    response = await _post(app, _body(canary.removeprefix(CANARY_PREFIX), _history(canary, with_user_turn=False)))
    assert parse_sse(response.content)[-1][1]["kind"] == "clarify"
    assert search.calls == []
    return {"body": response.text}


async def _medical(canary: str, sinks: CanarySinks, mp: pytest.MonkeyPatch) -> dict[str, str]:
    app = _app(sinks, FakeProvider(), StubSearchService(_hits(canary)))
    response = await _post(app, _body(f"How much ibuprofen should I take {canary}", _history(canary)))
    assert parse_sse(response.content)[-1][1]["reason"] == "medical"
    return {"body": response.text}


async def _provider_error(canary: str, sinks: CanarySinks, mp: pytest.MonkeyPatch) -> dict[str, str]:
    provider = FakeProvider(
        chunks=(f"{canary} one [1]. ", f"{canary} two [1]. ", "third"), fail_after=3, fail_with=ProviderUnavailable()
    )
    app = _app(sinks, provider, StubSearchService(_hits(canary)))
    response = await _post(app, _body(f"What are the visiting hours? {canary}", _history(canary)))
    assert parse_sse(response.content)[-1] == ("error", {"code": "provider_unavailable", "retryable": True})
    return {"exception_text": f"{ProviderUnavailable()!r} {ProviderUnavailable()}"}


async def _timeout(canary: str, sinks: CanarySinks, mp: pytest.MonkeyPatch) -> dict[str, str]:
    mp.setattr(settings, "stream_total_timeout_seconds", 0.2)
    provider = StallingProvider(canary)
    app = _app(sinks, provider, StubSearchService(_hits(canary)))
    response = await asyncio.wait_for(_post(app, _body(f"What are the visiting hours? {canary}", _history(canary))), WAIT)
    assert parse_sse(response.content)[-1] == ("error", {"code": "stream_timeout", "retryable": True})
    return {"body": response.text}


async def _disconnect(canary: str, sinks: CanarySinks, mp: pytest.MonkeyPatch) -> dict[str, str]:
    provider = StallingProvider(canary)
    app = _app(sinks, provider, StubSearchService(_hits(canary)))
    stream = await asyncio.wait_for(
        open_asgi_stream(app, path="/api/assistant/chat", headers=AUTH, body=_body(f"What are the visiting hours? {canary}", _history(canary))),
        WAIT,
    )
    try:
        seen = b""
        chunks = stream.chunks()
        while b"event: token" not in seen:
            seen += await asyncio.wait_for(chunks.__anext__(), WAIT)
        await stream.disconnect()
        await asyncio.wait_for(provider.closed.wait(), 1.0)
        await _settle(lambda: app.state.bulkhead.admitted == 0)
    finally:
        await stream.aclose()
    return {}


async def _tracing_on(canary: str, sinks: CanarySinks, mp: pytest.MonkeyPatch) -> dict[str, str]:
    mp.setenv("LANGSMITH_TRACING", "true")
    search = StubSearchService(_hits(canary))
    app = _app(sinks, FakeProvider(), search)
    response = await _post(app, _body(f"What are the visiting hours? {canary}", _history(canary)))
    assert parse_sse(response.content) == [("error", {"code": "internal", "retryable": False})]
    assert search.calls == []
    return {"body": response.text}


async def _http_401(canary: str, sinks: CanarySinks, mp: pytest.MonkeyPatch) -> dict[str, str]:
    app = _app(sinks, FakeProvider(), StubSearchService(_hits(canary)), user=None)
    response = await _post(app, _body(canary, _history(canary)), headers={"content-type": "application/json"})
    assert response.status_code == 401
    return {"body": response.text}


async def _http_403(canary: str, sinks: CanarySinks, mp: pytest.MonkeyPatch) -> dict[str, str]:
    app = _app(sinks, FakeProvider(), StubSearchService(_hits(canary)))
    response = await _post(app, _body(f"What are the visiting hours? {canary}", _history(canary), clinic_id=CLINIC_B))
    assert response.status_code == 403
    return {"body": response.text}


async def _http_413(canary: str, sinks: CanarySinks, mp: pytest.MonkeyPatch) -> dict[str, str]:
    app = _app(sinks, FakeProvider(), StubSearchService(_hits(canary)))
    big = _body("What are the visiting hours?", [{"role": "user", "content": canary * 30}] * 20)
    assert len(big) > settings.chat_max_body_bytes
    response = await _post(app, big)
    assert response.status_code == 413
    return {"body": response.text}


async def _http_422(canary: str, sinks: CanarySinks, mp: pytest.MonkeyPatch) -> dict[str, str]:
    app = _app(sinks, FakeProvider(), StubSearchService(_hits(canary)))
    payload = {"message": canary * 20, "history": [{"role": "system", "content": canary}], "clinic_id": canary}
    response = await _post(app, json.dumps(payload).encode())
    assert response.status_code == 422
    return {"body": response.text}


async def _http_503(canary: str, sinks: CanarySinks, mp: pytest.MonkeyPatch) -> dict[str, str]:
    app = _app(sinks, FakeProvider(), StubSearchService(_hits(canary)), bulkhead=Bulkhead(0, 0, 1, 1.0))
    response = await _post(app, _body(f"What are the visiting hours? {canary}", _history(canary)))
    assert response.status_code == 503
    return {"body": response.text}


async def _settle(predicate: Any, seconds: float = 1.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.01)
    return predicate()


STREAMED = {"answer", "unanswerable", "clarify", "medical", "provider_error", "timeout", "disconnect", "tracing_on"}
RUNNERS = {
    "answer": _answer,
    "unanswerable": _unanswerable,
    "clarify": _clarify,
    "medical": _medical,
    "provider_error": _provider_error,
    "timeout": _timeout,
    "disconnect": _disconnect,
    "tracing_on": _tracing_on,
    "http_401": _http_401,
    "http_403": _http_403,
    "http_413": _http_413,
    "http_422": _http_422,
    "http_503": _http_503,
}


@pytest.mark.parametrize("state", list(RUNNERS))
async def test_no_canary_reaches_any_sink_on_any_outcome(
    state: str, canary_sinks: CanarySinks, monkeypatch: pytest.MonkeyPatch
) -> None:
    extra = await RUNNERS[state](canary_sinks.canary, canary_sinks, monkeypatch)

    sinks = canary_sinks.assert_clean(**extra)
    if state in STREAMED:
        # The sinks must be live, or a clean result would mean nothing.
        assert "assistant.chat" in sinks["structlog"], "the log sink must be live"
        assert '"name": "assistant.chat"' in sinks["spans"], "the span sink must be live"


# --- positive controls: the detector can fail ---------------------------------------------------------------------


def test_the_detector_finds_a_canary_in_every_sink_kind(canary_sinks: CanarySinks) -> None:
    canary = canary_sinks.canary
    app_module.log.info("control", value=canary)
    print(canary)  # noqa: T201
    sys.stderr.write(f"{canary}\n")
    logging.getLogger("canary.control").warning("control %s", canary)
    with canary_sinks.tracer.start_as_current_span("control") as span:
        span.set_attribute("query", canary)

    sinks = canary_sinks.collect()

    assert find_canary(sinks, canary) == ["caplog", "spans", "stderr", "stdout", "structlog"]
    registry = CollectorRegistry()
    Counter("canary_control_total", "control", ["label"], registry=registry).labels(label=canary).inc()
    assert find_canary({"metrics": generate_latest(registry).decode()}, canary) == ["metrics"]
    assert find_canary({"x": canary.removeprefix(CANARY_PREFIX)}, canary) == ["x"]
    assert find_canary({"x": "nothing"}, canary) == []


async def test_a_deliberately_leaky_variant_of_the_real_code_is_caught(
    canary_sinks: CanarySinks, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = graph_module.retrieval_query

    def leaky(message: str, history: Any, max_chars: int) -> str:
        graph_module.log.info("leaky", text=message)
        return real(message, history, max_chars)

    monkeypatch.setattr(graph_module, "retrieval_query", leaky)
    app = _app(canary_sinks, FakeProvider(), StubSearchService(_hits(canary_sinks.canary)))

    await _post(app, _body(f"What are the visiting hours? {canary_sinks.canary}"))

    found = find_canary(canary_sinks.collect(), canary_sinks.canary)
    # capture_logs diverts events from stdout into the captured list, so the log sink is "structlog".
    assert "structlog" in found


# --- log call allowlist (AST) -------------------------------------------------------------------------------------


def _logger_names(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            func = node.value.func
            called = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
            if called == "get_logger":
                names.update(t.id for t in node.targets if isinstance(t, ast.Name))
    return names


def log_call_violations(source: str, filename: str = "<snippet>") -> list[str]:
    """Every structlog call must use an `assistant.` event name, no extra positional arguments and only allowlisted keywords."""
    tree = ast.parse(source)
    loggers = _logger_names(tree)
    problems: list[str] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in LOG_METHODS):
            continue
        base = node.func.value
        if not (isinstance(base, ast.Name) and base.id in loggers):
            continue
        where = f"{filename}:{node.lineno}"
        event = node.args[0] if node.args else None
        if not (isinstance(event, ast.Constant) and isinstance(event.value, str) and event.value.startswith("assistant.")):
            problems.append(f"{where}: the event name must be a string constant starting with 'assistant.'")
            continue
        if len(node.args) > 1:
            problems.append(f"{where}: positional arguments besides the event name")
        for keyword in node.keywords:
            if keyword.arg is None:
                # `**fields` is accepted for the outcome event only; its runtime keys are checked below.
                if event.value != "assistant.chat":
                    problems.append(f"{where}: ** expansion outside the outcome event")
            elif keyword.arg not in LOG_KEYWORD_ALLOWLIST:
                problems.append(f"{where}: keyword '{keyword.arg}' is not allowlisted")
    return problems


def test_every_log_call_in_the_package_uses_an_assistant_event_and_allowlisted_fields() -> None:
    problems: list[str] = []
    calls = 0
    for path in sorted(PACKAGE.rglob("*.py")):
        source = path.read_text()
        problems.extend(log_call_violations(source, path.name))
        calls += sum(source.count(f"log.{method}(") for method in ("info", "warning", "error", "debug", "exception"))
    assert calls >= 10, "the scan must actually see log calls"
    assert problems == []


def test_the_log_scan_flags_a_violating_snippet() -> None:
    bad = (
        "from libs.observability.logging import get_logger\n"
        "log = get_logger(__name__)\n"
        "def f(question):\n"
        "    log.info('assistant.ok', query=question)\n"
        "    log.info('plain event')\n"
        "    log.info('assistant.ok', question)\n"
        "    log.warning('assistant.ok', **{'a': 1})\n"
    )
    assert len(log_call_violations(bad)) == 4
    good = "from x import get_logger\nlog = get_logger(1)\nlog.info('assistant.ok', role='patient', code='x')\n"
    assert log_call_violations(good) == []


def test_no_assistant_module_calls_print() -> None:
    offenders = [
        f"{path.name}:{node.lineno}"
        for path in PACKAGE.rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print"
    ]
    assert offenders == []


async def test_the_outcome_event_and_span_carry_only_allowlisted_fields(canary_sinks: CanarySinks) -> None:
    for provider, search in ((FakeProvider(), StubSearchService(_hits("x"))), (FakeProvider(), StubSearchService([]))):
        app = _app(canary_sinks, provider, search)
        await _post(app, _body("What are the visiting hours at the clinic?"))

    events = [event for event in canary_sinks.captured if event.get("event") == "assistant.chat"]
    assert len(events) == 2
    for event in events:
        assert set(event) - CAPTURE_ADDED_KEYS <= LOG_KEYWORD_ALLOWLIST
    spans = [span for span in canary_sinks.exporter.get_finished_spans() if span.name == "assistant.chat"]
    assert len(spans) == 2
    for span in spans:
        attributes = dict(span.attributes or {})
        assert attributes and set(attributes) <= SPAN_ATTRIBUTE_ALLOWLIST
        for value in attributes.values():
            assert isinstance(value, int | bool | str)
            assert not isinstance(value, str) or len(value) <= 40
        assert not span.events


# --- callbacks and tracing --------------------------------------------------------------------------------------------


class _RecordingHandler(AsyncCallbackHandler):
    def __init__(self) -> None:
        self.queries: list[str] = []

    async def on_retriever_start(self, serialized: Any, query: str, **kwargs: Any) -> None:
        self.queries.append(query)


async def test_a_callback_configured_on_the_graph_run_never_receives_the_query_but_a_direct_one_does() -> None:
    handler = _RecordingHandler()
    graph = build_test_graph(FakeProvider())
    state = {
        "message": "What are the visiting hours at the clinic?",
        "history": (),
        "principal": Principal(Role.PATIENT, None),
        "clinic_id": None,
        "search_service": StubSearchService(_hits("x")),
    }

    items = [item async for item in graph.astream(state, config={"callbacks": [handler]}, stream_mode="custom")]

    assert terminal_of(items)["event"] == "final"
    assert handler.queries == [], "a handler configured on the run received the question"

    control = _RecordingHandler()
    retriever = build_retriever(Principal(Role.PATIENT, None), service=StubSearchService(_hits("x")))
    await retriever.ainvoke("a direct question", config={"callbacks": [control]})
    assert control.queries == ["a direct question"], "the framework hands the query to handlers it is given"


@pytest.mark.parametrize("variable", TRACING_ENV_VARS)
async def test_with_each_tracing_variable_set_the_stream_is_one_error_and_search_is_never_called(
    monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    monkeypatch.setenv(variable, "true")
    search = StubSearchService(_hits("x"))
    provider = FakeProvider()
    app = build_test_app(provider, user=make_user(Role.PATIENT, CLINIC_A), search_service=search)

    response = await _post(app, _body("What are the visiting hours at the clinic?"))

    events = parse_sse(response.content)
    assert [name for name, _ in events] == ["error"]
    assert search.calls == [] and provider.calls == 0


# --- fixed texts ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "search", "expected"),
    [
        ("How much ibuprofen should I take for a headache?", StubSearchService(_hits("x")), REFUSAL_MEDICAL),
        ("I have chest pain and cannot breathe", StubSearchService(_hits("x")), REFUSAL_EMERGENCY),
        ("What is the parking policy for visitors?", StubSearchService([]), REFUSAL_UNANSWERABLE),
        ("help", StubSearchService(_hits("x")), CLARIFY_TEXT),
    ],
)
async def test_fixed_refusals_and_the_clarifying_question_appear_exactly_as_the_constants(
    message: str, search: StubSearchService, expected: str
) -> None:
    app = build_test_app(FakeProvider(), user=make_user(Role.PATIENT, CLINIC_A), search_service=search)

    response = await _post(app, _body(message))

    events = parse_sse(response.content)
    tokens = [data["text"] for name, data in events if name == "token"]
    assert tokens == [expected]
    assert "[" not in expected and "]" not in expected
    assert events[-1][1]["disclaimer"] == DISCLAIMER
    assert "[" not in DISCLAIMER


async def test_diagnosis_like_and_dose_like_model_sentences_are_blocked() -> None:
    provider = FakeProvider(
        chunks=(
            "Take 500 mg of paracetamol every four hours [1]. ",
            "You probably have the flu [1]. ",
            "The clinic opens at nine [1].",
        )
    )
    items = await run_graph(
        build_test_graph(provider),
        message="What are the visiting hours at the clinic?",
        search_service=StubSearchService(_hits("x")),
    )

    terminal = terminal_of(items)
    released = "".join(i["data"]["text"] for i in items if i["event"] == "token")
    assert released == "The clinic opens at nine [1]."
    assert terminal["stats"]["blocked"] == 2


# --- no server-side storage (OD-10-2) -------------------------------------------------------------------------------

_FORBIDDEN_IMPORTS = ("redis", "pymongo", "motor", "libs.db.redis", "libs.db.mongo")
_MUTATORS = frozenset({"append", "extend", "insert", "update", "add", "pop", "popitem", "setdefault", "clear", "remove", "discard", "appendleft"})
_MUTABLE_CALLS = frozenset({"dict", "list", "set", "defaultdict", "OrderedDict", "deque", "Counter"})


def storage_violations(source: str, filename: str = "<snippet>") -> list[str]:
    tree = ast.parse(source)
    problems: list[str] = []
    for node in ast.walk(tree):
        modules: list[str] = []
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules = [node.module] + [f"{node.module}.{alias.name}" for alias in node.names]
        for module in modules:
            if any(module == bad or module.startswith(bad + ".") for bad in _FORBIDDEN_IMPORTS):
                problems.append(f"{filename}:{node.lineno}: imports {module}")
        if isinstance(node, ast.Global):
            problems.append(f"{filename}:{node.lineno}: global statement")

    mutable: set[str] = set()
    for node in tree.body:
        targets: list[ast.expr] = []
        value: ast.expr | None = None
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        if value is None:
            continue
        is_mutable = isinstance(value, ast.Dict | ast.List | ast.Set) or (
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Name)
            and value.func.id in _MUTABLE_CALLS
        )
        if is_mutable:
            mutable.update(t.id for t in targets if isinstance(t, ast.Name))
    for node in ast.walk(tree):
        written: ast.expr | None = None
        if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store | ast.Del):
            written = node.value
        elif isinstance(node, ast.AugAssign):
            written = node.target
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _MUTATORS:
            written = node.func.value
        if isinstance(written, ast.Name) and written.id in mutable:
            problems.append(f"{filename}:{node.lineno}: writes the module-level mutable '{written.id}'")
    return problems


def test_no_assistant_module_stores_anything_server_side() -> None:
    files = sorted(PACKAGE.rglob("*.py"))
    assert len(files) >= 8
    problems = [p for path in files for p in storage_violations(path.read_text(), path.name)]
    assert problems == []


def test_the_storage_scan_flags_a_module_level_session_store_and_a_redis_import() -> None:
    bad = (
        "import redis\n"
        "from libs.db.mongo import get_collection\n"
        "_SESSIONS = {}\n"
        "def remember(user, text):\n"
        "    _SESSIONS[user] = text\n"
        "_LOG = []\n"
        "def note(x):\n"
        "    _LOG.append(x)\n"
    )
    problems = "\n".join(storage_violations(bad))
    for expected in ("imports redis", "imports libs.db.mongo", "'_SESSIONS'", "'_LOG'"):
        assert expected in problems
    assert storage_violations("X = {'a': 1}\ndef f():\n    return X['a']\n") == []
