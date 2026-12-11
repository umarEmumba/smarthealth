"""Knowledge service settings: the platform infra settings plus Knowledge's OWN
database URL (knowledge_db), the embedder probe knobs and the peer URLs it calls.

`KnowledgeSettings` subclasses `PlatformSettings`, NOT `SharedSettings`. Pydantic
cannot delete an inherited field, and `SharedSettings` carries `patient_service_url`;
the knowledge service must never reach the Patient service (D-16, KNW-04), so it
declares only the two peers its catalog client calls (Organization and Provider)
with the same names, defaults and environment variables as `SharedSettings`.

`database_url` is bound to `KNOWLEDGE_DATABASE_URL` only (alias binding, never a bare
`DATABASE_URL`) and is the ONE database this package holds. The default is the
local-dev placeholder credential for the `knowledge_svc` role the db-init job
creates; real deployments override it from the environment.
"""

from __future__ import annotations

from pydantic import Field

from libs.config import PlatformSettings


class KnowledgeSettings(PlatformSettings):
    # The only peer services the knowledge catalog client calls (04-08).
    organization_service_url: str = "http://organization:8000"
    provider_service_url: str = "http://provider:8000"

    database_url: str = Field(
        default="postgresql+asyncpg://knowledge_svc:changeme-knowledge-local-dev-only@localhost:5433/knowledge_db",
        validation_alias="KNOWLEDGE_DATABASE_URL",
    )

    # The embedder container's base URL; the status probe calls its /health.
    embedder_url: str = Field(
        default="http://embedder:8000", validation_alias="KNOWLEDGE_EMBEDDER_URL"
    )
    # Upper bound on the embedder probe so a slow embedder cannot stall /status.
    embedder_probe_timeout_seconds: float = Field(
        default=1.0, gt=0, le=5, validation_alias="KNOWLEDGE_EMBEDDER_PROBE_TIMEOUT_SECONDS"
    )

    # Path of this client's secret for Identity's service-token mint (read by 04-08).
    client_secret_path: str = Field(
        default="/run/secrets/knowledge.secret", validation_alias="KNOWLEDGE_CLIENT_SECRET_PATH"
    )


settings = KnowledgeSettings()
