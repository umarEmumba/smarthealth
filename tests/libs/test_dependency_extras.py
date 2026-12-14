"""D-12 guard (plan 04-08): the Phase 4 packages live in optional extras only.

Static scans of pyproject.toml and the service Dockerfiles; no Docker, no install. The base
`dependencies` list must not contain the embedding stack, the two extras must be exactly the
pins approved at the 04-05 package-legitimacy gate, every pre-existing service image must still
install the bare project (so none of them grew), and the two new images install their own extra
and run as a non-root user (T-04-47, T-04-32).
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
PYPROJECT = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())

EXISTING_SERVICES = (
    "identity",
    "organization",
    "provider",
    "patient",
    "scheduling",
    "billing",
    "visit",
    "analytics",
    "gateway",
    "notification",
)
FORBIDDEN_IN_BASE = (
    "fastembed",
    "pgvector",
    "onnxruntime",
    "numpy",
    "pdfplumber",
    "semchunk",
    "tokenizers",
    "reportlab",
    "langchain-core",
    "langsmith",
    "langgraph",
    "anthropic",
)
TRACING_PREFIXES = ("LANGSMITH_", "LANGCHAIN_")


def _package_name(requirement: str) -> str:
    return re.split(r"[\[<>=!~; ]", requirement.strip(), maxsplit=1)[0].lower().replace("_", "-")


def _install_lines(service: str) -> list[str]:
    text = (REPO_ROOT / "services" / service / "Dockerfile").read_text()
    return [line.strip() for line in text.splitlines() if "pip install" in line]


def _user_lines(service: str) -> list[str]:
    text = (REPO_ROOT / "services" / service / "Dockerfile").read_text()
    return [line.split(None, 1)[1].strip() for line in text.splitlines() if line.startswith("USER ")]


def test_base_dependencies_contain_none_of_the_phase_4_packages() -> None:
    base = {_package_name(requirement) for requirement in PYPROJECT["project"]["dependencies"]}
    assert base, "no base dependencies parsed"
    assert [name for name in base if name in FORBIDDEN_IN_BASE] == []


def test_the_knowledge_extra_is_exactly_the_approved_pins() -> None:
    # pgvector approved at 04-05; pdfplumber, semchunk and tokenizers at the 05-01 gate (A10, A17).
    assert PYPROJECT["project"]["optional-dependencies"]["knowledge"] == [
        "pgvector==0.5.1",
        "pdfplumber==0.11.11",
        "semchunk==4.1.1",
        "tokenizers==0.23.3",
    ]


def test_the_corpus_extra_is_exactly_reportlab() -> None:
    assert PYPROJECT["project"]["optional-dependencies"]["corpus"] == ["reportlab==5.1.3"]


def test_no_dockerfile_installs_the_corpus_extra() -> None:
    # reportlab is host tooling for scripts/generate_corpus.py; no service image carries it.
    offenders = [
        str(path.relative_to(REPO_ROOT))
        for path in sorted((REPO_ROOT / "services").glob("*/Dockerfile"))
        for line in path.read_text().splitlines()
        if "pip install" in line and "corpus" in line
    ]
    assert offenders == []


def test_the_embedder_extra_is_exactly_the_approved_fastembed_pin() -> None:
    assert PYPROJECT["project"]["optional-dependencies"]["embedder"] == ["fastembed==0.9.1"]


@pytest.mark.parametrize("service", EXISTING_SERVICES)
def test_existing_service_images_install_the_bare_project(service: str) -> None:
    lines = _install_lines(service)
    assert len(lines) == 1, lines
    # `pip install --no-cache-dir .` : the project itself, no extra in brackets.
    assert re.fullmatch(r"(RUN )?pip install --no-cache-dir \.", lines[0]), lines[0]


def test_the_embedder_image_installs_its_own_extra() -> None:
    lines = _install_lines("embedder")
    assert len(lines) == 1, lines
    assert 'pip install --no-cache-dir ".[embedder]"' in lines[0]
    assert "[knowledge]" not in lines[0]


def test_the_knowledge_image_installs_its_own_extra() -> None:
    lines = _install_lines("knowledge")
    assert len(lines) == 1, lines
    assert lines[0] == 'RUN pip install --no-cache-dir ".[knowledge]"'


@pytest.mark.parametrize("service", ("embedder", "knowledge"))
def test_the_new_images_run_as_a_non_root_user(service: str) -> None:
    users = _user_lines(service)
    assert users, f"{service}: no USER line"
    assert users[-1] not in {"root", "0"}, users


def test_the_retriever_extra_is_exactly_the_approved_pin() -> None:
    # langchain-core approved at the 06-02 gate (OD-4); the only home of the dependency tree.
    assert PYPROJECT["project"]["optional-dependencies"]["retriever"] == ["langchain-core==1.9.4"]


ASSISTANT_DOCKERFILE = "services/knowledge/Dockerfile.assistant"


def _dockerfiles_installing(extra: str) -> list[str]:
    """Every `Dockerfile` or `Dockerfile.*` under services/ with a pip install line naming `extra`."""
    paths = sorted(
        path
        for path in (REPO_ROOT / "services").rglob("Dockerfile*")
        if path.name == "Dockerfile" or path.name.startswith("Dockerfile.")
    )
    assert paths, "no service Dockerfile found: the scan would pass vacuously"
    return [
        str(path.relative_to(REPO_ROOT))
        for path in paths
        for line in path.read_text().splitlines()
        if "pip install" in line and extra in line
    ]


def test_only_the_assistant_dockerfile_installs_the_retriever_extra() -> None:
    # The retriever adapter (RET-07) is installed by the assistant image (10-05) and by no other.
    assert _dockerfiles_installing("retriever") == [ASSISTANT_DOCKERFILE]


def test_the_assistant_extra_is_exactly_the_approved_pins() -> None:
    # langgraph and anthropic approved at the 10-01 gate (OD-10-8); the only home of the dependency trees.
    assert PYPROJECT["project"]["optional-dependencies"]["assistant"] == [
        "langgraph==1.2.24",
        "anthropic==1.17.0",
    ]


def test_only_the_assistant_dockerfile_installs_the_assistant_extra() -> None:
    # The AI libraries (langgraph, anthropic) live in the assistant image alone (10-05, OD-10-1).
    assert _dockerfiles_installing("assistant") == [ASSISTANT_DOCKERFILE]


def test_the_assistant_image_installs_three_extras_and_runs_as_non_root() -> None:
    text = (REPO_ROOT / ASSISTANT_DOCKERFILE).read_text()
    installs = [line.strip() for line in text.splitlines() if "pip install" in line and not line.startswith("#")]
    assert installs == ['RUN pip install --no-cache-dir ".[knowledge,retriever,assistant]"']
    users = [line.split(None, 1)[1].strip() for line in text.splitlines() if line.startswith("USER ")]
    assert users, "assistant image: no USER line"
    assert users[-1] not in {"root", "0"}, users


def _environment_keys(environment: object) -> list[str]:
    if isinstance(environment, dict):
        return [str(key) for key in environment]
    if isinstance(environment, list):
        return [str(item).split("=", 1)[0] for item in environment]
    return []


def test_compose_sets_no_langchain_tracing_variables() -> None:
    # LangSmith tracing stays off (OD-4, T-6-09): no LANGSMITH_ or LANGCHAIN_ key may be set.
    compose = yaml.safe_load((REPO_ROOT / "infra" / "docker-compose.yml").read_text())
    keys: list[str] = []
    for service in compose.get("services", {}).values():
        keys.extend(_environment_keys(service.get("environment")))
    for top_level, value in compose.items():
        if str(top_level).startswith("x-") and isinstance(value, dict):
            keys.extend(_environment_keys(value))
    for env_example in (REPO_ROOT / ".env.example", REPO_ROOT / "infra" / ".env.example"):
        if env_example.exists():
            keys.extend(
                line.split("=", 1)[0].strip()
                for line in env_example.read_text().splitlines()
                if "=" in line and not line.lstrip().startswith("#")
            )
    assert keys, "no environment keys parsed"
    assert [key for key in keys if key.startswith(TRACING_PREFIXES)] == []
