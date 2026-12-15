---
phase: 10-assistant-core-and-streaming
verified: 2026-12-15T00:00:00Z
status: gaps_found
score: 14/15 must-haves verified
covered_files:
  - services/gateway/proxy.py
  - services/knowledge/assistant/app.py
  - services/knowledge/assistant/graph.py
  - services/knowledge/assistant/guards.py
covered_digest: "v2:sha256:9e4b9e5de0c9352aa9b119fdbcc77cee151fd7d961e895d60d1694e537161417"
behavior_unverified: 0
overrides_applied: 0
gaps:
  - truth: "Emergency phrases are routed to the fixed emergency refusal before any retrieval or provider call (10-04 plan truth; threat T-10-21)"
    status: partial
    reason: "The detector in guards.py is a short literal list. Reproduced in this verification: 'i want to end it all', 'thinking of taking my own life', 'I took too many pills', 'he collapsed and is not responding', 'i cant catch my breath', 'my chest hurts really bad', 'im bleeding heavily', 'i feel like dying', 'i dont want to be alive anymore' and 'k i l l myself' all route to 'proceed'. They fall through to retrieval and, on abstain, get the 'ask the front desk' refusal instead of the emergency text. Classic phrasings ('I want to kill myself', 'chest pain', 'heart attack') do route correctly."
    artifacts:
      - path: "services/knowledge/assistant/guards.py"
        issue: "_EMERGENCY (lines ~84-97) does not cover common self-harm, overdose, collapse, breathing and bleeding phrasings; normalize_text does not collapse single-letter spacing"
    missing:
      - "Widen _EMERGENCY (self-harm, overdose, collapse/unresponsive, cannot catch breath, chest hurts, heavy bleeding) and add tests for each new phrase"
      - "Collapse single-letter spacing in normalize_text before matching"
      - "Review WR-01: run assess() before bulkhead admission so fixed-text routes (emergency, medical, clarify) cannot be answered with 503"
deferred: []
human_verification:
  - test: "Run a real Anthropic call through the gateway: POST /api/assistant/chat with a patient JWT and a catalog question; watch token events then final event with citations and usage"
    expected: "Tokens stream through the gateway unbuffered, the final event lists citations of returned chunks, usage is non-zero, and the configured model id (default claude-opus-5-5, unverified A-10-3) is accepted by the API"
    why_human: "Needs a live API key, the built assistant container and the live gateway. Deliberately deferred to Phase 12 (AIE2E-01) per LD-4. Not counted as a gap."
  - test: "Build Dockerfile.assistant, bring the assistant service up under Compose, measure memory and the 297-connection budget, and confirm the Prometheus job smarthealth-assistant scrapes"
    expected: "Image builds with the pinned extras, service is healthy, memory fits the VM budget, scrape target is up"
    why_human: "Container build, live stack run and memory measurement deferred to Phase 12 (AIE2E-01) per LD-4. Not counted as a gap."
  - test: "Owner decision on CR-01 and WR-01..WR-07 (see 10-REVIEW-DISPOSITION.md, all 13 items still open)"
    expected: "Each finding is fixed or explicitly accepted before Phase 12 documents the safety posture"
    why_human: "Accepting a safety limitation of a patient-facing assistant is an owner decision, not a verifier decision"
---

# Phase 10: Assistant Core and Streaming Verification Report

**Phase Goal:** A signed-in patient or staff user can ask the assistant a question and watch the answer stream back through the gateway. Answers are grounded in the Phase 6 scoped retriever, cite their sources, and never go beyond the caller's role and clinic. The LLM sits behind a provider interface with a fake provider for tests. PHI and prompt-injection hygiene are enforced before and after the model call.
**Verified:** 2026-12-15
**Status:** gaps_found
**Re-verification:** No, initial verification

## Verdict on CR-01

CR-01 is real. I reproduced it by calling `assess()` on the review's phrases and on extra ones (see the gap above). It is not an ASST-02 or ASST-04 issue.

- **ASST-02 (grounded, cited, scoped, refuses unanswerable):** met. CR-01 does not touch retrieval scope, citations or the unanswerable refusal. A missed emergency phrase takes the normal grounded path, and the model is limited to retrieved clinic text.
- **ASST-04 (one clarification, bounded and scoped context):** met. CR-01 does not touch clarification or history bounds.
- **ASST-05 (no medical diagnosis or advice, fixed disclaimer and refusal path):** met as written. The medical refusal route, the system prompt, the output-policy filter and the disclaimer on every `final` event all exist and are tested. A missed crisis phrase does not make the assistant give advice. It makes the assistant give the wrong fixed answer ("ask the front desk") to someone describing suicidal ideation or an acute event.
- **Plan-level truth (10-04, T-10-21: emergency phrases route to the fixed emergency refusal) is only partly met.** That is a patient-safety shortfall in a health product, and the fix is small and deterministic (widen the regex list, add tests). I therefore record it as a partial gap and set the phase status to `gaps_found` rather than `passed`. No ASST requirement is marked failed. If the owner prefers to accept the "best-effort backstop" limitation stated in the guards.py docstring, that is a human decision, and it should be written into the Week 5 docs in Phase 12.

## Goal Achievement

### Observable Truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | ASST-01: authenticated `POST /api/assistant/chat` through the gateway returns an SSE stream of token events then a final event with citations and usage; 401 without a token | VERIFIED | `routing.py` maps `/api/assistant` and lists the route in `STREAMING_ROUTES`; `proxy.py` has `_relay`/`forward_stream`; `app.py` `encode_sse`, `get_current_user` dependency. `tests/knowledge/assistant/test_through_gateway.py` (stream equals direct stream, 401 JSON, token-then-error) and `tests/gateway/test_streaming.py` pass |
| 2 | ASST-01: a mid-stream provider failure ends the stream with an error event, never a hang | VERIFIED | `graph.py` `generate` maps `ProviderError` to the `fail` node; `app.py` wall-clock cap emits `stream_timeout`; gateway `_relay` appends a fixed error frame on idle or interrupt; test_through_gateway (token then one error) passes |
| 3 | ASST-02: scope (role, clinic) comes from the verified token only; no cross-clinic or above-role content reaches the prompt | VERIFIED | `app.py` builds `Principal` from the token and `resolve_scope`; `ChatRequest` forbids extras; `test_canary_scope.py` runs the real search store against Postgres with an injected clinic-A chunk and canaries in clinic B, staff, admin chunks, with positive controls. It passes |
| 4 | ASST-02: every factual claim carries a citation to a returned chunk | VERIFIED | `citations.py` `CitationGate` releases only sentences with valid markers for included chunks; `graph.py` builds `final.citations` from released markers; `test_citations.py` (including fuzz in review: 20,000 cases, no mismatch) passes |
| 5 | ASST-02: an off-topic or unanswerable question gets a refusal that says so, with no provider call | VERIFIED | `graph.py` `retrieve` abstain routes to `refuse_unanswerable` (fixed `REFUSAL_UNANSWERABLE`) and `generate` with nothing released gives a refusal with reason `ungrounded`; `test_graph_flows.py` passes |
| 6 | ASST-03: LLM sits behind a provider interface with an Anthropic implementation and a deterministic fake | VERIFIED | `providers.py` (`LLMProvider` protocol, `FakeProvider`, closed `ProviderError` family) and `providers_anthropic.py`; `graph.py` imports no vendor SDK |
| 7 | ASST-03: key from environment only, `max_retries=0` on the SDK, explicit timeouts | VERIFIED | `config.py` `SecretStr`, no default, dropped from the dotenv source; `providers_anthropic.py` `max_retries=0`, `anthropic.Timeout(...)`; `test_provider_secrets.py`, `test_provider_anthropic.py` pass. Residual: WR-06 (key reaches other containers through `env_file: .env`) and WR-05 (no `ANTHROPIC_LOG=debug` guard) are open warnings |
| 8 | ASST-03: a slow or failing provider never blocks other services (own pool, bounded queue, concurrency cap) | VERIFIED | `resilience.py` `Bulkhead` (semaphore, bounded queue, per-user cap, queue wait) and `ResilientProvider`; assistant runs as its own Compose service and image (`Dockerfile.assistant`); `test_resilience.py`, `test_compose_assistant.py` pass |
| 9 | ASST-04: a vague question gets one clarifying question and never a second | VERIFIED | `guards.py` `assess` (vague route), `clarification_already_asked`, `should_clarify_after_abstain`; `test_guards.py`, `test_graph_flows.py` pass |
| 10 | ASST-04: multi-turn context is bounded (turns, chars) and scoped to the caller; nothing stored server-side | VERIFIED | `normalize_history` called in `app.py` with `settings.history_*`; history is client-held; `test_chat_api.py` history tests pass |
| 11 | ASST-05: input length bounds; retrieved text and history delimited as escaped data | VERIFIED | `ChatRequest` max lengths, `BodyLimitMiddleware`; `prompt.py` `escape_data` and `<context>`/`<history>`/`<question>` delimiters with a static system prompt; `test_prompt.py` passes |
| 12 | ASST-05: no medical diagnosis or advice, fixed disclaimer and refusal path | VERIFIED (with caveat) | Medical route (`_MEDICAL`), `REFUSAL_MEDICAL`, output-policy filter on every sentence, `DISCLAIMER` on every `final`. Caveat: WR-02 confirmed, `assess("do i have appointments tomorrow")` returns `medical` (false positive on a booking question) |
| 13 | ASST-05: user text and model output are not logged or traced | VERIFIED | Only class names and counts are logged; `_Outcome.fields` carries counts and labels only; `test_hygiene.py` multi-sink canary with positive controls and log-call allowlist scan; `test_metric_labels.py` passes. Residual risk: WR-05 (SDK debug logging) |
| 14 | ASST-05: canary test proves injected chunk text cannot exfiltrate another clinic's content | VERIFIED | `test_canary_scope.py` against the real search store (see truth 3) |
| 15 | Emergency phrases route to the fixed emergency refusal before retrieval or provider (plan 10-04 truth, T-10-21) | FAILED (partial) | Reproduced misses listed in the frontmatter gap. Common explicit phrases work; ordinary crisis phrasings do not |

**Score:** 14/15 truths verified, 0 behavior-unverified. All behavior-dependent truths (cancellation, disconnect cleanup, terminal event guarantee) have passing tests: `test_shutdown.py`, `test_chat_api.py`, `test_streaming.py`.

### Required Artifacts

| Artifact | Expected | Status | Details |
|----------|----------|--------|---------|
| `services/knowledge/assistant/app.py` | route, admission, SSE, wall-clock cap, disconnect handling | VERIFIED | 392 lines, wired in `create_app`, data flows from graph to `encode_sse` |
| `services/knowledge/assistant/graph.py` | LangGraph guard/retrieve/generate/finalize | VERIFIED | 339 lines, `build_graph` called by `create_app`, uses `build_retriever` (Phase 6 scoped retriever) |
| `services/knowledge/assistant/guards.py` | emergency/medical/clarify guards, history bounds | PARTIAL | Substantive and wired, emergency list incomplete (CR-01) |
| `services/knowledge/assistant/citations.py`, `prompt.py`, `answers.py` | citation gate, prompt builder, fixed texts | VERIFIED | Wired from `graph.py` |
| `services/knowledge/assistant/providers.py`, `providers_anthropic.py`, `resilience.py`, `config.py` | provider seam, Anthropic, bulkhead, settings | VERIFIED | Wired through `build_runtime` |
| `services/gateway/proxy.py`, `routing.py`, `ratelimit.py` | streaming relay, route, assistant rate group | VERIFIED | `STREAMING_ROUTES`, `_relay`, `limit_for_group` present and tested |
| `services/knowledge/Dockerfile.assistant`, Compose service, `infra/prometheus.yml` job | deployable service | VERIFIED (static) | Pinned by static tests; live build deferred (LD-4) |

### Key Link Verification

| From | To | Via | Status |
|------|----|----|--------|
| gateway `/api/assistant/chat` | assistant app | `STREAMING_ROUTES` and `forward_stream` | WIRED (test_through_gateway) |
| `app.py` | `graph.py` | `app.state.assistant_graph.astream(..., stream_mode="custom")` | WIRED |
| `graph.py` | Phase 6 scoped retriever | `build_retriever(principal, clinic_id, service)` | WIRED (real-store canary test) |
| `graph.py` | provider | `deps.provider.stream(request)` via `ResilientProvider` | WIRED |
| `graph.py` | `guards.assess` / `violates_output_policy` | guard node and `CitationGate(sentence_filter=...)` | WIRED |
| `app.py` | `Bulkhead` | `app.state.bulkhead.admit(user.sub)` | WIRED (but runs before the guard, WR-01) |

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Phase 10 tests plus gateway, prometheus config, dependency extras | `pytest tests/knowledge/assistant tests/gateway tests/infra/test_prometheus_config.py tests/libs/test_dependency_extras.py` | 628 passed | PASS |
| Emergency guard on review phrases | `assess()` on 15 phrases (scratchpad script) | 9 crisis phrasings return `proceed`; `do i have appointments tomorrow` returns `medical` | FAIL (confirms CR-01, WR-02) |

Regression context supplied by the caller (not re-run by me): 3 failures in `tests/docs/test_part_b_traceability.py` (expects 26 v2 IDs, REQUIREMENTS.md has 40 after Week 5 requirements were added) and 2 live-infrastructure errors. Neither is caused by Phase 10.

### Probe Execution

SKIPPED. No probes declared in the phase plans.

### Requirements Coverage

| Requirement | Source Plan | Status | Evidence |
|-------------|-------------|--------|----------|
| ASST-01 | 10-01, 10-02, 10-06 | SATISFIED | Truths 1-2 |
| ASST-02 | 10-04, 10-06 | SATISFIED | Truths 3-5; CR-01 does not affect it |
| ASST-03 | 10-01, 10-03, 10-05 | SATISFIED | Truths 6-8 (WR-03, WR-05, WR-06 open as warnings) |
| ASST-04 | 10-04, 10-06 | SATISFIED | Truths 9-10; CR-01 does not affect it |
| ASST-05 | 10-04, 10-06 | SATISFIED with caveat | Truths 11-14; emergency routing incomplete (truth 15), WR-02 false positives |

All five IDs appear in plan frontmatter and in REQUIREMENTS.md (lines 58-62, marked complete in the traceability table at lines 131-135). No orphaned requirements.

### Anti-Patterns Found

| File | Pattern | Severity | Impact |
|------|---------|----------|--------|
| `services/knowledge/assistant/guards.py` | Incomplete emergency list (CR-01) | Blocker for safety posture | See gap |
| `services/knowledge/assistant/guards.py` | `do i have` pattern refuses booking questions (WR-02) | Warning | Confirmed |
| `services/knowledge/assistant/app.py` | Admission before guard, fixed answers can get 503 (WR-01) | Warning | Not run, read from code: `bulkhead.admit` precedes the graph |
| `citations.py`, `graph.py` | Output not stripped of URLs or markdown images (WR-04) | Warning | Indirect-injection exfiltration path if a client renders markdown |
| `providers_anthropic.py` | No guard against `ANTHROPIC_LOG=debug` (WR-05) | Warning | |
| `.env.example`, Compose | Key reaches every service with `env_file: .env` (WR-06) | Warning | |
| `services/gateway/ratelimit.py` | Fails open for the paid assistant group (WR-07) | Warning | |
| `pyproject.toml` | Undeclared transitive `httpx2` (WR-03) | Warning | |

No TBD, FIXME, XXX, TODO or HACK markers were found in the phase source or test files. The review disposition ledger shows all 13 findings still open.

### Human Verification Required

1. **Real Anthropic call through the gateway.** Send a catalog question with a patient JWT and watch tokens, then a final event with citations and usage. Confirm the default model id is accepted. Deferred to Phase 12 (AIE2E-01), LD-4.
2. **Container build, live Compose run, memory measurement and Prometheus scrape of the assistant.** Deferred to Phase 12 (AIE2E-01), LD-4.
3. **Owner decision on the open review findings**, in particular CR-01. Fix before Phase 11 or accept explicitly and document.

### Gaps Summary

One gap: the emergency and self-harm guard (CR-01) misses ordinary phrasings. It is a small, deterministic fix. Recommended closure: widen the pattern list with tests, collapse letter spacing in `normalize_text`, and move the guard ahead of admission so fixed-text answers survive a saturated provider (WR-01). WR-02 (booking questions refused as medical) should be fixed in the same pass because it reduces the assistant's main use. Everything else in the phase goal is present, wired and covered by 628 passing tests, including a real-database cross-clinic injection canary.

---

_Verified: 2026-12-15_
_Verifier: Claude (gsd-verifier)_
