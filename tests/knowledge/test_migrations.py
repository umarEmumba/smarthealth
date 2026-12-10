"""knowledge_0001 and knowledge_0002: the knowledge service owns knowledge_db through its own Alembic chain.

Runs alembic as a subprocess from the repository root under the `knowledge_svc` role
(KNOWLEDGE_DATABASE_URL, default from settings) against the live knowledge_db: the
upgrade is applied twice (idempotent), the database holds `alembic_version` plus the
three chunk-store tables (D-23), and offline mode (`--sql`) completes against an
unreachable database URL, so it provably does not connect. The downgrade is checked in
offline mode ONLY: the live database is never downgraded (later phases hold real chunks
there). A unit test drives revision 0001's `upgrade` with a fake bind and checks the
missing-extension failure names the db-init job (D-04).
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from services.knowledge.config import settings

REPO_ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI = "services/knowledge/migrations/alembic.ini"
REVISION_FILE = REPO_ROOT / "services/knowledge/migrations/versions/knowledge_0001_baseline.py"


_UNREACHABLE_ENV = {
    **os.environ,
    "KNOWLEDGE_DATABASE_URL": "postgresql+asyncpg://nobody:nopass@127.0.0.1:1/knowledge_db",
}


def _alembic(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "alembic", "-c", ALEMBIC_INI, *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env=env,
    )


def _load_revision():
    spec = importlib.util.spec_from_file_location("knowledge_0001_under_test", REVISION_FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.integration
async def test_upgrade_head_is_idempotent_and_creates_the_chunk_store() -> None:
    first = _alembic("upgrade", "head")
    assert first.returncode == 0, first.stderr
    second = _alembic("upgrade", "head")
    assert second.returncode == 0, second.stderr

    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            versions = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalars().all()
            tables = (
                (
                    await conn.execute(
                        text("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename")
                    )
                )
                .scalars()
                .all()
            )
            page_rule = (
                await conn.execute(
                    text(
                        "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                        "WHERE conname = 'ck_chunks_page_a19' AND conrelid = 'public.chunks'::regclass"
                    )
                )
            ).scalar_one_or_none()
            candidate_type = (
                await conn.execute(
                    text(
                        "SELECT data_type FROM information_schema.columns WHERE table_schema = 'public' "
                        "AND table_name = 'generations' AND column_name = 'candidate_keys'"
                    )
                )
            ).scalar_one_or_none()
            hnsw = (
                await conn.execute(
                    text("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_chunks_embedding_hnsw'")
                )
            ).scalar_one_or_none()
    finally:
        await engine.dispose()
    assert versions == ["knowledge_0002"]
    assert tables == ["alembic_version", "chunks", "documents", "generations"]
    assert page_rule is not None and "record" in page_rule and "page IS NOT NULL" in page_rule  # A19, A23
    assert candidate_type == "jsonb"  # A26c
    assert hnsw is not None
    assert "USING hnsw" in hnsw
    assert "vector_cosine_ops" in hnsw
    assert "m='16'" in hnsw
    assert "ef_construction='64'" in hnsw


@pytest.mark.integration
def test_offline_mode_emits_sql_without_touching_the_database() -> None:
    # A database URL that cannot be reached: offline mode must complete anyway.
    result = _alembic("upgrade", "head", "--sql", env=_UNREACHABLE_ENV)
    assert result.returncode == 0, result.stderr
    assert "knowledge_0001" in result.stdout
    assert "CREATE TABLE alembic_version" in result.stdout


@pytest.mark.integration
def test_offline_upgrade_to_0002_emits_the_chunk_store_and_no_extension() -> None:
    result = _alembic("upgrade", "knowledge_0001:knowledge_0002", "--sql", env=_UNREACHABLE_ENV)
    assert result.returncode == 0, result.stderr
    sql = result.stdout
    assert "VECTOR(384)" in sql
    assert "USING hnsw" in sql
    assert "vector_cosine_ops" in sql
    assert "ck_chunks_page_a19" in sql
    assert "record(-[2-9]|-[1-9][0-9]+)?" in sql
    assert "candidate_keys" in sql
    assert "EXTENSION" not in sql.upper()  # D-04: db-init owns the extension


@pytest.mark.integration
def test_offline_downgrade_drops_exactly_the_three_tables() -> None:
    result = _alembic("downgrade", "knowledge_0002:knowledge_0001", "--sql", env=_UNREACHABLE_ENV)
    assert result.returncode == 0, result.stderr
    drops = [line.strip() for line in result.stdout.splitlines() if line.strip().startswith("DROP TABLE")]
    assert drops == ["DROP TABLE chunks;", "DROP TABLE documents;", "DROP TABLE generations;"]
    assert "EXTENSION" not in result.stdout.upper()


def test_missing_extension_fails_naming_the_db_init_job(monkeypatch: pytest.MonkeyPatch) -> None:
    revision = _load_revision()

    class _Result:
        def scalar(self):
            return None

    class _Bind:
        def __init__(self) -> None:
            self.statements: list[str] = []

        def execute(self, statement):
            self.statements.append(str(statement))
            return _Result()

    bind = _Bind()
    monkeypatch.setattr(revision, "op", SimpleNamespace(get_bind=lambda: bind))
    monkeypatch.setattr(revision, "context", SimpleNamespace(is_offline_mode=lambda: False))

    with pytest.raises(RuntimeError) as excinfo:
        revision.upgrade()
    assert "db-init" in str(excinfo.value)
    assert "vector" in str(excinfo.value)
    # D-04: the revision only reads pg_extension; it never creates or alters one.
    assert len(bind.statements) == 1
    assert "pg_extension" in bind.statements[0]
    assert "extension" not in bind.statements[0].lower().replace("pg_extension", "").replace("extname", "")


def test_upgrade_passes_when_the_extension_is_present(monkeypatch: pytest.MonkeyPatch) -> None:
    revision = _load_revision()

    class _Result:
        def scalar(self):
            return 1

    bind = SimpleNamespace(execute=lambda statement: _Result())
    monkeypatch.setattr(revision, "op", SimpleNamespace(get_bind=lambda: bind))
    monkeypatch.setattr(revision, "context", SimpleNamespace(is_offline_mode=lambda: False))
    revision.upgrade()
    revision.downgrade()
    assert revision.revision == "knowledge_0001"
    assert revision.down_revision is None
