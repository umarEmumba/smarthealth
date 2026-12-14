---
phase: 10-assistant-core-and-streaming
plan: 04
subsystem: assistant
tags: [guards, citations, prompt-injection, refusal, clarification, streaming, pure-modules]

requires:
  - phase: 10-assistant-core-and-streaming
    provides: LLMRequest and LLMMessage provider dataclasses, AssistantSettings bounds (10-01)
provides:
  - answers.py fixed texts (disclaimer, clarifying question, unanswerable, medical and emergency refusals)
  - guards.py assess routing, one-clarification rule, bounded history, follow-up retrieval query, output policy
  - citations.py CitationGate and GateReport (sentence-gated release with valid-marker enforcement)
  - prompt.py static SYSTEM_PROMPT, escape_data, ContextChunk, render_context, render_history, build_request
affects: [10-06, phase-11, phase-12]

actuals:
  tokens: 19800
  tasks: 3
  commits: 3

plan_head_before: 01d9abc5a2bd14b22e52b3565b72421f6c879298
plan_head_after: 47a4e7b458f460bd51f055aa0e9d30ae2e36187b

tech-stack:
  added: []
  patterns:
    - "pure rule modules (stdlib plus provider dataclasses): no logging, no I/O, no AI library, enforced by AST tests with a positive control"
    - "guard patterns built only from literal alternations and bounded quantifiers, matched on NFKC-normalised, invisible-character-free text; timing tests on 100,000-character adversarial strings"
    - "citation gate: character list plus forward scan index, every look-ahead bounded by a constant, each unit parsed once; decisions independent of delta boundaries"
    - "prompt = constant system field plus one user message of escaped, delimited sections; delimiter-count property under hostile text"

key-files:
  created:
    - services/knowledge/assistant/answers.py
    - services/knowledge/assistant/guards.py
    - services/knowledge/assistant/citations.py
    - services/knowledge/assistant/prompt.py
    - tests/knowledge/assistant/test_guards.py
    - tests/knowledge/assistant/test_citations.py
    - tests/knowledge/assistant/test_prompt.py
  modified: []

key-decisions:
  - "OD-10-3 prompt part (pending owner acceptance): static system prompt; one user message with <context> numbered <chunk n=...>, <history untrusted=\"true\"> <turn role=...>, <question>; history never a real assistant message; no tools, one provider call per answer"
  - "OD-10-4 citation scheme and sentence-gated streaming (pending owner acceptance): chunks numbered 1..k, model ends each sentence with [n]; the gate releases one complete sentence at a time only with a valid marker, strips invalid markers, drops and counts uncited sentences, blocks and counts policy violations; streaming granularity is one sentence. Stated limit: structural coverage only (the cited chunk is one the caller was shown, not proof it supports the sentence)"
  - "OD-10-5 refusal and clarification policy (pending owner acceptance): all texts are constants; emergency and medical-advice phrases refused before any retrieval or provider call; symptom routing (which specialist) is NOT refused; one clarifying question per conversation, skipped when history holds the clarifying prefix; abstained retrieval with a short query asks it if still allowed; pattern lists are a best-effort backstop, not a clinical classifier"
  - "A-10-4 character-budget convention (pending owner acceptance): about 4 characters per token, no tokenizer dependency; the caps come from AssistantSettings (history 4000 chars, item 1500, 12 messages, context 6000, message 500)"
  - "Gate decisions local to this plan: a marker-only or punctuation-only unit is ignored (neither released nor counted); abbreviations and a.m./p.m. never end a sentence even when they truly do (safe failure: merged sentence, never an uncited one in isolation); invalid markers inside a group are rewritten to the valid numbers"

requirements-completed: []

duration: about 6 min
completed: 2026-12-14
status: complete

coverage:
  - id: D1
    description: "Fixed texts are non-empty, at most 400 characters, marker-free, pairwise different; the clarifying text starts with the prefix the one-clarification rule detects; refusals name a clinician or emergency number and no drug or dose"
    requirement: ASST-05
    verification:
      - kind: unit
        ref: "tests/knowledge/assistant/test_guards.py#test_each_text_is_non_empty_short_and_has_no_citation_marker"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_guards.py#test_the_clarifying_text_starts_with_the_prefix_the_rule_detects"
        status: pass
    human_judgment: false
  - id: D2
    description: "Emergency phrases and diagnosis, treatment, medication, dose and result-interpretation requests route to a fixed refusal; symptom routing, preparation and booking questions proceed; emergency wins over medical wins over vague; detection ignores case, spacing, punctuation, invisible characters and width"
    requirement: ASST-05
    verification:
      - kind: unit
        ref: "tests/knowledge/assistant/test_guards.py#test_medical_advice_requests_route_to_medical"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_guards.py#test_emergency_phrases_route_to_emergency"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_guards.py#test_symptom_routing_preparation_and_booking_questions_are_not_refused"
        status: pass
    human_judgment: false
  - id: D3
    description: "Vague messages get one clarifying question and never a second; a vague message with an earlier user turn proceeds; abstain-then-clarify follows the same once-only rule"
    requirement: ASST-04
    verification:
      - kind: unit
        ref: "tests/knowledge/assistant/test_guards.py#test_vague_messages_get_the_one_clarifying_question"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_guards.py#test_a_vague_message_is_never_asked_twice"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_guards.py#test_should_clarify_after_abstain"
        status: pass
    human_judgment: false
  - id: D4
    description: "History is bounded: newest kept, oldest dropped first, whole messages, item and total character caps, message-count cap, newest user message kept; the retrieval query prepends the previous user turn only for a short follow-up and never exceeds the bound"
    requirement: ASST-04
    verification:
      - kind: unit
        ref: "tests/knowledge/assistant/test_guards.py#test_normalize_history_keeps_the_newest_within_both_caps_and_drops_the_oldest_first"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_guards.py#test_the_newest_user_message_is_never_dropped_for_budget"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_guards.py#test_the_query_never_exceeds_the_bound_and_keeps_the_message_whole"
        status: pass
    human_judgment: false
  - id: D5
    description: "The citation gate releases a sentence only with a valid [n] marker (1..chunks), strips invalid markers, counts dropped and blocked sentences, and is independent of delta boundaries (200 seeded random splits plus single characters)"
    requirement: ASST-02
    verification:
      - kind: unit
        ref: "tests/knowledge/assistant/test_citations.py#test_the_same_text_as_one_delta_single_characters_or_random_splits_gives_the_same_result"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_citations.py#test_random_model_like_text_never_releases_an_uncited_sentence_or_an_out_of_range_marker"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_citations.py#test_the_safety_helper_is_not_vacuous"
        status: pass
    human_judgment: false
  - id: D6
    description: "The static system prompt equals the constant for 200 generated combinations; hostile text in chunks, titles, history and question cannot change any delimiter count; history is never an assistant-role message"
    requirement: ASST-05
    verification:
      - kind: unit
        ref: "tests/knowledge/assistant/test_prompt.py#test_for_200_generated_combinations_the_system_field_equals_the_constant"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_prompt.py#test_hostile_text_cannot_change_the_delimiter_counts_wherever_it_is_placed"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_prompt.py#test_no_assistant_role_message_is_ever_produced"
        status: pass
    human_judgment: false
  - id: D7
    description: "Adversarial and very long inputs run in linear time (100,000 to 200,000 characters, one-character deltas); the four modules import no logging, I/O, database or AI library"
    requirement: ASST-05
    verification:
      - kind: unit
        ref: "tests/knowledge/assistant/test_guards.py#test_every_guard_returns_within_the_time_bound_on_adversarial_input"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_citations.py#test_a_200k_character_sentence_fed_one_character_at_a_time_finishes_quickly"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_prompt.py#test_the_module_imports_no_logging_io_or_ai_library"
        status: pass
    human_judgment: false
  - id: D8
    description: "Wired end to end: the graph calls these rules, a cross-clinic canary proves injected chunk text cannot exfiltrate another clinic's content, and prompt, answer and PHI stay out of logs and traces"
    requirement: ASST-05
    verification: []
    human_judgment: false
    rationale: "Wiring and the canary belong to 10-06; this plan delivers the pure rules only"
---

# Phase 10 Plan 04: Assistant Rules Summary

**Four pure modules hold the assistant's deterministic rules: fixed refusal and clarification texts, linear-time input and output guards with bounded history, a delta-independent citation gate that releases only cited sentences, and a prompt builder that keeps retrieved text and history as escaped, delimited data under a constant system prompt.**

## Performance

- **Duration:** about 6 min
- **Completed:** 2026-12-14
- **Tasks:** 3 of 3
- **Files modified:** 7 (all created)

## Accomplishments

- `answers.py`: five constants (`DISCLAIMER`, `CLARIFY_PREFIX`/`CLARIFY_TEXT`, `REFUSAL_UNANSWERABLE`, `REFUSAL_MEDICAL`, `REFUSAL_EMERGENCY`), each at most 400 characters, marker-free, no drug or dose.
- `guards.py`: `assess` returns `proceed`, `medical`, `emergency` or `clarify` with a fixed reason label (never user text); emergency beats medical beats vague. `normalize_history` keeps the newest contiguous run within message and character caps, never cuts a message and never drops the newest user message for budget; `retrieval_query` prepends the previous user turn only for a message of four words or fewer and never exceeds the bound; `violates_output_policy` flags dose amounts with a unit, take-or-start-a-medicine directions and diagnoses of the user.
- `citations.py`: `CitationGate(allowed, sentence_filter=...)` with `feed` and `finish`. Units end at a newline or a confirmed sentence end; abbreviations, decimals, ellipses, list numbers and a.m./p.m. do not end a sentence; a marker after the full stop attaches to the sentence it follows. Invalid markers are stripped, uncited units dropped, policy hits blocked, and the report counts each. A 200,000-character sentence fed one character at a time runs in well under a second.
- `prompt.py`: `SYSTEM_PROMPT` (under 1,800 characters, six rules), `escape_data`, `render_context` (renumbers included chunks 1..k, omits later chunks whole, cuts the first on an entity boundary), `render_history`, `build_request` returning the request and the included chunks for marker-to-chunk mapping.
- 225 tests in the three new test modules (126 guards, 61 citations, 38 prompt); mutation check: disabling the "drop uncited sentence" branch fails 18 gate tests, so the safety tests are not vacuous.

## Task Commits

1. **Task 1: Fixed texts, input guards, clarification policy, history** - `e347fa4` (feat)
2. **Task 2: Citation gate** - `bb4e363` (feat)
3. **Task 3: Prompt builder** - `47a4e7b` (feat)

**Plan metadata:** the docs commit following this summary.

## Files Created/Modified

- `services/knowledge/assistant/answers.py`, `guards.py`, `citations.py`, `prompt.py` - the four pure modules
- `tests/knowledge/assistant/test_guards.py`, `test_citations.py`, `test_prompt.py` - parametrized tables, seeded property tests, timing tests, AST purity checks with positive controls

## Decisions Made

OD-10-3 (prompt part), OD-10-4, OD-10-5 and the A-10-4 character-budget convention are written in the plan and implemented here; all four are **pending owner acceptance** (see key-decisions). The stated limit of OD-10-4: citation coverage is structural, not semantic; the gate guarantees every released sentence carries a valid marker for a chunk the caller was shown, not that the chunk supports the sentence. It is mitigated by the system prompt, the retrieval abstain threshold and the output filter. Streaming granularity is one sentence, so time to first visible text is the time to the first complete cited sentence.

## Deviations from Plan

None - plan executed exactly as written. Local choices inside the plan's latitude: a marker-only or punctuation-only unit is ignored rather than counted as dropped; invalid numbers inside a multi-number marker are rewritten to the valid ones; `normalize_history` guarantees the newest user message by dropping newer assistant messages when needed (the plan only states the invariant).

## Issues Encountered

- None blocking. `ruff` is not installed in `.venv`, so no lint run was possible.

## Verification Results

- `tests/knowledge/assistant/test_guards.py test_citations.py test_prompt.py` (OTEL_SDK_DISABLED=true): 225 passed
- `tests/knowledge/search/test_retriever_adapter.py -k "allowed_ai_modules or no_other_knowledge"`: 2 passed (the four modules import no AI library)
- `tests/knowledge/test_no_patient_client.py`: 7 passed
- `tests/knowledge/assistant` (whole package): 319 passed

## Known Stubs

None.

## Threat Flags

None beyond the plan's register. T-10-19 to T-10-23 are covered by the delimiter-count, forged-history, output-filter, AST-purity and timing tests; T-10-24 and T-10-25 are accepted as planned (the second with the stated structural-coverage limit).

## Open items for the owner

- OD-10-3 (prompt part), OD-10-4, OD-10-5 and the A-10-4 budget convention: pending owner acceptance.
- Known gaps of the pattern lists (backstop, not a classifier): "do I have a cold" is deliberately not caught as a diagnosis request (it collides with booking questions); a.m./p.m. and abbreviation handling merges a real sentence end into the next sentence (safe direction); output-filter false positives such as "Drink 500 ml of water" are not blocked, but "Take your medication as usual before the scan [1]" is (safe direction).
- ASST-02, ASST-04 and ASST-05 are NOT marked complete: the rules exist and are tested, but the graph wiring, the cross-clinic canary and the log and trace hygiene test land in 10-06.

## Hand-off notes for later plans

- 10-06: build `ContextChunk` values from retriever Documents (title, section), call `build_request`, map marker `n` to `included[n-1]`; pass `CitationGate(len(included), sentence_filter=violates_output_policy)`; if the report shows nothing released, answer with `REFUSAL_UNANSWERABLE`; run `assess` before any retrieval and `should_clarify_after_abstain` when retrieval abstains; compute `normalize_history` caps from `history_max_messages` (and twice `history_max_turns`), `history_max_chars`, `history_item_max_chars`.
- The gate holds a sentence until the next non-space character arrives, so the graph must call `finish()` at stream end to flush the last sentence.

## Self-Check: PASSED

- Created files verified on disk; commits `e347fa4`, `bb4e363` and `47a4e7b` present in `git log`; all plan verification commands re-run and green.
