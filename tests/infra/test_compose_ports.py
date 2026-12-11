"""Static check of the host ports infra/docker-compose.yml publishes (WR-08); no Docker needed.

Every infrastructure port is bound to 127.0.0.1 (the stores have no auth or only default
credentials) and stays overridable through its HOST_PORT variable. The gateway is the one
published port left on all interfaces: the k6 container reaches it through
host.docker.internal.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSE_FILE = REPO_ROOT / "infra" / "docker-compose.yml"

INFRA_PORT_COUNTS = {
    "postgres": 1,
    "mongo": 1,
    "redis": 1,
    "rabbitmq": 2,
    "kafka": 1,
    "schema-registry": 1,
    "temporal": 1,
    "temporal-ui": 1,
    "jaeger": 3,
    "prometheus": 1,
    "grafana": 1,
}
LOOPBACK_ENTRY = re.compile(r"^127\.0\.0\.1:\$\{[A-Z0-9_]+_HOST_PORT:-\d+\}:\d+$")


def _published() -> dict[str, list[Any]]:
    services = yaml.safe_load(COMPOSE_FILE.read_text())["services"]
    return {name: service["ports"] for name, service in services.items() if service.get("ports")}


def test_only_the_infra_services_and_the_gateway_publish_ports() -> None:
    assert set(_published()) == set(INFRA_PORT_COUNTS) | {"gateway"}


def test_each_infra_service_publishes_the_expected_number_of_ports() -> None:
    published = _published()

    assert {name: len(published[name]) for name in INFRA_PORT_COUNTS} == INFRA_PORT_COUNTS
    assert sum(INFRA_PORT_COUNTS.values()) == 14


def test_every_infra_port_is_loopback_with_an_overridable_variable() -> None:
    published = _published()

    bad = [
        (name, entry)
        for name in INFRA_PORT_COUNTS
        for entry in published[name]
        if not (isinstance(entry, str) and LOOPBACK_ENTRY.match(entry))
    ]
    assert not bad, f"infra ports must look like 127.0.0.1:${{X_HOST_PORT:-n}}:m, got {bad}"


def test_the_gateway_entry_is_unchanged() -> None:
    assert _published()["gateway"] == ["${GATEWAY_HOST_PORT:-8000}:8000"]


def test_connect_publishes_nothing() -> None:
    services = yaml.safe_load(COMPOSE_FILE.read_text())["services"]

    assert "ports" not in services["connect"]
