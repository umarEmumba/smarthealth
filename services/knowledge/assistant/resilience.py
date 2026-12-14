"""Bulkhead, admission tickets and the resilient provider wrapper (Phase 10, 10-03; ASST-03, C-1).

Every provider call runs under:

- a concurrency cap (an `asyncio.Semaphore`), a bounded admission queue, a per-user cap and a
  queue-wait timeout, so a slow or failing provider holds at most its own bounded slots and never
  blocks core operations (T-10-14);
- three timeouts: first token, idle between deltas, and total;
- a retry rule that cannot garble a half-streamed answer: retry only a retryable error that
  happens before the first text delta, at most `max_attempts`, with a linear backoff (T-10-16).

All state lives in one process: the container runs one worker (OD-10-1). Nothing here logs a
prompt, a delta or a key: the only fields ever logged are `code`, `attempt` and `emitted` (C-2).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from libs.observability.logging import get_logger
from services.knowledge.assistant.providers import (
    FakeProvider,
    LLMProvider,
    LLMRequest,
    ProviderError,
    ProviderOverloaded,
    ProviderTimeout,
    StreamItem,
    TextDelta,
)

log = get_logger(__name__)


class Ticket:
    """An admission ticket for one stream; `release()` is idempotent, and it is a context manager."""

    __slots__ = ("_bulkhead", "_released", "user_key")

    def __init__(self, bulkhead: "Bulkhead", user_key: str) -> None:
        self._bulkhead = bulkhead
        self.user_key = user_key
        self._released = False

    @property
    def released(self) -> bool:
        return self._released

    def release(self) -> None:
        if self._released:
            return
        self._released = True
        self._bulkhead._release_admission(self.user_key)

    def __enter__(self) -> "Ticket":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.release()


class Bulkhead:
    """Admission control plus the concurrency slot, all in one process."""

    def __init__(self, max_active: int, max_waiting: int, per_user: int, wait_timeout_seconds: float) -> None:
        self.max_active = max_active
        self.max_waiting = max_waiting
        self.per_user = per_user
        self.wait_timeout_seconds = wait_timeout_seconds
        self._semaphore = asyncio.Semaphore(max_active)
        self._active = 0
        self._waiting = 0
        self._admitted = 0
        self._per_user_counts: dict[str, int] = {}

    # --- read-only counters (tests and the Phase 12 metrics) ---
    @property
    def active(self) -> int:
        return self._active

    @property
    def waiting(self) -> int:
        return self._waiting

    @property
    def admitted(self) -> int:
        return self._admitted

    def admit(self, user_key: str) -> Ticket | None:
        """A ticket, or None when the whole platform or this user is at its limit. Synchronous."""
        if self._admitted >= self.max_active + self.max_waiting:
            return None
        if self._per_user_counts.get(user_key, 0) >= self.per_user:
            return None
        self._admitted += 1
        self._per_user_counts[user_key] = self._per_user_counts.get(user_key, 0) + 1
        return Ticket(self, user_key)

    def _release_admission(self, user_key: str) -> None:
        self._admitted -= 1
        remaining = self._per_user_counts.get(user_key, 0) - 1
        if remaining > 0:
            self._per_user_counts[user_key] = remaining
        else:
            self._per_user_counts.pop(user_key, None)

    @asynccontextmanager
    async def slot(self) -> AsyncIterator[None]:
        """Hold one concurrency slot; a caller that waits longer than the queue wait is refused."""
        self._waiting += 1
        try:
            try:
                await asyncio.wait_for(self._semaphore.acquire(), self.wait_timeout_seconds)
            except TimeoutError:
                raise ProviderOverloaded from None
        finally:
            self._waiting -= 1
        self._active += 1
        try:
            yield
        finally:
            self._active -= 1
            self._semaphore.release()


async def _close(stream: Any) -> None:
    """Close the inner stream, shielded from cancellation; a failing close never masks the real error."""
    aclose = getattr(stream, "aclose", None)
    if aclose is None:
        return
    try:
        await asyncio.shield(aclose())
    except Exception:  # noqa: BLE001, S110 - closing is best effort, the original outcome wins
        pass


class ResilientProvider:
    """`LLMProvider` that puts an inner provider behind the bulkhead, the timeouts and the retry rule."""

    def __init__(
        self,
        inner: LLMProvider,
        bulkhead: Bulkhead,
        *,
        first_token_timeout: float,
        idle_timeout: float,
        total_timeout: float,
        max_attempts: int,
        backoff_seconds: float,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._inner = inner
        self._bulkhead = bulkhead
        self._first_token_timeout = first_token_timeout
        self._idle_timeout = idle_timeout
        self._total_timeout = total_timeout
        self._max_attempts = max_attempts
        self._backoff_seconds = backoff_seconds
        self._sleep = sleep
        self._monotonic = monotonic

    @property
    def bulkhead(self) -> Bulkhead:
        return self._bulkhead

    async def stream(self, request: LLMRequest) -> AsyncIterator[StreamItem]:
        async with self._bulkhead.slot():
            deadline = self._monotonic() + self._total_timeout
            attempt = 0
            while True:
                attempt += 1
                emitted = False
                inner_stream = self._inner.stream(request)
                try:
                    while True:
                        bound = self._idle_timeout if emitted else self._first_token_timeout
                        timeout = min(bound, deadline - self._monotonic())
                        if timeout <= 0:
                            raise ProviderTimeout
                        try:
                            item = await asyncio.wait_for(anext(inner_stream), timeout)
                        except StopAsyncIteration:
                            return
                        except TimeoutError:
                            raise ProviderTimeout from None
                        if isinstance(item, TextDelta):
                            emitted = True
                        yield item
                except ProviderError as exc:
                    retry = (
                        not emitted
                        and exc.retryable
                        and attempt < self._max_attempts
                        and self._monotonic() < deadline
                    )
                    if not retry:
                        log.warning("assistant.provider.failed", code=exc.code, attempt=attempt, emitted=emitted)
                        raise
                    log.info("assistant.provider.retry", code=exc.code, attempt=attempt, emitted=emitted)
                finally:
                    await _close(inner_stream)
                await self._sleep(self._backoff_seconds * attempt)

    async def aclose(self) -> None:
        """Shut the inner provider down (10-05 calls this from the app lifespan)."""
        aclose = getattr(self._inner, "aclose", None)
        if aclose is not None:
            await aclose()


@dataclass(frozen=True, slots=True)
class AssistantRuntime:
    """The provider the graph calls and the bulkhead the route uses for admission control."""

    provider: ResilientProvider
    bulkhead: Bulkhead


def build_runtime(settings: Any) -> AssistantRuntime:
    """Build the inner provider, one bulkhead from the settings, and the wrapper around them."""
    if settings.provider == "fake":
        inner: LLMProvider = FakeProvider()
    else:
        from services.knowledge.assistant.providers_anthropic import AnthropicProvider

        inner = AnthropicProvider(settings)
    bulkhead = Bulkhead(
        settings.concurrency,
        settings.queue,
        settings.per_user_streams,
        settings.queue_wait_seconds,
    )
    provider = ResilientProvider(
        inner,
        bulkhead,
        first_token_timeout=settings.first_token_timeout_seconds,
        idle_timeout=settings.idle_timeout_seconds,
        total_timeout=settings.total_timeout_seconds,
        max_attempts=settings.max_attempts,
        backoff_seconds=settings.retry_backoff_seconds,
    )
    return AssistantRuntime(provider=provider, bulkhead=bulkhead)


__all__ = ["AssistantRuntime", "Bulkhead", "ResilientProvider", "Ticket", "build_runtime"]
