"""Fixtures for the embedder tests: a deterministic fake backend, no model, no fastembed."""

from __future__ import annotations

import hashlib
import math
import threading
import time
from collections.abc import Iterator

import pytest
from starlette.testclient import TestClient

from libs.embedding import BGE_QUERY_INSTRUCTION
from services.embedder.app import create_app


class FakeBackend:
    """Implements `libs.embedding.EmbeddingBackend` with hash-derived unit vectors."""

    def __init__(
        self,
        *,
        dim: int = 384,
        instruction: str = BGE_QUERY_INSTRUCTION,
        delay: float = 0.0,
        error: Exception | None = None,
    ) -> None:
        self.model_id = "BAAI/bge-small-en-v1.5"
        self.revision = "fake-revision"
        self.dim = dim
        self.max_tokens = 512
        self.query_instruction = instruction
        self.delay = delay
        self.error = error
        self.calls: list[list[str]] = []  # the exact strings received, per call
        self.warm_calls = 0
        self.active = 0
        self.max_active = 0
        self._guard = threading.Lock()

    @staticmethod
    def vector_for(text: str, dim: int = 384) -> list[float]:
        raw: list[float] = []
        counter = 0
        while len(raw) < dim:
            digest = hashlib.sha256(f"{counter}:{text}".encode()).digest()
            raw.extend((byte - 127.5) for byte in digest)
            counter += 1
        raw = raw[:dim]
        norm = math.sqrt(sum(x * x for x in raw))
        return [x / norm for x in raw]

    def embed(self, texts: list[str]) -> tuple[list[list[float]], list[bool]]:
        with self._guard:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            self.calls.append(list(texts))
        try:
            if self.delay:
                time.sleep(self.delay)
            if self.error is not None:
                raise self.error
            return (
                [self.vector_for(text, self.dim) for text in texts],
                [len(text) > 2000 for text in texts],
            )
        finally:
            with self._guard:
                self.active -= 1

    def token_count(self, text: str) -> int:
        return len(text.split())

    def warm(self) -> None:
        self.warm_calls += 1


@pytest.fixture
def fake_backend() -> FakeBackend:
    return FakeBackend()


@pytest.fixture
def embedder_client(fake_backend: FakeBackend) -> Iterator[TestClient]:
    with TestClient(create_app(backend_factory=lambda: fake_backend)) as client:
        yield client
