"""Bounded liveness probe of the embedder container (Phase 4, D-10).

The embedder is a separate process that loads its model at start-up; it answers
503 on `/health` until the model is warm. The knowledge status route reports that
state but must never be held up or broken by it, so the probe is bounded by the
caller's timeout and NEVER raises: every failure maps to a state.

    200 -> "ok"          503 -> "not_ready"       anything else / error -> "unreachable"
"""

from __future__ import annotations

from typing import Literal

import httpx

EmbedderState = Literal["ok", "not_ready", "unreachable"]


async def probe_embedder(http: httpx.AsyncClient, base_url: str, timeout: float) -> EmbedderState:
    try:
        response = await http.get(f"{base_url.rstrip('/')}/health", timeout=timeout)
    except httpx.HTTPError:
        # Connection errors and timeouts alike: the embedder is not answering.
        return "unreachable"
    if response.status_code == 200:
        return "ok"
    if response.status_code == 503:
        return "not_ready"
    return "unreachable"
