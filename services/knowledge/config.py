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

from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator

from libs.config import PlatformSettings
from libs.embedding import SUPPORTED_MODELS
from services.knowledge.workflows.contracts import (
    CATALOG_STAGE_TIMEOUT_DEFAULT_S,
    SYNC_DEBOUNCE_DEFAULT_S,
    SYNC_MAX_WAIT_DEFAULT_S,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]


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

    # --- ingestion (Phase 5, 05-07) ---
    # The model the chunker counts tokens for and the embedder must answer with (D-29).
    embedding_model: str = Field(
        default="sentence-transformers/all-MiniLM-L6-v2", validation_alias="KNOWLEDGE_EMBEDDING_MODEL"
    )
    # One embed call: Temporal owns retries, so the client makes a single bounded attempt.
    embedder_timeout_seconds: float = Field(
        default=30.0, ge=1, le=120, validation_alias="KNOWLEDGE_EMBEDDER_TIMEOUT_SECONDS"
    )
    embed_batch_size: int = Field(default=32, ge=1, le=32, validation_alias="KNOWLEDGE_EMBED_BATCH_SIZE")
    corpus_root: Path = Field(default=_REPO_ROOT / "data" / "corpus", validation_alias="KNOWLEDGE_CORPUS_ROOT")
    # Threads of the parse and chunk pool (D-30): parsing is CPU-bound pure Python.
    parse_workers: int = Field(default=2, ge=1, le=8, validation_alias="KNOWLEDGE_PARSE_WORKERS")
    # A21: a documented conservative CEILING for the stage_catalog activity, not an estimate;
    # 05-08 replaces it in Compose with a value derived from the measured first full run.
    catalog_stage_timeout_seconds: int = Field(
        default=CATALOG_STAGE_TIMEOUT_DEFAULT_S,
        ge=60,
        le=7200,
        validation_alias="KNOWLEDGE_CATALOG_STAGE_TIMEOUT_SECONDS",
    )
    # A14: "all" renders every active entity (D-18 as written). "corpus-clinics" renders only the
    # manifest's clinics and what sits under them: a deviation from D-18 that needs an explicit
    # owner waiver recorded against D-18 at the 05-08 waiver checkpoint.
    catalog_scope: Literal["all", "corpus-clinics"] = Field(
        default="all", validation_alias="KNOWLEDGE_CATALOG_SCOPE"
    )

    # --- search (Phase 6, 06-01) ---
    # OD-1: "ann" uses the HNSW index; "exact" forces a sequential scan (06-05 adds the fallback).
    search_mode: Literal["ann", "exact"] = Field(default="ann", validation_alias="KNOWLEDGE_SEARCH_MODE")
    # A2: query bounds, k bounds and the body cap (the cap is applied in 06-06).
    search_query_max_chars: int = Field(
        default=500, ge=1, le=2000, validation_alias="KNOWLEDGE_SEARCH_QUERY_MAX_CHARS"
    )
    search_k_default: int = Field(default=5, ge=1, le=50, validation_alias="KNOWLEDGE_SEARCH_K_DEFAULT")
    search_k_max: int = Field(default=20, ge=1, le=50, validation_alias="KNOWLEDGE_SEARCH_K_MAX")
    search_max_body_bytes: int = Field(
        default=8192, ge=1024, le=65536, validation_alias="KNOWLEDGE_SEARCH_MAX_BODY_BYTES"
    )
    # One bounded attempt for the query embedding: a slow embedder must not hold the request.
    search_embed_timeout_seconds: float = Field(
        default=2.0, gt=0, le=10, validation_alias="KNOWLEDGE_SEARCH_EMBED_TIMEOUT_SECONDS"
    )
    # A3: hnsw.ef_search, applied transaction-locally with relaxed_order iterative scans.
    hnsw_ef_search: int = Field(default=40, ge=1, le=1000, validation_alias="KNOWLEDGE_HNSW_EF_SEARCH")
    # A6: advisory abstain threshold on the top-1 cosine similarity. Calibrated by plan 06-09 on the
    # real model; it must equal data/golden/relevance_bar.json (tests/knowledge/relevance/test_bar_pins.py).
    abstain_threshold: float = Field(default=0.55, ge=0, le=1, validation_alias="KNOWLEDGE_ABSTAIN_THRESHOLD")

    # --- freshness (Phase 7, 07-01) ---
    # knowledge-index consumer: its Prometheus port (internal to the Compose network, never
    # published), the heartbeat file the Compose healthcheck reads, and where a NEW group starts
    # reading (`auto.offset.reset`). Code default `earliest`; Compose sets `latest` with
    # pin_start_offsets (the analytics convention, D-13); the scheduled full sync backstops
    # events produced before the first start.
    consumer_metrics_port: int = Field(
        default=9100, ge=1024, le=65535, validation_alias="KNOWLEDGE_CONSUMER_METRICS_PORT"
    )
    consumer_heartbeat_path: str = Field(
        default="/tmp/knowledge-consumer.alive", validation_alias="KNOWLEDGE_CONSUMER_HEARTBEAT_PATH"
    )
    consumer_start: Literal["latest", "earliest"] = Field(
        default="earliest", validation_alias="KNOWLEDGE_CONSUMER_START"
    )

    # --- freshness schedules (Phase 7, 07-06; A1 / OD-7-5) ---
    # The drain Schedule ticks every `sync_drain_interval_seconds`; the full Schedule re-walks every
    # `sync_full_interval_seconds` and backstops anything the events missed. Debounce and max wait
    # are passed to every round (SyncInput). An existing Schedule is never updated by
    # `ensure_schedules` (services/knowledge/schedules.py documents the one-time update).
    sync_drain_interval_seconds: int = Field(
        default=30, ge=10, le=300, validation_alias="KNOWLEDGE_SYNC_DRAIN_INTERVAL_SECONDS"
    )
    sync_full_interval_seconds: int = Field(
        default=900, ge=60, le=86400, validation_alias="KNOWLEDGE_SYNC_FULL_INTERVAL_SECONDS"
    )
    sync_debounce_seconds: int = Field(
        default=SYNC_DEBOUNCE_DEFAULT_S, ge=0, le=600, validation_alias="KNOWLEDGE_SYNC_DEBOUNCE_SECONDS"
    )
    sync_max_wait_seconds: int = Field(
        default=SYNC_MAX_WAIT_DEFAULT_S, ge=1, le=3600, validation_alias="KNOWLEDGE_SYNC_MAX_WAIT_SECONDS"
    )

    @model_validator(mode="after")
    def _debounce_within_max_wait(self) -> "KnowledgeSettings":
        if self.sync_debounce_seconds > self.sync_max_wait_seconds:
            raise ValueError("sync_debounce_seconds must not exceed sync_max_wait_seconds")
        return self

    @model_validator(mode="after")
    def _k_default_within_k_max(self) -> "KnowledgeSettings":
        if self.search_k_default > self.search_k_max:
            raise ValueError("search_k_default must not exceed search_k_max")
        return self

    @field_validator("embedding_model")
    @classmethod
    def _embedding_model_is_supported(cls, value: str) -> str:
        if value not in SUPPORTED_MODELS:
            raise ValueError("embedding_model must be a key of libs.embedding.SUPPORTED_MODELS")
        return value


settings = KnowledgeSettings()
