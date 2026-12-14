"""The Anthropic implementation of the provider seam (Phase 10, 10-03; LD-1, OD-10-6, ASST-03).

This is the only module that imports `anthropic`. It streams text deltas, then usage, then a stop
reason through the same `LLMProvider` protocol the fake implements.

Rules this module keeps:

- The key is read from the settings (environment only) once, when the SDK client is built, and
  never appears in a repr, a log event or an exception (T-10-12).
- The request carries `model`, `max_tokens`, `system`, `messages` and optionally `output_config`
  with the effort. No sampling parameter, thinking budget, prefill or forced tool choice: the
  target models reject them (OD-10-6, T-10-17).
- The SDK's own retries are off (`max_retries=0`): the platform's policy in `resilience.py` is the
  only one, otherwise timeouts multiply.
- Every SDK failure becomes a fixed-message `ProviderError` raised `from None`: the SDK message
  can echo request content (T-10-15, C-2).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import anthropic

from libs.observability.logging import get_logger
from services.knowledge.assistant.providers import (
    LLMRequest,
    ProviderError,
    ProviderNotConfigured,
    ProviderRejected,
    ProviderTimeout,
    ProviderUnavailable,
    StreamEnd,
    StreamItem,
    TextDelta,
    Usage,
)

log = get_logger(__name__)

_KNOWN_STOP_REASONS = frozenset({"end_turn", "max_tokens", "refusal"})
_CONNECT_TIMEOUT_SECONDS = 5.0


def map_stop_reason(stop_reason: object) -> str:
    """The platform's stop vocabulary: `end_turn`, `max_tokens`, `refusal`, otherwise `other`."""
    if isinstance(stop_reason, str) and stop_reason in _KNOWN_STOP_REASONS:
        return stop_reason
    return "other"


def map_sdk_error(exc: BaseException) -> ProviderError | None:
    """The fixed `ProviderError` for an SDK exception, or None when it is not an SDK exception.

    `APITimeoutError` subclasses `APIConnectionError`, so it is checked first. A 429 and any 5xx
    (including 529 overloaded) are retryable `ProviderUnavailable`; other 4xx are `ProviderRejected`.
    """
    if isinstance(exc, anthropic.APITimeoutError):
        return ProviderTimeout()
    if isinstance(exc, anthropic.APIConnectionError):
        return ProviderUnavailable()
    if isinstance(exc, anthropic.RateLimitError):
        return ProviderUnavailable()
    if isinstance(exc, anthropic.APIStatusError):
        status = getattr(exc, "status_code", 0)
        if isinstance(status, int) and status >= 500:
            return ProviderUnavailable()
        return ProviderRejected()
    if isinstance(exc, anthropic.APIError):
        # An error event inside an otherwise open stream, or any other SDK-raised API error.
        return ProviderUnavailable()
    return None


class AnthropicProvider:
    """`LLMProvider` over the async SDK streaming helper. The SDK client is injectable for tests."""

    def __init__(self, settings: Any, *, client: Any = None) -> None:
        self._settings = settings
        self._client: Any = client
        self._owns_client = False

    def __repr__(self) -> str:
        return f"AnthropicProvider(model={self._settings.model!r})"

    __str__ = __repr__

    def _api_key(self) -> str | None:
        secret = self._settings.anthropic_api_key
        if secret is None:
            return None
        value = secret.get_secret_value()
        return value or None

    def _get_client(self) -> Any:
        """The injected client, or the SDK client built once and lazily, only when a key is present."""
        if self._client is not None:
            return self._client
        key = self._api_key()
        if key is None:
            raise ProviderNotConfigured
        self._client = anthropic.AsyncAnthropic(
            api_key=key,
            max_retries=0,
            timeout=anthropic.Timeout(self._settings.total_timeout_seconds, connect=_CONNECT_TIMEOUT_SECONDS),
        )
        self._owns_client = True
        return self._client

    def _kwargs(self, request: LLMRequest) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "model": self._settings.model,
            "max_tokens": request.max_output_tokens,
            "system": request.system,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
        }
        if self._settings.effort != "none":
            kwargs["output_config"] = {"effort": self._settings.effort}
        return kwargs

    async def stream(self, request: LLMRequest) -> AsyncIterator[StreamItem]:
        client = self._get_client()  # ProviderNotConfigured here, on the first iteration
        kwargs = self._kwargs(request)
        try:
            async with client.messages.stream(**kwargs) as sdk_stream:
                async for piece in sdk_stream.text_stream:
                    if piece:
                        yield TextDelta(piece)
                final = await sdk_stream.get_final_message()
                usage = getattr(final, "usage", None)
                yield Usage(
                    input_tokens=int(getattr(usage, "input_tokens", 0) or 0),
                    output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
                )
                yield StreamEnd(map_stop_reason(getattr(final, "stop_reason", None)))
        except ProviderError:
            raise
        except Exception as exc:
            mapped = map_sdk_error(exc)
            if mapped is None:
                raise
            log.warning("assistant.provider.error", code=mapped.code, sdk_error=type(exc).__name__)
            raise mapped from None

    async def aclose(self) -> None:
        """Close the SDK client this provider built (an injected client belongs to its owner)."""
        client, owned = self._client, self._owns_client
        if client is not None and owned:
            self._client = None
            self._owns_client = False
            await client.close()


__all__ = ["AnthropicProvider", "map_sdk_error", "map_stop_reason"]
