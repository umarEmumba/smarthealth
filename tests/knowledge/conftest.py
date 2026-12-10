"""Knowledge test fixtures.

`knowledge_schema` gives each test its own PostgreSQL schema inside `knowledge_db`, with
the knowledge tables created by `KnowledgeBase.metadata.create_all`, so a test can write
chunks without ever touching the live `public` tables the running service owns. The
`knowledge_svc` role owns the database (infra/postgres-init/create-service-databases.sh),
so `CREATE SCHEMA` succeeds; the fixture checks that first and fails loudly rather than
falling back silently.

The test engine's `search_path` is `<schema>,public`: unqualified table names resolve to
the per-test schema, and the `vector` type and operator classes (installed in `public` by
the db-init job) stay resolvable. `create_all` runs with `checkfirst=False` because the
existence check would otherwise see the live `public.chunks` and skip creating the table.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from services.knowledge.config import settings
from services.knowledge.repository.models import KnowledgeBase


@dataclass(slots=True)
class KnowledgeTestDB:
    schema: str
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]


@pytest_asyncio.fixture
async def knowledge_schema() -> AsyncIterator[KnowledgeTestDB]:
    schema = f"test_k_{uuid.uuid4().hex[:12]}"
    admin = create_async_engine(settings.database_url, poolclass=NullPool, hide_parameters=True)
    engine: AsyncEngine | None = None
    try:
        async with admin.begin() as conn:
            can_create = (
                await conn.execute(text("SELECT has_database_privilege(current_user, current_database(), 'CREATE')"))
            ).scalar_one()
            assert can_create, "knowledge_svc cannot CREATE a schema in knowledge_db"
            await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        engine = create_async_engine(
            settings.database_url,
            poolclass=NullPool,
            hide_parameters=True,
            connect_args={"server_settings": {"search_path": f"{schema},public"}},
        )
        async with engine.begin() as conn:
            await conn.run_sync(KnowledgeBase.metadata.create_all, checkfirst=False)
        yield KnowledgeTestDB(
            schema=schema,
            engine=engine,
            session_factory=async_sessionmaker(bind=engine, expire_on_commit=False),
        )
    finally:
        if engine is not None:
            await engine.dispose()
        async with admin.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await admin.dispose()
