"""Bulkhead, admission tickets and the resilient provider (Phase 10, 10-03 Task 2; ASST-03, C-1).

A scripted `FakeInner` stands in for the provider; bounds are tens of milliseconds and every await
is guarded so a hang fails fast.
"""

from __future__ import annotations

import asyncio
import random
from contextlib import aclosing
from typing import Any

import pytest

from services.knowledge.assistant import resilience
from services.knowledge.assistant.config import AssistantSettings
from services.knowledge.assistant.providers import (
    LLMMessage,
    LLMRequest,
    ProviderError,
    ProviderNotConfigured,
    ProviderOverloaded,
    ProviderRejected,
    ProviderTimeout,
    ProviderUnavailable,
    StreamEnd,
    StreamItem,
    TextDelta,
    Usage,
    build_provider,
)
from services.knowledge.assistant.resilience import Bulkhead, ResilientProvider, build_runtime

GUARD = 5.0

OK_SCRIPT = [("delta", "a"), ("delta", "b"), ("end",)]


def request() -> LLMRequest:
    return LLMRequest(system="s", messages=(LLMMessage("user", "question"),), max_output_tokens=100)


class FakeInner:
    """Scripted inner provider: one script per attempt (the last repeats), an active counter, a close count."""

    def __init__(self, *scripts: list[tuple[Any, ...]]) -> None:
        self.scripts = scripts or (OK_SCRIPT,)
        self.calls = 0
        self.active = 0
        self.max_active = 0
        self.closed = 0
        self.release = asyncio.Event()  # for the "hold" step

    async def stream(self, req: LLMRequest):  # noqa: ANN201
        self.calls += 1
        script = self.scripts[min(self.calls - 1, len(self.scripts) - 1)]
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            for step in script:
                kind = step[0]
                if kind == "delta":
                    yield TextDelta(step[1])
                elif kind == "raise":
                    raise step[1]
                elif kind == "stall":
                    await asyncio.Event().wait()
                elif kind == "hold":
                    await self.release.wait()
                elif kind == "sleep":
                    await asyncio.sleep(step[1])
                elif kind == "trickle":
                    while True:
                        await asyncio.sleep(0.01)
                        yield TextDelta("x")
                elif kind == "end":
                    yield Usage(1, 1)
                    yield StreamEnd("end_turn")
        finally:
            self.active -= 1
            self.closed += 1


class Sleeps:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, delay: float) -> None:
        self.delays.append(delay)


def make_provider(
    inner: Any,
    *,
    concurrency: int = 4,
    queue: int = 8,
    per_user: int = 2,
    queue_wait: float = 1.0,
    first: float = 0.1,
    idle: float = 0.1,
    total: float = 1.0,
    max_attempts: int = 2,
    backoff: float = 0.25,
    sleep: Any = None,
) -> ResilientProvider:
    bulkhead = Bulkhead(concurrency, queue, per_user, queue_wait)
    return ResilientProvider(
        inner,
        bulkhead,
        first_token_timeout=first,
        idle_timeout=idle,
        total_timeout=total,
        max_attempts=max_attempts,
        backoff_seconds=backoff,
        sleep=sleep if sleep is not None else Sleeps(),
    )


async def run(provider: ResilientProvider, seen: list[StreamItem] | None = None) -> list[StreamItem]:
    items: list[StreamItem] = [] if seen is None else seen

    async def consume() -> None:
        async with aclosing(provider.stream(request())) as stream:
            async for item in stream:
                items.append(item)

    await asyncio.wait_for(consume(), GUARD)
    return items


def assert_idle(provider: ResilientProvider) -> None:
    bulkhead = provider.bulkhead
    assert (bulkhead.active, bulkhead.waiting, bulkhead.admitted) == (0, 0, 0)


# --- retry -----------------------------------------------------------------------------------------


async def test_a_failure_before_any_delta_is_retried_once_with_the_backoff() -> None:
    inner = FakeInner([("raise", ProviderUnavailable())], OK_SCRIPT)
    sleeps = Sleeps()
    provider = make_provider(inner, sleep=sleeps, backoff=0.25)

    items = await run(provider)

    assert items == [TextDelta("a"), TextDelta("b"), Usage(1, 1), StreamEnd("end_turn")]
    assert inner.calls == 2
    assert sleeps.delays == [0.25]
    assert inner.closed == 2
    assert_idle(provider)


async def test_the_second_failure_re_raises_the_same_error() -> None:
    first, second = ProviderUnavailable(), ProviderUnavailable()
    inner = FakeInner([("raise", first)], [("raise", second)])
    sleeps = Sleeps()
    provider = make_provider(inner, max_attempts=2, sleep=sleeps)

    with pytest.raises(ProviderUnavailable) as caught:
        await run(provider)

    assert caught.value is second
    assert inner.calls == 2 and len(sleeps.delays) == 1
    assert_idle(provider)


async def test_a_rejection_is_never_retried() -> None:
    inner = FakeInner([("raise", ProviderRejected())], OK_SCRIPT)
    sleeps = Sleeps()
    provider = make_provider(inner, sleep=sleeps)
    with pytest.raises(ProviderRejected):
        await run(provider)
    assert inner.calls == 1 and sleeps.delays == []
    assert_idle(provider)


async def test_a_provider_that_is_not_configured_is_not_retried() -> None:
    inner = FakeInner([("raise", ProviderNotConfigured())], OK_SCRIPT)
    provider = make_provider(inner)
    with pytest.raises(ProviderNotConfigured):
        await run(provider)
    assert inner.calls == 1


async def test_a_timeout_error_before_the_first_delta_is_retried() -> None:
    inner = FakeInner([("raise", ProviderTimeout())], OK_SCRIPT)
    provider = make_provider(inner)
    items = await run(provider)
    assert items[-1] == StreamEnd("end_turn") and inner.calls == 2


async def test_backoff_grows_with_the_attempt_number() -> None:
    inner = FakeInner([("raise", ProviderUnavailable())], [("raise", ProviderUnavailable())], OK_SCRIPT)
    sleeps = Sleeps()
    provider = make_provider(inner, max_attempts=3, backoff=0.5, sleep=sleeps)
    await run(provider)
    assert sleeps.delays == [0.5, 1.0] and inner.calls == 3


async def test_no_retry_after_output_so_the_text_is_never_duplicated() -> None:
    inner = FakeInner([("delta", "partial"), ("raise", ProviderUnavailable())], OK_SCRIPT)
    sleeps = Sleeps()
    provider = make_provider(inner, sleep=sleeps)
    seen: list[StreamItem] = []

    with pytest.raises(ProviderUnavailable):
        await run(provider, seen)

    assert seen == [TextDelta("partial")]
    assert inner.calls == 1 and sleeps.delays == []
    assert_idle(provider)


# --- timeouts --------------------------------------------------------------------------------------


async def test_a_provider_that_never_answers_fails_at_the_first_token_bound() -> None:
    inner = FakeInner([("stall",)])
    provider = make_provider(inner, first=0.03, idle=1.0, total=2.0, max_attempts=1)
    started = asyncio.get_running_loop().time()
    with pytest.raises(ProviderTimeout):
        await run(provider)
    assert asyncio.get_running_loop().time() - started < 1.0
    assert inner.closed == 1 and inner.active == 0
    assert_idle(provider)


async def test_a_first_token_timeout_is_retried_while_attempts_remain() -> None:
    inner = FakeInner([("stall",)], OK_SCRIPT)
    provider = make_provider(inner, first=0.03, idle=1.0, total=2.0, max_attempts=2)
    items = await run(provider)
    assert items[-1] == StreamEnd("end_turn") and inner.calls == 2 and inner.closed == 2


async def test_a_stream_that_goes_quiet_fails_at_the_idle_bound() -> None:
    inner = FakeInner([("delta", "one"), ("stall",)])
    provider = make_provider(inner, first=1.0, idle=0.03, total=2.0)
    seen: list[StreamItem] = []
    with pytest.raises(ProviderTimeout):
        await run(provider, seen)
    assert seen == [TextDelta("one")]
    assert inner.calls == 1 and inner.closed == 1 and inner.active == 0
    assert_idle(provider)


async def test_a_trickling_stream_fails_at_the_total_bound() -> None:
    inner = FakeInner([("trickle",)])
    provider = make_provider(inner, first=1.0, idle=1.0, total=0.12)
    seen: list[StreamItem] = []
    started = asyncio.get_running_loop().time()
    with pytest.raises(ProviderTimeout):
        await run(provider, seen)
    elapsed = asyncio.get_running_loop().time() - started
    assert seen and elapsed < 1.0
    assert inner.calls == 1 and inner.closed == 1 and inner.active == 0
    assert_idle(provider)


# --- concurrency, admission, queue wait ------------------------------------------------------------


async def test_never_more_than_the_cap_of_inner_streams_are_active() -> None:
    inner = FakeInner([("delta", "a"), ("sleep", 0.05), ("end",)])
    provider = make_provider(inner, concurrency=2, queue=10, queue_wait=3.0, idle=1.0, first=1.0, total=5.0)

    results = await asyncio.wait_for(asyncio.gather(*(run(provider) for _ in range(5))), GUARD)

    assert inner.max_active == 2
    assert all(r[-1] == StreamEnd("end_turn") for r in results)
    assert inner.calls == 5
    assert_idle(provider)


def test_admission_is_bounded_globally_and_per_user() -> None:
    bulkhead = Bulkhead(max_active=2, max_waiting=1, per_user=2, wait_timeout_seconds=1.0)
    t1, t2, t3 = bulkhead.admit("a"), bulkhead.admit("b"), bulkhead.admit("c")
    assert t1 and t2 and t3 and bulkhead.admitted == 3
    assert bulkhead.admit("d") is None  # 2 active + 1 queued in flight

    t1.release()
    assert bulkhead.admitted == 2
    assert bulkhead.admit("d") is not None


def test_a_user_at_the_per_user_cap_is_refused_while_another_user_is_admitted() -> None:
    bulkhead = Bulkhead(max_active=4, max_waiting=8, per_user=2, wait_timeout_seconds=1.0)
    assert bulkhead.admit("u1") and bulkhead.admit("u1")
    assert bulkhead.admit("u1") is None
    assert bulkhead.admit("u2") is not None


def test_releasing_a_ticket_frees_exactly_one_admission_however_it_is_released() -> None:
    bulkhead = Bulkhead(max_active=4, max_waiting=8, per_user=2, wait_timeout_seconds=1.0)
    first = bulkhead.admit("u")
    second = bulkhead.admit("u")
    assert first and second and bulkhead.admit("u") is None

    first.release()
    first.release()  # idempotent
    assert bulkhead.admitted == 1 and first.released
    assert bulkhead.admit("u") is not None  # exactly one place came free
    assert bulkhead.admit("u") is None

    third = bulkhead.admit("v")
    assert third is not None
    with third:
        assert bulkhead.admitted == 3
    assert third.released and bulkhead.admitted == 2
    third.release()
    assert bulkhead.admitted == 2


async def test_a_caller_that_waits_longer_than_the_queue_wait_is_refused_and_not_counted_active() -> None:
    inner = FakeInner([("hold",), ("end",)])
    provider = make_provider(inner, concurrency=1, queue=2, queue_wait=0.05, first=2.0, idle=2.0, total=5.0)
    holder = asyncio.create_task(run(provider))
    await asyncio.wait_for(_until(lambda: provider.bulkhead.active == 1), GUARD)

    with pytest.raises(ProviderOverloaded) as caught:
        await run(provider)
    assert caught.value.code == "assistant_busy" and caught.value.retryable is True
    assert provider.bulkhead.active == 1 and provider.bulkhead.waiting == 0
    assert inner.calls == 1  # the refused caller never reached the provider

    inner.release.set()
    await asyncio.wait_for(holder, GUARD)
    assert_idle(provider)


async def _until(predicate: Any) -> None:
    while not predicate():
        await asyncio.sleep(0.005)


# --- cancellation ----------------------------------------------------------------------------------


async def test_cancelling_the_consumer_mid_stream_closes_the_inner_stream_and_frees_the_slot() -> None:
    inner = FakeInner([("delta", "a"), ("stall",)])
    provider = make_provider(inner, concurrency=1, first=2.0, idle=2.0, total=5.0)
    seen: list[StreamItem] = []
    task = asyncio.create_task(run(provider, seen))
    await asyncio.wait_for(_until(lambda: len(seen) == 1), GUARD)
    assert provider.bulkhead.active == 1

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, GUARD)

    assert inner.closed == 1 and inner.active == 0
    assert_idle(provider)

    # The freed slot is usable at once.
    inner.scripts = (OK_SCRIPT,)
    inner.calls = 0
    assert (await run(provider))[-1] == StreamEnd("end_turn")


async def test_closing_the_stream_early_closes_the_inner_stream_and_frees_the_slot() -> None:
    inner = FakeInner([("delta", "a"), ("delta", "b"), ("end",)])
    provider = make_provider(inner, concurrency=1)
    stream = provider.stream(request())
    assert await asyncio.wait_for(anext(stream), GUARD) == TextDelta("a")
    assert provider.bulkhead.active == 1

    await asyncio.wait_for(stream.aclose(), GUARD)

    assert inner.closed == 1 and inner.active == 0
    assert_idle(provider)


async def test_counters_return_to_zero_after_a_random_mix_of_outcomes() -> None:
    rng = random.Random(20260514)
    scenarios: dict[str, list[list[tuple[Any, ...]]]] = {
        "success": [OK_SCRIPT],
        "retry-then-success": [[("raise", ProviderUnavailable())], OK_SCRIPT],
        "failure": [[("raise", ProviderUnavailable())], [("raise", ProviderUnavailable())]],
        "rejected": [[("raise", ProviderRejected())]],
        "timeout": [[("stall",)]],
        "midstream-failure": [[("delta", "x"), ("raise", ProviderUnavailable())]],
        "cancel": [[("delta", "x"), ("stall",)]],
    }
    inners: list[FakeInner] = []
    bulkhead = Bulkhead(max_active=3, max_waiting=27, per_user=30, wait_timeout_seconds=GUARD)

    async def one(index: int) -> str:
        name = rng.choice(list(scenarios))
        inner = FakeInner(*scenarios[name])
        inners.append(inner)
        provider = ResilientProvider(
            inner,
            bulkhead,
            first_token_timeout=0.03,
            idle_timeout=0.03,
            total_timeout=1.0,
            max_attempts=2,
            backoff_seconds=0.0,
            sleep=_instant_sleep,
        )
        ticket = bulkhead.admit(f"user-{index % 5}")
        assert ticket is not None
        try:
            task = asyncio.create_task(run(provider))
            if name == "cancel":
                await asyncio.sleep(0.01)
                task.cancel()
            try:
                await asyncio.wait_for(task, GUARD)
            except (ProviderError, asyncio.CancelledError):
                pass
        finally:
            ticket.release()
        return name

    names = await asyncio.wait_for(asyncio.gather(*(one(i) for i in range(30))), 30)

    assert len(set(names)) >= 5, "the random mix should exercise most scenarios"
    assert (bulkhead.active, bulkhead.waiting, bulkhead.admitted) == (0, 0, 0)
    assert all(inner.active == 0 for inner in inners)
    assert all(inner.closed == inner.calls for inner in inners)


async def _instant_sleep(delay: float) -> None:
    await asyncio.sleep(0)


# --- wiring, shutdown, logs ------------------------------------------------------------------------


def make_settings(**overrides: Any) -> AssistantSettings:
    return AssistantSettings(_env_file=None, **overrides)


@pytest.mark.parametrize("name", ["fake", "anthropic"])
def test_build_provider_and_build_runtime_return_the_wrapper_with_the_settings_numbers(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    settings = make_settings(
        ASSISTANT_PROVIDER=name,
        ASSISTANT_CONCURRENCY=3,
        ASSISTANT_QUEUE=5,
        ASSISTANT_PER_USER_STREAMS=1,
        ASSISTANT_QUEUE_WAIT_SECONDS=2.5,
        ASSISTANT_FIRST_TOKEN_TIMEOUT_SECONDS=7,
        ASSISTANT_IDLE_TIMEOUT_SECONDS=8,
        ASSISTANT_TOTAL_TIMEOUT_SECONDS=30,
        ASSISTANT_MAX_ATTEMPTS=3,
        ASSISTANT_RETRY_BACKOFF_SECONDS=1.5,
    )

    assert isinstance(build_provider(settings), ResilientProvider)
    runtime = build_runtime(settings)

    assert isinstance(runtime.provider, ResilientProvider)
    assert runtime.bulkhead is runtime.provider.bulkhead
    bulkhead = runtime.bulkhead
    assert (bulkhead.max_active, bulkhead.max_waiting, bulkhead.per_user, bulkhead.wait_timeout_seconds) == (3, 5, 1, 2.5)
    provider = runtime.provider
    assert (provider._first_token_timeout, provider._idle_timeout, provider._total_timeout) == (7, 8, 30)
    assert (provider._max_attempts, provider._backoff_seconds) == (3, 1.5)


async def test_the_fake_provider_streams_through_the_wrapper() -> None:
    runtime = build_runtime(make_settings(ASSISTANT_PROVIDER="fake"))
    items = await run(runtime.provider)
    assert isinstance(items[0], TextDelta) and items[-1] == StreamEnd("end_turn")
    assert_idle(runtime.provider)


async def test_an_anthropic_provider_without_a_key_fails_each_call_without_a_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    sleeps = Sleeps()
    runtime = build_runtime(make_settings(ASSISTANT_PROVIDER="anthropic"))
    runtime.provider._sleep = sleeps
    for _ in range(2):
        with pytest.raises(ProviderNotConfigured):
            await run(runtime.provider)
    assert sleeps.delays == []  # non-retryable: never slept, never retried
    assert_idle(runtime.provider)


async def test_aclose_awaits_the_inner_aclose_and_is_a_no_op_without_one() -> None:
    class Closable(FakeInner):
        closed_provider = False

        async def aclose(self) -> None:
            self.closed_provider = True

    closable = Closable()
    await make_provider(closable).aclose()
    assert closable.closed_provider is True

    await make_provider(FakeInner()).aclose()  # no aclose on the inner: nothing happens


class RecordingLog:
    def __init__(self) -> None:
        self.events: list[tuple[str, str, dict[str, Any]]] = []

    def info(self, event: str, **fields: Any) -> None:
        self.events.append(("info", event, fields))

    def warning(self, event: str, **fields: Any) -> None:
        self.events.append(("warning", event, fields))


async def test_the_wrapper_logs_only_code_attempt_and_emitted(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = RecordingLog()
    monkeypatch.setattr(resilience, "log", recorder)
    secret_prompt = "PROMPT-CANARY-0b7d"
    inner = FakeInner([("raise", ProviderUnavailable())], [("delta", secret_prompt), ("raise", ProviderUnavailable())])
    provider = make_provider(inner)

    with pytest.raises(ProviderUnavailable):
        await run(provider)

    assert [(level, event) for level, event, _ in recorder.events] == [
        ("info", "assistant.provider.retry"),
        ("warning", "assistant.provider.failed"),
    ]
    for _, _, fields in recorder.events:
        assert set(fields) == {"code", "attempt", "emitted"}
        assert isinstance(fields["emitted"], bool) and isinstance(fields["attempt"], int)
        assert secret_prompt not in repr(fields)
    assert recorder.events[1][2] == {"code": "provider_unavailable", "attempt": 2, "emitted": True}
