"""Shared DB engine hides bound parameters (CR-02); Redis client is bounded (WR-14).

CR-02: SQLAlchemy's error message carries a `[parameters: (...)]` block with every
bound value (patient name, date of birth, phone, address, e-mail). The shared async
engine is built with `hide_parameters=True` so that block can never reach a log line
or a trace exception event. The live test uses a harmless sentinel, never PHI, and a
control engine without the option proves the test bites.

WR-14: the per-request Redis client carries connect and read timeouts from settings, so
a paused or blackholed Redis fails fast instead of blocking every authenticated request.
"""

from __future__ import annotations

import asyncio
import time
import traceback
from collections.abc import Iterator
from typing import Any

import pytest
from pydantic import ValidationError
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from libs.config import SharedSettings, shared_settings
from libs.db import postgres
from libs.db.redis import get_redis
from services.visit.config import VisitSettings

VISIT_URL = VisitSettings().database_url
OFFLINE_URL = "postgresql+asyncpg://nobody:nothing@127.0.0.1:1/nowhere"
SENTINEL = "CR02-SENTINEL-NOT-PHI"
FAILING_STATEMENT = "SELECT 1 FROM cr02_no_such_table WHERE name = :v"


@pytest.fixture
def isolated_registry(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[Any, Any]]:
    fresh: dict[Any, Any] = {}
    monkeypatch.setattr(postgres, "_registry", fresh)
    yield fresh


def _everything(exc: BaseException) -> str:
    return "\n".join(
        [str(exc), repr(exc), "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))]
    )


async def test_shared_engine_is_built_with_hide_parameters(
    isolated_registry: dict[Any, Any],
) -> None:
    engine = postgres.get_engine(OFFLINE_URL)
    try:
        assert engine.sync_engine.hide_parameters is True
    finally:
        await engine.dispose()


@pytest.mark.integration
async def test_failing_statement_through_shared_engine_does_not_expose_bound_value(
    isolated_registry: dict[Any, Any],
) -> None:
    engine = postgres.get_engine(VISIT_URL)
    try:
        with pytest.raises(DBAPIError) as hidden:
            async with engine.connect() as conn:
                await conn.execute(text(FAILING_STATEMENT), {"v": SENTINEL})
    finally:
        await engine.dispose()

    assert "hidden due to hide_parameters=True" in str(hidden.value)
    assert SENTINEL not in _everything(hidden.value)

    control = create_async_engine(VISIT_URL)
    try:
        with pytest.raises(DBAPIError) as exposed:
            async with control.connect() as conn:
                await conn.execute(text(FAILING_STATEMENT), {"v": SENTINEL})
    finally:
        await control.dispose()

    assert SENTINEL in str(exposed.value), "the control must expose the value or the test proves nothing"


def test_redis_timeout_settings_default_to_two_seconds() -> None:
    settings = SharedSettings(_env_file=None)

    assert settings.redis_connect_timeout_seconds == 2.0
    assert settings.redis_socket_timeout_seconds == 2.0


def test_redis_timeout_settings_read_their_environment_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REDIS_CONNECT_TIMEOUT_SECONDS", "0.75")
    monkeypatch.setenv("REDIS_SOCKET_TIMEOUT_SECONDS", "3.5")

    settings = SharedSettings(_env_file=None)

    assert settings.redis_connect_timeout_seconds == 0.75
    assert settings.redis_socket_timeout_seconds == 3.5


@pytest.mark.parametrize("name", ["REDIS_CONNECT_TIMEOUT_SECONDS", "REDIS_SOCKET_TIMEOUT_SECONDS"])
@pytest.mark.parametrize("value", ["0", "-1"])
def test_redis_timeout_settings_must_be_positive(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError):
        SharedSettings(_env_file=None)


async def test_get_redis_passes_the_configured_timeouts_to_the_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shared_settings, "redis_connect_timeout_seconds", 1.25)
    monkeypatch.setattr(shared_settings, "redis_socket_timeout_seconds", 1.5)

    generator = get_redis()
    client = await anext(generator)
    try:
        kwargs = client.connection_pool.connection_kwargs
        assert kwargs["socket_connect_timeout"] == 1.25
        assert kwargs["socket_timeout"] == 1.5
    finally:
        await generator.aclose()


async def test_hung_redis_fails_fast_with_a_redis_error(monkeypatch: pytest.MonkeyPatch) -> None:
    writers: list[asyncio.StreamWriter] = []

    async def accept_and_stay_silent(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        writers.append(writer)
        await asyncio.sleep(30)

    server = await asyncio.start_server(accept_and_stay_silent, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    monkeypatch.setattr(shared_settings, "redis_url", f"redis://127.0.0.1:{port}/0")
    monkeypatch.setattr(shared_settings, "redis_connect_timeout_seconds", 0.3)
    monkeypatch.setattr(shared_settings, "redis_socket_timeout_seconds", 0.3)

    generator = get_redis()
    client = await anext(generator)
    started = time.monotonic()
    try:
        with pytest.raises(RedisError):
            await asyncio.wait_for(client.get("k"), 10)
        assert time.monotonic() - started < 2.0
    finally:
        await generator.aclose()
        server.close()
        for writer in writers:
            writer.close()
        await server.wait_closed()
