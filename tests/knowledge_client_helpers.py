"""Helpers for tests that act as the knowledge service (Phase 4, D-16).

The knowledge client authenticates to Identity's service-token mint with a
per-client secret file named `knowledge.secret` in `SERVICE_CLIENT_SECRETS_DIR`.
`tests/conftest.py` creates the secret files of the other clients at session
start; this helper creates `knowledge.secret` only when it is absent, so it works
whether or not the conftest client tuple already lists `knowledge` (plan 04-06
adds it) and never rotates an existing secret.
"""

from __future__ import annotations

import os
import secrets
from pathlib import Path

import httpx

from tests.conftest import service_base_url


def knowledge_secret_path() -> Path:
    """Path of the knowledge client secret, created (0600) if it does not exist."""
    path = Path(os.environ["SERVICE_CLIENT_SECRETS_DIR"]) / "knowledge.secret"
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return path
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(secrets.token_urlsafe(32))
    return path


async def knowledge_token(mesh: httpx.AsyncClient, audience: str) -> str:
    """A service token minted by Identity for the knowledge client."""
    from libs.auth.service_tokens import ServiceTokenProvider, load_client_secret  # noqa: PLC0415

    provider = ServiceTokenProvider(
        "knowledge",
        load_client_secret(str(knowledge_secret_path())),
        service_base_url("identity"),
        http=mesh,
    )
    return await provider.get(audience)


def signed_service_token(service: str, audience: str) -> str:
    """A service token signed directly by Identity's key, for 'other caller' cases."""
    from services.identity.security.signing import create_service_token  # noqa: PLC0415

    return create_service_token(service, audience=audience)
