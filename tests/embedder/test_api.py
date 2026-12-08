"""The /embed contract against a fake backend (no model, no fastembed, no network)."""

from __future__ import annotations

import os
import subprocess
import sys

from starlette.testclient import TestClient

from libs.embedding import BGE_QUERY_INSTRUCTION
from services.embedder.app import create_app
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
