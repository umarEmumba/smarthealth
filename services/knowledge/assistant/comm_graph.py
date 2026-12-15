"""The communication-draft LangGraph graph: guard, scoped public facts, gated fact lines, one final draft (Phase 11, 11-03).

Shape (COMM-01, COMM-02; OD-11-7, OD-11-8, OD-11-13): deterministic gates plus at most one model call.
No LLM routing, no tool calling, no agent loop, no checkpointer; the compiled graph holds no per-request
state (everything per-request travels in the input state).

    START -> guard -> refuse_emergency | refuse_medical | retrieve | fail
    retrieve -> write_draft | fail
    write_draft -> finalize | fail
    refuse_emergency, refuse_medical -> finalize;  finalize, fail -> END

Nodes write the same wire events as the chat graph through the LangGraph custom stream writer:

    {"event": "token", "data": {"text": str}}
    {"event": "final", "data": {kind, reason, citations, usage, disclaimer, draft?}, "stats": {...}}
    {"event": "error", "data": {"code": str, "retryable": bool}, "stats": {...}}

Exactly one of `final` or `error` is written per run. `final.draft` holds kind, type (Part A's
notification type name where one exists), status "draft", sent false, subject, body (the exact
concatenation of the streamed token texts), placeholders and a note. It is absent on a refusal.

A draft is the constant opening, one line per fact the model wrote and the citation gate released
(citation markers stripped only after the filters ran), and the constant closing. When retrieval finds
nothing usable the draft is the bare template, the reason is `no_facts` and the model is not called.
The retrieval principal is the patient-shaped one the route derived (`comms.draft_principal`), so
staff-only and admin-only text cannot reach a patient-facing draft. Nothing here sends anything, calls
Part A or logs the topic, the reference, the passages or the draft: the only logs are exception class
names and provider codes. Only `langgraph.graph` and `langgraph.config` are imported from AI libraries.
"""

from __future__ import annotations

from contextlib import aclosing
from typing import Any, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from libs.observability.logging import get_logger
from services.knowledge.assistant.answers import DISCLAIMER, REFUSAL_EMERGENCY, REFUSAL_MEDICAL
from services.knowledge.assistant.citations import CitationGate
from services.knowledge.assistant.comms import (
    NO_FACTS_NOTE,
    TEMPLATES,
    blocks_draft_sentence,
    build_draft_request,
    cited_numbers,
    closing_piece,
    draft_retrieval_query,
    fact_line,
    opening_piece,
    placeholders_in,
)
from services.knowledge.assistant.graph import (
    GraphDeps,
    citation_of,
    context_chunk_of,
    error_payload,
    retrieval_error,
    stats_payload,
    tracing_is_on,
)
from services.knowledge.assistant.guards import assess
from services.knowledge.assistant.providers import ProviderError, StreamEnd, TextDelta, Usage
from services.knowledge.retriever import build_retriever
from services.knowledge.scope import Principal

log = get_logger(__name__)


class DraftState(TypedDict, total=False):
    # input (per request); the principal is the patient-shaped draft principal, never the caller's own
    kind: str
    topic: str | None
    reference: str | None
    principal: Principal
    clinic_id: Any
    search_service: Any
    # derived
    route: str
    outcome: str
    reason: str | None
    documents: list[Any]
    citations: list[dict[str, Any]]
    usage: Usage | None
    stats: dict[str, int]
    error: dict[str, Any] | None
    body: str
    note: str | None


def build_draft_graph(deps: GraphDeps) -> Any:
    settings = deps.settings

    async def guard(state: DraftState) -> dict[str, Any]:
        if tracing_is_on():
            return {"route": "fail", "error": error_payload("internal", False)}
        topic = state.get("topic")
        if topic:
            # The clarify route is ignored for topics: a short topic is normal staff input.
            route = assess(topic).route
            if route == "emergency":
                return {"route": "refuse_emergency"}
            if route == "medical":
                return {"route": "refuse_medical"}
        return {"route": "retrieve"}

    async def retrieve(state: DraftState) -> dict[str, Any]:
        template = TEMPLATES[state["kind"]]  # type: ignore[index]
        query = draft_retrieval_query(template, state.get("topic"), settings.search_query_max_chars)
        try:
            retriever = build_retriever(
                state["principal"],
                k=settings.search_k_default,
                clinic_id=state.get("clinic_id"),
                service=state["search_service"],
            )
            # An empty callbacks list overrides any handler configured on the enclosing graph run,
            # so no callback ever receives the topic (A-10-10).
            documents = await retriever.ainvoke(query, config={"callbacks": []})
        except Exception as exc:  # noqa: BLE001 - mapped to a fixed code; only the class name is logged
            log.warning("assistant.retrieval.failed", error=type(exc).__name__)
            return {"route": "fail", "error": retrieval_error(exc)}
        abstain = not documents or bool(documents[0].metadata.get("abstain", True))
        # An abstained or empty retrieval is not a refusal: the draft is the bare template (OD-11-8).
        return {"route": "write_draft", "documents": [] if abstain else list(documents)}

    def fixed_text(text: str, reason: str) -> Any:
        async def node(state: DraftState) -> dict[str, Any]:
            get_stream_writer()({"event": "token", "data": {"text": text}})
            return {"outcome": "refusal", "reason": reason, "citations": [], "usage": None, "stats": stats_payload()}

        return node

    async def write_draft(state: DraftState) -> dict[str, Any]:
        writer = get_stream_writer()
        template = TEMPLATES[state["kind"]]  # type: ignore[index]
        reference = state.get("reference")
        documents = list(state.get("documents") or [])
        pieces: list[str] = []

        def emit(text: str) -> None:
            pieces.append(text)
            writer({"event": "token", "data": {"text": text}})

        emit(opening_piece(template, reference))

        facts = 0
        cited: set[int] = set()
        usage: Usage | None = None
        included_count = 0
        dropped = 0
        blocked = 0

        def release(segment: str) -> None:
            nonlocal facts
            if facts >= settings.draft_max_facts:
                return  # a hard cap on fact lines, whatever the model wrote
            line = fact_line(segment)
            if not line:
                return
            emit(line)
            facts += 1
            cited.update(cited_numbers(segment))

        if documents:
            chunks = [context_chunk_of(n, document) for n, document in enumerate(documents, start=1)]
            request, included = build_draft_request(
                template,
                chunks,
                state.get("topic"),
                max_facts=settings.draft_max_facts,
                max_output_tokens=settings.draft_max_output_tokens,
                context_max_chars=settings.context_max_chars,
            )
            included_count = len(included)
            gate = CitationGate(included_count, sentence_filter=blocks_draft_sentence)
            try:
                async with aclosing(deps.provider.stream(request)) as stream:
                    async for item in stream:
                        if isinstance(item, TextDelta):
                            for segment in gate.feed(item.text):
                                release(segment)
                        elif isinstance(item, Usage):
                            usage = item
                        elif isinstance(item, StreamEnd):
                            pass
            except ProviderError as exc:
                log.warning("assistant.draft.failed", code=exc.code)
                return {"route": "fail", "error": error_payload(exc.code, exc.retryable)}
            except Exception as exc:  # noqa: BLE001 - an unexpected failure is reported as a fixed code
                log.warning("assistant.draft.failed", error=type(exc).__name__)
                return {"route": "fail", "error": error_payload("internal", False)}
            tail, report = gate.finish()
            for segment in tail:
                release(segment)
            dropped, blocked = report.dropped, report.blocked

        emit(closing_piece(template, reference, has_facts=facts > 0))

        # Markers are numbered 1..k over the included chunks, which are a prefix of the documents.
        citations = [citation_of(n, documents[n - 1]) for n in sorted(cited) if 1 <= n <= len(documents)]
        return {
            "route": "finalize",
            "outcome": "draft",
            "reason": None if facts else "no_facts",
            "citations": citations,
            "usage": usage,
            "body": "".join(pieces),
            "note": None if facts else NO_FACTS_NOTE,
            "stats": stats_payload(
                retrieved=len(documents),
                included=included_count,
                released=facts,
                dropped=dropped,
                blocked=blocked,
                cited=len(citations),
            ),
        }

    async def finalize(state: DraftState) -> dict[str, Any]:
        usage = state.get("usage")
        data: dict[str, Any] = {
            "kind": state.get("outcome", "draft"),
            "reason": state.get("reason"),
            "citations": list(state.get("citations", [])),
            "usage": {
                "input_tokens": usage.input_tokens if usage else 0,
                "output_tokens": usage.output_tokens if usage else 0,
            },
            "disclaimer": DISCLAIMER,
        }
        if "body" in state:
            template = TEMPLATES[state["kind"]]  # type: ignore[index]
            body = state["body"]
            data["draft"] = {
                "kind": template.kind,
                "type": template.type_label,
                "status": "draft",
                "sent": False,
                "subject": template.subject,
                "body": body,
                "placeholders": list(placeholders_in(body)),
                "note": state.get("note"),
            }
        get_stream_writer()({"event": "final", "data": data, "stats": state.get("stats") or stats_payload()})
        return {}

    async def fail(state: DraftState) -> dict[str, Any]:
        error = state.get("error") or error_payload("internal", False)
        get_stream_writer()(
            {
                "event": "error",
                "data": {"code": error["code"], "retryable": bool(error["retryable"])},
                "stats": stats_payload(retrieved=len(state.get("documents") or [])),
            }
        )
        return {}

    def route_by_state(state: DraftState) -> str:
        return state.get("route", "fail")

    graph = StateGraph(DraftState)
    graph.add_node("guard", guard)
    graph.add_node("refuse_emergency", fixed_text(REFUSAL_EMERGENCY, "emergency"))
    graph.add_node("refuse_medical", fixed_text(REFUSAL_MEDICAL, "medical"))
    graph.add_node("retrieve", retrieve)
    graph.add_node("write_draft", write_draft)
    graph.add_node("finalize", finalize)
    graph.add_node("fail", fail)

    graph.add_edge(START, "guard")
    graph.add_conditional_edges(
        "guard",
        route_by_state,
        {
            "refuse_emergency": "refuse_emergency",
            "refuse_medical": "refuse_medical",
            "retrieve": "retrieve",
            "fail": "fail",
        },
    )
    graph.add_conditional_edges("retrieve", route_by_state, {"write_draft": "write_draft", "fail": "fail"})
    graph.add_conditional_edges("write_draft", route_by_state, {"finalize": "finalize", "fail": "fail"})
    for node in ("refuse_emergency", "refuse_medical"):
        graph.add_edge(node, "finalize")
    graph.add_edge("finalize", END)
    graph.add_edge("fail", END)
    return graph.compile()


__all__ = ["DraftState", "build_draft_graph"]
