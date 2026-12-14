"""Bounded metric labels and span attributes for the knowledge and embedder services (08-03, D-02).

Two static checks over the source of `services/knowledge` and `services/embedder`, so a high
cardinality label, a free-text span attribute or an id-bearing span name cannot be added without a
test failing (KOBS-01, T-08-08, T-08-09):

* every `prometheus_client` declaration (`Counter`, `Histogram`, `Gauge`, `Summary`, `Info`,
  `Enum`) uses only label names from `ALLOWED_LABELS`, and no label name looks like an id or free
  text;
* every span name is a string literal matching `^[a-z0-9_.]+$`, every span attribute key is a
  string literal in `ALLOWED_SPAN_KEYS`, and no key looks like text or an entity id.

A small local wrapper such as `SearchService._span(name)` that forwards its own parameter to
`start_as_current_span` is recognised: its inner call is not a span name (it is a parameter), and
every call TO the wrapper must pass a literal instead, so no span name escapes the check.

The scanner works on the AST only; nothing is imported or run, and no failure message carries more
than a file, a line, a metric name and a label or key.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCANNED_TREES = (REPO_ROOT / "services" / "knowledge", REPO_ROOT / "services" / "embedder")

METRIC_CLASSES = frozenset({"Counter", "Histogram", "Gauge", "Summary", "Info", "Enum"})
SPAN_OPENERS = frozenset({"start_as_current_span", "start_span"})

# Confirmed against the scan of the current tree (see the sanity test below).
ALLOWED_LABELS = frozenset(
    {"stage", "outcome", "role", "status", "entity_type", "error_type", "mode", "model", "revision", "dim"}
)

# Starts from the allow-list pinned by tests/knowledge/search/test_filtered_hnsw.py::ALLOWED_SPAN_KEYS
# (copied, not imported). Every current call site was read and uses only these keys.
ALLOWED_SPAN_KEYS = frozenset(
    {
        "search.k",
        "search.result_count",
        "search.mode",
        "search.fallback",
        "search.role",
        "search.outcome",
        "error.type",
        # The assistant's one `assistant.chat` span per stream (Phase 10, 10-06, OD-10-7): fixed labels,
        # counts, token counts and a duration only; never the question, history, chunks or answer.
        "assistant.role",
        "assistant.kind",
        "assistant.reason",
        "assistant.code",
        "assistant.retrieved",
        "assistant.included",
        "assistant.released",
        "assistant.dropped",
        "assistant.blocked",
        "assistant.cited",
        "assistant.input_tokens",
        "assistant.output_tokens",
        "assistant.duration_ms",
    }
)

LABEL_DENY_PARTS = frozenset(
    {
        "id", "ids", "query", "text", "email", "user", "document", "chunk",
        "provider", "clinic", "patient", "name",
    }
)  # fmt: skip
SPAN_KEY_DENY_PARTS = frozenset(
    {
        "id", "ids", "query", "text", "content", "body", "email", "name", "title", "patient",
        "phone", "user", "provider", "clinic", "document", "chunk",
    }
)  # fmt: skip
SPAN_NAME_PATTERN = re.compile(r"^[a-z0-9_.]+$")


@dataclass(frozen=True)
class MetricDeclaration:
    path: str
    line: int
    kind: str
    name: str
    labels: tuple[str, ...]
    problem: str | None = None


@dataclass(frozen=True)
class SpanUse:
    path: str
    line: int
    category: str  # "name" or "attribute"
    value: str | None  # the literal, or None when it is not a literal
    where: str  # a short description for failure messages


def _python_files() -> Iterator[Path]:
    for tree in SCANNED_TREES:
        yield from sorted(tree.rglob("*.py"))


def _called_name(call: ast.Call) -> str | None:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _literal_strings(node: ast.AST) -> tuple[str, ...] | None:
    if isinstance(node, (ast.List, ast.Tuple)) and all(
        isinstance(item, ast.Constant) and isinstance(item.value, str) for item in node.elts
    ):
        return tuple(item.value for item in node.elts)  # type: ignore[attr-defined]
    return None


def scan_metric_declarations(source: str, path: str) -> list[MetricDeclaration]:
    found: list[MetricDeclaration] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        kind = _called_name(node)
        if kind not in METRIC_CLASSES:
            continue
        if not node.args or not (
            isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)
        ):
            continue  # collections.Counter(iterable) and friends are not declarations
        labels_node: ast.AST | None = node.args[2] if len(node.args) >= 3 else None
        for keyword in node.keywords:
            if keyword.arg == "labelnames":
                labels_node = keyword.value
        if labels_node is None:
            labels: tuple[str, ...] = ()
            problem = None
        else:
            literal = _literal_strings(labels_node)
            labels = literal or ()
            problem = None if literal is not None else "labels are not a literal list of strings"
        found.append(
            MetricDeclaration(path, node.lineno, str(kind), str(node.args[0].value), labels, problem)
        )
    return found


def _span_wrappers(tree: ast.AST) -> set[str]:
    """Names of local functions that pass one of their own parameters to a span opener."""
    wrappers: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        params = {arg.arg for arg in node.args.args + node.args.kwonlyargs}
        for inner in ast.walk(node):
            if (
                isinstance(inner, ast.Call)
                and _called_name(inner) in SPAN_OPENERS
                and inner.args
                and isinstance(inner.args[0], ast.Name)
                and inner.args[0].id in params
            ):
                wrappers.add(node.name)
    return wrappers


def _wrapper_inner_calls(tree: ast.AST, wrappers: set[str]) -> set[int]:
    """`id()` of the opener calls inside wrappers that forward a parameter (not a span name)."""
    skipped: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in wrappers:
            params = {arg.arg for arg in node.args.args + node.args.kwonlyargs}
            for inner in ast.walk(node):
                if (
                    isinstance(inner, ast.Call)
                    and _called_name(inner) in SPAN_OPENERS
                    and inner.args
                    and isinstance(inner.args[0], ast.Name)
                    and inner.args[0].id in params
                ):
                    skipped.add(id(inner))
    return skipped


def _string_or_none(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def scan_span_uses(source: str, path: str) -> list[SpanUse]:
    tree = ast.parse(source)
    wrappers = _span_wrappers(tree)
    skipped = _wrapper_inner_calls(tree, wrappers)
    uses: list[SpanUse] = []

    def attribute_keys(node: ast.AST, line: int, where: str) -> None:
        if isinstance(node, ast.Dict):
            for key in node.keys:
                uses.append(SpanUse(path, getattr(key, "lineno", line), "attribute", _string_or_none(key), where))
        else:
            uses.append(SpanUse(path, line, "attribute", None, where + " (attributes are not a dict literal)"))

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        called = _called_name(node)
        if (called in SPAN_OPENERS and id(node) not in skipped) or called in wrappers:
            first = node.args[0] if node.args else None
            uses.append(SpanUse(path, node.lineno, "name", _string_or_none(first), f"{called}()"))
        if called in SPAN_OPENERS:
            for keyword in node.keywords:
                if keyword.arg == "attributes":
                    attribute_keys(keyword.value, node.lineno, f"{called}(attributes=)")
        if called == "set_attribute":
            first = node.args[0] if node.args else None
            uses.append(SpanUse(path, node.lineno, "attribute", _string_or_none(first), "set_attribute()"))
        if called == "set_attributes" and node.args:
            attribute_keys(node.args[0], node.lineno, "set_attributes()")
    return uses


def _scan_tree_metrics() -> list[MetricDeclaration]:
    declarations: list[MetricDeclaration] = []
    for file in _python_files():
        declarations += scan_metric_declarations(file.read_text("utf-8"), str(file.relative_to(REPO_ROOT)))
    return declarations


def _scan_tree_spans() -> list[SpanUse]:
    uses: list[SpanUse] = []
    for file in _python_files():
        uses += scan_span_uses(file.read_text("utf-8"), str(file.relative_to(REPO_ROOT)))
    return uses


def _parts(name: str) -> set[str]:
    return set(re.split(r"[._]", name.lower()))


# --- the scanner finds what is there ---------------------------------------------------------------


def test_the_label_scanner_finds_the_known_declarations() -> None:
    by_name = {d.name: d for d in _scan_tree_metrics()}
    assert by_name["knowledge_search_stage_seconds"].labels == ("stage", "outcome")
    assert by_name["embedder_embed_seconds"].labels == ("mode",)
    assert by_name["knowledge_search_requests_total"].labels == ("outcome", "role")
    assert len(by_name) >= 15, sorted(by_name)  # 5 search + 6 sync/ingest + 7 more, not a handful


def test_the_span_scanner_finds_the_known_span_names_and_keys() -> None:
    uses = _scan_tree_spans()
    names = {u.value for u in uses if u.category == "name"}
    assert {"knowledge.search", "knowledge.search.embed", "knowledge.search.db"} <= names
    keys = {u.value for u in uses if u.category == "attribute"}
    assert {"search.k", "search.result_count", "search.mode", "search.fallback", "search.role"} <= keys
    assert "error.type" in keys


# --- metric labels ---------------------------------------------------------------------------------


def test_knowledge_and_embedder_metric_labels_are_from_a_bounded_allow_list() -> None:
    for declaration in _scan_tree_metrics():
        assert declaration.problem is None, (declaration.path, declaration.name, declaration.problem)
        for label in declaration.labels:
            assert label in ALLOWED_LABELS, (declaration.path, declaration.name, label)


def test_no_label_name_looks_like_an_id_or_free_text() -> None:
    for declaration in _scan_tree_metrics():
        for label in declaration.labels:
            assert not (_parts(label) & LABEL_DENY_PARTS), (declaration.path, declaration.name, label)


# --- span names and attributes ---------------------------------------------------------------------


def test_span_attribute_keys_are_literal_and_allow_listed() -> None:
    for use in _scan_tree_spans():
        if use.category != "attribute":
            continue
        assert use.value is not None, (use.path, use.line, f"non-literal attribute key in {use.where}")
        assert use.value in ALLOWED_SPAN_KEYS, (use.path, use.line, use.value)


def test_no_span_attribute_key_looks_like_text_or_an_entity_id() -> None:
    for use in _scan_tree_spans():
        if use.category == "attribute" and use.value is not None:
            assert not (_parts(use.value) & SPAN_KEY_DENY_PARTS), (use.path, use.line, use.value)


def test_span_names_are_static_literals() -> None:
    for use in _scan_tree_spans():
        if use.category != "name":
            continue
        assert use.value is not None, (use.path, use.line, f"span name in {use.where} is not a string literal")
        assert SPAN_NAME_PATTERN.match(use.value), (use.path, use.line, use.value)


# --- the checks themselves can fail (so a green run means something) ------------------------------


def test_the_scanner_flags_a_bad_label_and_a_free_text_label() -> None:
    source = (
        "from prometheus_client import Counter, Histogram\n"
        'A = Counter("a_total", "h", ["document_id"])\n'
        'B = Histogram("b_seconds", "h", labelnames=["query_text"], buckets=(1,))\n'
        'C = Counter("c_total", "h", labelnames=LABELS)\n'
    )
    found = {d.name: d for d in scan_metric_declarations(source, "x.py")}
    assert found["a_total"].labels == ("document_id",)
    assert "document_id" not in ALLOWED_LABELS
    assert _parts("document_id") & LABEL_DENY_PARTS
    assert _parts("query_text") & LABEL_DENY_PARTS
    assert found["c_total"].problem is not None


def test_the_scanner_flags_non_literal_names_and_keys_but_accepts_a_forwarding_wrapper() -> None:
    bad = (
        "def f(tracer, query, name):\n"
        "    with tracer.start_as_current_span(f'search {query}') as span:\n"
        "        span.set_attribute(name, 1)\n"
        "        span.set_attribute('search.query', query)\n"
        "        span.set_attributes({'chunk_text': query})\n"
    )
    uses = scan_span_uses(bad, "x.py")
    names = [u for u in uses if u.category == "name"]
    keys = [u for u in uses if u.category == "attribute"]
    assert [u.value for u in names] == [None]
    assert [u.value for u in keys] == [None, "search.query", "chunk_text"]
    assert _parts("search.query") & SPAN_KEY_DENY_PARTS
    assert _parts("chunk_text") & SPAN_KEY_DENY_PARTS

    wrapper = (
        "class S:\n"
        "    def _span(self, name):\n"
        "        return self._tracer.start_as_current_span(name)\n"
        "    def run(self, q):\n"
        "        with self._span('knowledge.x'):\n"
        "            pass\n"
        "        with self._span(q):\n"
        "            pass\n"
    )
    wrapped = [u for u in scan_span_uses(wrapper, "x.py") if u.category == "name"]
    assert [u.value for u in wrapped] == ["knowledge.x", None]


@pytest.mark.parametrize("name", ["knowledge.search", "knowledge.search.embed", "run_task.1"])
def test_the_span_name_pattern_accepts_static_names(name: str) -> None:
    assert SPAN_NAME_PATTERN.match(name)


@pytest.mark.parametrize("name", ["Search 12", "knowledge/search", "a-b", ""])
def test_the_span_name_pattern_rejects_names_that_could_carry_data(name: str) -> None:
    assert not SPAN_NAME_PATTERN.match(name)
