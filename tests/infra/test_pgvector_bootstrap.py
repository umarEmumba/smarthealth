"""Phase 4 (plan 04-02, KNW-01): the pgvector image swap and the knowledge_db bootstrap.

Three groups:

* static pins: parse the Compose file and the bootstrap script, no Docker needed;
* the empty-cluster probe: runs the edited bootstrap twice on a throwaway
  ``pgvector/pgvector`` container (no named volume, ``--network none``). It only runs
  with env ``PHASE4_EMPTY_CLUSTER_PROBE=1`` because it starts a container;
* integration checks (``pytest.mark.integration``): need the live server after the swap.
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path

import pytest
import yaml
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from services.provider.config import ProviderSettings

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "infra" / "docker-compose.yml"
BOOTSTRAP = ROOT / "infra" / "postgres-init" / "create-service-databases.sh"
SECRETS_DIR = ROOT / "infra" / "secrets" / "infra"

PGVECTOR_IMAGE = "pgvector/pgvector:0.8.7-pg15-trixie"
PROBE_CONTAINER = "smarthealth-pg-empty-probe"
EXPECTED_SERVICES = (
    "identity organization provider patient scheduling visit billing analytics knowledge"
).split()
DEFAULT_KNOWLEDGE_URL = (
    "postgresql+asyncpg://knowledge_svc:changeme-knowledge-local-dev-only@localhost:5433/knowledge_db"
)


def _compose() -> dict:
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))


# --- static pins ------------------------------------------------------------------


def test_postgres_image_is_pinned_pgvector_trixie() -> None:
    assert _compose()["services"]["postgres"]["image"] == PGVECTOR_IMAGE
    # the pin appears exactly once as an image line (only postgres changes image)
    assert len(re.findall(rf"^\s*image:\s*{re.escape(PGVECTOR_IMAGE)}\s*$", COMPOSE.read_text(), re.M)) == 1


def test_db_init_keeps_stock_image() -> None:
    assert _compose()["services"]["db-init"]["image"] == "postgres:15-trixie"


def test_no_postgres_image_uses_bookworm_or_a_floating_tag() -> None:
    for name, service in _compose()["services"].items():
        image = str(service.get("image", ""))
        if "postgres" in image or "pgvector" in image:
            assert "bookworm" not in image, f"{name}: {image}"
            assert not image.endswith(":latest"), f"{name}: {image}"
            assert ":" in image, f"{name}: {image} has no tag"


def test_bootstrap_lists_knowledge_and_creates_vector_as_superuser() -> None:
    script = BOOTSTRAP.read_text(encoding="utf-8")
    match = re.search(r"^SERVICES=\(([^)]*)\)", script, re.M)
    assert match, "SERVICES array not found"
    assert match.group(1).split() == EXPECTED_SERVICES

    btree = script.index("CREATE EXTENSION IF NOT EXISTS btree_gist")
    vector = script.index("CREATE EXTENSION IF NOT EXISTS vector")
    assert btree < vector, "the vector step must come after the btree_gist step"
    step = script[vector - 200 : vector + 200]
    assert "--dbname knowledge_db" in step and "ON_ERROR_STOP=1" in step
    assert "vector ready in knowledge_db" in script
    assert script.count("CREATE EXTENSION IF NOT EXISTS vector") == 1
    assert "set -x" not in re.sub(r"#.*", "", script), "the bootstrap handles passwords"


def test_db_init_has_knowledge_password() -> None:
    env = _compose()["services"]["db-init"]["environment"]
    assert "KNOWLEDGE_DB_PASSWORD" in env
    assert "KNOWLEDGE_DB_PASSWORD" in (ROOT / "infra" / ".env.example").read_text(encoding="utf-8")


def test_no_compose_teardown_with_volumes_anywhere() -> None:
    pattern = re.compile(r"\bdown\b[^\n]*(\s-v\b|\s--volumes\b)")
    offenders: list[str] = []
    for top in ("infra", "scripts"):
        for path in (ROOT / top).rglob("*"):
            if not path.is_file() or "secrets" in path.parts:
                continue
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
            except (UnicodeDecodeError, OSError):
                continue
            for number, line in enumerate(lines, 1):
                if "docker" in line and "compose" in line and pattern.search(line):
                    offenders.append(f"{path.relative_to(ROOT)}:{number}")
    assert not offenders, offenders


def test_knowledge_package_never_creates_an_extension() -> None:
    """D-04: CREATE EXTENSION belongs to the superuser bootstrap (vacuous until 04-06)."""
    root = ROOT / "services" / "knowledge"
    if not root.exists():
        return
    pattern = re.compile(r"create\s+extension", re.I)
    hits = [
        str(path.relative_to(ROOT))
        for path in root.rglob("*")
        if path.is_file()
        and path.suffix in {".py", ".sql", ".sh", ".mako", ".ini"}
        and pattern.search(path.read_text(encoding="utf-8", errors="ignore"))
    ]
    assert not hits, hits


# --- empty-cluster probe -----------------------------------------------------------


def _docker(*args: str, check: bool = True, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", *args], capture_output=True, text=True, timeout=timeout, check=check
    )


def _wait_ready(container: str, seconds: int = 90) -> None:
    """Wait for the FINAL server: the entrypoint's temporary init server listens on the
    socket only, so probe the loopback TCP address, which only the final server opens."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = _docker(
            "exec", container, "pg_isready", "-h", "127.0.0.1", "-U", "probe", check=False
        )
        if result.returncode == 0:
            return
        time.sleep(1)
    raise AssertionError(f"{container} did not become ready:\n{_docker('logs', container, check=False).stdout}")


def _bootstrap_env(user: str, password: str) -> list[str]:
    names = [f"{name.upper()}_DB_PASSWORD" for name in EXPECTED_SERVICES]
    args = ["-e", f"PGUSER={user}"]
    for name in names:
        args += ["-e", f"{name}={password}"]
    return args


def _run_bootstrap(container: str, user: str, password: str) -> subprocess.CompletedProcess[str]:
    return _docker(
        "exec",
        *_bootstrap_env(user, password),
        container,
        "bash",
        "/postgres-init/create-service-databases.sh",
        check=False,
    )


def _psql(container: str, user: str, database: str, sql: str) -> str:
    return _docker(
        "exec", container, "psql", "-U", user, "-d", database, "-tA", "-v", "ON_ERROR_STOP=1", "-c", sql
    ).stdout.strip()


@pytest.mark.skipif(
    os.environ.get("PHASE4_EMPTY_CLUSTER_PROBE") != "1",
    reason="starts a throwaway container; set PHASE4_EMPTY_CLUSTER_PROBE=1",
)
def test_bootstrap_on_an_empty_pgvector_cluster() -> None:
    user, password = "probe", "probe-throwaway-only"
    # No named volume (the anonymous one goes with --rm) and no network: the
    # probe can never touch the live project.
    _docker(
        "run", "-d", "--rm", "--name", PROBE_CONTAINER, "--network", "none",
        "-e", f"POSTGRES_USER={user}",
        "-e", f"POSTGRES_PASSWORD={password}",
        "-v", f"{ROOT / 'infra' / 'postgres-init'}:/postgres-init:ro",
        "-v", f"{SECRETS_DIR / 'debezium.properties'}:/run/secrets/debezium.properties:ro",
        "-v", f"{SECRETS_DIR / 'grafana_ro.secret'}:/run/secrets/grafana_ro.secret:ro",
        PGVECTOR_IMAGE,
        "postgres", "-c", "max_connections=300", "-c", "wal_level=logical",
        "-c", "max_slot_wal_keep_size=2GB",
    )
    try:
        _wait_ready(PROBE_CONTAINER)
        for attempt in (1, 2):
            result = _run_bootstrap(PROBE_CONTAINER, user, password)
            assert result.returncode == 0, f"run {attempt}: {result.stdout}\n{result.stderr}"
        assert _psql(
            PROBE_CONTAINER, user, "knowledge_db",
            "SELECT extversion FROM pg_extension WHERE extname = 'vector'",
        ) == "0.8.7"
        assert _psql(
            PROBE_CONTAINER, user, "postgres",
            "SELECT count(*) FROM pg_roles WHERE rolname = 'knowledge_svc'",
        ) == "1"
        assert _psql(
            PROBE_CONTAINER, user, "postgres",
            "SELECT has_database_privilege('public', 'knowledge_db', 'CONNECT')",
        ) == "f"
    finally:
        _docker("rm", "-f", PROBE_CONTAINER, check=False)


# --- integration: the live server after the swap ----------------------------------


def _knowledge_url() -> str:
    return os.environ.get("KNOWLEDGE_DATABASE_URL", DEFAULT_KNOWLEDGE_URL)


@pytest.mark.integration
async def test_knowledge_db_has_vector_owned_by_superuser() -> None:
    engine = create_async_engine(_knowledge_url(), poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            version = (
                await conn.execute(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'"))
            ).scalar_one()
            owner = (
                await conn.execute(
                    text(
                        "SELECT r.rolname, r.rolsuper FROM pg_extension e "
                        "JOIN pg_roles r ON r.oid = e.extowner WHERE e.extname = 'vector'"
                    )
                )
            ).one()
    finally:
        await engine.dispose()
    assert version == "0.8.7"
    assert owner.rolsuper is True
    assert owner.rolname != "knowledge_svc"


@pytest.mark.integration
async def test_knowledge_role_can_create_tables() -> None:
    """Phase 5 is not blocked: the service role owns knowledge_db and can run migrations."""
    engine = create_async_engine(_knowledge_url(), poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("DROP TABLE IF EXISTS phase4_probe"))
            await conn.execute(text("CREATE TABLE phase4_probe (id integer PRIMARY KEY)"))
            await conn.execute(text("DROP TABLE phase4_probe"))
    finally:
        await engine.dispose()


async def _refused(url) -> str:
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        # asyncpg raises InsufficientPrivilegeError from the first connect, so catch
        # broadly and then pin the reason.
        with pytest.raises(Exception) as excinfo:
            async with engine.connect():
                pass
        return str(excinfo.value).lower()
    finally:
        await engine.dispose()


@pytest.mark.integration
async def test_other_roles_are_refused_on_knowledge_db() -> None:
    provider_url = make_url(ProviderSettings().database_url).set(database="knowledge_db")
    assert "permission denied" in await _refused(provider_url)


@pytest.mark.integration
async def test_knowledge_role_is_refused_elsewhere() -> None:
    url = make_url(_knowledge_url()).set(database="provider_db")
    assert "permission denied" in await _refused(url)
