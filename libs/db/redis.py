"""Per-request Redis dependency (shared JWT denylist + rate-limit counters).

A fresh client per request is intentionally simple — connection pooling/reuse
is a later optimization, not a correctness requirement for this phase.

The client carries connect and read timeouts from `SharedSettings` (WR-14): without them
a paused or blackholed Redis blocks every authenticated request until the gateway's
upstream timeout. A timeout raises `redis.exceptions.TimeoutError`, a `RedisError`, which
the callers already treat as a fail-closed 503.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from redis.asyncio import Redis

from libs.config import shared_settings


async def get_redis() -> AsyncIterator[Redis]:
    client = Redis.from_url(
        shared_settings.redis_url,
        decode_responses=True,
        socket_connect_timeout=shared_settings.redis_connect_timeout_seconds,
        socket_timeout=shared_settings.redis_socket_timeout_seconds,
    )
    try:
        yield client
    finally:
        await client.aclose()
