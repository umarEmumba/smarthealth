"""Static pins for the embedder block of infra/docker-compose.yml (plan 04-09, KNW-03).

No Docker needed: the Compose file is loaded with yaml.safe_load. Pins: the 768 MiB cap with
swap equal to it, the 2-CPU cap, the explicit thread caps (nproc reports every VM core inside a
cpus-limited container, research Pitfall 4), the offline flag, no published port, a healthcheck,
no multi-worker or multiprocess-metrics variable (one copy of the model in one process), and the
knowledge service never waiting for the embedder (research Pitfall 12). Applies to the
separate-container topology confirmed by the owner in 04-TOPOLOGY.json.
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
def embedder(compose: dict[str, Any]) -> dict[str, Any]:
    return compose["services"]["embedder"]


def test_embedder_memory_and_swap_are_768m(embedder: dict[str, Any]) -> None:
    assert embedder["mem_limit"] == "768m"
    assert embedder["memswap_limit"] == "768m", "swap must not extend the cap"


def test_embedder_is_capped_at_two_cpus(embedder: dict[str, Any]) -> None:
    assert float(embedder["cpus"]) == 2.0


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("EMBEDDER_THREADS", "2"),
        ("OMP_NUM_THREADS", "2"),
        ("TOKENIZERS_PARALLELISM", "false"),
        ("HF_HUB_OFFLINE", "1"),
        ("EMBEDDER_BATCH_SIZE", "8"),
    ],
)
def test_embedder_environment_pins(embedder: dict[str, Any], name: str, value: str) -> None:
    assert str(embedder["environment"][name]) == value


def test_embedder_publishes_no_port(embedder: dict[str, Any]) -> None:
    assert "ports" not in embedder, "reached only over the Compose network (T-04-36)"


def test_embedder_has_a_healthcheck_and_restart_policy(embedder: dict[str, Any]) -> None:
    assert embedder["healthcheck"]["test"], "/health is 503 until the model is warm"
    assert embedder["restart"] == "unless-stopped"


def test_embedder_is_a_single_process(embedder: dict[str, Any]) -> None:
    env = embedder["environment"]
    assert "WEB_CONCURRENCY" not in env
    assert "PROMETHEUS_MULTIPROC_DIR" not in env


def test_knowledge_does_not_wait_for_the_embedder(compose: dict[str, Any]) -> None:
    assert "embedder" not in compose["services"]["knowledge"]["depends_on"]


def test_both_phase_4_services_have_a_memory_limit(compose: dict[str, Any]) -> None:
    for name in ("knowledge", "embedder"):
        assert compose["services"][name].get("mem_limit"), f"{name} needs a mem_limit (D-08)"
