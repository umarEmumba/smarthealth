"""Assistant settings: the knowledge settings plus every knob of Phases 10 and 11 (10-01, 11-01, OD-10-8).

All knobs of each phase are declared here, with bounds, so no later plan of Phase 11 edits this
file (the Phase 11 knobs, live reads, booking, drafts and reports, all arrive with plan 11-01). Every
field binds to an `ASSISTANT_*` environment variable except the provider key, which binds to
`ANTHROPIC_API_KEY` only: it is a `SecretStr` (never in repr or str), has no default, and is NEVER
read from the `.env` file by this code (the dotenv source drops it), so a committed or copied
`.env` cannot carry it into the process (LD-1, T-10-03).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource

from services.knowledge.config import KnowledgeSettings

_KEY_FIELD = "anthropic_api_key"


class AssistantSettings(KnowledgeSettings):
    # --- provider ---
    provider: Literal["anthropic", "fake"] = Field(default="anthropic", validation_alias="ASSISTANT_PROVIDER")
    # A-10-3: taken from the bundled Claude API reference, not verified live in this phase.
    model: str = Field(default="claude-opus-5-5", validation_alias="ASSISTANT_MODEL")
    # "none" means the effort parameter is omitted from the request.
    effort: Literal["none", "low", "medium", "high"] = Field(default="low", validation_alias="ASSISTANT_EFFORT")
    anthropic_api_key: SecretStr | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")

    # --- generation bounds and timeouts ---
    max_output_tokens: int = Field(default=700, ge=64, le=2000, validation_alias="ASSISTANT_MAX_OUTPUT_TOKENS")
    first_token_timeout_seconds: float = Field(
        default=15.0, ge=1, le=60, validation_alias="ASSISTANT_FIRST_TOKEN_TIMEOUT_SECONDS"
    )
    idle_timeout_seconds: float = Field(default=15.0, ge=1, le=60, validation_alias="ASSISTANT_IDLE_TIMEOUT_SECONDS")
    total_timeout_seconds: float = Field(
        default=60.0, ge=5, le=300, validation_alias="ASSISTANT_TOTAL_TIMEOUT_SECONDS"
    )
    max_attempts: int = Field(default=2, ge=1, le=3, validation_alias="ASSISTANT_MAX_ATTEMPTS")
    retry_backoff_seconds: float = Field(default=0.5, ge=0, le=5, validation_alias="ASSISTANT_RETRY_BACKOFF_SECONDS")

    # --- bulkhead (C-1: the assistant never blocks core operations) ---
    concurrency: int = Field(default=4, ge=1, le=16, validation_alias="ASSISTANT_CONCURRENCY")
    queue: int = Field(default=8, ge=0, le=64, validation_alias="ASSISTANT_QUEUE")
    per_user_streams: int = Field(default=2, ge=1, le=4, validation_alias="ASSISTANT_PER_USER_STREAMS")
    queue_wait_seconds: float = Field(default=5.0, ge=0.1, le=30, validation_alias="ASSISTANT_QUEUE_WAIT_SECONDS")
    stream_total_timeout_seconds: float = Field(
        default=90.0, ge=10, le=300, validation_alias="ASSISTANT_STREAM_TOTAL_TIMEOUT_SECONDS"
    )

    # --- request and history bounds ---
    chat_message_max_chars: int = Field(default=500, ge=1, le=2000, validation_alias="ASSISTANT_CHAT_MESSAGE_MAX_CHARS")
    history_max_messages: int = Field(default=12, ge=0, le=40, validation_alias="ASSISTANT_HISTORY_MAX_MESSAGES")
    history_max_turns: int = Field(default=6, ge=0, le=20, validation_alias="ASSISTANT_HISTORY_MAX_TURNS")
    history_max_chars: int = Field(default=4000, ge=0, le=16000, validation_alias="ASSISTANT_HISTORY_MAX_CHARS")
    history_item_max_chars: int = Field(
        default=1500, ge=1, le=4000, validation_alias="ASSISTANT_HISTORY_ITEM_MAX_CHARS"
    )
    context_max_chars: int = Field(default=6000, ge=500, le=20000, validation_alias="ASSISTANT_CONTEXT_MAX_CHARS")
    chat_max_body_bytes: int = Field(
        default=16384, ge=2048, le=65536, validation_alias="ASSISTANT_CHAT_MAX_BODY_BYTES"
    )

    # --- Phase 11: live read-only Part A reads (11-01, OD-11-2) ---
    # Direct internal URLs, never through the gateway (one per-IP budget) and never an /internal route.
    scheduling_service_url: str = "http://scheduling:8000"
    analytics_service_url: str = "http://analytics:8000"
    live_read_timeout_seconds: float = Field(
        default=4.0, ge=0.5, le=10, validation_alias="ASSISTANT_LIVE_READ_TIMEOUT_SECONDS"
    )
    live_read_total_seconds: float = Field(
        default=6.0, ge=1, le=15, validation_alias="ASSISTANT_LIVE_READ_TOTAL_SECONDS"
    )
    live_read_max_bytes: int = Field(
        default=262144, ge=4096, le=1048576, validation_alias="ASSISTANT_LIVE_READ_MAX_BYTES"
    )

    # --- Phase 11: booking guidance ---
    booking_retrieval_k: int = Field(default=10, ge=1, le=50, validation_alias="ASSISTANT_BOOKING_RETRIEVAL_K")
    booking_max_providers: int = Field(default=3, ge=1, le=5, validation_alias="ASSISTANT_BOOKING_MAX_PROVIDERS")
    booking_slots_per_provider: int = Field(
        default=5, ge=1, le=10, validation_alias="ASSISTANT_BOOKING_SLOTS_PER_PROVIDER"
    )
    booking_window_max_days: int = Field(default=7, ge=1, le=7, validation_alias="ASSISTANT_BOOKING_WINDOW_MAX_DAYS")
    # Below Part A's default 28-day slot horizon.
    booking_horizon_days: int = Field(default=14, ge=1, le=28, validation_alias="ASSISTANT_BOOKING_HORIZON_DAYS")

    # --- Phase 11: communication drafts ---
    draft_max_facts: int = Field(default=4, ge=1, le=8, validation_alias="ASSISTANT_DRAFT_MAX_FACTS")
    draft_max_output_tokens: int = Field(
        default=400, ge=64, le=1000, validation_alias="ASSISTANT_DRAFT_MAX_OUTPUT_TOKENS"
    )
    draft_topic_max_chars: int = Field(default=200, ge=20, le=500, validation_alias="ASSISTANT_DRAFT_TOPIC_MAX_CHARS")

    # --- Phase 11: analytics reports ---
    report_window_max_days: int = Field(default=31, ge=1, le=31, validation_alias="ASSISTANT_REPORT_WINDOW_MAX_DAYS")
    report_default_window_days: int = Field(
        default=7, ge=1, le=31, validation_alias="ASSISTANT_REPORT_DEFAULT_WINDOW_DAYS"
    )
    report_max_output_tokens: int = Field(
        default=300, ge=64, le=800, validation_alias="ASSISTANT_REPORT_MAX_OUTPUT_TOKENS"
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[Any, ...]:
        def dotenv_without_the_key() -> dict[str, Any]:
            return {key: value for key, value in dotenv_settings().items() if key.lower() != "anthropic_api_key"}

        # No secrets-directory source: the key comes from the process environment only.
        return (init_settings, env_settings, dotenv_without_the_key)

    @model_validator(mode="after")
    def _message_within_search_query_bound(self) -> "AssistantSettings":
        if self.chat_message_max_chars > self.search_query_max_chars:
            raise ValueError("chat_message_max_chars must not exceed search_query_max_chars")
        return self

    @model_validator(mode="after")
    def _first_token_within_total(self) -> "AssistantSettings":
        if self.first_token_timeout_seconds > self.total_timeout_seconds:
            raise ValueError("first_token_timeout_seconds must not exceed total_timeout_seconds")
        return self

    @model_validator(mode="after")
    def _live_timeout_within_total(self) -> "AssistantSettings":
        if self.live_read_timeout_seconds > self.live_read_total_seconds:
            raise ValueError("live_read_timeout_seconds must not exceed live_read_total_seconds")
        return self

    @model_validator(mode="after")
    def _booking_retrieval_within_search_bound(self) -> "AssistantSettings":
        if self.booking_retrieval_k > self.search_k_max:
            raise ValueError("booking_retrieval_k must not exceed search_k_max")
        return self

    @model_validator(mode="after")
    def _booking_window_within_horizon(self) -> "AssistantSettings":
        if self.booking_window_max_days > self.booking_horizon_days:
            raise ValueError("booking_window_max_days must not exceed booking_horizon_days")
        return self

    @model_validator(mode="after")
    def _report_default_within_max(self) -> "AssistantSettings":
        if self.report_default_window_days > self.report_window_max_days:
            raise ValueError("report_default_window_days must not exceed report_window_max_days")
        return self

    @model_validator(mode="after")
    def _fake_provider_is_not_for_production(self) -> "AssistantSettings":
        if self.provider == "fake" and self.environment.strip().lower() == "production":
            raise ValueError("the fake provider is refused when environment is production")
        return self


settings = AssistantSettings()

__all__ = ["AssistantSettings", "settings"]
