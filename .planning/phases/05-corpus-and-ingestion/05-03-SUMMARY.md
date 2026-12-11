---
phase: 05-corpus-and-ingestion
plan: 03
subsystem: chunking
tags: [chunker, tokenizers, semchunk, minilm, content-hash, ordinals, half-a, purity-guard]

requires:
  - phase: 05-corpus-and-ingestion
    provides: "05-02 parse_pdf and Block; 05-04 RenderedRecord, render_catalog (injected fits and count_tokens), find_patient_shaped; 05-06 ck_chunks_page_a19 (same page rule)"
provides:
  - "chunk_blocks(blocks, ctx, count_tokens): one budgeted, provenance-tagged chunk per unit of meaning (FAQ q-and-a, policy clause, table row sentence, sentence-split prose)"
  - "record_chunks, record_text, record_fits, record_ordinal, is_record_ordinal: catalog records as 1..N part chunks (record, record-2, ...) with page None (A19, A23)"
  - "TokenCounter over the vendored MiniLM tokenizer.json, SHA-256 pinned and tied to the embedder's MODEL_REVISION"
  - "Chunk, ChunkContext, ChunkOverBudget, content_hash, max_chunk_tokens, CHUNKER_VERSION 2026-12-08.1; ModelSpec.passage_prefix"
  - "D-01 purity test over every Half A package and generator script"
affects: [05-07 staging and storage of chunks and record parts, 05-06 page rule parity, 05-08 knowledge image (package-data asset)]

actuals:
  tokens: 17200
  tasks: 3
  commits: 4

commits: 4
plan_head_before: 2aa54026773b3f18d4b4f350081ca82e290aef96
plan_head_after: 8836df0e21b17ce740028fd299560b314e0419ef

tech-stack:
  added: []
  patterns:
    - "token counter injected into the chunker (fake in unit tests, vendored MiniLM counter in budget tests)"
    - "split-then-verify: semchunk chunk size derived from the prefix cost, every stored part re-counted, size lowered until all fit"
    - "ordinals unique by construction: occurrence suffix ~n, part suffix ~pk, slugs never contain ~"
    - "one definition of a record part's measured text (record_text) shared by the renderer's fits predicate and the stored chunk"

key-files:
  created:
    - services/knowledge/assets/minilm-l6-v2/tokenizer.json
    - services/knowledge/chunking/__init__.py
    - services/knowledge/chunking/tokens.py
    - services/knowledge/chunking/chunker.py
    - tests/knowledge/chunking/__init__.py
    - tests/knowledge/chunking/test_tokenizer_asset.py
    - tests/knowledge/chunking/test_chunker.py
    - tests/knowledge/chunking/test_corpus_budget.py
    - tests/knowledge/test_half_a_purity.py
  modified:
    - libs/embedding.py
    - pyproject.toml

key-decisions:
  - "Numbered clause markers open a clause ('1.1 text' dotted numbers, '1.' and '1)'); lettered items ('a)', '(a)', 'a.') attach to the open clause and open one only when none is open; a bare number such as '30 percent' is never a marker. The plan's regex required a trailing dot after the number and would not have matched the corpus's '1.1 text' form."
  - "An FAQ chunk's first line is the full section path including the question; the question is not repeated in the body (text shape section-prefix + body). Non-question headings with body text (page title introductions) go through the prose path as para-N chunks."
  - "Prose (bios, catalogue introduction, policy text before the first clause) is one run per section split by semchunk into para-NNN chunks, not into ~p parts; ~p parts exist only for an over-budget FAQ answer, clause or table row."
  - "Table-row slug is capped at 80 characters (plan left it open); collisions are still handled by the occurrence suffix."
  - "Uniqueness assertion failure raises RuntimeError with ids (not ChunkOverBudget): it is an invariant breach, unreachable by construction."

patterns-established:
  - "ChunkOverBudget, TokenizerAssetMismatch and Chunk page-rule errors carry document id and ordinal only (D-34, T-05-11)"

requirements-completed: []

coverage:
  - id: D1
    description: "Tokenizer asset vendored byte-for-byte, SHA-256 pinned, model and revision equal the embedder build args, counter includes specials"
    requirement: "ING-03"
    verification:
      - kind: unit
        ref: "tests/knowledge/chunking/test_tokenizer_asset.py"
        status: pass
    human_judgment: false
  - id: D2
    description: "Every chunk of all 13 corpus documents is at most 200 real tokens with the full provenance set, page >= 1, unique ordinals, no patient-shaped text"
    requirement: "ING-03"
    verification:
      - kind: unit
        ref: "tests/knowledge/chunking/test_corpus_budget.py::test_every_document_is_budgeted_with_provenance_and_no_patient_shaped_text"
        status: pass
    human_judgment: false
  - id: D3
    description: "Clause, table-row, prose chunking, numbered split parts, A26b unique ordinals, one-word-edit stability and scope-aware hashes"
    requirement: "ING-03"
    verification:
      - kind: unit
        ref: "tests/knowledge/chunking/test_chunker.py"
        status: pass
    human_judgment: false
  - id: D4
    description: "Catalog records become 1..N budgeted part chunks; worst-case and minimal-part records lose no name or window and never exceed 200 tokens"
    requirement: "ING-04"
    verification:
      - kind: unit
        ref: "tests/knowledge/chunking/test_corpus_budget.py::test_worst_case_records_split_into_budgeted_parts_and_lose_nothing"
        status: pass
      - kind: unit
        ref: "tests/knowledge/chunking/test_corpus_budget.py::test_minimal_part_fits_at_the_name_bound_under_the_widest_time_zone"
        status: pass
    human_judgment: false
  - id: D5
    description: "Half A packages and generator scripts import no SQLAlchemy, Temporal, asyncpg, pgvector, httpx or embedder/repository/catalog-client module"
    requirement: "ING-03"
    verification:
      - kind: unit
        ref: "tests/knowledge/test_half_a_purity.py"
        status: pass
    human_judgment: false

duration: 15min
completed: 2026-12-11
status: complete
---

# Phase 5 Plan 03: Chunker Summary

**A type-aware chunker that sizes every chunk with the embedder's own vendored MiniLM tokenizer (hash-pinned to the model revision), keys chunks by section path with ordinals unique by construction, hashes text together with scope, and turns each catalog record into 1..N budgeted part chunks, plus the D-01 purity guard that closes Half A.**

## Corpus results (real tokenizer, specials included)

Chunks per document (244 in total): network-service-catalogue 72 (70 table rows + 2 prose), network-appointment-policy 24, network-billing-cancellation-policy 17, network-faq 13, clinic-a-policies 28, clinic-a-provider-bios 6, clinic-a-faq 9, clinic-b-policies 16, clinic-b-provider-bios 6, clinic-b-billing-cancellation-override 12, clinic-b-front-desk-procedures 14, staff-escalation-refund-procedure 14, admin-records-access-review 13.

- **Maximum token_count over the corpus: 188** (budget 200, model window 256, so zero would-be truncations and a 68-token margin to the window).
- **Split parts: 3**, all from the long clause 3.3 of the network billing and cancellation policy (`...clause-3-3~p1` 164 tokens, `~p2` 188, `~p3` 61); each part repeats the section prefix and the marker "3.3" and ends at a sentence boundary.
- Every corpus chunk has an integer page >= 1 (A19), none matches the record ordinal pattern, and `find_patient_shaped` returns None for every chunk text (A16), so the committed corpus will not trip the 05-07 staging detector.

## Operational record outcomes (A23, real tokenizer)

- **Worst case** (120-character names, 4 specialties of 120 characters per provider, 21 weekly windows each, one clinic with 12 departments and 30 providers, plus a normal clinic): no failures, no exception, 46 records. Part counts: big clinic 21 parts, departments 1 to 3 parts, providers 1 to 3 parts; the small clinic, small department and small provider stay one part (`record`). **Largest part: 198 tokens.** Every name and every weekly window of every entity is present in its parts (windows are re-parsed from the part text and compared as a set).
- **Minimal part** (each name grown to exactly **NAME_MAX_TOKENS = 42** tokens, 79 characters, widest passing time zone `Africa/Dar_es_Salaam`, 11 tokens): clinic 1 part, department 1 part, provider 3 parts; every part within budget, **largest exactly 200**. So the split cannot fail on any value inside the A9 name bounds, with no headroom to spare at the bound.

## Task Commits

1. Task 1 (tracer): `ed01313` feat(05-03): vendored tokenizer, `TokenCounter`, `ModelSpec.passage_prefix`, package-data, `Chunk` and ordinals, FAQ path. Tracer gate: the plan's `<verify>` command re-run end to end (34 passed, embedder tests included) before expanding.
2. Task 2 RED: `0a7c947` test(05-03): fake-counter behavior tests, corpus budget, worst-case and minimal-part tests (collection failed on the missing `record_chunks`).
3. Task 2 GREEN: `d518063` feat(05-03): clause, table-row, prose and record chunking, numbered split parts, A26b suffixes.
4. Task 3: `8836df0` test(05-03): D-01 purity guard (also re-exports the record helpers from the chunking package `__init__`).

## Verification

- `pytest tests/knowledge/chunking tests/knowledge/test_half_a_purity.py tests/knowledge/test_no_patient_client.py tests/embedder -q`: 132 passed, 1 skipped (the pre-existing embedder skip); chunking suite about 1.3 s.
- Wave sampling `pytest tests/knowledge tests/libs/test_dependency_extras.py tests/libs/test_service_isolation.py -q -m "not e2e"`: 365 passed in 70 s.
- Acceptance one-liners: tokenizer SHA-256 `851ca671...72c3c`; `passage_prefix` values `['', '']`; package-data `['assets/minilm-l6-v2/tokenizer.json']`; `test_corpus_budget.py` has 13 parametrised document passes.

## Semgrep

Passed: `semgrep --config p/python --metrics=off services/knowledge/chunking libs/embedding.py tests/knowledge/test_half_a_purity.py tests/knowledge/chunking`: 151 rules, 5 files scanned (test files under `.semgrepignore`), 0 findings, no action needed. `--config auto` was not used because it requires metrics on, which was not enabled without owner consent (same as 05-02).

## Deviations from Plan

### Owner-confirmed amendments recorded here (not unplanned work)

- **A19 (owner-confirmed 2026-12-08), widened by A23 (owner decision 2026-12-09):** document chunks always carry a non-null integer page >= 1; catalog-record chunks carry `page` None because a catalog record has no PDF page. They are identified by source kind, entity id (`document_id`) and a record ordinal (`record`, `record-2`, ...). No page value is fabricated; every other provenance field is set on records. The rule is enforced by `Chunk.__post_init__` here and by `ck_chunks_page_a19` in 05-06 with the same pattern `^record(-[2-9]|-[1-9][0-9]+)?$`.
- **A26b ordinal rule:** the n-th (n >= 2) unit in a document whose base ordinal was already used gets `~n`; split parts append `~pk` after any occurrence suffix; slugs never contain `~`, so keys are unique by construction and `chunk_blocks` asserts it.

### Auto-fixed Issues

**1. [Rule 1 - Bug] Plan's clause regex does not match the corpus's clause form**
- **Found during:** Task 2 design (read of the parsed corpus blocks)
- **Issue:** the regex `^(\d+(\.\d+)*[.)]|...)\s` needs a dot or bracket after the number, but the corpus writes clauses as `1.1 text` and `2.4 text`; no clause would have matched.
- **Fix:** numbered marker is `^(\d+(?:\.\d+)+|\d+[.)])(?=\s)`; a bare number is still not a marker. Lettered items attach to the open clause (the behavior text requires a clause to contain "all its paragraphs and list items").
- **Files modified:** services/knowledge/chunking/chunker.py
- **Verification:** test_chunker.py clause tests; corpus chunk counts per document above.
- **Committed in:** d518063

### Ordering note

Task 2 followed RED then GREEN with separate commits (`0a7c947`, `d518063`); the RED commit leaves `tests/knowledge/chunking` uncollectable until GREEN, as intended by the TDD flow. The `__init__` re-export of the record helpers was added with the Task 3 commit rather than Task 2.

**Total deviations:** 1 auto-fixed (Rule 1). **Impact:** none on scope; the marker regex change was required for the chunker to see any policy clause.

## Issues Encountered

None blocking. The vendored tokenizer was copied from the running embedder container (`docker exec ... cat /opt/model/tokenizer.json`, content not symlink) and matched the pinned hash first time; the container was already running and nothing was rebuilt.

## Known Stubs

None.

## Risks and Notes

- **ING-03 and ING-04 are NOT marked complete.** This plan delivers the chunk-level half only (budget, provenance, keys, hashes, record parts); the plan's own success criteria defer storage (05-06 done) and the real-embedder `truncated` check and record storage (05-07), and ING-04 also needs the export routes and staging wiring. They complete with 05-07.
- Part boundaries of an over-budget clause or row depend on semchunk's splitter order; the corpus has 3 parts today. Any rule change must bump `CHUNKER_VERSION` (D-16).
- The minimal-part case reaches exactly 200 tokens: a future change to the provider head wording, to `NAME_MAX_TOKENS` or to the weekly-hours sentence needs the budget tests re-run (they are the guard).
- A bio section is one chunk (up to about 146 tokens today). If bios grow, they split into `para-NNN` chunks at sentence boundaries without any rule change.
- Threat model: T-05-09 (SHA-256 checked on the exact loaded bytes, `TokenizerAssetMismatch` carries no content, pin tied to compose build args by test), T-05-10 (budget counted with specials and prefix over the whole corpus and the worst-case fixtures), T-05-11 (ids-only errors, asserted for `ChunkOverBudget`, `TokenizerAssetMismatch` and the page rule) are mitigated. No new endpoint, auth path or schema; no threat flags.
- `ruff` is not installed in `.venv`, so no lint run was possible.

## Self-Check: PASSED

All files in key-files exist; commits `ed01313`, `0a7c947`, `d518063`, `8836df0` exist on the branch; the 132-test and 365-test runs are green.
