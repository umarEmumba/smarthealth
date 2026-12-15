"""The assistant LangGraph graph: guard, fixed answers, scoped retrieval, cited generation (Phase 10, 10-06).

Shape (OD-10-3): deterministic gates plus exactly one model call. No LLM routing, no tool calling,
no agent loop, no checkpointer; the compiled graph holds no per-request state (everything
per-request travels in the input state).

    START -> guard -> refuse_emergency | refuse_medical | clarify | availability | retrieve | fail
    availability -> retrieve | booking_steps | fail          (11-02: live, read-only, no model call)
    retrieve -> generate | refuse_unanswerable | clarify | fail
    generate | refuse_unanswerable -> booking_steps (when a booking intent is set) | finalize | fail
    booking_steps -> finalize
    refuse_emergency, refuse_medical, clarify -> finalize;  finalize, fail -> END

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

import asyncio
from collections.abc import Sequence
from contextlib import aclosing
from dataclasses import dataclass
from datetime import UTC, datetime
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
from services.knowledge.assistant.booking import (
    BOOKING_STEPS_TEXT,
    ProviderCandidate,
    ProviderListing,
    SlotView,
    availability_window,
    booking_intent,
    booking_retrieval_query,
    next_step_payload,
    parse_slots,
    provider_candidates,
    render_availability,
)
from services.knowledge.assistant.citations import CitationGate
from services.knowledge.assistant.guards import (
    HistoryItem,
    assess,
    retrieval_query,
    should_clarify_after_abstain,
    violates_output_policy,
)
from services.knowledge.assistant.live_reads import SLOTS_PATH, LiveDataUnavailable, ReadOnlyViolation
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
    now: Any  # optional aware datetime; tests fix it, the booking nodes read the clock when it is absent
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
    intent: Any  # BookingIntent, set by the guard only for a proceed-routed booking question (11-02)
    booking: dict[str, Any]  # what the booking nodes found; finalize turns it into `final.booking`


@dataclass(frozen=True, slots=True)
class GraphDeps:
    provider: LLMProvider
    settings: Any


def _wire_instant(moment: datetime) -> str:
    """An aware instant as an ISO UTC string with a Z suffix (what the wire and Part A both accept)."""
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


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
        # The booking intent is computed only here, after the safety routes had their say (T-11-10).
        intent = booking_intent(state["message"])
        if intent.availability:
            return {"route": "availability", "query": query, "intent": intent}
        if intent.guidance:
            return {"route": "retrieve", "query": query, "intent": intent}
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

    def _now(state: AssistantState) -> datetime:
        fixed = state.get("now")
        return fixed if isinstance(fixed, datetime) else datetime.now(UTC)

    async def _read_one(
        reader: Any, candidate: ProviderCandidate, window: tuple[datetime, datetime]
    ) -> list[SlotView] | None:
        """One provider's open slots, or None for any failure; nothing escapes, nothing is retried."""
        try:
            payload = await reader.get_json(
                SLOTS_PATH,
                {
                    "provider_id": candidate.provider_id,
                    "start": _wire_instant(window[0]),
                    "end": _wire_instant(window[1]),
                },
            )
        except (LiveDataUnavailable, ReadOnlyViolation):
            return None  # the reader already logged the fixed code (its own event)
        except Exception:  # noqa: BLE001 - a live read never fails the answer; the provider is just not listed
            return None
        if not isinstance(payload, list):
            return None
        return parse_slots(payload, candidate.provider_id, window, settings.booking_slots_per_provider)

    async def _read_all(
        reader: Any, candidates: list[ProviderCandidate], window: tuple[datetime, datetime]
    ) -> list[ProviderListing]:
        """Concurrent reads bounded by one total deadline; pending reads are cancelled and awaited."""
        if reader is None or not candidates:
            return []
        tasks = [asyncio.ensure_future(_read_one(reader, candidate, window)) for candidate in candidates]
        _, pending = await asyncio.wait(tasks, timeout=settings.live_read_total_seconds)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        listings: list[ProviderListing] = []
        for candidate, task in zip(candidates, tasks, strict=True):
            if task in pending or task.cancelled() or task.exception() is not None:
                continue
            slots = task.result()
            if slots is not None:
                listings.append(ProviderListing(candidate, slots))
        return listings

    async def availability(state: AssistantState) -> dict[str, Any]:
        """Provider-directed scoped retrieval, then live slot reads with the caller's token; no model call."""
        writer = get_stream_writer()
        intent = state["intent"]
        now = _now(state)
        try:
            retriever = build_retriever(
                state["principal"],
                k=settings.booking_retrieval_k,
                clinic_id=state.get("clinic_id"),
                service=state["search_service"],
            )
            documents = await retriever.ainvoke(
                booking_retrieval_query(state["message"], settings.search_query_max_chars),
                config={"callbacks": []},
            )
        except Exception as exc:  # noqa: BLE001 - mapped to a fixed code; only the class name is logged
            log.warning("assistant.retrieval.failed", error=type(exc).__name__)
            return {"route": "fail", "error": retrieval_error(exc)}

        window = availability_window(
            intent.window,
            now,
            max_days=settings.booking_window_max_days,
            horizon_days=settings.booking_horizon_days,
        )
        # Provider ids come only from the scoped retrieval's provider chunks, whether or not it abstained.
        candidates = provider_candidates(documents, settings.booking_max_providers)
        listings = await _read_all(state.get("reader"), candidates, window)
        failed = len(candidates) - len(listings)

        if not candidates:
            reason: str | None = "no_provider"
        elif not listings:
            reason = "live_unavailable"
        elif failed:
            reason = "live_partial"
        else:
            reason = None
        for line in render_availability(window, listings, failed=failed):
            writer({"event": "token", "data": {"text": line}})
        if intent.guidance:
            writer({"event": "token", "data": {"text": "\n"}})  # a blank line before the cited answer
        booking = {
            "checked": True,
            "as_of": _wire_instant(now),
            "window": {"start": _wire_instant(window[0]), "end": _wire_instant(window[1])},
            "live": bool(listings),
            "reason": reason,
            "options": [
                {
                    "provider_id": listing.candidate.provider_id,
                    "name": listing.candidate.name,
                    "slots": [
                        {"slot_id": slot.slot_id, "start": _wire_instant(slot.start), "end": _wire_instant(slot.end)}
                        for slot in listing.slots
                    ],
                    "document": listing.candidate.document,
                }
                for listing in listings
            ],
        }
        return {
            "route": "retrieve" if intent.guidance else "booking_steps",
            "booking": booking,
            "stats": stats_payload(retrieved=len(documents)),
        }

    async def booking_steps(state: AssistantState) -> dict[str, Any]:
        """The fixed booking steps, always the last text of booking guidance (BOOK-01)."""
        intent = state.get("intent")
        availability_only = bool(intent and intent.availability and not intent.guidance)
        writer = get_stream_writer()
        writer({"event": "token", "data": {"text": "\n" if availability_only else "\n\n"}})
        writer({"event": "token", "data": {"text": BOOKING_STEPS_TEXT}})
        if state.get("booking"):
            return {}
        return {
            "booking": {
                "checked": False,
                "as_of": _wire_instant(_now(state)),
                "window": None,
                "live": None,
                "reason": None,
                "options": [],
            }
        }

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

    def _booking_wire(state: AssistantState, citations: list[dict[str, Any]]) -> dict[str, Any]:
        """`final.booking`, and the provider citations appended to `citations` (OD-11-12 numbering).

        Provider entries are numbered after the preparation prompt's markers (k = chunks included in
        the prompt, 0 without a model call), so they never collide with a `[n]` marker in the stream.
        """
        booking = state["booking"]
        included = int((state.get("stats") or {}).get("included", 0))
        options: list[dict[str, Any]] = []
        for offset, option in enumerate(booking["options"], start=1):
            n = included + offset
            citations.append(citation_of(n, option["document"]))
            options.append(
                {
                    "provider_id": option["provider_id"],
                    "name": option["name"],
                    "slots": option["slots"],
                    "citation": n,
                }
            )
        return {
            "as_of": booking["as_of"],
            "window": booking["window"],
            "live": booking["live"],
            "options": options,
            "next_step": next_step_payload(),
        }

    async def finalize(state: AssistantState) -> dict[str, Any]:
        usage = state.get("usage")
        data: dict[str, Any] = {
            "kind": state.get("kind", "answer"),
            "reason": state.get("reason"),
            "citations": list(state.get("citations", [])),
            "usage": {
                "input_tokens": usage.input_tokens if usage else 0,
                "output_tokens": usage.output_tokens if usage else 0,
            },
            "disclaimer": DISCLAIMER,
        }
        booking = state.get("booking")
        if booking:
            data["booking"] = _booking_wire(state, data["citations"])
            if booking["checked"]:
                data["kind"] = "booking"
                data["reason"] = booking["reason"]
        get_stream_writer()({"event": "final", "data": data, "stats": state.get("stats") or stats_payload()})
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

    def after_answer(state: AssistantState) -> str:
        """After a cited answer or the unanswerable refusal: the booking steps when a booking intent is set."""
        if state.get("route") == "fail":
            return "fail"
        return "booking_steps" if state.get("intent") else "finalize"

    graph = StateGraph(AssistantState)
    graph.add_node("guard", guard)
    graph.add_node("refuse_emergency", fixed_text(REFUSAL_EMERGENCY, "refusal", "emergency"))
    graph.add_node("refuse_medical", fixed_text(REFUSAL_MEDICAL, "refusal", "medical"))
    graph.add_node("clarify", fixed_text(CLARIFY_TEXT, "clarify", None))
    graph.add_node("retrieve", retrieve)
    graph.add_node("refuse_unanswerable", fixed_text(REFUSAL_UNANSWERABLE, "refusal", "unanswerable"))
    graph.add_node("generate", generate)
    graph.add_node("availability", availability)
    graph.add_node("booking_steps", booking_steps)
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
            "availability": "availability",
            "retrieve": "retrieve",
            "fail": "fail",
        },
    )
    graph.add_conditional_edges(
        "availability",
        route_by_state,
        {"retrieve": "retrieve", "booking_steps": "booking_steps", "fail": "fail"},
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
    answer_targets = {"finalize": "finalize", "booking_steps": "booking_steps", "fail": "fail"}
    graph.add_conditional_edges("generate", after_answer, answer_targets)
    graph.add_conditional_edges("refuse_unanswerable", after_answer, answer_targets)
    graph.add_edge("booking_steps", "finalize")
    for node in ("refuse_emergency", "refuse_medical", "clarify"):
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
