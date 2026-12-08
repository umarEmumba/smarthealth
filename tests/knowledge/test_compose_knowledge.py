"""Static pins for the knowledge block of infra/docker-compose.yml (plan 04-08).

No Docker needed: the Compose file is loaded with yaml.safe_load, which resolves the
merge keys and aliases, so the environment checked here is the one Compose would pass.
Pins: the memory cap (D-08), no published port, the explicit startup gate that never
waits for the embedder (research Pitfall 12), the 3 + 2 pool (D-11), no Patient setting
(D-16), and the client secret mounted only where it belongs (T-04-33).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSE_FILE = REPO_ROOT / "infra" / "docker-compose.yml"


@pytest.fixture(scope="module")
def compose() -> dict[str, Any]:
    return yaml.safe_load(COMPOSE_FILE.read_text())


@pytest.fixture(scope="module")
def knowledge(compose: dict[str, Any]) -> dict[str, Any]:
    return compose["services"]["knowledge"]


def test_knowledge_has_a_memory_limit_and_no_extra_swap(knowledge: dict[str, Any]) -> None:
    assert knowledge["mem_limit"], "every new container gets a mem_limit (D-08)"
    assert knowledge["memswap_limit"] == knowledge["mem_limit"], "swap must not extend the cap"


def test_knowledge_publishes_no_port(knowledge: dict[str, Any]) -> None:
    assert "ports" not in knowledge, "reached only through the gateway at /api/knowledge"


def test_knowledge_waits_only_for_its_own_stores_never_for_the_embedder(knowledge: dict[str, Any]) -> None:
    assert set(knowledge["depends_on"]) == {"db-init", "postgres", "redis"}
    assert knowledge["depends_on"]["db-init"]["condition"] == "service_completed_successfully"
    assert knowledge["depends_on"]["postgres"]["condition"] == "service_healthy"
    assert knowledge["depends_on"]["redis"]["condition"] == "service_healthy"


def test_knowledge_pool_is_three_plus_two(knowledge: dict[str, Any]) -> None:
    env = knowledge["environment"]
    assert env["DB_POOL_SIZE"] == "3"
    assert env["DB_MAX_OVERFLOW"] == "2"


def test_knowledge_names_its_own_database_embedder_and_secret_path(knowledge: dict[str, Any]) -> None:
    env = knowledge["environment"]
    assert env["KNOWLEDGE_DATABASE_URL"].startswith("postgresql+asyncpg://knowledge_svc:")
    assert env["KNOWLEDGE_DATABASE_URL"].endswith("@postgres:5432/knowledge_db")
    assert env["KNOWLEDGE_EMBEDDER_URL"] == "http://embedder:8000"
    assert env["KNOWLEDGE_CLIENT_SECRET_PATH"] == "/run/secrets/knowledge.secret"


def test_knowledge_sets_no_worker_count_or_multiprocess_directory(knowledge: dict[str, Any]) -> None:
    env = knowledge["environment"]
    assert not {"WEB_CONCURRENCY", "PROMETHEUS_MULTIPROC_DIR", "GUNICORN_WORKERS"} & set(env)


def test_knowledge_environment_names_no_patient_setting(knowledge: dict[str, Any]) -> None:
    """D-16: no key or value of the resolved environment mentions the Patient service."""
    offenders = [
        (key, value)
        for key, value in knowledge["environment"].items()
        if "patient" in str(key).lower() or "patient" in str(value).lower()
    ]
    assert offenders == []


def test_knowledge_secret_is_mounted_under_the_name_the_settings_expect(knowledge: dict[str, Any]) -> None:
    assert {"source": "knowledge_client_secret", "target": "knowledge.secret"} in knowledge["secrets"]


def test_only_identity_and_knowledge_mount_the_knowledge_secret(compose: dict[str, Any]) -> None:
    mounted = {
        name
        for name, service in compose["services"].items()
        for entry in (service.get("secrets") or [])
        if (entry.get("source") if isinstance(entry, dict) else entry) == "knowledge_client_secret"
    }
    assert mounted == {"identity", "knowledge"}
    assert compose["secrets"]["knowledge_client_secret"]["file"].endswith("service-clients/knowledge.secret")


def test_the_gateway_waits_for_knowledge_like_every_routed_service(compose: dict[str, Any]) -> None:
    assert compose["services"]["gateway"]["depends_on"]["knowledge"]["condition"] == "service_healthy"
