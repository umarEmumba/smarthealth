"""Search request bounds and failure mapping (Phase 6, 06-06; RET-05, RET-01 error-body half).

The gateway buffers whole bodies and has no cap of its own (v1.0 WR-11), so the knowledge
service refuses an oversized body itself, through the same middleware the embedder uses. Every
error body is fixed or limited to loc, msg and type: the query (a CANARY here) never comes back.
"""

from __future__ import annotations

import json
import uuid

import pytest
from httpx import AsyncClient

from services.knowledge.config import settings
from tests.knowledge.search.conftest import SeededSearch, token_for


def _canary() -> str:
    return "CANARY-QUERY-" + uuid.uuid4().hex


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.integration
async def test_declared_oversize_body_is_413_through_the_gateway(
    client: AsyncClient, search_app: SeededSearch
) -> None:
    canary = _canary()
    prefix = json.dumps({"query": canary, "k": 3})[:-1]  # drop the closing brace
    padding = settings.search_max_body_bytes + 1 - len(prefix.encode()) - len(b', "pad": ""}')
    body = prefix + ', "pad": "' + "a" * padding + '"}'
    assert len(body.encode()) == settings.search_max_body_bytes + 1
    calls_before = search_app.embedder.calls

    resp = await client.post(
        "/api/knowledge/search",
        content=body.encode(),
        headers={**_bearer(token_for("patient", search_app.clinic_a)), "Content-Type": "application/json"},
    )

    assert resp.status_code == 413, resp.text
    assert resp.json() == {"detail": "request body too large"}
    assert canary not in resp.text
    assert search_app.embedder.calls == calls_before
