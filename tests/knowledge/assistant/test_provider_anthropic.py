"""The Anthropic provider against a fake SDK client (Phase 10, 10-03 Task 1; ASST-03, LD-1).

No network and no key: the SDK client is injected. SDK exceptions are built the SDK's own way from
`httpx2` request and response objects (A-10-2c).
"""

from __future__ import annotations

import asyncio
import inspect
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest

from services.knowledge.assistant.config import AssistantSettings
from services.knowledge.assistant.providers import (
    LLMMessage,
    LLMRequest,
    ProviderError,
    ProviderNotConfigured,
    ProviderRejected,
    ProviderTimeout,
    ProviderUnavailable,
    StreamEnd,
    TextDelta,
    Usage,
)
from services.knowledge.assistant.providers_anthropic import AnthropicProvider, map_sdk_error

KEY = "sk-ant-test-0123456789"
MARKER = "MARKER-7f3a9c1e-echoed-prompt"

_REQUEST = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def make_settings(*, key: str | None = KEY, effort: str = "low") -> AssistantSettings:
    kwargs: dict[str, Any] = {"_env_file": None, "ASSISTANT_PROVIDER": "anthropic", "ASSISTANT_EFFORT": effort}
    if key is not None:
        kwargs["ANTHROPIC_API_KEY"] = key
    return AssistantSettings(**kwargs)


def make_request() -> LLMRequest:
    return LLMRequest(
        system="system text",
        messages=(LLMMessage("user", "first question"), LLMMessage("assistant", "first answer"), LLMMessage("user", "second question")),
        max_output_tokens=321,
    )


def status_error(cls: type[anthropic.APIStatusError], status: int, message: str = MARKER) -> anthropic.APIStatusError:
    response = httpx2.Response(status, request=_REQUEST)
    return cls(message, response=response, body=None)


class FakeMessageStream:
    def __init__(
        self,
        pieces: list[str],
        *,
        usage: tuple[int, int] = (11, 7),
        stop_reason: str | None = "end_turn",
        raise_on_enter: BaseException | None = None,
        raise_after: tuple[int, BaseException] | None = None,
        raise_on_final: BaseException | None = None,
    ) -> None:
        self.pieces = pieces
        self.usage = usage
        self.stop_reason = stop_reason
        self.raise_on_enter = raise_on_enter
        self.raise_after = raise_after
        self.raise_on_final = raise_on_final
        self.exited = False

    async def __aenter__(self) -> "FakeMessageStream":
        if self.raise_on_enter is not None:
            raise self.raise_on_enter
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        self.exited = True

    @property
    def text_stream(self):  # noqa: ANN201 - async iterator
        return self._iterate()

    async def _iterate(self):  # noqa: ANN202
        for index, piece in enumerate(self.pieces):
            if self.raise_after is not None and index >= self.raise_after[0]:
                raise self.raise_after[1]
            yield piece
        if self.raise_after is not None and len(self.pieces) <= self.raise_after[0]:
            raise self.raise_after[1]

    async def get_final_message(self) -> Any:
        if self.raise_on_final is not None:
            raise self.raise_on_final
        return SimpleNamespace(
            usage=SimpleNamespace(input_tokens=self.usage[0], output_tokens=self.usage[1]),
            stop_reason=self.stop_reason,
        )


class FakeSdkClient:
    """Records the kwargs of every `messages.stream` call and hands out a scripted stream."""

    def __init__(self, script: FakeMessageStream | None = None) -> None:
        self.script = script if script is not None else FakeMessageStream(["a", "b", "c"])
        self.calls: list[dict[str, Any]] = []
        self.closed = False
        self.messages = SimpleNamespace(stream=self._stream)

    def _stream(self, **kwargs: Any) -> FakeMessageStream:
        self.calls.append(kwargs)
        return self.script

    async def close(self) -> None:
        self.closed = True


async def collect(provider: AnthropicProvider, request: LLMRequest | None = None) -> list[Any]:
    async def run() -> list[Any]:
        return [item async for item in provider.stream(request or make_request())]

    return await asyncio.wait_for(run(), timeout=5)


@pytest.fixture(autouse=True)
def _no_ambient_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


# --- request shape ---------------------------------------------------------------------------------


async def test_the_request_carries_only_the_allowed_parameters() -> None:
    client = FakeSdkClient()
    await collect(AnthropicProvider(make_settings(effort="low"), client=client))

    (kwargs,) = client.calls
    assert set(kwargs) == {"model", "max_tokens", "system", "messages", "output_config"}
    assert kwargs["model"] == "claude-opus-5-5"
    assert kwargs["max_tokens"] == 321
    assert kwargs["system"] == "system text"
    assert kwargs["output_config"] == {"effort": "low"}
    assert kwargs["messages"] == [
        {"role": "user", "content": "first question"},
        {"role": "assistant", "content": "first answer"},
        {"role": "user", "content": "second question"},
    ]
    for forbidden in ("temperature", "top_p", "top_k", "thinking", "tool_choice", "tools", "stop_sequences", "extra_body"):
        assert forbidden not in kwargs


async def test_effort_none_omits_output_config() -> None:
    client = FakeSdkClient()
    await collect(AnthropicProvider(make_settings(effort="none"), client=client))
    assert set(client.calls[0]) == {"model", "max_tokens", "system", "messages"}


# --- event mapping ---------------------------------------------------------------------------------


async def test_text_then_usage_then_stop_reason() -> None:
    client = FakeSdkClient(FakeMessageStream(["Hel", "lo ", "there"], usage=(11, 7), stop_reason="end_turn"))
    items = await collect(AnthropicProvider(make_settings(), client=client))
    assert items == [TextDelta("Hel"), TextDelta("lo "), TextDelta("there"), Usage(11, 7), StreamEnd("end_turn")]


async def test_empty_text_pieces_are_skipped() -> None:
    client = FakeSdkClient(FakeMessageStream(["", "a", "", "b"]))
    items = await collect(AnthropicProvider(make_settings(), client=client))
    assert [i for i in items if isinstance(i, TextDelta)] == [TextDelta("a"), TextDelta("b")]


@pytest.mark.parametrize(
    ("sdk_reason", "mapped"),
    [
        ("end_turn", "end_turn"),
        ("max_tokens", "max_tokens"),
        ("refusal", "refusal"),
        ("stop_sequence", "other"),
        ("tool_use", "other"),
        ("pause_turn", "other"),
        ("something_new", "other"),
        (None, "other"),
    ],
)
async def test_stop_reasons_map_to_the_platform_vocabulary(sdk_reason: str | None, mapped: str) -> None:
    client = FakeSdkClient(FakeMessageStream(["x"], stop_reason=sdk_reason))
    items = await collect(AnthropicProvider(make_settings(), client=client))
    assert items[-1] == StreamEnd(mapped)


async def test_the_sdk_stream_context_is_closed_after_a_normal_end() -> None:
    script = FakeMessageStream(["x"])
    await collect(AnthropicProvider(make_settings(), client=FakeSdkClient(script)))
    assert script.exited is True


# --- error mapping ---------------------------------------------------------------------------------

ERROR_CASES = [
    pytest.param(lambda: anthropic.APITimeoutError(request=_REQUEST), ProviderTimeout, id="timeout"),
    pytest.param(lambda: anthropic.APIConnectionError(message=MARKER, request=_REQUEST), ProviderUnavailable, id="connection"),
    pytest.param(lambda: status_error(anthropic.RateLimitError, 429), ProviderUnavailable, id="rate-limit-429"),
    pytest.param(lambda: status_error(anthropic.APIStatusError, 500), ProviderUnavailable, id="status-500"),
    pytest.param(lambda: status_error(anthropic.APIStatusError, 503), ProviderUnavailable, id="status-503"),
    pytest.param(lambda: status_error(anthropic.APIStatusError, 529), ProviderUnavailable, id="overloaded-529"),
    pytest.param(lambda: status_error(anthropic.AuthenticationError, 401), ProviderRejected, id="authentication-401"),
    pytest.param(lambda: status_error(anthropic.PermissionDeniedError, 403), ProviderRejected, id="permission-403"),
    pytest.param(lambda: status_error(anthropic.BadRequestError, 400), ProviderRejected, id="bad-request-400"),
    pytest.param(lambda: status_error(anthropic.NotFoundError, 404), ProviderRejected, id="not-found-404"),
    pytest.param(lambda: status_error(anthropic.APIStatusError, 422), ProviderRejected, id="other-4xx-422"),
]


@pytest.mark.parametrize(("build", "expected"), ERROR_CASES)
async def test_sdk_errors_raised_on_enter_map_to_the_fixed_family(build, expected: type[ProviderError]) -> None:
    client = FakeSdkClient(FakeMessageStream(["x"], raise_on_enter=build()))
    with pytest.raises(expected) as caught:
        await collect(AnthropicProvider(make_settings(), client=client))
    assert type(caught.value) is expected


@pytest.mark.parametrize(("build", "expected"), ERROR_CASES)
async def test_sdk_errors_raised_while_iterating_map_the_same_way_after_two_deltas(build, expected: type[ProviderError]) -> None:
    client = FakeSdkClient(FakeMessageStream(["one", "two", "three"], raise_after=(2, build())))
    provider = AnthropicProvider(make_settings(), client=client)
    seen: list[Any] = []

    async def run() -> None:
        async for item in provider.stream(make_request()):
            seen.append(item)

    with pytest.raises(expected):
        await asyncio.wait_for(run(), timeout=5)
    assert seen == [TextDelta("one"), TextDelta("two")]


async def test_an_sdk_error_on_the_final_message_is_mapped_too() -> None:
    client = FakeSdkClient(FakeMessageStream(["x"], raise_on_final=anthropic.APIConnectionError(message=MARKER, request=_REQUEST)))
    with pytest.raises(ProviderUnavailable):
        await collect(AnthropicProvider(make_settings(), client=client))


async def test_an_exception_that_is_not_the_sdks_is_not_swallowed() -> None:
    client = FakeSdkClient(FakeMessageStream(["x"], raise_on_enter=ValueError("programming error")))
    with pytest.raises(ValueError, match="programming error"):
        await collect(AnthropicProvider(make_settings(), client=client))


@pytest.mark.parametrize(("build", "expected"), ERROR_CASES)
async def test_mapped_errors_have_fixed_text_no_cause_and_never_the_sdk_message(build, expected: type[ProviderError]) -> None:
    client = FakeSdkClient(FakeMessageStream(["x"], raise_on_enter=build()))
    with pytest.raises(expected) as caught:
        await collect(AnthropicProvider(make_settings(), client=client))
    exc = caught.value
    assert exc.__cause__ is None
    assert exc.__suppress_context__ is True
    assert str(exc) == f"provider failure: {expected.code}"
    for text in (str(exc), repr(exc)):
        assert MARKER not in text and KEY not in text


def test_map_sdk_error_returns_none_for_non_sdk_exceptions() -> None:
    assert map_sdk_error(ValueError("x")) is None
    assert map_sdk_error(asyncio.CancelledError()) is None


# --- key and client lifecycle ----------------------------------------------------------------------


async def test_no_key_fails_at_the_first_iteration_and_never_builds_the_sdk_client(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(**kwargs: Any) -> Any:  # pragma: no cover - must not run
        raise AssertionError("the SDK client must not be built without a key")

    monkeypatch.setattr(anthropic, "AsyncAnthropic", boom)
    provider = AnthropicProvider(make_settings(key=None))  # the constructor never raises
    with pytest.raises(ProviderNotConfigured):
        await collect(provider)
    with pytest.raises(ProviderNotConfigured):
        await collect(provider)


async def test_with_a_key_the_client_is_built_once_lazily_without_sdk_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[dict[str, Any]] = []
    fake = FakeSdkClient()

    def factory(**kwargs: Any) -> FakeSdkClient:
        built.append(kwargs)
        return fake

    monkeypatch.setattr(anthropic, "AsyncAnthropic", factory)
    provider = AnthropicProvider(make_settings())
    assert built == []  # lazy: nothing built by the constructor

    await collect(provider)
    await collect(provider)

    assert len(built) == 1
    assert built[0]["max_retries"] == 0
    assert built[0]["api_key"] == KEY
    timeout = built[0]["timeout"]
    assert isinstance(timeout, anthropic.Timeout)
    assert len(fake.calls) == 2

    await provider.aclose()
    assert fake.closed is True
    await provider.aclose()  # a second close is a no-op


async def test_aclose_without_a_built_client_is_a_no_op_and_an_injected_client_is_left_open() -> None:
    await AnthropicProvider(make_settings(key=None)).aclose()
    client = FakeSdkClient()
    provider = AnthropicProvider(make_settings(), client=client)
    await collect(provider)
    await provider.aclose()
    assert client.closed is False


# --- SDK shape (A-10-2b) ---------------------------------------------------------------------------


def test_the_installed_sdk_has_the_documented_shape() -> None:
    client = anthropic.AsyncAnthropic(api_key="x", max_retries=0)  # constructing sends nothing
    parameters = inspect.signature(client.messages.stream).parameters
    for name in ("model", "max_tokens", "messages", "system", "output_config"):
        assert name in parameters, f"messages.stream has no `{name}` parameter"
    for name in (
        "APITimeoutError",
        "APIConnectionError",
        "RateLimitError",
        "APIStatusError",
        "AuthenticationError",
        "PermissionDeniedError",
        "BadRequestError",
        "NotFoundError",
        "Timeout",
    ):
        assert hasattr(anthropic, name), f"anthropic.{name} is missing"
    assert issubclass(anthropic.APITimeoutError, anthropic.APIConnectionError)
    assert issubclass(anthropic.RateLimitError, anthropic.APIStatusError)
    assert client.max_retries == 0
