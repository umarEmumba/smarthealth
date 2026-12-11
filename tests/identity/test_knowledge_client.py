"""The knowledge service's client in Identity's service-token mint (D-16, KNW-04).

`knowledge` may obtain tokens for the `organization` and `provider` audiences only:
never `patient`, and never a token whose audience is another service or itself.
"""

from __future__ import annotations

import httpx
import pytest

from tests.conftest import service_base_url, verify_identity_token
from tests.knowledge_client_helpers import knowledge_secret_path


def _mint_url() -> str:
    return f"{service_base_url('identity')}/internal/service-tokens"


def _secret() -> str:
    return knowledge_secret_path().read_text().strip()


@pytest.mark.integration
async def test_knowledge_mints_an_organization_token(mesh: httpx.AsyncClient) -> None:
    resp = await mesh.post(
        _mint_url(), json={"audience": "organization"}, auth=httpx.BasicAuth("knowledge", _secret())
    )

    assert resp.status_code == 200, resp.text
    claims = verify_identity_token(resp.json()["access_token"], audience="organization")
    assert claims["sub"] == "service:knowledge"
    assert claims["type"] == "service"


@pytest.mark.integration
async def test_knowledge_mints_a_provider_token(mesh: httpx.AsyncClient) -> None:
    resp = await mesh.post(
        _mint_url(), json={"audience": "provider"}, auth=httpx.BasicAuth("knowledge", _secret())
    )

    assert resp.status_code == 200, resp.text
    claims = verify_identity_token(resp.json()["access_token"], audience="provider")
    assert claims["sub"] == "service:knowledge"


@pytest.mark.integration
@pytest.mark.parametrize("audience", ["patient", "scheduling", "identity", "knowledge"])
async def test_knowledge_is_refused_every_other_audience(
    mesh: httpx.AsyncClient, audience: str
) -> None:
    resp = await mesh.post(
        _mint_url(), json={"audience": audience}, auth=httpx.BasicAuth("knowledge", _secret())
    )

    assert resp.status_code == 403, resp.text


@pytest.mark.integration
async def test_knowledge_with_a_wrong_secret_is_401(mesh: httpx.AsyncClient) -> None:
    resp = await mesh.post(
        _mint_url(),
        json={"audience": "organization"},
        auth=httpx.BasicAuth("knowledge", "definitely-not-the-secret"),
    )

    assert resp.status_code == 401


def test_knowledge_audiences_are_exactly_organization_and_provider() -> None:
    from services.identity.api.internal import SERVICE_TOKEN_AUDIENCES  # noqa: PLC0415

    assert SERVICE_TOKEN_AUDIENCES["knowledge"] == frozenset({"organization", "provider"})
    assert "patient" not in SERVICE_TOKEN_AUDIENCES["knowledge"]
