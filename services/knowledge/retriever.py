"""A LangChain retriever over the scoped knowledge search (Phase 6, 06-07; RET-07, OD-4).

`ScopedKnowledgeRetriever` is a thin adapter: it maps `SearchService` results to LangChain
`Document`s. Retrieval itself stays on our own SQL and pgvector code (scope predicate, active
generation, filtered HNSW); nothing from LangChain beyond `langchain_core` retrievers,
documents and callbacks is imported, and `langchain_core` is installed only through the
`retriever` extra, never in a service image. The knowledge API process never imports this
module.

Trust and safety rules the Week 5 assistant must honour:

* The adapter takes a `Principal`, never a raw token or a free-form role. The assistant MUST
  derive that Principal from a verified access token (role and clinic claims); a Principal
  built from user-supplied text would hand the caller its own scope.
* Tracing must stay off. The adapter refuses to construct or run when any LangSmith or
  LangChain tracing variable is truthy, because a tracer would ship the patient's question
  and the retrieved text to a third party.
* LangChain hands the query to every callback handler that is explicitly configured on the
  call (`config={"callbacks": [...]}`), by design. The adapter configures none and the default
  callback manager has no handler, but a caller must not configure a handler that persists or
  ships the query.
* The adapter is async-only (SearchService is async and its engine is keyed by event loop), and
  it adds no logging of its own.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Mapping
from typing import Any

from langchain_core.callbacks import AsyncCallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from pydantic import ConfigDict, Field, ValidationError

from services.knowledge.config import settings
from services.knowledge.scope import Principal
from services.knowledge.search.models import SearchRequest
from services.knowledge.search.service import SearchService, build_search_service

TRACING_ENV_VARS = (
    "LANGSMITH_TRACING",
    "LANGSMITH_TRACING_V2",
    "LANGCHAIN_TRACING_V2",
    "LANGCHAIN_TRACING",
)
_TRUTHY = frozenset({"1", "true", "yes", "on"})

METADATA_KEYS = frozenset({"document_id", "ordinal", "title", "page", "section", "score", "abstain"})

_BOUNDS_MESSAGE = "query rejected by search bounds"
_ASYNC_ONLY_MESSAGE = "ScopedKnowledgeRetriever is async-only; use ainvoke"


class TracingEnabledError(RuntimeError):
    """A LangSmith or LangChain tracing variable is on; the retriever refuses to run."""

    def __init__(self) -> None:
        super().__init__("LangChain tracing is enabled; the knowledge retriever refuses to run")


def assert_tracing_off(environ: Mapping[str, str] = os.environ) -> None:
    for name in TRACING_ENV_VARS:
        if environ.get(name, "").strip().lower() in _TRUTHY:
            raise TracingEnabledError


class ScopedKnowledgeRetriever(BaseRetriever):
    """`ainvoke(query)` returns the chunks `POST /api/knowledge/search` would return for `principal`."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    service: SearchService
    principal: Principal
    k: int = Field(default=settings.search_k_default, ge=1, le=settings.search_k_max)
    clinic_id: uuid.UUID | None = None

    def model_post_init(self, context: Any, /) -> None:
        super().model_post_init(context)
        assert_tracing_off()

    def invoke(self, input: str, config: Any = None, **kwargs: Any) -> list[Document]:
        # Refused before LangChain configures callbacks: no handler ever sees a sync call.
        raise NotImplementedError(_ASYNC_ONLY_MESSAGE)

    async def ainvoke(
        self, input: str, config: Any = None, **kwargs: Any
    ) -> list[Document]:
        # Checked before `super().ainvoke` configures callbacks: with tracing on, LangChain
        # would start its tracer there, ahead of `_aget_relevant_documents`.
        assert_tracing_off()
        return await super().ainvoke(input, config, **kwargs)

    def _get_relevant_documents(self, query: str, *, run_manager: Any = None) -> list[Document]:
        raise NotImplementedError(_ASYNC_ONLY_MESSAGE)

    async def _aget_relevant_documents(
        self, query: str, *, run_manager: AsyncCallbackManagerForRetrieverRun
    ) -> list[Document]:
        assert_tracing_off()
        request: SearchRequest | None = None
        try:
            request = SearchRequest(query=query, k=self.k, clinic_id=self.clinic_id)
        except ValidationError:
            pass
        if request is None:
            # Raised outside the handler: pydantic's message embeds the input value (A22), and
            # LangChain passes raised errors to `on_retriever_error` handlers.
            raise ValueError(_BOUNDS_MESSAGE)

        response = await self.service.search(self.principal, request)
        return [
            Document(
                page_content=hit.text,
                id=f"{hit.citation.document_id}:{hit.ordinal}",
                metadata={
                    "document_id": hit.citation.document_id,
                    "ordinal": hit.ordinal,
                    "title": hit.citation.title,
                    "page": hit.citation.page,
                    "section": hit.citation.section,
                    "score": hit.score,
                    "abstain": response.abstain,
                },
            )
            for hit in response.results
        ]


def build_retriever(
    principal: Principal,
    *,
    k: int | None = None,
    clinic_id: uuid.UUID | None = None,
    service: SearchService | None = None,
) -> ScopedKnowledgeRetriever:
    """A retriever for a verified `principal`; the production search service unless one is given."""
    return ScopedKnowledgeRetriever(
        service=service if service is not None else build_search_service(settings),
        principal=principal,
        k=k if k is not None else settings.search_k_default,
        clinic_id=clinic_id,
    )


__all__ = [
    "METADATA_KEYS",
    "TRACING_ENV_VARS",
    "ScopedKnowledgeRetriever",
    "TracingEnabledError",
    "assert_tracing_off",
    "build_retriever",
]
