"""Validating client for the embedder container (Phase 5, 05-07, D-29, A8, T-05-25, T-05-26).

The knowledge worker sends chunk text to `POST {embedder}/embed` (mode "document") in batches
of at most `MAX_TEXTS`. One call is exactly ONE attempt with a bounded timeout: Temporal owns
the retries (`EMBED_ACTIVITY`), so a client-side retry loop would multiply them. The embedder
is reachable only on the Compose network and takes no auth header (Phase 4 decision).

The response is never trusted. A reply whose model or dimension differs from the expected
ones, whose vector count differs from the text count, whose vectors are not all numbers of
the right length, or any of whose `truncated` flags is true is rejected: a silently truncated
chunk or a vector from the wrong model is a stored defect that retrieval could never detect
(T-05-25). Contract problems are NOT retryable (`EmbedderContractError`,
`TruncatedChunkError`); a transport failure or a 5xx is (`EmbedderUnavailable`, which is
deliberately absent from `ERROR_TYPES` so Temporal retries it).

Every exception message carries a status code, a count or a fixed reason, never an input text
and never a response body (D-34).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import httpx

MAX_TEXTS = 32
"""Texts per request: the embedder's own `max_texts` ceiling."""

MAX_TEXT_CHARS = 8000
"""Characters per text: the embedder's own `max_text_chars` ceiling."""

EXPECTED_DIM = 384


class EmbedderContractError(Exception):
    """The request or the response broke the embedder contract. Not retryable."""

    def __init__(self, reason: str, status: int | None = None) -> None:
        self.reason = reason
        self.status = status
        suffix = f" status={status}" if status is not None else ""
        super().__init__(f"embedder contract: {reason}{suffix}")


class TruncatedChunkError(Exception):
    """The embedder truncated `count` of the texts it was sent. Not retryable."""

    def __init__(self, count: int) -> None:
        self.count = count
        super().__init__(f"embedder truncated {count} text(s)")


class EmbedderUnavailable(Exception):
    """A transport error, a timeout or a 5xx: worth retrying."""

    def __init__(self, reason: str, status: int | None = None) -> None:
        self.reason = reason
        self.status = status
        suffix = f" status={status}" if status is not None else ""
        super().__init__(f"embedder unavailable: {reason}{suffix}")


class EmbedderClient:
    def __init__(
        self,
        base_url: str,
        http: httpx.AsyncClient,
        *,
        expected_model: str,
        expected_dim: int = EXPECTED_DIM,
        timeout: float = 30.0,
    ) -> None:
        self._url = base_url.rstrip("/") + "/embed"
        self._http = http
        self._model = expected_model
        self._dim = expected_dim
        self._timeout = httpx.Timeout(timeout)

    async def aclose(self) -> None:
        """Close the underlying HTTP client (graceful shutdown, Phase 6 WR-04). Closing twice is harmless."""
        await self._http.aclose()

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """One vector per text, in order, or an exception. Never partial."""
        batch = list(texts)
        if not batch:
            raise EmbedderContractError("no texts")
        if len(batch) > MAX_TEXTS:
            raise EmbedderContractError("too many texts")
        if any((not isinstance(text, str)) or not text or len(text) > MAX_TEXT_CHARS for text in batch):
            raise EmbedderContractError("a text is empty or over the character limit")

        response = await self._post({"mode": "document", "texts": batch})
        return self._validate(response, len(batch))

    async def embed_query(self, query: str) -> list[float]:
        """The vector of one search query (mode "query"), or an exception. One attempt, no retry.

        Used by the search path, which has its own short timeout (`build_search_embedder_client`);
        a failure is the caller's to map, never retried here.
        """
        if not isinstance(query, str) or not query or len(query) > MAX_TEXT_CHARS:
            raise EmbedderContractError("a text is empty or over the character limit")
        response = await self._post({"mode": "query", "texts": [query]})
        return self._validate(response, 1, expected_mode="query")[0]

    async def _post(self, payload: dict[str, Any]) -> httpx.Response:
        try:
            response = await self._http.post(self._url, json=payload, timeout=self._timeout)
        except httpx.HTTPError as exc:
            # The class name only: an httpx message can echo a URL, never the texts, but keep it fixed.
            raise EmbedderUnavailable(type(exc).__name__) from None

        status = response.status_code
        if status in (413, 422):
            raise EmbedderContractError("request refused", status)
        if status >= 500 or status in (408, 429):
            raise EmbedderUnavailable("server error", status)
        if status != 200:
            raise EmbedderContractError("unexpected status", status)
        return response

    def _validate(
        self, response: httpx.Response, count: int, *, expected_mode: str | None = None
    ) -> list[list[float]]:
        try:
            body: Any = response.json()
        except ValueError:
            raise EmbedderContractError("response is not JSON") from None
        if not isinstance(body, dict):
            raise EmbedderContractError("response is not an object")
        if expected_mode is not None and body.get("mode") != expected_mode:
            raise EmbedderContractError("mode mismatch")
        if body.get("model") != self._model:
            raise EmbedderContractError("model mismatch")
        if body.get("dim") != self._dim:
            raise EmbedderContractError("dimension mismatch")
        vectors = body.get("vectors")
        truncated = body.get("truncated")
        if not isinstance(vectors, list) or len(vectors) != count:
            raise EmbedderContractError("vector count mismatch")
        if not isinstance(truncated, list) or len(truncated) != count:
            raise EmbedderContractError("truncated flag count mismatch")
        for vector in vectors:
            if not isinstance(vector, list) or len(vector) != self._dim:
                raise EmbedderContractError("vector length mismatch")
            for value in vector:
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                    raise EmbedderContractError("vector holds a non-number")
        if any(flag is not False for flag in truncated):
            raise TruncatedChunkError(sum(1 for flag in truncated if flag is not False))
        return [[float(value) for value in vector] for vector in vectors]


def build_embedder_client(settings: Any) -> EmbedderClient:
    """A client over its own `httpx.AsyncClient`: the shared default client's 2 s timeout is too
    short for an embed call."""
    http = httpx.AsyncClient(timeout=httpx.Timeout(settings.embedder_timeout_seconds))
    return EmbedderClient(
        settings.embedder_url,
        http,
        expected_model=settings.embedding_model,
        timeout=settings.embedder_timeout_seconds,
    )


def build_search_embedder_client(settings: Any) -> EmbedderClient:
    """The search path's client: its own `httpx.AsyncClient` at the short search timeout, so a slow
    embedder fails the request quickly instead of holding it for the ingestion timeout."""
    timeout = settings.search_embed_timeout_seconds
    http = httpx.AsyncClient(timeout=httpx.Timeout(timeout))
    return EmbedderClient(
        settings.embedder_url, http, expected_model=settings.embedding_model, timeout=timeout
    )


__all__ = [
    "EXPECTED_DIM",
    "MAX_TEXTS",
    "MAX_TEXT_CHARS",
    "EmbedderClient",
    "EmbedderContractError",
    "EmbedderUnavailable",
    "TruncatedChunkError",
    "build_embedder_client",
    "build_search_embedder_client",
]
