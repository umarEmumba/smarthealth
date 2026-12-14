"""Static pins for the knowledge blocks of infra/docker-compose.yml (plans 04-08, 05-08).

No Docker needed: the Compose file is loaded with yaml.safe_load, which resolves the
merge keys and aliases, so the environment checked here is the one Compose would pass.
Pins: the memory cap (D-08), no published port, the explicit startup gate that never
waits for the embedder (research Pitfall 12), the 3 + 2 pool (D-11), no Patient setting
(D-16), and the client secret mounted only where it belongs (T-04-33). Plan 05-08 adds the
`knowledge-worker` service (same image, command override): the shared pins are parametrised over
both services and the worker-only pins (command, startup gate, heartbeat, catalog scope and
staging timeout) follow. Plan 07-06 adds `knowledge-consumer` (the knowledge-index Kafka consumer):
least privilege (no client secret, no port, no Patient setting) and a 2 + 2 pool inside the
connection budget; its own pins are at the end of this module.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSE_FILE = REPO_ROOT / "infra" / "docker-compose.yml"


@pytest.fixture(scope="module")
def compose() -> dict[str, Any]:
    return yaml.safe_load(COMPOSE_FILE.read_text())


KNOWLEDGE_SERVICES = ("knowledge", "knowledge-worker")
# Every container on the knowledge image, for the pins that must hold for all of them (07-06).
ALL_KNOWLEDGE_IMAGE_SERVICES = (*KNOWLEDGE_SERVICES, "knowledge-consumer")


@pytest.fixture(scope="module")
def knowledge(compose: dict[str, Any]) -> dict[str, Any]:
    return compose["services"]["knowledge"]


@pytest.fixture(scope="module")
def worker(compose: dict[str, Any]) -> dict[str, Any]:
    return compose["services"]["knowledge-worker"]


@pytest.fixture(scope="module")
def consumer(compose: dict[str, Any]) -> dict[str, Any]:
    return compose["services"]["knowledge-consumer"]


@pytest.fixture(params=ALL_KNOWLEDGE_IMAGE_SERVICES)
def any_svc(request: pytest.FixtureRequest, compose: dict[str, Any]) -> dict[str, Any]:
    """Each service on the knowledge image in turn, the consumer included (07-06)."""
    return compose["services"][request.param]


@pytest.fixture(params=KNOWLEDGE_SERVICES)
def svc(request: pytest.FixtureRequest, compose: dict[str, Any]) -> dict[str, Any]:
    """Each knowledge service in turn, for the pins both share."""
    return compose["services"][request.param]


def test_knowledge_has_a_memory_limit_and_no_extra_swap(any_svc: dict[str, Any]) -> None:
    svc = any_svc
    assert svc["mem_limit"], "every new container gets a mem_limit (D-08)"
    assert svc["memswap_limit"] == svc["mem_limit"], "swap must not extend the cap"


def test_knowledge_publishes_no_port(any_svc: dict[str, Any]) -> None:
    svc = any_svc
    assert "ports" not in svc, "reached only through the gateway at /api/knowledge (the worker has no port)"


def test_knowledge_waits_only_for_its_own_stores_never_for_the_embedder(knowledge: dict[str, Any]) -> None:
    assert set(knowledge["depends_on"]) == {"db-init", "postgres", "redis"}
    assert knowledge["depends_on"]["db-init"]["condition"] == "service_completed_successfully"
    assert knowledge["depends_on"]["postgres"]["condition"] == "service_healthy"
    assert knowledge["depends_on"]["redis"]["condition"] == "service_healthy"


def test_knowledge_pool_is_three_plus_two(svc: dict[str, Any]) -> None:
    env = svc["environment"]
    assert env["DB_POOL_SIZE"] == "3"
    assert env["DB_MAX_OVERFLOW"] == "2"


def test_knowledge_names_its_own_database_embedder_and_secret_path(svc: dict[str, Any]) -> None:
    env = svc["environment"]
    assert env["KNOWLEDGE_DATABASE_URL"].startswith("postgresql+asyncpg://knowledge_svc:")
    assert env["KNOWLEDGE_DATABASE_URL"].endswith("@postgres:5432/knowledge_db")
    assert env["KNOWLEDGE_EMBEDDER_URL"] == "http://embedder:8000"
    assert env["KNOWLEDGE_CLIENT_SECRET_PATH"] == "/run/secrets/knowledge.secret"


def test_knowledge_sets_no_worker_count_or_multiprocess_directory(svc: dict[str, Any]) -> None:
    env = svc["environment"]
    assert not {"WEB_CONCURRENCY", "PROMETHEUS_MULTIPROC_DIR", "GUNICORN_WORKERS"} & set(env)


def test_knowledge_environment_names_no_patient_setting(any_svc: dict[str, Any]) -> None:
    """D-16: no key or value of the resolved environment mentions the Patient service
    (07-06: the consumer is checked too, T-07-22)."""
    offenders = [
        (key, value)
        for key, value in any_svc["environment"].items()
        if "patient" in str(key).lower() or "patient" in str(value).lower()
    ]
    assert offenders == []


def test_knowledge_secret_is_mounted_under_the_name_the_settings_expect(svc: dict[str, Any]) -> None:
    assert {"source": "knowledge_client_secret", "target": "knowledge.secret"} in svc["secrets"]


def test_only_identity_knowledge_and_the_worker_mount_the_knowledge_secret(compose: dict[str, Any]) -> None:
    mounted = {
        name
        for name, service in compose["services"].items()
        for entry in (service.get("secrets") or [])
        if (entry.get("source") if isinstance(entry, dict) else entry) == "knowledge_client_secret"
    }
    assert mounted == {"identity", "knowledge", "knowledge-worker"}
    assert compose["secrets"]["knowledge_client_secret"]["file"].endswith("service-clients/knowledge.secret")


def test_the_gateway_waits_for_knowledge_like_every_routed_service(compose: dict[str, Any]) -> None:
    assert compose["services"]["gateway"]["depends_on"]["knowledge"]["condition"] == "service_healthy"


# --- the worker only (plan 05-08) ------------------------------------------------------------


def test_worker_runs_the_knowledge_worker_module_on_the_knowledge_image(
    worker: dict[str, Any], knowledge: dict[str, Any]
) -> None:
    assert worker["command"] == ["python", "-m", "services.knowledge.worker"]
    assert worker["build"] == knowledge["build"], "same Dockerfile as the knowledge API (D-27)"


def test_worker_waits_for_knowledge_temporal_and_mongo_never_the_embedder(worker: dict[str, Any]) -> None:
    assert set(worker["depends_on"]) == {"knowledge", "temporal", "mongo"}
    assert all(entry["condition"] == "service_healthy" for entry in worker["depends_on"].values())
    assert "embedder" not in worker["depends_on"]


def test_worker_heartbeat_healthcheck_and_restart_policy(worker: dict[str, Any]) -> None:
    probe = " ".join(str(part) for part in worker["healthcheck"]["test"])
    assert "/tmp/knowledge-worker.alive" in probe
    assert worker["restart"] == "unless-stopped"


def test_worker_embedding_model_equals_the_embedder_build_model(
    worker: dict[str, Any], compose: dict[str, Any]
) -> None:
    built = compose["services"]["embedder"]["build"]["args"]["MODEL_NAME"]
    assert worker["environment"]["KNOWLEDGE_EMBEDDING_MODEL"] == built


def test_worker_catalog_scope_is_all_unless_the_owner_waived_d18(worker: dict[str, Any]) -> None:
    """A14: D-18 holds by default. This pin changes only together with a waiver recorded
    against D-18 by the owner (05-08 Task 2: the owner answered "all")."""
    assert worker["environment"]["KNOWLEDGE_CATALOG_SCOPE"] == "all"


def test_worker_catalog_staging_timeout_pin(worker: dict[str, Any]) -> None:
    """A21: derived from the measured first full run (05-08 Task 3): stage_catalog took 13.03 s,
    so max(300, 60 x ceil(3 x 13.03 / 60)) = 300 s. Change this pin only after a new measurement."""
    measured_seconds = 13.03
    derived = max(300, 60 * math.ceil(3 * measured_seconds / 60))
    assert derived == 300
    assert worker["environment"]["KNOWLEDGE_CATALOG_STAGE_TIMEOUT_SECONDS"] == str(derived)


def test_worker_names_the_temporal_server(worker: dict[str, Any]) -> None:
    assert worker["environment"]["TEMPORAL_ADDRESS"] == "temporal:7233"


def test_the_crash_switch_is_set_in_no_service_environment(compose: dict[str, Any]) -> None:
    """KNOWLEDGE_TEST_CRASH_AT makes the kill-recovery test runner call os._exit; it is a test-only
    switch (05-09, T-05-37) and no service, shared block or override may set it."""
    switch = "KNOWLEDGE_TEST_CRASH_AT"
    assert switch not in COMPOSE_FILE.read_text()
    for name, service in compose["services"].items():
        environment = service.get("environment") or {}
        names = environment.keys() if isinstance(environment, dict) else [item.split("=", 1)[0] for item in environment]
        assert switch not in names, f"{name} sets {switch}"


def test_the_production_code_never_reads_the_crash_switch() -> None:
    """05 review WR-01: the crash hook is injected (`IngestActivities(crash_hook=...)`), so no module
    under services/ may mention the variable. A stray value in an env_file then has no effect."""
    switch = "KNOWLEDGE_TEST_CRASH_AT"
    offenders = [
        str(path.relative_to(REPO_ROOT))
        for path in (REPO_ROOT / "services").rglob("*.py")
        if switch in path.read_text(encoding="utf-8")
    ]
    assert offenders == []


def test_a_default_activities_object_ignores_the_crash_switch(monkeypatch: pytest.MonkeyPatch) -> None:
    """With the variable set and no injected hook, the worker's default hook is inert."""
    import os  # noqa: PLC0415

    from services.knowledge.activities import ingest as ingest_module  # noqa: PLC0415

    exits: list[int] = []
    monkeypatch.setattr(os, "_exit", exits.append)
    monkeypatch.setenv("KNOWLEDGE_TEST_CRASH_AT", "before_activate")
    for name in ingest_module.CRASH_POINTS:
        ingest_module._no_crash(name)  # noqa: SLF001
    assert exits == []


# --- the knowledge-index consumer only (plan 07-06, FRESH-02, T-07-22, T-07-23) -----------------


def test_consumer_runs_the_consumer_module_on_the_knowledge_image(
    consumer: dict[str, Any], knowledge: dict[str, Any]
) -> None:
    assert consumer["command"] == ["python", "-m", "services.knowledge.consumer"]
    assert consumer["build"] == knowledge["build"], "same Dockerfile as the knowledge API"


def test_consumer_pool_is_two_plus_two_inside_the_connection_budget(consumer: dict[str, Any]) -> None:
    env = consumer["environment"]
    assert env["DB_POOL_SIZE"] == "2"
    assert env["DB_MAX_OVERFLOW"] == "2"
    assert env["KNOWLEDGE_DATABASE_URL"].startswith("postgresql+asyncpg://knowledge_svc:")
    assert env["KNOWLEDGE_DATABASE_URL"].endswith("@postgres:5432/knowledge_db")


def test_consumer_memory_cap_has_no_extra_swap(consumer: dict[str, Any]) -> None:
    assert consumer["mem_limit"] == "192m", "starting value (A7); 07-07 measures idle use (D-08)"
    assert consumer["memswap_limit"] == consumer["mem_limit"]


def test_consumer_has_no_client_secret_and_no_published_port(consumer: dict[str, Any]) -> None:
    """T-07-22: it reads Kafka and knowledge_db only, so it holds no token-mint secret."""
    assert "secrets" not in consumer
    assert "ports" not in consumer
    assert "KNOWLEDGE_CLIENT_SECRET_PATH" not in consumer["environment"]


def test_consumer_starts_at_latest_like_the_analytics_consumer(consumer: dict[str, Any]) -> None:
    assert consumer["environment"]["KNOWLEDGE_CONSUMER_START"] == "latest"


def test_consumer_waits_for_the_api_kafka_the_registry_and_the_topics(consumer: dict[str, Any]) -> None:
    depends = consumer["depends_on"]
    assert set(depends) == {"knowledge", "kafka", "schema-registry", "kafka-init"}
    for name in ("knowledge", "kafka", "schema-registry"):
        assert depends[name]["condition"] == "service_healthy"
    assert depends["kafka-init"]["condition"] == "service_completed_successfully"


def test_consumer_heartbeat_healthcheck_and_restart_policy(consumer: dict[str, Any]) -> None:
    from services.knowledge.config import settings  # noqa: PLC0415

    probe = " ".join(str(part) for part in consumer["healthcheck"]["test"])
    assert "/tmp/knowledge-consumer.alive" in probe
    assert settings.consumer_heartbeat_path == "/tmp/knowledge-consumer.alive"
    assert consumer["restart"] == "unless-stopped"


def test_consumer_metrics_port_is_the_scraped_one(consumer: dict[str, Any]) -> None:
    from services.knowledge.config import settings  # noqa: PLC0415

    assert settings.consumer_metrics_port == 9100
    assert "KNOWLEDGE_CONSUMER_METRICS_PORT" not in consumer["environment"], "the default is the scraped port"


def test_the_budget_comment_names_the_consumer_term() -> None:
    text = COMPOSE_FILE.read_text()
    assert "knowledge-consumer, 1 process x (2 + 2)" in text
    assert "assistant API, 1 gunicorn worker x (2 + 1)" in text
    assert text.count("Worst-case connection total: 263 of 297") == 1
