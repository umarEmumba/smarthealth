---
phase: 09-part-b-documentation-and-decision-record
plan: 01
subsystem: documentation
tags: [prd, traceability, docs-gate, pytest, part-b]

requires:
  - phase: 08-retrieval-observability-and-measured-nfrs
    provides: measured KNFR verdicts in docs/knowledge-nfr.md, loadtest/knowledge_nfr.json, ROADMAP completion dates
provides:
  - docs/part-b-prd.md (AI use cases, functional and non-functional requirements, milestones, PB-1..PB-9, 26-row trace, limits)
  - tests/docs/test_part_b_traceability.py (gate that parses the PRD table itself)
affects: [09-02, 09-03, 09-04, 09-05, 09-06, 09-07]

actuals:
  tokens: 12157
  tasks: 2
  commits: 2
plan_head_before: 827f280de3a4e1b7ce7a3ff845198256805996a2
plan_head_after: 0a0701639fd7ee5b51a9f0ad13e65cb53c599425

tech-stack:
  added: []
  patterns:
    - "Docs gate parses the table in the document itself (no second copy of the map in the test)"
    - "Gate self-check feeds synthetic bad rows to the same helpers so it cannot pass vacuously"

key-files:
  created:
    - docs/part-b-prd.md
    - tests/docs/test_part_b_traceability.py
  modified: []

key-decisions:
  - "PRD lives at docs/part-b-prd.md (OD-9-2, planner resolution, pending owner acceptance); the id set is read from the v2.0 section of REQUIREMENTS.md with the archive as fallback"
  - "Caveated requirements carry their caveat in the status cell and a test asserts none is a plain Complete (T-09-01)"
  - "KDOC rows say Phase 9 in progress; not yet verified; completed at the 09-07 gate (OD-9-5: no KDOC checkbox ticked by this plan)"

requirements-completed: [KDOC-03]

coverage:
  - id: D1
    description: "Part B PRD with a 26-row requirement-to-code-and-tests table parsed and checked by a gate"
    requirement: KDOC-03
    verification:
      - kind: unit
        ref: "tests/docs/test_part_b_traceability.py"
        status: pass
    human_judgment: false
  - id: D2
    description: "PRD honesty content (KNFR-02 and KNFR-04 not met, drills and D-15 not run, Debezium leg unverified, Phase 7 human_needed) matches docs/knowledge-nfr.md and the ROADMAP"
    requirement: KDOC-03
    verification:
      - kind: unit
        ref: "tests/docs/test_part_b_traceability.py tests/loadtest/test_knowledge_nfr_consistency.py"
        status: pass
    human_judgment: false
  - id: D3
    description: "Whether a mentor or client reader finds the PRD clear and its caveats well placed"
    verification: []
    human_judgment: true
    rationale: "Readability and audience fit are not asserted by any test"

duration: 65min
completed: 2026-12-14
status: complete
---

# Phase 9 Plan 01: Part B PRD and traceability gate Summary

**A Part B PRD under docs/ maps all 26 v2.0 requirements to existing code and tests, states the Phase 8 results and every unverified item plainly, and is kept honest by a gate that parses the PRD table itself.**

## Performance

- **Duration:** about 65 min (2026-12-14T11:12Z to 12:17Z, including a tool timeout and a cut-off turn)
- **Tasks:** 2 (Task 1 tracer, Task 2 auto, both TDD, red then green)
- **Files:** 2 created, none modified

## Accomplishments

- `docs/part-b-prd.md` with eight sections in order: Summary, AI use cases, Functional requirements, Non-functional requirements (measured 2026-12-14), Delivery milestones, Part B decisions (PB-1 to PB-9, canonical titles, pointer to `docs/knowledge-retrieval-decisions.md`), Feature traceability, Limits of this document.
- 26-row traceability table (Code, Tests offline, Tests live stack). Every path was re-checked to exist before writing; none of the research map's paths was missing.
- Gate `tests/docs/test_part_b_traceability.py` (27 tests): 26 parsed rows asserted, id set equals the v2.0 section (RET-09 and RET-10 excluded), path shape (no absolute, parent-relative or annotated tokens), `path::test_name` node ids need the function, every test file defines a test function, no code path under `tests/`, live-stack paths only under `tests/e2e/` or the real-model gate, caveated rows never a plain Complete, KNFR verdicts and decimals equal the same row of `docs/knowledge-nfr.md`, no sentence says KNFR-02 or KNFR-04 is met, ROADMAP dates match, compliance-claim and secret sweeps, Phase 3 helpers reused for exactly-once, stale-claim, topic, setting and event-type checks. Self-checks prove the helpers reject bad tokens, bad met-claims, compliance claims and secrets.

## Task Commits

1. **Task 1: traceability table and its gate** - `b9b1205` (feat)
2. **Task 2: PRD body and honesty guards** - `0a07016` (feat)

## Verification run

- `.venv/bin/python -m pytest tests/docs/test_part_b_traceability.py tests/loadtest/test_knowledge_nfr_consistency.py -q`: 42 passed in 0.41 s.
- `git diff --stat` for `.planning/REQUIREMENTS.md`, `docs/knowledge-nfr.md` and `loadtest/knowledge_nfr.json`: no change.

## Verification skipped (owner directive, OD-9-4)

Not run: the full non-e2e and e2e regression, any e2e or live-stack test, the real-model relevance gate, Docker Compose, load tests and live rehearsals. The gate proves only that mapped paths exist and test files define tests; it does not show that any mapped test passes. Semgrep and the code-review gate for the new Python test module belong to plan 09-07 and were not run here.

## Deviations from Plan

None - plan executed exactly as written. The only differences from the plan text are implementation choices inside its scope: the milestone-date check reads the ROADMAP Progress table with the archive as fallback, and the Functional requirements section uses bullet lines (not table rows) so the trace parser sees only the traceability table.

## Known Stubs

None.

## Issues Encountered

- Phase 7 has no completion date in the ROADMAP Progress table, so its PRD row carries none and says human_needed.
- `.planning/REQUIREMENTS.md` was not edited (OD-9-5). It still carries the stale "human dashboard check pending" note for KOBS-02, which 08-VERIFICATION contradicts; that note is the owner's to correct and is listed for plan 09-07.
- `requirements-completed: [KDOC-03]` copies the plan frontmatter as the workflow requires, but KDOC-03 is not verified and its checkbox was deliberately not ticked.

## Threat Flags

None. No endpoints, auth paths or schema changes; the new files are a markdown document and a read-only test.

## Next Phase Readiness

Ready for the remaining Wave 1 plans (09-02 to 09-06). Plan 09-07 completes the KDOC-01 and KDOC-02 rows and runs the phase gate.

## Self-Check: PASSED

- docs/part-b-prd.md: FOUND
- tests/docs/test_part_b_traceability.py: FOUND
- commits b9b1205 and 0a07016: FOUND
