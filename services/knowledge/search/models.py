"""Request and response models of `POST /api/knowledge/search` (RET-01).

The response carries cited text and a score, never a vector, a clinic UUID or an audience.
The three key-set constants are the wire contract tests pin.
"""

from __future__ import annotations

import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

from services.knowledge.config import settings


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=settings.search_query_max_chars)
    k: int = Field(default=settings.search_k_default, ge=1, le=settings.search_k_max)
    clinic_id: uuid.UUID | None = None

    @field_validator("query")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("query is blank")
        return value


class Citation(BaseModel):
    document_id: str
    title: str | None
    page: int | None
    section: str | None


class SearchHit(BaseModel):
    text: str
    score: float
    ordinal: str
    citation: Citation


class SearchResponse(BaseModel):
    results: list[SearchHit]
    abstain: bool


RESPONSE_KEYS = frozenset({"results", "abstain"})
HIT_KEYS = frozenset({"text", "score", "ordinal", "citation"})
CITATION_KEYS = frozenset({"document_id", "title", "page", "section"})

__all__ = [
    "CITATION_KEYS",
    "HIT_KEYS",
    "RESPONSE_KEYS",
    "Citation",
    "SearchHit",
    "SearchRequest",
    "SearchResponse",
]
