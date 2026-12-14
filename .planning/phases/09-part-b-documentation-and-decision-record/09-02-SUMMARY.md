---
phase: 09-part-b-documentation-and-decision-record
plan: 02
subsystem: documentation
tags: [architecture, rbac, drift-guards, pytest, part-b]

requires:
  - phase: 08-retrieval-observability-and-measured-nfrs
    provides: measured KNFR verdicts in docs/knowledge-nfr.md, metrics, dashboard uid
provides:
  - docs/architecture.md section 11 "Part B: knowledge service" (11.1 to 11.10)
  - docs/architecture.html Part B view and limitation item
  - tests/docs/test_part_b_docs.py (Part B architecture drift guards)
affects: [09-07]

actuals:
  tokens: 16000
  tasks: 2
  commits: 2
plan_head_before: 07cd8224f15e86a0aa1a4305a51b27190f67523d
plan_head_after: c90e4ed2bf5fad248ad063660540bcb1465501e7

tech-stack:
  added: []
  patterns:
    - "Part B text appended as section 11 inside the slice phase3_markdown() returns, so every Phase 3 guard also checks it"
    - "RBAC table parsed from the doc and compared with ROLE_AUDIENCES imported from the code (and again from the HTML rows)"

key-files:
  created:
    - tests/docs/test_part_b_docs.py
  modified:
    - docs/architecture.md
    - docs/architecture.html

key-decisions:
  - "tests/docs/test_phase3_docs.py was not edited; Part B checks live in the new module and import its helpers"
  - "Section 11.6 (RBAC) was written in Task 1 and 11.2 to 11.5 inserted before it in Task 2, so numbering is final"
  - "Where decision record and scope.py could be read differently, the code was followed; no difference was found"

requirements-completed: [KDOC-01]

coverage:
  - id: D1
    description: "architecture.md section 11 with service table held to Compose and RBAC table held equal to ROLE_AUDIENCES"
    requirement: KDOC-01
    verification:
      - kind: unit
        ref: "tests/docs/test_part_b_docs.py"
        status: pass
    human_judgment: false
  - id: D2
    description: "Every route, setting, Schedule id, Prometheus job, dashboard uid, metric, image and pin named in section 11 exists in code or config"
    requirement: KDOC-01
    verification:
      - kind: unit
        ref: "tests/docs/test_part_b_docs.py tests/docs/test_phase3_docs.py"
        status: pass
    human_judgment: false
  - id: D3
    description: "architecture.html Part B view names the same services, tables, RBAC rows and decisions as section 11"
    requirement: KDOC-01
    verification:
      - kind: unit
        ref: "tests/docs/test_part_b_docs.py"
        status: pass
    human_judgment: false
  - id: D4
    description: "Honesty items (KNFR-02 and KNFR-04 not met, drills not run, Debezium leg unverified, Phase 7 human_needed) and no compliance claim"
    requirement: KDOC-01
    verification:
      - kind: unit
        ref: "tests/docs/test_part_b_docs.py"
        status: pass
    human_judgment: false
  - id: D5
    description: "Whether a mentor finds the diagram, flows and limits clear and correctly placed; Mermaid rendering and HTML layout"
    verification: []
    human_judgment: true
    rationale: "No test renders the Mermaid block or the HTML page; readability is a visual and editorial judgment"

duration: about 3h elapsed including a session-limit pause
completed: 2026-12-14
status: complete
---

# Phase 9 Plan 02: Part B architecture section and drift guards Summary

**Section 11 of docs/architecture.md and a Part B view in docs/architecture.html describe the knowledge service as built (services, flows, RBAC, observability, stack, nine decisions, limits), and a new test module ties every name in them to Compose, the code and the configuration.**

## Accomplishments

- `docs/architecture.md`: H1 retitled for Part A and Part B; the section 10 heading line is byte-identical. Section 11 holds 11.1 Services (table headed "Part B service", four services), 11.2 Mermaid component diagram, 11.3 ingestion flow, 11.4 search flow, 11.5 event flow and freshness, 11.6 RBAC and clinic scope (the OD-2 exception stated), 11.7 observability, 11.8 stack additions (including the note that the Dockerfile ARG default and the `EMBEDDER_MODEL_NAME` default are still `BAAI/bge-small-en-v1.5`), 11.9 PB-1 to PB-9 with canonical titles, 11.10 limitations.
- `docs/architecture.html`: a Part B block between the event backbone and the service breakdown (four services, five tables in code elements, short search, ingestion and freshness flows, RBAC rows, PB list, unmet items) and one Part B item in "Known limitations and unverified items".
- `tests/docs/test_part_b_docs.py` (about 45 tests): section order and heading, service table equals Compose, RBAC table (and HTML rows) equals `ROLE_AUDIENCES` with a bite test, routes against router decorators and the gateway prefix, `/internal/catalog` routes, `KNOWLEDGE_` and `EMBEDDER_` tokens against `validation_alias`, Schedule ids derived from `schedules.py`, Prometheus jobs and dashboard uid, metric names against Counter/Histogram/Gauge definitions, image and package pins against Compose and pyproject.toml, retention rule against `RETIRED_KEEP`, consumer group and DLQ, PB titles, honesty items in md, html view and html limitation item, compliance-claim checker with a bite test, secret sweep.

## Task Commits

1. **Task 1 (tracer): section 11 opening, service and RBAC tables with guards** - `d262926`
2. **Task 2: flows, observability, stack, decisions, limits and the HTML view** - `c90e4ed`

Tracer gate (end-of-phase mode, automated-only verify): verify re-run green, expansion continued.

## Verification run

- `.venv/bin/python -m pytest tests/docs tests/loadtest/test_knowledge_nfr_consistency.py -q`: 248 passed in 1.18 s (includes tests/docs/test_part_b_docs.py and tests/docs/test_phase3_docs.py, the plan's verify command, passing together).
- Acceptance: `git diff` shows no change to the `## 10.` heading line; 11.1 to 11.10 in numeric order and the 11.2 Mermaid block closed, both asserted by tests.

## Verification skipped (owner directive, OD-9-4)

Not run: the full non-e2e and e2e suites, any live-stack or e2e test, Docker Compose, load tests, live rehearsals. The tests here read files and import small pure modules; they prove names match code, not that the described behaviour holds. Semgrep and the code-review gate for the new Python test module belong to plan 09-07 and were not run. No Mermaid renderer exists in the repo, so the diagram was not rendered; the HTML page was not viewed in a browser.

## Deviations from Plan

None - plan executed exactly as written. Implementation choices inside scope: the tests were committed together with the content they guard (one commit per task, red run observed before the content was written), and three test assertions were loosened during green (whitespace-normalised phrase match, "not by Scheduling" accepted as the existing wording, case-insensitive match for the "no tool re-activates" sentence).

## Source disagreements

The decision record (section 6) and `services/knowledge/scope.py` agree; no difference to report. The decision record does not mark OD-2 as pending owner acceptance, so section 11.6 states only that the malformed-claim rule is an owner amendment of 2026-12-12.

## Known Stubs

None.

## Issues Encountered

- A session limit interrupted execution after Task 1 and part of Task 2; resumed from the uncommitted working-tree edits with no work redone.
- `docs/part-b-prd.md` is pointed to by name; `docs/knowledge-runbook.md` (plan 09-05) is pointed to by name and was not checked for existence here (09-07 tests that).
- The stale README and dashboard statements noted in 09-RESEARCH are outside this plan's files and were not touched.

## Threat Flags

None. Only documentation and a read-only test module changed; no credentials or hostnames beyond Compose service names are written (secret sweep test added).

## Next Phase Readiness

Ready for the remaining Wave 1 plans. KDOC-01 is not marked complete: per OD-9-5 plan 09-07 completes the KDOC rows after the phase gate.

## Self-Check: PASSED

- docs/architecture.md, docs/architecture.html, tests/docs/test_part_b_docs.py: FOUND
- commits d262926 and c90e4ed: FOUND
