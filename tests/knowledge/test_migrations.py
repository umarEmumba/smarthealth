"""knowledge_0001 to knowledge_0003: the knowledge service owns knowledge_db through its own Alembic chain.

The live knowledge_db is NEVER migrated or downgraded by these tests. Alembic runs as a
subprocess from the repository root in offline mode (`--sql`) only, against an unreachable
database URL, so it provably does not connect. Revision 0003 (`processed_events`,
`dirty_sources`, chunk autovacuum tuning) is applied and reverted on a per-test scratch schema
through alembic's MigrationContext, and the live database is only READ: it must sit on a
revision of the script chain and hold the chunk store (D-23). 07-07 applies knowledge_0003
live, through the knowledge image's start command, after its logical backup. A unit test
drives revision 0001's `upgrade` with a fake bind and checks the missing-extension failure
names the db-init job (D-04).
"""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from services.knowledge.config import settings

REPO_ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI = "services/knowledge/migrations/alembic.ini"
REVISION_FILE = REPO_ROOT / "services/knowledge/migrations/versions/knowledge_0001_baseline.py"
REVISION_0003_FILE = REPO_ROOT / "services/knowledge/migrations/versions/knowledge_0003_freshness.py"
CHAIN = ("knowledge_0001", "knowledge_0002", "knowledge_0003")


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


def _load_revision(path: Path = REVISION_FILE, name: str = "knowledge_0001_under_test"):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _live_tables_and_version() -> tuple[list[str], list[str]]:
    """Read-only snapshot of the live public table list and alembic_version rows."""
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
    finally:
        await engine.dispose()
    return list(tables), list(versions)


@pytest.mark.integration
def test_the_script_head_is_knowledge_0003() -> None:
    result = _alembic("heads", env=_UNREACHABLE_ENV)
    assert result.returncode == 0, result.stderr
    heads = [line.split()[0] for line in result.stdout.splitlines() if line.strip()]
    assert heads == ["knowledge_0003"]


@pytest.mark.integration
async def test_live_database_is_on_the_chain_and_holds_the_chunk_store() -> None:
    """Read-only (SELECT only): the live database is never migrated by a test run."""
    tables, versions = await _live_tables_and_version()
    assert len(versions) == 1 and versions[0] in CHAIN[1:]  # knowledge_0002 before 07-07, 0003 after
    for table in ("alembic_version", "chunks", "documents", "generations"):
        assert table in tables
    if versions == ["knowledge_0003"]:
        assert "dirty_sources" in tables and "processed_events" in tables

    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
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
                    text(
                        "SELECT indexdef FROM pg_indexes "
                        "WHERE schemaname = 'public' AND indexname = 'ix_chunks_embedding_hnsw'"
                    )
                )
            ).scalar_one_or_none()
    finally:
        await engine.dispose()
    assert page_rule is not None and "record" in page_rule and "page IS NOT NULL" in page_rule  # A19, A23
    assert candidate_type == "jsonb"  # A26c
    assert hnsw is not None
    assert "USING hnsw" in hnsw
    assert "vector_cosine_ops" in hnsw
    assert "m='16'" in hnsw
    assert "ef_construction='64'" in hnsw


@pytest.mark.integration
async def test_knowledge_0003_upgrade_and_downgrade_on_a_scratch_schema() -> None:
    """Apply and revert knowledge_0003 on a private schema; the live database is untouched."""
    from services.knowledge.repository.models import Chunk, Document, Generation

    revision = _load_revision(REVISION_0003_FILE, "knowledge_0003_under_test")
    assert revision.revision == "knowledge_0003" and revision.down_revision == "knowledge_0002"

    schema = f"test_m_{uuid.uuid4().hex[:12]}"
    live_before = await _live_tables_and_version()
    admin = create_async_engine(settings.database_url, poolclass=NullPool, hide_parameters=True)
    engine = create_async_engine(
        settings.database_url,
        poolclass=NullPool,
        hide_parameters=True,
        connect_args={"server_settings": {"search_path": f"{schema},public"}},
    )

    def _apply(sync_conn, step) -> None:
        with Operations.context(MigrationContext.configure(sync_conn)):
            step()

    async def _tables(conn) -> set[str]:
        rows = await conn.execute(
            text("SELECT tablename FROM pg_tables WHERE schemaname = :s"), {"s": schema}
        )
        return set(rows.scalars().all())

    async def _chunk_options(conn) -> list[str]:
        value = (
            await conn.execute(
                text(
                    "SELECT c.reloptions FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = :s AND c.relname = 'chunks'"
                ),
                {"s": schema},
            )
        ).scalar_one()
        return list(value or [])

    try:
        async with admin.begin() as conn:
            await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        async with engine.begin() as conn:
            await conn.run_sync(
                lambda c: Generation.metadata.create_all(
                    c, tables=[Generation.__table__, Document.__table__, Chunk.__table__], checkfirst=False
                )
            )
            assert await _tables(conn) == {"generations", "documents", "chunks"}
            assert await _chunk_options(conn) == []

        async with engine.begin() as conn:
            await conn.run_sync(_apply, revision.upgrade)
        async with engine.connect() as conn:
            assert await _tables(conn) == {
                "generations",
                "documents",
                "chunks",
                "processed_events",
                "dirty_sources",
            }
            names = set(
                (
                    await conn.execute(
                        text(
                            "SELECT conname FROM pg_constraint WHERE conrelid = "
                            "(quote_ident(:s) || '.dirty_sources')::regclass"
                        ),
                        {"s": schema},
                    )
                )
                .scalars()
                .all()
            )
            options = await _chunk_options(conn)
        assert {
            "pk_dirty_sources",
            "ck_dirty_sources_source_type",
            "ck_dirty_sources_event_count",
            "ck_dirty_sources_order",
        } <= names
        assert "autovacuum_vacuum_scale_factor=0.02" in options
        assert "autovacuum_analyze_scale_factor=0.02" in options

        async with engine.begin() as conn:
            await conn.run_sync(_apply, revision.downgrade)
        async with engine.connect() as conn:
            assert await _tables(conn) == {"generations", "documents", "chunks"}
            options = await _chunk_options(conn)
        assert not [o for o in options if o.startswith("autovacuum_")]
    finally:
        await engine.dispose()
        async with admin.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await admin.dispose()

    assert await _live_tables_and_version() == live_before  # the live database never moved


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


@pytest.mark.integration
def test_offline_upgrade_to_0003_emits_the_freshness_tables_and_no_extension() -> None:
    result = _alembic("upgrade", "knowledge_0002:knowledge_0003", "--sql", env=_UNREACHABLE_ENV)
    assert result.returncode == 0, result.stderr
    sql = result.stdout
    assert "CREATE TABLE dirty_sources" in sql
    assert "CREATE TABLE processed_events" in sql
    assert "autovacuum_vacuum_scale_factor" in sql
    assert "autovacuum_analyze_scale_factor" in sql
    assert "EXTENSION" not in sql.upper()


@pytest.mark.integration
def test_offline_downgrade_from_0003_drops_exactly_the_two_new_tables() -> None:
    result = _alembic("downgrade", "knowledge_0003:knowledge_0002", "--sql", env=_UNREACHABLE_ENV)
    assert result.returncode == 0, result.stderr
    drops = [line.strip() for line in result.stdout.splitlines() if line.strip().startswith("DROP TABLE")]
    assert drops == ["DROP TABLE dirty_sources;", "DROP TABLE processed_events;"]
    assert re.search(
        r"ALTER TABLE chunks RESET \(autovacuum_vacuum_scale_factor, autovacuum_analyze_scale_factor\)",
        result.stdout,
    )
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
