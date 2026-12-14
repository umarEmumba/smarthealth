---
phase: 09-part-b-documentation-and-decision-record
plan: 06
subsystem: documentation
tags: [dashboard, decision-cards, svg-flows, roadmap, honesty, pytest]
status: complete

requires:
  - phase: 09-part-b-documentation-and-decision-record
    provides: decision record Part B stack decisions (09-04), runbook (09-05), architecture section 11 (09-02), PRD (09-01)
provides:
  - "docs/architecture-dashboard.html at v5 · Part B: header, Phase 1 to 9 roadmap with one active block, nine PB decision cards, three Part B flow figures, six Part B Q&A answers, overview card and architecture callout"
  - "tests/docs/test_dashboard.py: rewritten marker and roadmap tests plus 9 Part B tests (cards, canonical titles, Q&A themes, honesty items, links, numbers-from-the-record, flows, overview and architecture mentions)"
affects: [09-07]

requirements-completed: []
requirements-deferred-to-verifier: [KDOC-02]

actuals:
  tokens: 30000
  tasks: 3
  commits: 3
plan_head_before: 2db7c312b7582ced1dc95c147448b286415d1ef4
plan_head_after: 5facec92cc77d7ce02babea224906c79ee0f773b

tech-stack:
  added: []
  patterns:
    - "Roadmap test keys blocks by their p-num line and finds each by prefix, so a block cannot satisfy two phases"
    - "A test extracts every number on the PB cards and in the Part B Q&A and requires it to occur in the decision record or the NFR page"

key-files:
  created: []
  modified:
    - docs/architecture-dashboard.html
    - tests/docs/test_dashboard.py

key-decisions:
  - "Phase 8 block reads 'complete with owner overrides' (ROADMAP and 08-VERIFICATION say passed with one owner override) and states KNFR-02 and KNFR-04 not met, drills not run, D-15 not run"
  - "Phase 7 block reads 'executed · verification human_needed' and never says complete"
  - "Part B figure and marker ids are sd-kb-{search,ingest,fresh}-t and ah-kb-*, so the Phase 3 flow test still sees exactly five sd-ev- figures"

duration: about 45 min
completed: 2026-12-14
---

# Phase 9 Plan 06: Architecture and Decision Dashboard, Part B Summary

The dashboard now shows Part B: a `v5 · Part B` marker, an honest Phase 1 to 9 roadmap with Phase 9 as the only active block, nine decision cards (PB-1 to PB-9) that summarise the decision record, three accessible inline SVG flows (search, ingestion, freshness), and six Part B Q&A answers that state what is not met and not run. The two stale tests were rewritten first, in the same plan, instead of being bypassed.

## Accomplishments

- **Marker and header.** `v5 · Part B` in the meta row and the footer; eyebrow "Part A + Part B"; lede says v5 adds Part B and that the assistant is Week 5 and not built. `v4 · Phase 3` is gone.
- **Roadmap.** Phase 3 block now complete with the v1.0 facts (shipped 2026-12-06, NFR-01..05 not met, Phases 3.1 and 3.2 carried forward and not executed). New blocks for Phases 4 to 9 with requirement lines. Phase 7: `executed · verification human_needed`. Phase 8: KNFR-01 and KNFR-03 met, KNFR-02 and KNFR-04 not met, drills not run, D-15 not run. Phase 9: `active · documentation plans executed; phase gate and visual check pending`.
- **Decision cards.** PB-1 to PB-9 in a "Part B decisions (Week 4)" group in the decisions section, each with a chip, a chosen line and Alternatives, Why this and Tradeoff rows (plus an Open or unverified row where the record has one), each linking `knowledge-retrieval-decisions.md`; PB-2 also links the runbook. They add no claim the record does not make.
- **Q&A.** Six answers: pgvector versus a separate vector database; patient kept from staff chunks and other clinics (same-statement predicate, OD-2 exception); how a provider schedule change reaches search (`provider.schedule_changed` consumed by `knowledge-index`, not Scheduling; at-least-once with an idempotent effect; Debezium leg unverified); embedder down (503, drills not run, diagnosis not shown); re-embed and roll back (runbook, mixed-vector window, no tool re-activates a retired generation, not rehearsed, known deviation from ROADMAP criterion 2); what is measured and what is not met (numbers from `docs/knowledge-nfr.md`).
- **Flows.** Three new figures after the Phase 3 figures, each with `role="img"`, `aria-labelledby`, title, desc, its own marker, a caption line and a note box. Search: gateway, knowledge API, scope, embedder, one scoped SQL statement over `knowledge_db`, citations, 403 and 503 paths. Ingestion: Temporal workflow, parse and chunk, catalog export routes, PHI guard, content hash including the model, embedder batches, generation written then activated in one transaction. Freshness: `smarthealth.provider.events`, `knowledge-consumer` in group `knowledge-index`, `processed_events` and `dirty_sources` in one transaction, drain 30 s and full 900 s Schedules, `smarthealth.dlq.knowledge-index`, Debezium leg unverified.
- **Overview and architecture.** A "Part B adds the knowledge service" card and a callout naming the four services, the pgvector `knowledge_db` and the separate embedder.

## Task Commits

| Task | Name | Commit | Files |
|------|------|--------|-------|
| 1 | Marker, header, roadmap and PB-1 card (tracer, tests rewritten red then green) | e1bfe4d | docs/architecture-dashboard.html, tests/docs/test_dashboard.py |
| 2 | Cards PB-2 to PB-9 and the Part B Q&A | 0a08639 | docs/architecture-dashboard.html, tests/docs/test_dashboard.py |
| 3 | Search, ingestion and freshness figures, overview and architecture notes | 5facec9 | docs/architecture-dashboard.html, tests/docs/test_dashboard.py |

RED was observed before GREEN in each task (3, 7 and 2 failing tests respectively); RED states were not committed separately because the plan asks for one commit per task. The Task 3 and Task 2 tests were written together; the Task 3 tests were held out of the Task 2 commit so each commit is green.

## Acceptance Checks

- `grep -c "v5 · Part B" docs/architecture-dashboard.html` prints 2.
- Numbers on the cards and in the Part B Q&A: checked by `test_part_b_numbers_come_from_the_record`, which strips identifiers (PB-n, OD-n-n, KNFR-nn, D-nn) and requires every remaining number to occur in `docs/knowledge-retrieval-decisions.md` or `docs/knowledge-nfr.md`. It extracted 80-odd numbers and found none missing. Figure notes quote the same figures (120 s, 43.8 s, 13.8 s, 960 s, 68 of 90, 30 s, 900 s); figures are not covered by that test.
- The Phase 3 flow test (`test_phase3_flows_present`) is unchanged and still sees exactly five `sd-ev-` figures.

## Verification Run (fast tests only, per the owner directive)

| Command | Result |
|---------|--------|
| `.venv/bin/python -m pytest tests/docs/test_dashboard.py tests/docs/test_phase3_docs.py -q` | 109 passed (final); 102 after Task 1, 107 after Task 2 |
| `.venv/bin/python -m pytest tests/docs tests/loadtest/test_knowledge_nfr_consistency.py -q` | 370 passed in 1.6 s |
| `git diff --stat services/ .planning/ROADMAP.md` over the plan | empty |

### Skipped (owner directive)

- **Visual check of the page (plan Task 3 human-check) was not done and is not answered here.** It stays owner-pending: plan 09-07 Task 3 records it as OP-1 (status "pending"). No browser was opened. As a substitute, a script parsed the three new SVGs as XML and estimated text widths against their boxes and the viewBox (no overflow found); this is a heuristic and not a rendering. Arrow and label overlaps and light/dark appearance are unchecked.
- No e2e, docker compose, load test, full suite or live rehearsal was run.
- Semgrep and the atlas-code-reviewer pass on the changed Python test module were not run here; the plan set assigns that gate to 09-07.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Figure geometry errors found by my own check**
- **Found during:** Task 3 review of the generated SVG
- **Issue:** a stray "unavailable" label overlapped the 503 box; the "new generation" box was too short for its two label lines; the freshness DLQ label and "after retries" label collided with the DLQ box; one note line was wider than the figure.
- **Fix:** removed or moved the labels, enlarged the box, shortened and re-wrapped the note lines.
- **Commit:** 5facec9 (before commit; no separate commit).

**2. [Rule 1 - Bug] Test helper left unused**
- **Found during:** Task 1
- **Issue:** a `_cards` helper in the new tests was unused.
- **Fix:** removed. **Commit:** e1bfe4d.

**Total deviations:** 2 auto-fixed, none affecting scope.

## Notes for Later Plans

- `.planning/ROADMAP.md` still lists Phase 7 as In Progress and Phase 9 as in progress; the dashboard follows the verification files (Phase 7 human_needed). ROADMAP was not edited by this plan.
- The decision record (P9.2) listed the dashboard's stale "Phase 3 active" block as not corrected; this plan corrects it. 09-07 may want to update that line.
- The dashboard still has "20 Prometheus targets" and "four Grafana dashboards" in a Phase 3 card; that is Phase 3 history and was left as written, and the test suite does not guard it.
- KDOC-02 is not marked complete (OD-9-5, owner directive); 09-07 owns it, together with the OP-1 visual check.

## Known Stubs

None.

## Threat Flags

None. A static HTML page and its tests; no new endpoint or trust boundary. T-09-15 (external resources) is held by the unchanged `test_self_contained`; T-09-16 (status claims) is held by the rewritten roadmap test (Phase 7 never complete, Phase 8 states not met) and `test_part_b_honesty_items_present` (no met claim for KNFR-02 or KNFR-04).

## Self-Check: PASSED

- FOUND: docs/architecture-dashboard.html, tests/docs/test_dashboard.py
- FOUND commits e1bfe4d, 0a08639, 5facec9; `git rev-list --count 2db7c31..HEAD` = 3 at SUMMARY time
- Acceptance re-run: `grep -c "v5 · Part B"` = 2; pytest green (370 passed)
