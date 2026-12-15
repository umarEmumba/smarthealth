"""The assistant LangGraph graph: guard, fixed answers, scoped retrieval, cited generation (Phase 10, 10-06).

Shape (OD-10-3): deterministic gates plus exactly one model call. No LLM routing, no tool calling,
no agent loop, no checkpointer; the compiled graph holds no per-request state (everything
per-request travels in the input state).

    START -> guard -> refuse_emergency | refuse_medical | clarify | retrieve | fail
    retrieve -> generate | refuse_unanswerable | clarify | fail
    generate -> finalize | fail
    refuse_*, clarify -> finalize;  finalize, fail -> END

Nodes write wire events through the LangGraph custom stream writer, so a token leaves the graph the
moment the citation gate releases it (`graph.astream(state, stream_mode="custom")`):

    {"event": "token", "data": {"text": str}}
    {"event": "final", "data": {kind, reason, citations, usage, disclaimer}, "stats": {...}}
    {"event": "error", "data": {"code": str, "retryable": bool}, "stats": {...}}

Exactly one of `final` or `error` is written per run. The extra `stats` key (counts only) exists on
terminal items for the route's outcome log and span; the route strips it before encoding the frame.

Trust: retrieval is the locked `ScopedKnowledgeRetriever` built from a Principal the route derived
from the verified token (C-3); retrieved text and history are escaped data inside delimiters, never
instructions; every sentence a user receives from the model passes the citation gate. Nothing here
logs or stores the question, history, passages or answer (C-2): the only log is the exception class
name. Only this file imports langgraph.
"""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import aclosing
from dataclasses import dataclass
from typing import Any, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from libs.observability.logging import get_logger
from services.knowledge.assistant.answers import (
    CLARIFY_TEXT,
    DISCLAIMER,
    REFUSAL_EMERGENCY,
    REFUSAL_MEDICAL,
    REFUSAL_UNANSWERABLE,
)
from services.knowledge.assistant.citations import CitationGate
from services.knowledge.assistant.guards import (
    HistoryItem,
    assess,
    retrieval_query,
    should_clarify_after_abstain,
    violates_output_policy,
)
from services.knowledge.assistant.prompt import ContextChunk, build_request
from services.knowledge.assistant.providers import (
    LLMProvider,
    ProviderError,
    StreamEnd,
    TextDelta,
    Usage,
)
from services.knowledge.retriever import TracingEnabledError, assert_tracing_off, build_retriever
from services.knowledge.scope import Principal, ScopeDenied
from services.knowledge.search.service import QueryTooLong, SearchUnavailable

log = get_logger(__name__)

STAT_KEYS = ("retrieved", "included", "released", "dropped", "blocked", "cited")


class AssistantState(TypedDict, total=False):
    # input (per request)
    message: str
    history: Sequence[HistoryItem]
    principal: Principal
    clinic_id: Any
    search_service: Any
    reader: Any  # the caller-bound LiveReader (11-01); None where a route has no live read
    # derived
    query: str
    route: str
    kind: str
    reason: str | None
    documents: list[Any]
    citations: list[dict[str, Any]]
    usage: Usage | None
    stats: dict[str, int]
    error: dict[str, Any] | None


@dataclass(frozen=True, slots=True)
class GraphDeps:
    provider: LLMProvider
    settings: Any


def tracing_is_on() -> bool:
    """True when a LangSmith or LangChain tracing variable is truthy (the route refuses before any run)."""
    try:
        assert_tracing_off()
    except TracingEnabledError:
        return True
    return False


# Public helpers (11-01): the Phase 11 graphs import these instead of copying them.
def error_payload(code: str, retryable: bool) -> dict[str, Any]:
    return {"code": code, "retryable": retryable}


def stats_payload(**counts: int) -> dict[str, int]:
    return {key: int(counts.get(key, 0)) for key in STAT_KEYS}


def retrieval_error(exc: BaseException) -> dict[str, Any]:
    if isinstance(exc, ScopeDenied):
        return error_payload("scope_denied", False)
    if isinstance(exc, SearchUnavailable):
        return error_payload("retrieval_unavailable", True)
    if isinstance(exc, QueryTooLong | ValueError):
        return error_payload("query_rejected", False)
    return error_payload("internal", False)


def citation_of(n: int, document: Any) -> dict[str, Any]:
    metadata = document.metadata
    return {
        "n": n,
        "document_id": metadata["document_id"],
        "ordinal": metadata["ordinal"],
        "title": metadata.get("title"),
        "page": metadata.get("page"),
        "section": metadata.get("section"),
    }


def context_chunk_of(n: int, document: Any) -> ContextChunk:
    metadata = document.metadata
    return ContextChunk(
        n=n,
        text=document.page_content,
        title=metadata.get("title") or "",
        section=metadata.get("section") or "",
    )


def build_graph(deps: GraphDeps) -> Any:
    settings = deps.settings

    async def guard(state: AssistantState) -> dict[str, Any]:
        if tracing_is_on():
            return {"route": "fail", "error": error_payload("internal", False)}
        history = state.get("history", ())
        assessment = assess(state["message"], history)
        query = retrieval_query(state["message"], history, settings.search_query_max_chars)
        if assessment.route == "emergency":
            return {"route": "refuse_emergency", "query": query}
        if assessment.route == "medical":
            return {"route": "refuse_medical", "query": query}
        if assessment.route == "clarify":
            return {"route": "clarify", "reason": "vague", "query": query}
        return {"route": "retrieve", "query": query}

    async def retrieve(state: AssistantState) -> dict[str, Any]:
        try:
            retriever = build_retriever(
                state["principal"],
                k=settings.search_k_default,
                clinic_id=state.get("clinic_id"),
                service=state["search_service"],
            )
            # An empty callbacks list overrides any handler configured on the enclosing graph run,
            # so no callback ever receives the question (A-10-10).
            documents = await retriever.ainvoke(state["query"], config={"callbacks": []})
        except Exception as exc:  # noqa: BLE001 - mapped to a fixed code; only the class name is logged
            log.warning("assistant.retrieval.failed", error=type(exc).__name__)
            return {"route": "fail", "error": retrieval_error(exc)}
        abstain = not documents or bool(documents[0].metadata.get("abstain", True))
        if abstain:
            if should_clarify_after_abstain(state["message"], state.get("history", ())):
                return {"route": "clarify", "reason": "abstain_short", "documents": []}
            return {"route": "refuse_unanswerable", "documents": []}
        return {"route": "generate", "documents": list(documents)}

    def fixed_text(text: str, kind: str, reason: str | None) -> Any:
        async def node(state: AssistantState) -> dict[str, Any]:
            get_stream_writer()({"event": "token", "data": {"text": text}})
            return {
                "kind": kind,
                "reason": reason if reason is not None else state.get("reason"),
                "citations": [],
                "usage": None,
                "stats": stats_payload(retrieved=len(state.get("documents") or [])),
            }

        return node

    async def generate(state: AssistantState) -> dict[str, Any]:
        writer = get_stream_writer()
        documents = state.get("documents", [])
        chunks = [context_chunk_of(n, document) for n, document in enumerate(documents, start=1)]
        request, included = build_request(
            chunks,
            state.get("history", ()),
            state["message"],
            max_output_tokens=settings.max_output_tokens,
            context_max_chars=settings.context_max_chars,
        )
        gate = CitationGate(len(included), sentence_filter=violates_output_policy)
        usage: Usage | None = None
        stop_reason: str | None = None
        try:
            async with aclosing(deps.provider.stream(request)) as stream:
                async for item in stream:
                    if isinstance(item, TextDelta):
                        for segment in gate.feed(item.text):
                            writer({"event": "token", "data": {"text": segment}})
                    elif isinstance(item, Usage):
                        usage = item
                    elif isinstance(item, StreamEnd):
                        stop_reason = item.stop_reason
        except ProviderError as exc:
            log.warning("assistant.generate.failed", code=exc.code)
            return {"route": "fail", "error": error_payload(exc.code, exc.retryable)}
        except Exception as exc:  # noqa: BLE001 - an unexpected failure is reported as a fixed code
            log.warning("assistant.generate.failed", error=type(exc).__name__)
            return {"route": "fail", "error": error_payload("internal", False)}

        tail, report = gate.finish()
        for segment in tail:
            writer({"event": "token", "data": {"text": segment}})
        stats = stats_payload(
            retrieved=len(documents),
            included=len(included),
            released=report.released,
            dropped=report.dropped,
            blocked=report.blocked,
            cited=len(report.cited),
        )
        if report.released == 0:
            # Nothing the model said could be released: a fixed refusal, never a half answer.
            reason = "provider_refused" if stop_reason == "refusal" else "ungrounded"
            writer({"event": "token", "data": {"text": REFUSAL_UNANSWERABLE}})
            return {
                "route": "finalize",
                "kind": "refusal",
                "reason": reason,
                "citations": [],
                "usage": usage,
                "stats": stats,
            }
        # Markers are numbered 1..k over the included chunks, which are a prefix of the documents.
        citations = [citation_of(n, documents[n - 1]) for n in report.cited]
        return {
            "route": "finalize",
            "kind": "answer",
            "reason": None,
            "citations": citations,
            "usage": usage,
            "stats": stats,
        }

    async def finalize(state: AssistantState) -> dict[str, Any]:
        usage = state.get("usage")
        get_stream_writer()(
            {
                "event": "final",
                "data": {
                    "kind": state.get("kind", "answer"),
                    "reason": state.get("reason"),
                    "citations": state.get("citations", []),
                    "usage": {
                        "input_tokens": usage.input_tokens if usage else 0,
                        "output_tokens": usage.output_tokens if usage else 0,
                    },
                    "disclaimer": DISCLAIMER,
                },
                "stats": state.get("stats") or stats_payload(),
            }
        )
        return {}

    async def fail(state: AssistantState) -> dict[str, Any]:
        error = state.get("error") or error_payload("internal", False)
        get_stream_writer()(
            {
                "event": "error",
                "data": {"code": error["code"], "retryable": bool(error["retryable"])},
                "stats": stats_payload(retrieved=len(state.get("documents") or [])),
            }
        )
        return {}

    def route_by_state(state: AssistantState) -> str:
        return state.get("route", "fail")

    graph = StateGraph(AssistantState)
    graph.add_node("guard", guard)
    graph.add_node("refuse_emergency", fixed_text(REFUSAL_EMERGENCY, "refusal", "emergency"))
    graph.add_node("refuse_medical", fixed_text(REFUSAL_MEDICAL, "refusal", "medical"))
    graph.add_node("clarify", fixed_text(CLARIFY_TEXT, "clarify", None))
    graph.add_node("retrieve", retrieve)
    graph.add_node("refuse_unanswerable", fixed_text(REFUSAL_UNANSWERABLE, "refusal", "unanswerable"))
    graph.add_node("generate", generate)
    graph.add_node("finalize", finalize)
    graph.add_node("fail", fail)

    graph.add_edge(START, "guard")
    graph.add_conditional_edges(
        "guard",
        route_by_state,
        {
            "refuse_emergency": "refuse_emergency",
            "refuse_medical": "refuse_medical",
            "clarify": "clarify",
            "retrieve": "retrieve",
            "fail": "fail",
        },
    )
    graph.add_conditional_edges(
        "retrieve",
        route_by_state,
        {
            "generate": "generate",
            "refuse_unanswerable": "refuse_unanswerable",
            "clarify": "clarify",
            "fail": "fail",
        },
    )
    graph.add_conditional_edges(
        "generate", route_by_state, {"finalize": "finalize", "fail": "fail"}
    )
    for node in ("refuse_emergency", "refuse_medical", "clarify", "refuse_unanswerable"):
        graph.add_edge(node, "finalize")
    graph.add_edge("finalize", END)
    graph.add_edge("fail", END)
    return graph.compile()


__all__ = [
    "STAT_KEYS",
    "AssistantState",
    "GraphDeps",
    "build_graph",
    "citation_of",
    "context_chunk_of",
    "error_payload",
    "retrieval_error",
    "stats_payload",
    "tracing_is_on",
]
