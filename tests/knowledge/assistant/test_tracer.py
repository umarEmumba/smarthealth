"""Tracer: one question streamed end to end through the assistant app, LangGraph and the fake provider.

Proves the architecture of Phase 10 before anything grows on it: auth, scoped retrieval, token
streaming that really is incremental (A-10-1), exactly one terminal event, and a clean failure
path. No network, no database, no real provider (LD-1, LD-4).
"""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from libs.auth.roles import Role
from services.knowledge.assistant.config import AssistantSettings
from services.knowledge.assistant.providers import FakeProvider, ProviderUnavailable, build_provider
from services.knowledge.scope import Principal
from services.knowledge.search.service import SearchUnavailable
from tests.asgi_stream import open_asgi_stream, parse_sse
from tests.knowledge.assistant.conftest import StubSearchService, build_test_app, make_hit, make_user

QUESTION = "What are the visiting hours?"
CLINIC = "2f6c1c2e-3b9a-4d51-9d3e-0a1b2c3d4e5f"
BODY = json.dumps({"message": QUESTION}).encode()
JSON_HEADERS = {"content-type": "application/json", "authorization": "Bearer ignored-by-override"}


def _hits() -> list:
    return [
        make_hit(text="Visiting hours are 9am to 5pm.", document_id="doc-visiting", ordinal="clause-001", page=2),
        make_hit(text="Check in at the front desk.", document_id="doc-checkin", ordinal="faq-004", title=None, page=None, section=None, score=0.7),
    ]


async def _post(app, *, headers=None, content: bytes | None = None) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://assistant") as client:
        return await client.post(
            "/api/assistant/chat", headers=headers if headers is not None else JSON_HEADERS, content=BODY if content is None else content
        )


async def test_stream_shape_tokens_then_exactly_one_final() -> None:
    provider = FakeProvider()
    search = StubSearchService(_hits())
    app = build_test_app(provider, user=make_user(Role.PATIENT, CLINIC), search_service=search)

    response = await _post(app)

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/event-stream; charset=utf-8"
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-accel-buffering"] == "no"
    events = parse_sse(response.content)
    names = [name for name, _ in events]
    assert names[-1] == "final"
    assert names.count("final") == 1 and "error" not in names
    assert names[:-1] and set(names[:-1]) == {"token"}
    assert "".join(data["text"] for name, data in events if name == "token") == provider.script_text
    final = events[-1][1]
    assert final["kind"] == "answer" and final["reason"] is None
    # The default script cites chunk 1 only, so only chunk 1 is listed (citations come from cited markers).
    assert final["citations"] == [
        {"n": 1, "document_id": "doc-visiting", "ordinal": "clause-001", "title": "Visiting Policy", "page": 2, "section": "Hours"},
    ]
    assert final["usage"] == {"input_tokens": 42, "output_tokens": 17}
    assert isinstance(final["disclaimer"], str) and final["disclaimer"]
    # The question and the passages reached the provider as data inside the user message.
    assert provider.last_request is not None
    assert QUESTION in provider.last_request.messages[0].content
    assert "Visiting hours are 9am to 5pm." in provider.last_request.messages[0].content


async def test_retrieval_uses_a_principal_from_the_token_only() -> None:
    search = StubSearchService(_hits())
    app = build_test_app(FakeProvider(), user=make_user(Role.FRONT_DESK, CLINIC), search_service=search)

    await _post(app)

    assert len(search.calls) == 1
    principal, request = search.calls[0]
    assert principal == Principal(role=Role.FRONT_DESK, clinic_id=CLINIC)
    assert request.query == QUESTION
    assert request.k == 5  # the default k
    assert request.clinic_id is None


async def test_body_cannot_widen_scope() -> None:
    search = StubSearchService(_hits())
    app = build_test_app(FakeProvider(), user=make_user(Role.PATIENT, CLINIC), search_service=search)

    response = await _post(app, content=json.dumps({"message": QUESTION, "clinic_id": "x", "role": "admin"}).encode())

    assert response.status_code == 422
    assert search.calls == []
    assert QUESTION not in response.text


@pytest.mark.parametrize("authorization", [None, "Bearer not-a-jwt"])
async def test_unauthenticated_chat_is_401_and_never_echoes_the_request(authorization: str | None) -> None:
    secret_message = "my-private-question-canary"
    app = build_test_app(FakeProvider(), user=None, search_service=StubSearchService(_hits()))
    headers = {"content-type": "application/json"}
    if authorization:
        headers["authorization"] = authorization

    response = await _post(app, headers=headers, content=json.dumps({"message": secret_message}).encode())

    assert response.status_code == 401
    assert secret_message not in response.text


async def test_provider_failure_after_the_first_token_ends_with_one_error_event() -> None:
    # The gate releases the first sentence once the second one starts, so the failure comes after two deltas.
    provider = FakeProvider(
        chunks=("Visiting hours are 9 to 5 [1]. ", "Parking is free [1]. "), fail_after=2, fail_with=ProviderUnavailable()
    )
    app = build_test_app(provider, user=make_user(Role.PATIENT, CLINIC), search_service=StubSearchService(_hits()))

    response = await asyncio.wait_for(_post(app), timeout=5)

    events = parse_sse(response.content)
    assert [name for name, _ in events] == ["token", "error"]
    assert events[-1][1] == {"code": "provider_unavailable", "retryable": True}


async def test_the_first_token_reaches_the_client_before_the_answer_is_complete() -> None:
    release = asyncio.Event()

    async def hold() -> None:
        await release.wait()

    # The gate releases a sentence when the next sentence starts, so the first delta already opens the second one.
    provider = FakeProvider(chunks=("Visiting hours are 9 to 5 [1]. Park", "ing is free [1]."), after_first_delta=hold)
    app = build_test_app(provider, user=make_user(Role.PATIENT, CLINIC), search_service=StubSearchService(_hits()))
    stream = await asyncio.wait_for(
        open_asgi_stream(app, path="/api/assistant/chat", headers=JSON_HEADERS, body=BODY), timeout=5
    )
    try:
        assert stream.status == 200
        seen = b""
        chunks = stream.chunks()
        # A buffering implementation never yields before the Event is set, and this times out.
        while b"event: token" not in seen:
            seen += await asyncio.wait_for(chunks.__anext__(), timeout=5)
        assert not release.is_set()
        assert b"event: final" not in seen
        release.set()
        rest = await asyncio.wait_for(_drain(chunks), timeout=5)
    finally:
        release.set()
        await stream.aclose()

    events = parse_sse(seen + rest)
    names = [name for name, _ in events]
    assert names[-1] == "final" and names.count("final") == 1 and "error" not in names


async def _drain(chunks) -> bytes:
    return b"".join([chunk async for chunk in chunks])


async def test_an_unconfigured_provider_answers_with_one_error_event(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    cfg = AssistantSettings(ASSISTANT_PROVIDER="anthropic")
    assert cfg.anthropic_api_key is None

    app = build_test_app(build_provider(cfg), user=make_user(Role.PATIENT, CLINIC), search_service=StubSearchService(_hits()), settings=cfg)

    response = await asyncio.wait_for(_post(app), timeout=5)

    assert response.status_code == 200
    assert parse_sse(response.content) == [("error", {"code": "provider_not_configured", "retryable": False})]


async def test_a_retrieval_failure_is_a_single_error_event_with_no_provider_call() -> None:
    provider = FakeProvider()
    search = StubSearchService(raise_exc=SearchUnavailable("database"))
    app = build_test_app(provider, user=make_user(Role.PATIENT, CLINIC), search_service=search)

    response = await _post(app)

    assert parse_sse(response.content) == [("error", {"code": "retrieval_unavailable", "retryable": True})]
    assert provider.calls == 0


def test_the_api_key_is_a_secret_with_no_default_and_the_fake_is_refused_in_production(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    key = "sk-ant-test-key-canary-0123456789"
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    field = AssistantSettings.model_fields["anthropic_api_key"]
    assert field.default is None and field.validation_alias == "ANTHROPIC_API_KEY"

    configured = AssistantSettings(ANTHROPIC_API_KEY=key)
    assert configured.anthropic_api_key is not None
    assert configured.anthropic_api_key.get_secret_value() == key
    assert key not in repr(configured) and key not in str(configured)
    assert key not in repr(configured.model_dump())

    # Never read from a .env file by this code.
    (tmp_path / ".env").write_text(f"ANTHROPIC_API_KEY={key}\n")
    monkeypatch.chdir(tmp_path)
    assert AssistantSettings().anthropic_api_key is None
    monkeypatch.setenv("ANTHROPIC_API_KEY", key)
    assert AssistantSettings().anthropic_api_key is not None

    with pytest.raises(ValueError):
        AssistantSettings(ASSISTANT_PROVIDER="fake", environment="production")
    assert AssistantSettings(ASSISTANT_PROVIDER="fake", environment="development").provider == "fake"
    with pytest.raises(ValueError):
        AssistantSettings(ASSISTANT_CHAT_MESSAGE_MAX_CHARS=501)
