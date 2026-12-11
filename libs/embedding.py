"""Embedding model backend shared by the embedder container and the D-08 in-process fallback.

One implementation, two deployments (04-05 assumption-delta decision): the separate
`embedder` service builds a `FastembedBackend` at startup, and the in-process fallback
(plan 04-10) would build the very same class inside the knowledge API, so neither service
imports the other. This module NEVER imports fastembed at import time: `fastembed` (and the
onnxruntime/numpy stack it pulls in) is imported inside `FastembedBackend.__init__` only, so
the host test environment, which does not install the `embedder` extra, can still import it
(research Pitfall 9) and every image that does not carry the extra stays unchanged (D-12).

Two behaviours are made explicit here because fastembed does neither (research Patterns 3, 4):

* The BGE query instruction is applied by the CALLER (the embedder app prepends
  `ModelSpec.query_instruction` in query mode); fastembed's `query_embed` is a plain `embed`.
* fastembed silently truncates at the model's token window. `truncated[i]` is read from the
  tokenizer's overflowing pieces, never from the token-id count (an exact-window text has
  exactly `max_tokens` ids and is not truncated).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Protocol

BGE_QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "

EXPECTED_DIM = 384


@dataclass(frozen=True)
class ModelSpec:
    """What the service needs to know about one supported model."""

    dim: int
    max_tokens: int
    query_instruction: str
    # Text the embedder is given in front of every passage (not every query). Both supported
    # models embed passages bare, so it is "". The knowledge chunker (05-03, D-15) counts
    # `passage_prefix + chunk.text` against its budget, so a model that gains a prefix later
    # cannot silently overflow its window.
    passage_prefix: str = ""


# Keyed by the model name fastembed knows it under. bge-small is the default (D-06); MiniLM is
# the D-07 fallback, selected by a build-argument change and never by a code change.
SUPPORTED_MODELS: dict[str, ModelSpec] = {
    "BAAI/bge-small-en-v1.5": ModelSpec(
        dim=384, max_tokens=512, query_instruction=BGE_QUERY_INSTRUCTION
    ),
    "sentence-transformers/all-MiniLM-L6-v2": ModelSpec(
        dim=384, max_tokens=256, query_instruction=""
    ),
}


class EmbeddingBackend(Protocol):
    """The surface the embedder app (and tests' fake) relies on."""

    model_id: str
    revision: str
    dim: int
    max_tokens: int
    query_instruction: str

    def embed(self, texts: list[str]) -> tuple[list[list[float]], list[bool]]:
        """One vector and one truncated flag per input text, in order."""
        ...

    def token_count(self, text: str) -> int:
        """Token ids for `text`, including the pieces beyond the model window."""
        ...

    def warm(self) -> None:
        """Run one short inference so the first real request pays no start-up cost."""
        ...


class FastembedBackend:
    """fastembed's ONNX `TextEmbedding` loaded from a local, revision-pinned directory."""

    def __init__(
        self,
        model_name: str,
        model_path: str,
        revision: str,
        threads: int = 2,
        batch_size: int = 8,
    ) -> None:
        spec = SUPPORTED_MODELS.get(model_name)
        if spec is None:
            supported = ", ".join(sorted(SUPPORTED_MODELS))
            raise ValueError(
                f"unsupported embedding model {model_name!r}; supported models: {supported}"
            )
        if batch_size < 1:
            raise ValueError("batch_size must be at least 1")

        # Lazy import: see the module docstring.
        from fastembed import TextEmbedding  # noqa: PLC0415

        self.model_id = model_name
        self.revision = revision
        self.dim = spec.dim
        self.max_tokens = spec.max_tokens
        self.query_instruction = spec.query_instruction
        self._batch_size = batch_size
        self._model = TextEmbedding(model_name, specific_model_path=model_path, threads=threads)

        # The tokenizer is an internal attribute of fastembed 0.9.1 (research Pattern 3).
        # Fail startup with a clear message if a future fastembed moves it, instead of
        # silently losing the truncation flag.
        inner = getattr(self._model, "model", None)
        tokenizer = getattr(inner, "tokenizer", None)
        if tokenizer is None or not hasattr(tokenizer, "encode"):
            raise RuntimeError(
                "fastembed no longer exposes model.model.tokenizer; the truncated flag "
                "cannot be computed. Re-verify the pinned fastembed version."
            )
        self._tokenizer: Any = tokenizer

    def embed(self, texts: list[str]) -> tuple[list[list[float]], list[bool]]:
        # The internal batch is capped at batch_size whatever the request size: a batch of
        # 32 was OOM-killed at 768 MiB in research (Pitfall 5).
        vectors = [
            [float(x) for x in vector]
            for vector in self._model.embed(texts, batch_size=self._batch_size)
        ]
        truncated = [len(self._tokenizer.encode(text).overflowing) > 0 for text in texts]
        return vectors, truncated

    def token_count(self, text: str) -> int:
        encoding = self._tokenizer.encode(text)
        return len(encoding.ids) + sum(len(piece.ids) for piece in encoding.overflowing)

    def warm(self) -> None:
        self.embed(["warm up"])


_CHECK_DOCUMENT = "The clinic opens at 8 am on weekdays."
_CHECK_QUERY = "When does the clinic open?"


def _norm(vector: list[float]) -> float:
    return math.sqrt(sum(x * x for x in vector))


def model_checks(backend: EmbeddingBackend) -> list[str]:
    """Return failure strings for the properties the Phase 4 contract needs; [] is healthy.

    Checks: dimension 384 and equal to the model's table entry, unit L2 norm within 1e-3,
    the query-mode vector (instruction plus text) differing from the plain document vector
    yet equal to the document vector of instruction plus text, and the truncated flag false
    for a short text and true for an overflowing one.
    """
    failures: list[str] = []
    spec = SUPPORTED_MODELS.get(backend.model_id)
    expected_dim = spec.dim if spec is not None else EXPECTED_DIM

    prefixed_query = backend.query_instruction + _CHECK_QUERY
    long_text = " ".join(["clinic"] * 3000)
    texts = [_CHECK_DOCUMENT, _CHECK_QUERY, prefixed_query, long_text]
    vectors, truncated = backend.embed(texts)

    if len(vectors) != len(texts) or len(truncated) != len(texts):
        return [f"expected {len(texts)} vectors and flags, got {len(vectors)} and {len(truncated)}"]

    for index, vector in enumerate(vectors):
        if len(vector) != expected_dim or len(vector) != EXPECTED_DIM:
            failures.append(
                f"vector {index} has dim {len(vector)}, expected {expected_dim} (and {EXPECTED_DIM})"
            )
        elif abs(_norm(vector) - 1.0) > 1e-3:
            failures.append(f"vector {index} L2 norm {_norm(vector):.6f} is not within 1e-3 of 1")

    if backend.query_instruction:
        plain_query, instructed = vectors[1], vectors[2]
        if len(plain_query) == len(instructed):
            max_diff = max(abs(a - b) for a, b in zip(plain_query, instructed, strict=True))
            if max_diff <= 1e-5:
                failures.append(
                    "query instruction has no effect: instructed vector equals the plain one"
                )
        # The instructed text embedded in document mode IS what query mode embeds.
        document_of_instructed, _ = backend.embed([prefixed_query])
        if len(document_of_instructed[0]) == len(instructed) and any(
            abs(a - b) > 1e-5 for a, b in zip(document_of_instructed[0], instructed, strict=True)
        ):
            failures.append("query vector differs from the document vector of instruction plus text")

    if truncated[0]:
        failures.append("truncated is true for a short text")
    if not truncated[3]:
        failures.append("truncated is false for a text far beyond the token window")

    return failures
