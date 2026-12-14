"""The LLM provider seam (Phase 10, 10-01; LD-1).

The graph talks to an `LLMProvider`, never to a vendor SDK, so every test runs against the
deterministic `FakeProvider` and the real Anthropic implementation (10-03) sits behind the same
protocol in its own module. This module imports no AI library (the Anthropic module is imported
lazily inside `build_provider`).

Failures are a closed family: each `ProviderError` subclass carries a fixed `code` and a
`retryable` flag and is built with no arguments and a fixed message, so nothing from a vendor
error (a request id, a header, a fragment of the prompt) can travel in it (C-2).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol


@dataclass(frozen=True, slots=True)
class LLMMessage:
    role: Literal["user", "assistant"]
    content: str


@dataclass(frozen=True, slots=True)
class LLMRequest:
    system: str
    messages: tuple[LLMMessage, ...]
    max_output_tokens: int


@dataclass(frozen=True, slots=True)
class TextDelta:
    text: str


@dataclass(frozen=True, slots=True)
class Usage:
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True, slots=True)
class StreamEnd:
    stop_reason: str


StreamItem = TextDelta | Usage | StreamEnd


class LLMProvider(Protocol):
    def stream(self, request: LLMRequest) -> AsyncIterator[StreamItem]: ...


class ProviderError(Exception):
    """Base of the provider failure family; `code` and `retryable` are class attributes."""

    code: str = "provider_unavailable"
    retryable: bool = True

    def __init__(self) -> None:
        super().__init__(f"provider failure: {self.code}")


class ProviderTimeout(ProviderError):
    code = "provider_timeout"
    retryable = True


class ProviderUnavailable(ProviderError):
    code = "provider_unavailable"
    retryable = True


class ProviderRejected(ProviderError):
    code = "provider_rejected"
    retryable = False


class ProviderRefused(ProviderError):
    code = "provider_refused"
    retryable = False


class ProviderOverloaded(ProviderError):
    code = "assistant_busy"
    retryable = True


class ProviderNotConfigured(ProviderError):
    code = "provider_not_configured"
    retryable = False


DEFAULT_SCRIPT: tuple[str, ...] = (
    "Visiting hours are from 9am to 5pm [1]. ",
    "Please check in at the front desk on arrival [1].",
)


class FakeProvider:
    """Deterministic provider: scripted deltas, optional failure and an optional hook after the first delta.

    `fail_after=N` raises `fail_with` once N deltas were yielded (0 = before any). The hook is
    awaited after the first delta has been handed to the consumer, so a test can hold the stream
    open and prove the first frame already left the app.
    """

    def __init__(
        self,
        chunks: Sequence[str] = DEFAULT_SCRIPT,
        usage: Usage | None = None,
        fail_after: int | None = None,
        fail_with: ProviderError | None = None,
        after_first_delta: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.chunks = tuple(chunks)
        self.usage = usage if usage is not None else Usage(input_tokens=42, output_tokens=17)
        self.fail_after = fail_after
        self.fail_with = fail_with if fail_with is not None else ProviderUnavailable()
        self.after_first_delta = after_first_delta
        self.last_request: LLMRequest | None = None
        self.calls = 0

    @property
    def script_text(self) -> str:
        return "".join(self.chunks)

    async def stream(self, request: LLMRequest) -> AsyncIterator[StreamItem]:
        self.last_request = request
        self.calls += 1
        yielded = 0
        if self.fail_after == 0:
            raise self.fail_with
        for chunk in self.chunks:
            yield TextDelta(chunk)
            yielded += 1
            if yielded == 1 and self.after_first_delta is not None:
                await self.after_first_delta()
            if self.fail_after is not None and yielded >= self.fail_after:
                raise self.fail_with
        yield self.usage
        yield StreamEnd("end_turn")


def build_provider(settings: Any) -> LLMProvider:
    """The resilient wrapper over the fake (`fake`) or the Anthropic implementation (`anthropic`).

    Both inner providers are lazy about the key, so the app boots without one; an `anthropic`
    provider with no key fails each call with `ProviderNotConfigured` (not retried). The bulkhead
    and timeouts come from the settings (10-03). `resilience.build_runtime` also exposes the
    bulkhead for the route's admission control.
    """
    from services.knowledge.assistant.resilience import build_runtime

    return build_runtime(settings).provider


__all__ = [
    "DEFAULT_SCRIPT",
    "FakeProvider",
    "LLMMessage",
    "LLMProvider",
    "LLMRequest",
    "ProviderError",
    "ProviderNotConfigured",
    "ProviderOverloaded",
    "ProviderRefused",
    "ProviderRejected",
    "ProviderTimeout",
    "ProviderUnavailable",
    "StreamEnd",
    "StreamItem",
    "TextDelta",
    "Usage",
    "build_provider",
]
