# Phase 10: Assistant Core and Streaming - Context

**Gathered:** 2026-12-14 (express path, no discuss session; owner chose speed)

<domain>
A new assistant capability that answers service questions with cited, scoped, streamed answers. Requirements: ASST-01..05. Booking guidance, communications and reports are Phase 11; metrics, dashboards and docs are Phase 12.
</domain>

<decisions>
## Locked by the owner (2026-12-14)
- LLM provider: Anthropic Claude API behind a provider interface. A deterministic fake provider is used in every unit and integration test. The API key is read from the environment only and is never committed.
- Orchestration: LangGraph (Part B stack) over the existing `ScopedKnowledgeRetriever` (`services/knowledge/retriever.py`, `langchain-core` adapter from Phase 6).
- Delivery: Server-Sent Events through the existing gateway.
- Speed policy: lean plans. Verification per plan uses fast unit and integration tests only. No long real-stack e2e is run in this phase; all e2e is deferred to Phase 12 (AIE2E-01).

## Planner discretion (record every choice as an OD-10-N for owner review)
- Where the assistant lives: new `assistant` service vs a module in `knowledge`. Weigh the memory-tight Docker VM (about 1.7 GiB free) and the connection budget (about 275 of 297 used).
- Session context storage (stateless client history vs Redis vs Mongo), bounded either way.
- Prompt and graph shape, refusal wording, clarifying-question policy.
</decisions>

<constraints>
- Never weaken Part A reliability; the assistant must not block core operations (own pool, bounded queue, timeouts).
- No PHI or prompt/answer text in logs or traces. No diagnosis or medical advice.
- Retrieved text is data, never instructions. Scope (role, clinic) comes from the token only.
- Existing known failures (15 baseline non-e2e failures, macOS fork SIGTRAP class) are pre-existing, not regressions.
</constraints>

<canonical_refs>
- docs/smarthealth_part_b.md (Week 5 asks), docs/knowledge-retrieval-decisions.md (PB-3 and the LangChain adapter), services/knowledge/retriever.py, services/knowledge/scope.py, services/knowledge/search/, services/gateway/, .planning/REQUIREMENTS.md (ASST-01..05)
</canonical_refs>
