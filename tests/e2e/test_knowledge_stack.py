"""Real-stack checks for the knowledge service (plan 04-08, KNW-02, KNW-04).

Nothing runs in-process: the knowledge container is a Compose service, and the checks reach it
two ways, exactly as production traffic would. Through the PUBLISHED gateway port (401 without a
token, 200 with an admin token, `/internal/catalog/*` unrouted), and from INSIDE the Compose
network with `docker compose exec` (health, readiness and the authenticated status route, with
the token verified by the knowledge container against Identity's JWKS).

Run (stack up): `SMARTHEALTH_E2E_REQUIRE_STACK=1 pytest tests/e2e/test_knowledge_stack.py -m e2e`.
Environment: `SMARTHEALTH_GATEWAY_URL` (default http://localhost:8000). Without a reachable
gateway the tests are skipped, unless `SMARTHEALTH_E2E_REQUIRE_STACK=1` is set, in which case
they fail so a missing stack is never green. All data is synthetic.

The probe token travels in the subprocess environment, never in argv or in a printed value.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from tests.conftest import insert_admin_user, unique_email

pytestmark = pytest.mark.e2e

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSE_FILE = REPO_ROOT / "infra" / "docker-compose.yml"
GATEWAY_URL = os.environ.get("SMARTHEALTH_GATEWAY_URL", "http://localhost:8000").rstrip("/")
PASSWORD = "correct-horse-battery"
EXPECTED_VECTOR_VERSION = "0.8.7"
INTERNAL_CATALOG_PATHS = (
    "/internal/catalog/clinics",
    "/internal/catalog/departments",
    "/internal/catalog/providers",
)

# Runs inside the knowledge container (python:3.12-slim has no curl). Reads the token from the
# environment, requests the three paths with and without the bearer header and prints JSON.
_PROBE_SCRIPT = """
import json, os, urllib.error, urllib.request

token = os.environ["KNOWLEDGE_PROBE_TOKEN"]
base = "http://127.0.0.1:8000"


def fetch(path, bearer):
    request = urllib.request.Request(base + path)
    if bearer:
        request.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode()


out = {}
for key, path, bearer in (
    ("health", "/health", False),
    ("ready", "/ready", False),
    ("status_no_token", "/api/knowledge/status", False),
    ("status_admin", "/api/knowledge/status", True),
):
    code, body = fetch(path, bearer)
    out[key] = {"code": code, "body": json.loads(body) if code == 200 else None}
print(json.dumps(out))
"""


@pytest_asyncio.fixture
async def gateway() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(base_url=GATEWAY_URL, timeout=15.0) as http:
        try:
            await http.get("/health")
        except httpx.TransportError as exc:
            message = f"gateway not reachable at {GATEWAY_URL} ({type(exc).__name__}); start the stack first"
            if os.environ.get("SMARTHEALTH_E2E_REQUIRE_STACK") == "1":
                pytest.fail(message)
            pytest.skip(message)
        yield http


async def _admin_token(gateway: httpx.AsyncClient) -> str:
    email = unique_email("e2e-knowledge-admin")
    await insert_admin_user(email, PASSWORD)
    resp = await gateway.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def _exec_probe(token: str) -> dict:
    """Run the probe inside the knowledge container; the token only ever sits in the environment."""
    env = {**os.environ, "KNOWLEDGE_PROBE_TOKEN": token}
    completed = subprocess.run(  # noqa: S603 - fixed argv, no shell, token never in argv
        [
            "docker",
            "compose",
            "-f",
            str(COMPOSE_FILE),
            "exec",
            "-T",
            "-e",
            "KNOWLEDGE_PROBE_TOKEN",
            "knowledge",
            "python",
            "-c",
            _PROBE_SCRIPT,
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, f"probe failed ({completed.returncode}): {completed.stderr[-500:]}"
    return json.loads(completed.stdout.strip().splitlines()[-1])


async def test_status_inside_compose_network(gateway: httpx.AsyncClient) -> None:
    token = await _admin_token(gateway)
    result = await asyncio.to_thread(_exec_probe, token)

    assert result["health"]["code"] == 200, result["health"]
    assert result["ready"]["code"] == 200, result["ready"]
    assert result["status_no_token"]["code"] == 401, result["status_no_token"]
    assert result["status_admin"]["code"] == 200, result["status_admin"]
    status = result["status_admin"]["body"]
    assert status["database"] == "ok", status
    assert status["vector_extension"] == EXPECTED_VECTOR_VERSION, status


async def test_status_requires_a_token(gateway: httpx.AsyncClient) -> None:
    resp = await gateway.get("/api/knowledge/status")
    assert resp.status_code == 401, resp.text


async def test_status_with_admin_token(gateway: httpx.AsyncClient) -> None:
    token = await _admin_token(gateway)
    resp = await gateway.get("/api/knowledge/status", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["service"] == "knowledge"
    assert body["database"] == "ok", body
    assert body["vector_extension"] == EXPECTED_VECTOR_VERSION, body


@pytest.mark.parametrize("path", INTERNAL_CATALOG_PATHS)
async def test_internal_catalog_is_not_routed(gateway: httpx.AsyncClient, path: str) -> None:
    token = await _admin_token(gateway)
    resp = await gateway.get(path, headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 404, f"{path}: {resp.status_code}"


async def test_status_reports_embedder_ok(gateway: httpx.AsyncClient) -> None:
    """Run from 04-09 or 04-10, once the chosen embedder topology serves embeddings."""
    token = await _admin_token(gateway)
    resp = await gateway.get("/api/knowledge/status", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["embedder"] == "ok", resp.json()

