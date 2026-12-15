"""The LangChain retriever adapter over the scoped search (Phase 6, 06-07; RET-07, OD-4).

The adapter is a mapping over `SearchService`: for the same principal, clinic and query it must
return exactly the chunks, order and scores the HTTP route returns. The safety tests pin what
keeps it from becoming a leak: tracing refused, async-only, bounds errors that do not carry the
query, no vectors, and no LangChain in the API process.
"""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from libs.auth.roles import Role
from services.knowledge.config import settings
from services.knowledge.retriever import (
    METADATA_KEYS,
    TRACING_ENV_VARS,
    ScopedKnowledgeRetriever,
    TracingEnabledError,
    assert_tracing_off,
    build_retriever,
)
from services.knowledge.scope import Principal, ScopeDenied
from tests.knowledge.search.conftest import SeededSearch, token_for

REPO_ROOT = Path(__file__).resolve().parents[3]
KNOWLEDGE_DIR = REPO_ROOT / "services" / "knowledge"


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _clear_tracing(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in TRACING_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


# (role, token clinic: "A"/"B"/None, requested clinic: "A"/None, seed row whose text is the query)
CASES = [
    pytest.param("patient", "A", None, "public_a", id="patient-at-A"),
    pytest.param("front_desk", "B", None, "staff_b", id="front_desk-at-B"),
    pytest.param("provider", None, None, "staff_network", id="provider-unbound"),
    pytest.param("admin", None, "A", "admin_a", id="admin-requesting-A"),
    pytest.param("admin", None, None, "public_network", id="admin-unscoped"),
]


@pytest.mark.integration
@pytest.mark.parametrize(("role", "token_clinic", "requested", "row_key"), CASES)
async def test_retriever_returns_the_same_results_as_the_api(
    client: AsyncClient,
    search_app: SeededSearch,
    monkeypatch: pytest.MonkeyPatch,
    role: str,
    token_clinic: str | None,
    requested: str | None,
    row_key: str,
) -> None:
    _clear_tracing(monkeypatch)
    clinics = {"A": search_app.clinic_a, "B": search_app.clinic_b, None: None}
    token_clinic_id = clinics[token_clinic]
    requested_id = clinics[requested]
    query = search_app.rows[row_key].text
    body: dict[str, Any] = {"query": query, "k": 5}
    if requested_id is not None:
        body["clinic_id"] = str(requested_id)

    resp = await client.post(
        "/api/knowledge/search", json=body, headers=_bearer(token_for(role, token_clinic_id))
    )
    assert resp.status_code == 200, resp.text
    api = resp.json()
    assert api["results"], "the case must return something or the comparison is vacuous"

    retriever = build_retriever(
        Principal(role=Role(role), clinic_id=str(token_clinic_id) if token_clinic_id else None),
        k=5,
        clinic_id=requested_id,
        service=search_app.service,
    )
    documents = await retriever.ainvoke(query)

    assert [(d.metadata["document_id"], d.metadata["ordinal"]) for d in documents] == [
        (hit["citation"]["document_id"], hit["ordinal"]) for hit in api["results"]
    ]
    for document, hit in zip(documents, api["results"], strict=True):
        assert abs(document.metadata["score"] - hit["score"]) < 1e-9
        assert set(document.metadata) == METADATA_KEYS
        assert document.page_content == hit["text"]
        assert document.metadata["abstain"] is api["abstain"]
        assert document.metadata["title"] == hit["citation"]["title"]
        assert document.metadata["page"] == hit["citation"]["page"]
        assert document.metadata["section"] == hit["citation"]["section"]
        assert document.id == f"{hit['citation']['document_id']}:{hit['ordinal']}"


@pytest.mark.integration
async def test_the_top_hit_is_the_seeded_chunk(
    search_app: SeededSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_tracing(monkeypatch)
    target = search_app.rows["public_a"]
    retriever = build_retriever(
        Principal(role=Role.ADMIN, clinic_id=None), k=3, service=search_app.service
    )

    documents = await retriever.ainvoke(target.text)

    assert isinstance(retriever, ScopedKnowledgeRetriever)
    assert documents[0].page_content == target.text
    assert documents[0].metadata["document_id"] == target.document_id
    assert documents[0].metadata["score"] > 0.99


# --- adapter safety (Task 2) ---------------------------------------------------------------------


def _admin_retriever(search_app: SeededSearch) -> ScopedKnowledgeRetriever:
    return build_retriever(Principal(role=Role.ADMIN, clinic_id=None), service=search_app.service)


@pytest.mark.integration
async def test_tracing_enabled_at_construction_is_refused(
    search_app: SeededSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_tracing(monkeypatch)
    monkeypatch.setenv("LANGSMITH_TRACING", "true")

    with pytest.raises(TracingEnabledError):
        _admin_retriever(search_app)


@pytest.mark.integration
async def test_tracing_enabled_after_construction_stops_ainvoke_before_the_embedder(
    search_app: SeededSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_tracing(monkeypatch)
    retriever = _admin_retriever(search_app)
    calls_before = search_app.embedder.calls
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "true")

    with pytest.raises(TracingEnabledError):
        await retriever.ainvoke(search_app.rows["public_a"].text)

    assert search_app.embedder.calls == calls_before


@pytest.mark.parametrize("name", TRACING_ENV_VARS)
@pytest.mark.parametrize("value", ["1", "true", "TRUE", "Yes", "on"])
def test_every_tracing_variable_and_truthy_spelling_is_refused(name: str, value: str) -> None:
    with pytest.raises(TracingEnabledError):
        assert_tracing_off({name: value})


@pytest.mark.parametrize("value", ["", "0", "false", "no", "off"])
def test_falsy_tracing_values_are_allowed(value: str) -> None:
    assert_tracing_off({name: value for name in TRACING_ENV_VARS})


@pytest.mark.integration
async def test_sync_invoke_is_not_supported(
    search_app: SeededSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_tracing(monkeypatch)
    retriever = _admin_retriever(search_app)

    with pytest.raises(NotImplementedError, match="ScopedKnowledgeRetriever is async-only; use ainvoke"):
        retriever.invoke("anything")

    assert search_app.embedder.calls == 0


@pytest.mark.integration
async def test_bounds_violation_is_a_fixed_error_without_the_query(
    search_app: SeededSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_tracing(monkeypatch)
    retriever = _admin_retriever(search_app)
    query = "q" * (settings.search_query_max_chars + 1)

    with pytest.raises(ValueError) as caught:
        await retriever.ainvoke(query)

    assert str(caught.value) == "query rejected by search bounds"
    assert query[:20] not in str(caught.value)
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert search_app.embedder.calls == 0


@pytest.mark.integration
async def test_foreign_clinic_is_denied_before_the_embedder(
    search_app: SeededSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_tracing(monkeypatch)
    retriever = build_retriever(
        Principal(role=Role.FRONT_DESK, clinic_id=str(search_app.clinic_a)),
        clinic_id=search_app.clinic_b,
        service=search_app.service,
    )

    with pytest.raises(ScopeDenied):
        await retriever.ainvoke(search_app.rows["public_b"].text)

    assert search_app.embedder.calls == 0


@pytest.mark.integration
async def test_no_document_metadata_carries_a_vector(
    search_app: SeededSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_tracing(monkeypatch)
    documents = await _admin_retriever(search_app).ainvoke(search_app.rows["public_a"].text)

    assert documents
    for document in documents:
        assert set(document.metadata) == METADATA_KEYS
        assert not any(isinstance(value, (list, tuple, dict)) for value in document.metadata.values())


def test_the_knowledge_api_process_never_imports_langchain() -> None:
    probe = (
        "import sys\n"
        "import services.knowledge.app\n"
        "import services.knowledge.search.service\n"
        "import services.knowledge.api.search\n"
        "roots = ('langchain_core', 'langgraph', 'anthropic')\n"
        "bad = sorted(m for m in sys.modules if any(m == r or m.startswith(r + '.') for r in roots))\n"
        "print('\\n'.join(bad))\n"
        "sys.exit(1 if bad else 0)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env={**_clean_env(), "OTEL_SDK_DISABLED": "true"},
    )

    assert result.returncode == 0, f"an AI library (langchain_core, langgraph or anthropic) was imported:\n{result.stdout}\n{result.stderr[-500:]}"


def _clean_env() -> dict[str, str]:
    return {key: value for key, value in os.environ.items() if key not in TRACING_ENV_VARS}


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            found.add(node.module)
    return found


def test_retriever_imports_only_the_allowed_langchain_modules() -> None:
    langchain = {m for m in _imports(KNOWLEDGE_DIR / "retriever.py") if m.split(".")[0].startswith("lang")}

    assert langchain <= {
        "langchain_core.retrievers",
        "langchain_core.documents",
        "langchain_core.callbacks",
    }
    assert langchain, "the adapter must actually import BaseRetriever"


ASSISTANT_DIR = KNOWLEDGE_DIR / "assistant"


def test_no_other_knowledge_module_imports_langchain() -> None:
    # retriever.py is checked by the test above; the assistant package (Phase 10) is checked by
    # the stricter per-file allowlist below. Every other knowledge module imports no AI library.
    offenders = [
        str(path.relative_to(REPO_ROOT))
        for path in sorted(KNOWLEDGE_DIR.rglob("*.py"))
        if path.name != "retriever.py"
        and ASSISTANT_DIR not in path.parents
        and any(m.split(".")[0].startswith("lang") for m in _imports(path))
    ]

    assert offenders == []


AI_ROOTS = ("langgraph", "langchain_core", "anthropic")

# Per-file allowlist of AI-library modules the assistant package may import (10-01, T-10-05).
# Any file not listed may import none of them.
ASSISTANT_ALLOWED: dict[str, set[str]] = {
    "graph.py": {"langgraph.graph", "langgraph.config", "langchain_core.documents"},
    "providers_anthropic.py": {"anthropic"},
    # The communication-draft graph (11-03) is the second langgraph importer; it takes no langchain_core.
    "comm_graph.py": {"langgraph.graph", "langgraph.config"},
}


def _ai_violations(imports: set[str], allowed: set[str]) -> list[str]:
    return sorted(m for m in imports if m.split(".")[0] in AI_ROOTS and m not in allowed)


def test_assistant_package_imports_only_the_allowed_ai_modules() -> None:
    # A file that does not exist yet is not an error: later plans add providers_anthropic.py.
    offenders = {
        str(path.relative_to(REPO_ROOT)): violations
        for path in sorted(ASSISTANT_DIR.rglob("*.py"))
        if (violations := _ai_violations(_imports(path), ASSISTANT_ALLOWED.get(path.name, set())))
    }

    assert offenders == {}


def test_the_assistant_scanner_flags_a_violating_snippet(tmp_path: Path) -> None:
    # Positive control: the scan is not vacuous.
    snippet = tmp_path / "config.py"
    snippet.write_text("import anthropic\nfrom langgraph.prebuilt import create_react_agent\nimport json\n")

    assert _ai_violations(_imports(snippet), set()) == ["anthropic", "langgraph.prebuilt"]
    assert _ai_violations(_imports(snippet), {"anthropic"}) == ["langgraph.prebuilt"]
