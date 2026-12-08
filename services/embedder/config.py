"""Embedder service settings: the shared infra settings plus the model and the bounds on one request.

The embedder holds no database and no data (T-04-25): it turns text into vectors. Every
bound that protects its memory budget is a setting so a test can read the same number the
app enforces. The defaults match the research measurements: batch 8 inside the 768 MiB
container, at most 32 texts of 8000 characters per request, 1 MiB per body (T-04-22).

`EMBEDDER_MODEL_NAME` must be a key of `libs.embedding.SUPPORTED_MODELS`; the model is
baked into the image at `EMBEDDER_MODEL_PATH` at a pinned revision (T-04-24).
"""

from __future__ import annotations

from pydantic import Field

from libs.config import SharedSettings


class EmbedderSettings(SharedSettings):
    model_name: str = Field(default="BAAI/bge-small-en-v1.5", validation_alias="EMBEDDER_MODEL_NAME")
    model_path: str = Field(default="/opt/model", validation_alias="EMBEDDER_MODEL_PATH")
    model_revision: str = Field(
        default="aa8f8b060edb00e03bfdd08813a2949946c8ba55",
        validation_alias="EMBEDDER_MODEL_REVISION",
    )
    threads: int = Field(default=2, ge=1, le=8, validation_alias="EMBEDDER_THREADS")
    batch_size: int = Field(default=8, ge=1, le=16, validation_alias="EMBEDDER_BATCH_SIZE")
    max_texts: int = Field(default=32, ge=1, validation_alias="EMBEDDER_MAX_TEXTS")
    max_text_chars: int = Field(default=8000, ge=1, validation_alias="EMBEDDER_MAX_TEXT_CHARS")
    max_body_bytes: int = Field(default=1_048_576, ge=1, validation_alias="EMBEDDER_MAX_BODY_BYTES")


settings = EmbedderSettings()
