"""Static pins for the assistant container, its image and the provider key (Phase 10, plan 10-05).

No Docker is started: the Compose file is loaded with yaml.safe_load (merge keys and aliases
resolved, so the environment checked here is the one Compose would pass) and the Dockerfile and
`.env.example` are read as text. Pins: the isolation of the container (C-1, ASST-03: its own
image, a memory cap with equal swap, no published port, no secret, no `command`, a small pool
inside the derived Postgres budget, nothing depends on it, it never waits for the embedder), the
single path of the provider key into it (T-10-26), and the shape of its image (T-10-SC, T-10-27).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.libs.test_postgres_registry import gunicorn_workers_for, pool_connections_for

REPO_ROOT = Path(__file__).resolve().parents[3]
COMPOSE_FILE = REPO_ROOT / "infra" / "docker-compose.yml"
DOCKERFILE = REPO_ROOT / "services" / "knowledge" / "Dockerfile.assistant"
ENV_EXAMPLES = (REPO_ROOT / ".env.example", REPO_ROOT / "infra" / ".env.example")
KEY_NAME = "ANTHROPIC_API_KEY"
# Assembled at run time so this file itself holds no key-shaped literal.
KEY_SHAPED = re.compile("s" + r"k-[A-Za-z0-9_-]{16,}")


@pytest.fixture(scope="module")
def compose() -> dict[str, Any]:
    loaded = yaml.safe_load(COMPOSE_FILE.read_text())
    assert "assistant" in loaded["services"], "no assistant service: every pin below would pass vacuously"
    return loaded


@pytest.fixture(scope="module")
def assistant(compose: dict[str, Any]) -> dict[str, Any]:
    return compose["services"]["assistant"]


@pytest.fixture(scope="module")
def dockerfile_text() -> str:
    text = DOCKERFILE.read_text()
    assert text.strip(), "the assistant Dockerfile is empty"
    return text


def _instructions(text: str) -> list[str]:
    """Dockerfile instructions with continuation lines joined and comments dropped."""
    joined = re.sub(r"\\\n", " ", text)
    return [line.strip() for line in joined.splitlines() if line.strip() and not line.lstrip().startswith("#")]


def _env_values(service: dict[str, Any]) -> dict[str, str]:
    env = service.get("environment") or {}
    if isinstance(env, list):
        return {key: value for key, _, value in (item.partition("=") for item in env)}
    return {str(key): str(value) for key, value in env.items()}


# --- the container -----------------------------------------------------------------------


def test_the_assistant_builds_its_own_dockerfile_from_the_repository_root(assistant: dict[str, Any]) -> None:
    assert assistant["build"] == {"context": "..", "dockerfile": "services/knowledge/Dockerfile.assistant"}
    assert (COMPOSE_FILE.parent / assistant["build"]["context"] / assistant["build"]["dockerfile"]).resolve().is_file()


def test_the_memory_cap_has_no_extra_swap_and_the_container_restarts(assistant: dict[str, Any]) -> None:
    assert assistant["mem_limit"], "every container gets a mem_limit (D-08)"
    assert assistant["memswap_limit"] == assistant["mem_limit"], "swap must not extend the cap"
    assert assistant["restart"] == "unless-stopped"


def test_it_publishes_no_port_mounts_no_secret_and_overrides_no_command(assistant: dict[str, Any]) -> None:
    assert "ports" not in assistant
    assert "secrets" not in assistant, "no client secret and no signing material (T-10-27)"
    assert "command" not in assistant, "the image's default gunicorn command runs"
    assert "volumes" not in assistant, "no mounts at all, the Docker socket included"


def test_it_sets_no_worker_count_or_multiprocess_directory(assistant: dict[str, Any]) -> None:
    assert not {"WEB_CONCURRENCY", "GUNICORN_WORKERS", "PROMETHEUS_MULTIPROC_DIR"} & set(_env_values(assistant))


def test_the_pool_is_two_plus_one_and_costs_three_connections(
    assistant: dict[str, Any], dockerfile_text: str
) -> None:
    env = _env_values(assistant)
    assert (env["DB_POOL_SIZE"], env["DB_MAX_OVERFLOW"]) == ("2", "1")
    assert gunicorn_workers_for(assistant, dockerfile_text) == 1, "in-process caps need exactly one worker"
    assert gunicorn_workers_for(assistant, dockerfile_text) * pool_connections_for("assistant", assistant) == 3


def test_it_uses_the_knowledge_database_role_and_the_embedder(
    assistant: dict[str, Any], compose: dict[str, Any]
) -> None:
    env = _env_values(assistant)
    knowledge_env = _env_values(compose["services"]["knowledge"])
    assert env["KNOWLEDGE_DATABASE_URL"] == knowledge_env["KNOWLEDGE_DATABASE_URL"]
    assert env["KNOWLEDGE_DATABASE_URL"].startswith("postgresql+asyncpg://knowledge_svc:")
    assert env["KNOWLEDGE_DATABASE_URL"].endswith("@postgres:5432/knowledge_db")
    assert env["KNOWLEDGE_EMBEDDER_URL"] == "http://embedder:8000"


def test_it_waits_for_the_stores_and_the_knowledge_api_never_for_the_embedder(assistant: dict[str, Any]) -> None:
    assert assistant["depends_on"] == {
        "db-init": {"condition": "service_completed_successfully"},
        "postgres": {"condition": "service_healthy"},
        "redis": {"condition": "service_healthy"},
        "knowledge": {"condition": "service_healthy"},
    }
    assert "embedder" not in assistant["depends_on"]


def test_it_has_the_shared_python_healthcheck(assistant: dict[str, Any], compose: dict[str, Any]) -> None:
    assert assistant["healthcheck"] == compose["services"]["knowledge"]["healthcheck"]


# --- isolation (C-1, T-10-30) ------------------------------------------------------------


def test_no_service_depends_on_the_assistant(compose: dict[str, Any]) -> None:
    dependents = [
        name for name, service in compose["services"].items() if "assistant" in (service.get("depends_on") or {})
    ]
    assert dependents == []
    assert "assistant" not in compose["services"]["gateway"]["depends_on"], "the gateway never waits for it"


def test_the_environment_names_no_patient_setting(assistant: dict[str, Any]) -> None:
    offenders = [
        (key, value)
        for key, value in _env_values(assistant).items()
        if "patient" in key.lower() or "patient" in value.lower()
    ]
    assert offenders == []


def test_the_assistant_does_not_hold_the_knowledge_client_secret(compose: dict[str, Any]) -> None:
    mounted = {
        name
        for name, service in compose["services"].items()
        for entry in (service.get("secrets") or [])
        if (entry.get("source") if isinstance(entry, dict) else entry) == "knowledge_client_secret"
    }
    assert mounted, "the secret scan found no holder: it would pass vacuously"
    assert "assistant" not in mounted
    assert "KNOWLEDGE_CLIENT_SECRET_PATH" not in _env_values(compose["services"]["assistant"])


# --- the provider key (LD-1, T-10-26) ----------------------------------------------------


def test_only_the_assistant_service_has_the_provider_key(compose: dict[str, Any]) -> None:
    holders = [name for name, service in compose["services"].items() if KEY_NAME in _env_values(service)]
    assert holders == ["assistant"]
    for top_level, value in compose.items():
        if str(top_level).startswith("x-") and isinstance(value, dict):
            assert KEY_NAME not in value, f"{top_level}: the key must not be in a shared anchor"


def test_the_key_value_is_exactly_the_empty_default_interpolation(assistant: dict[str, Any]) -> None:
    assert _env_values(assistant)[KEY_NAME] == "${ANTHROPIC_API_KEY:-}"


def test_no_compose_value_is_key_shaped(compose: dict[str, Any]) -> None:
    text = COMPOSE_FILE.read_text()
    assert KEY_SHAPED.search(text) is None
    for name, service in compose["services"].items():
        for key, value in _env_values(service).items():
            assert KEY_SHAPED.search(value) is None, f"{name}.{key}"


def test_the_positive_control_the_key_pattern_matches_a_key_shaped_string() -> None:
    assert KEY_SHAPED.search("s" + "k-" + "a" * 20) is not None
    assert KEY_SHAPED.search("${ANTHROPIC_API_KEY:-}") is None


def test_env_example_has_the_key_name_empty_and_no_key_shaped_value() -> None:
    root = ENV_EXAMPLES[0].read_text()
    lines = [line for line in root.splitlines() if line.startswith(f"{KEY_NAME}=")]
    assert lines == [f"{KEY_NAME}="], "the example carries the name with an empty value"
    for path in ENV_EXAMPLES:
        if path.exists():
            assert KEY_SHAPED.search(path.read_text()) is None, str(path)


def test_no_compose_or_example_key_is_a_tracing_key(compose: dict[str, Any]) -> None:
    keys = [key for service in compose["services"].values() for key in _env_values(service)]
    for path in ENV_EXAMPLES:
        if path.exists():
            keys.extend(
                line.split("=", 1)[0].strip()
                for line in path.read_text().splitlines()
                if "=" in line and not line.lstrip().startswith("#")
            )
    assert keys, "no keys parsed"
    assert [key for key in keys if key.startswith(("LANGSMITH_", "LANGCHAIN_"))] == []


# --- the image (T-10-SC, T-10-27) --------------------------------------------------------


def test_the_image_has_exactly_one_pip_install_with_the_three_extras(dockerfile_text: str) -> None:
    installs = [line for line in _instructions(dockerfile_text) if "pip install" in line]
    assert installs == ['RUN pip install --no-cache-dir ".[knowledge,retriever,assistant]"']


def test_the_image_runs_as_a_non_root_user_last(dockerfile_text: str) -> None:
    users = [line.split(None, 1)[1] for line in _instructions(dockerfile_text) if line.startswith("USER ")]
    assert users and users[-1] not in {"root", "0"}, users


def test_the_default_command_runs_the_assistant_app_with_one_worker_and_no_migration(dockerfile_text: str) -> None:
    commands = [line for line in _instructions(dockerfile_text) if line.startswith("CMD ")]
    assert len(commands) == 1, commands
    cmd = commands[0]
    assert "services.knowledge.assistant.app:app" in cmd
    assert "-w ${WEB_CONCURRENCY:-1}" in cmd
    assert "exec gunicorn" in cmd and "python:libs.observability.gunicorn_conf" in cmd
    assert "export PROMETHEUS_MULTIPROC_DIR=/tmp/prometheus-multiproc" in cmd
    assert "alembic" not in cmd and "upgrade head" not in cmd


def test_the_image_copies_only_the_four_sources(dockerfile_text: str) -> None:
    sources: list[str] = []
    for line in _instructions(dockerfile_text):
        if line.startswith("COPY "):
            parts = line.split()[1:]
            sources.extend(parts[:-1])  # the last token is the destination
    assert sources == ["pyproject.toml", "README.md", "libs", "services/__init__.py", "services/knowledge"]


def test_the_image_takes_no_secret_through_build_arguments_or_environment(dockerfile_text: str) -> None:
    lowered = "\n".join(_instructions(dockerfile_text)).lower()
    assert not [line for line in lowered.splitlines() if line.startswith(("arg ", "env "))]
    assert "anthropic_api_key" not in lowered
    assert KEY_SHAPED.search(dockerfile_text) is None
