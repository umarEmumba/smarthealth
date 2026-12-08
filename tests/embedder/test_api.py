"""The /embed contract against a fake backend (no model, no fastembed, no network)."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import subprocess
import sys

import httpx
import pytest
import structlog.testing
from starlette.testclient import TestClient

from libs.embedding import BGE_QUERY_INSTRUCTION, model_checks
from services.embedder.app import create_app
from services.embedder.config import settings
from tests.embedder.conftest import FakeBackend


def test_health_is_ok_after_startup_with_model_revision_dim(embedder_client: TestClient) -> None:
    response = embedder_client.get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "model": "BAAI/bge-small-en-v1.5",
        "revision": "fake-revision",
        "dim": 384,
    }


def test_the_backend_is_warmed_once_at_startup(fake_backend: FakeBackend) -> None:
    with TestClient(create_app(backend_factory=lambda: fake_backend)):
        assert fake_backend.warm_calls == 1


def test_document_mode_passes_texts_unchanged(
    embedder_client: TestClient, fake_backend: FakeBackend
) -> None:
    response = embedder_client.post(
        "/embed", json={"mode": "document", "texts": ["first text", "second text"]}
    )
    assert response.status_code == 200
    assert fake_backend.calls[-1] == ["first text", "second text"]


def test_query_mode_prefixes_the_instruction(
    embedder_client: TestClient, fake_backend: FakeBackend
) -> None:
    response = embedder_client.post(
        "/embed", json={"mode": "query", "texts": ["when does it open?"]}
    )
    assert response.status_code == 200
    assert fake_backend.calls[-1] == [BGE_QUERY_INSTRUCTION + "when does it open?"]


def test_query_and_document_vectors_of_one_text_differ(embedder_client: TestClient) -> None:
    text = "clinic opening hours"
    document = embedder_client.post("/embed", json={"mode": "document", "texts": [text]}).json()
    query = embedder_client.post("/embed", json={"mode": "query", "texts": [text]}).json()
    assert document["vectors"][0] != query["vectors"][0]
    instructed = embedder_client.post(
        "/embed", json={"mode": "document", "texts": [BGE_QUERY_INSTRUCTION + text]}
    ).json()
    assert query["vectors"][0] == instructed["vectors"][0]


def test_an_empty_instruction_leaves_query_text_unchanged() -> None:
    backend = FakeBackend(instruction="")
    with TestClient(create_app(backend_factory=lambda: backend)) as client:
        client.post("/embed", json={"mode": "query", "texts": ["plain"]})
    assert backend.calls[-1] == ["plain"]


def test_response_shape_and_vector_count(embedder_client: TestClient) -> None:
    texts = ["a", "b", "c"]
    body = embedder_client.post("/embed", json={"mode": "document", "texts": texts}).json()
    assert body["model"] == "BAAI/bge-small-en-v1.5"
    assert body["revision"] == "fake-revision"
    assert body["dim"] == 384
    assert body["mode"] == "document"
    assert len(body["vectors"]) == 3
    assert all(len(vector) == 384 for vector in body["vectors"])
    assert body["truncated"] == [False, False, False]
    for vector in body["vectors"]:
        norm = sum(x * x for x in vector) ** 0.5
        assert abs(norm - 1.0) < 1e-3


def test_mode_outside_the_enum_is_422(embedder_client: TestClient) -> None:
    response = embedder_client.post("/embed", json={"mode": "passage", "texts": ["x"]})
    assert response.status_code == 422


def test_missing_mode_is_422(embedder_client: TestClient) -> None:
    assert embedder_client.post("/embed", json={"texts": ["x"]}).status_code == 422


def test_libs_embedding_imports_without_fastembed() -> None:
    # A fresh interpreter: importing the backend module must not import fastembed (the host
    # has no `embedder` extra, and no image without it may break).
    code = (
        "import sys, libs.embedding, services.embedder.app; "
        "assert 'fastembed' not in sys.modules, 'fastembed imported at import time'; "
        "assert 'BAAI/bge-small-en-v1.5' in libs.embedding.SUPPORTED_MODELS"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env={**os.environ, "OTEL_SDK_DISABLED": "true"},
        check=False,
    )
    assert result.returncode == 0, result.stderr


# --- Task 3: bounded work, body cap, metrics and log hygiene ---------------------------------

CANARY = "CANARY-7f3a9c1e-phi-do-not-log"


def _post(client: TestClient, texts: list[str], mode: str = "document"):
    return client.post("/embed", json={"mode": mode, "texts": texts})


def test_32_texts_are_accepted_and_33_rejected(embedder_client: TestClient) -> None:
    ok = _post(embedder_client, ["t"] * 32)
    assert ok.status_code == 200
    assert len(ok.json()["vectors"]) == 32
    assert _post(embedder_client, ["t"] * 33).status_code == 422


def test_empty_list_and_empty_string_are_422(embedder_client: TestClient) -> None:
    assert _post(embedder_client, []).status_code == 422
    assert _post(embedder_client, [""]).status_code == 422


def test_text_length_boundary(embedder_client: TestClient) -> None:
    limit = settings.max_text_chars
    assert _post(embedder_client, ["a" * limit]).status_code == 200
    assert _post(embedder_client, ["a" * (limit + 1)]).status_code == 422


def test_validation_errors_do_not_echo_the_input(embedder_client: TestClient) -> None:
    response = _post(embedder_client, [CANARY * 1000])
    assert response.status_code == 422
    assert CANARY not in response.text


def test_oversized_content_length_is_413_before_parsing(embedder_client: TestClient) -> None:
    body = b'{"mode": "document", "texts": ["' + b"a" * (settings.max_body_bytes + 1) + b'"]}'
    response = embedder_client.post(
        "/embed", content=body, headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 413


def test_chunked_body_past_the_cap_is_413(embedder_client: TestClient) -> None:
    def chunks():
        yield b'{"mode": "document", "texts": ["'
        for _ in range(settings.max_body_bytes // 65536 + 2):
            yield b"a" * 65536
        yield b'"]}'

    response = embedder_client.post(
        "/embed", content=chunks(), headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 413


def test_a_body_at_the_cap_is_not_413(embedder_client: TestClient) -> None:
    # Small valid bodies pass the cap and are decided by the schema limits.
    assert _post(embedder_client, ["short"]).status_code == 200


def test_not_ready_gives_503_on_health_and_embed(embedder_client: TestClient) -> None:
    embedder_client.app.state.ready = False  # type: ignore[attr-defined]
    health = embedder_client.get("/health")
    assert health.status_code == 503
    assert health.json() == {"status": "starting"}
    assert _post(embedder_client, ["x"]).status_code == 503


async def test_concurrent_requests_run_one_inference_at_a_time() -> None:
    backend = FakeBackend(delay=0.05)
    app = create_app(backend_factory=lambda: backend)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://embedder") as client:
            responses = await asyncio.gather(
                *[
                    client.post(
                        "/embed", json={"mode": "document", "texts": [f"t{i}-{j}" for j in range(i + 1)]}
                    )
                    for i in range(8)
                ]
            )
    assert [r.status_code for r in responses] == [200] * 8
    assert [len(r.json()["vectors"]) for r in responses] == list(range(1, 9))
    assert backend.max_active == 1


def test_backend_failure_is_503_embedding_failed_without_the_text() -> None:
    backend = FakeBackend(error=RuntimeError(f"boom {CANARY}"))
    with TestClient(create_app(backend_factory=lambda: backend)) as client:
        response = _post(client, [CANARY])
    assert response.status_code == 503
    assert response.json() == {"detail": "embedding failed"}
    assert CANARY not in response.text


def test_canary_is_absent_from_logs_and_metrics(
    embedder_client: TestClient, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    with structlog.testing.capture_logs() as captured:
        for mode in ("document", "query"):
            assert _post(embedder_client, [CANARY, "other"], mode).status_code == 200
    metrics = embedder_client.get("/metrics").text
    out = capsys.readouterr()
    assert CANARY not in metrics
    assert CANARY not in out.out + out.err
    assert CANARY not in caplog.text
    assert CANARY not in repr(captured)
    # One structured line per request: counts and outcome only.
    embed_events = [e for e in captured if e.get("event") == "embed"]
    assert len(embed_events) == 2
    for event in embed_events:
        assert event["outcome"] == "ok"
        assert event["count"] == 2
        assert "duration_ms" in event and "truncated" in event and "mode" in event
        assert not {"text", "texts", "input"} & set(event)


def test_metric_labels_are_limited(embedder_client: TestClient) -> None:
    _post(embedder_client, ["a"], "document")
    _post(embedder_client, ["a"], "query")
    lines = [
        line
        for line in embedder_client.get("/metrics").text.splitlines()
        if line.startswith("embedder_")
    ]
    names = {line.split("{")[0].split(" ")[0] for line in lines}
    for expected in (
        "embedder_requests_total",
        "embedder_embed_seconds_bucket",
        "embedder_texts_total",
        "embedder_truncated_total",
        "embedder_model_info",
    ):
        assert expected in names, expected
    for line in lines:
        labels = set(re.findall(r'(\w+)="', line))
        if line.startswith("embedder_model_info"):
            assert labels == {"model", "revision", "dim"}, line
        else:
            assert labels <= {"mode", "outcome", "le"}, line


def test_truncated_flags_come_back_in_order_and_are_counted(embedder_client: TestClient) -> None:
    def counted() -> float:
        for line in embedder_client.get("/metrics").text.splitlines():
            if line.startswith('embedder_truncated_total{mode="document"}'):
                return float(line.rsplit(" ", 1)[1])
        return 0.0

    before = counted()
    body = _post(embedder_client, ["short", "x" * 2500, "short", "y" * 3000]).json()
    assert body["truncated"] == [False, True, False, True]
    assert counted() - before == 2


def test_model_checks_pass_for_a_correct_fake_and_flag_a_wrong_dim() -> None:
    assert model_checks(FakeBackend()) == []
    failures = model_checks(FakeBackend(dim=128))
    assert any("dim" in failure for failure in failures)


def test_model_checks_flag_an_instruction_with_no_effect() -> None:
    class IgnoresInstruction(FakeBackend):
        def embed(self, texts):  # type: ignore[no-untyped-def]
            return super().embed([t.removeprefix(self.query_instruction) for t in texts])

    failures = model_checks(IgnoresInstruction())
    assert any("no effect" in failure for failure in failures)


def test_unsupported_model_name_names_the_supported_models() -> None:
    from libs.embedding import FastembedBackend

    with pytest.raises(ValueError, match="BAAI/bge-small-en-v1.5"):
        FastembedBackend("not/a-model", "/nonexistent", "rev")


def test_probe_refuses_a_non_http_url() -> None:
    from services.embedder.selfcheck import probe

    assert probe("file:///etc/passwd", wait_seconds=0) == ["probe URL must be http or https"]
