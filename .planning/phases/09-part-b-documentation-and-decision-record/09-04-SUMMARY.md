---
phase: 09-part-b-documentation-and-decision-record
plan: 04
subsystem: documentation
tags: [decision-record, part-b, drift-guards, pytest, honesty]
status: complete

requires:
  - phase: 08-retrieval-observability-and-measured-nfrs
    provides: owner_resolutions in 08-VERIFICATION.md, KNFR verdicts, the Phase 6 to 8 record parts
provides:
  - "docs/knowledge-retrieval-decisions.md as one Part B record: widened title, PB-1 to PB-9 section, Phase 9 part"
  - "dashboard-check wording corrected in the record (P8.3, P8.5 item 6) and the NFR page, citing 08-VERIFICATION"
  - "tests/docs/test_part_b_decision_record.py (54 tests: structure, paths, tradeoff needles, honesty)"
affects: [09-06, 09-07]

requirements-completed: []
requirements-deferred-to-verifier: [KDOC-01]

actuals:
  tokens: 15000
  tasks: 2
  commits: 2
plan_head_before: b765d6c513d20284671e71a941f058d05ac6945d
plan_head_after: 4eac7c34b558db36094ff64d7b54caba2c1381a0

tech-stack:
  added: []
  patterns:
    - "Decision entries carry nine bold labelled fields that a test asserts per entry, so a missing field fails the build"
    - "Pinned pre-edit distinct-email count measured from a named commit, never from the working tree"

key-files:
  created:
    - tests/docs/test_part_b_decision_record.py
  modified:
    - docs/knowledge-retrieval-decisions.md
    - docs/knowledge-nfr.md

key-decisions:
  - "OD-9-1 and OD-9-4 recorded as owner decisions of 2026-12-14; OD-9-2, OD-9-3, OD-9-5 and the guard design recorded as planner resolutions pending owner acceptance"
  - "PB entries copy reasons that already exist; entries with no owner answer on record read planner, pending owner acceptance"

duration: about 25 min
completed: 2026-12-14
---

# Phase 9 Plan 04: Part B Decision Record Summary

One Part B decision record: nine stack choices (PB-1 to PB-9) each argued against the defined stack with the same nine labelled fields, a Phase 9 part recording who decided what, and the stale dashboard-check wording corrected with a citation, all held in place by a 54-test guard.

## Accomplishments

- **Title and structure.** The record's H1 is now "Part B, Phase 4 to Phase 9"; the new "Part B stack decisions (PB-1 to PB-9)" section comes before "## 1. Decisions summary". The Phase 6, 7 and 8 parts are untouched except the two wording fixes below.
- **PB-1 to PB-9.** Each entry has Decision, Defined stack, Alternatives considered, Why this, Assumptions, Tradeoffs and costs, Evidence, Decided by, Open or unverified. Reasons are copied from PROJECT.md Key Decisions, the Phase 4 and 5 context files, the research summary and the Phase 6 and 7 parts. The tradeoffs a reviewer will challenge are in their entries: the OD-2 clinic-unbound patient exception, keep-0 catalog retention, delta activation deferred, template creation emitting no event, the 256-token MiniLM window, the mixed-vector window during a re-embed, the unbuilt in-process embedder fallback, and the Dockerfile and config default (bge-small) differing from the shipped model.
- **Phase 9 part (P9.1 to P9.3).** OD-9-1 and OD-9-4 are owner decisions of 2026-12-14; OD-9-2, OD-9-3, OD-9-5 and the guard design are planner resolutions, pending owner acceptance. OD-9-1 states that no re-activation tool exists and is recorded as a known deviation from ROADMAP Phase 9 criterion 2. P9.3 lists what is carried forward at unchanged status.
- **Stale wording.** P8.3 and P8.5 item 6 of the record and one clause of `docs/knowledge-nfr.md` now say the owner checked the Grafana dashboard and found it visible and showing data, citing `08-VERIFICATION.md` `owner_resolutions` (2026-12-14), as an owner statement and not a test.
- **Not rewritten as accepted:** OD-7-2 to OD-7-8 and the P8.6 list still read pending owner acceptance; OD-7-1 is still the owner's answer. No compliance claim, no new email address, no wire-level exactly-once sentence.

## Task Commits

| Task | Name | Commit | Files |
|------|------|--------|-------|
| 1 | PB-1 to PB-9, widened title, structure guard (tracer, TDD) | 220af65 | docs/knowledge-retrieval-decisions.md, tests/docs/test_part_b_decision_record.py |
| 2 | Phase 9 part, stale wording fixes, honesty guards (TDD) | 4eac7c3 | docs/knowledge-retrieval-decisions.md, docs/knowledge-nfr.md, tests/docs/test_part_b_decision_record.py |

`PRE_EDIT_SHA` = `b765d6c513d20284671e71a941f058d05ac6945d` (HEAD before Task 1). RED was shown before each GREEN (32 failed before the PB section, 12 failed before the Phase 9 part); the RED state was not committed separately, because the plan asks for one commit per task.

## Verification Run (fast tests only, per the owner directive)

| Command | Result |
|---------|--------|
| `.venv/bin/python -m pytest tests/docs/test_part_b_decision_record.py -q` | 34 passed after Task 1; 54 passed after Task 2 |
| `.venv/bin/python -m pytest tests/docs tests/loadtest/test_knowledge_nfr_consistency.py -q` | 329 passed in 1.5 s (includes the NFR page consistency test) |

### Verdict-unchanged check (plan-checker addendum W-a)

Command, run after Task 2 and before the commit:

```
git diff b765d6c513d20284671e71a941f058d05ac6945d -- docs/knowledge-nfr.md > /tmp/p9-04-nfr.diff
grep -E '^[-+]' /tmp/p9-04-nfr.diff | grep -vE '^(\+\+\+|---)' | grep -E '\| KNFR-0'
```

Output: empty (no added or removed `| KNFR-0N |` row). The plan's own form, `test -z "$(grep -E '^[-+][|] KNFR-0[1-4] ' /tmp/p9-04-nfr.diff)"`, exited 0 (git exit status was checked first and was 0). A word-level diff shows the only change on the page is the visual-check clause ("human ... still pending." replaced by the cited owner statement). `git diff --stat -- loadtest/knowledge_nfr.json data/golden/relevance_bar.json` is empty. The test `test_the_four_knfr_status_cells_on_the_nfr_page_are_unchanged` also pins KNFR-02 and KNFR-04 as "not met" and KNFR-01 and KNFR-03 as not "not met".

### Skipped (owner directive, OD-9-4 and the request to skip long-running steps)

- No full non-e2e or e2e suite, no docker compose, no load test, no live rehearsal (D-15 stays not run).
- Semgrep and the atlas-code-reviewer review of the new Python test file were not run here; the plan assigns that gate to 09-07.
- The plan's `<read_first>` JSON files (`04-EMBEDDER-BENCH.json` and the other two) were not opened; figures were taken only as quoted in PROJECT.md, as the plan allows.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Compliance-claim guard flagged my own sentence**
- **Found during:** Task 2 (running the existing `compliance_claims` helper over the record)
- **Issue:** the PB section intro said "Nothing here claims a control is in place...". The helper treats "in place" without a negation word (its list has "no", "not", not "nothing") as a claim.
- **Fix:** reworded to "No control is claimed as implemented here and no compliance standard is assessed". A later P9.3 bullet had the same problem ("nothing in this record has been assessed...") and was reworded to "no part of this record...".
- **Files:** docs/knowledge-retrieval-decisions.md. **Commits:** 4eac7c3 (the first fix was made in the working tree before the Task 2 commit, after the Task 1 commit 220af65 that carried the original sentence).

**2. [Rule 1 - Bug] Test helper assumed one table row per OD id**
- **Found during:** Task 2 (RED run)
- **Issue:** OD-7-2 to OD-7-8 each appear in two tables (P7.4 and the "Pending owner acceptance" list), so `table_row` found two rows.
- **Fix:** the test slices the P7.4 table and the pending list separately, requires "pending owner acceptance" in the P7.4 row, and requires each id to still be in the pending list.
- **Files:** tests/docs/test_part_b_decision_record.py. **Commit:** 4eac7c3.

**3. [Rule 1 - Bug] Stale-phrase guard matched the correction text**
- **Found during:** Task 2
- **Issue:** the first P9.2 draft quoted the old phrases "human dashboard check is pending" and "human dashboard check pending", which the guard forbids.
- **Fix:** described the old wording without quoting it.
- **Commit:** 4eac7c3.

**Total deviations:** 3 auto-fixed (all Rule 1, all in my own new text or test). **Impact:** none on scope.

## Notes for Later Plans

- `.planning/REQUIREMENTS.md` (Phase 8 note and KOBS-02 row) and `.planning/PROJECT.md` (the Phase 8 dashboard Key Decisions row) still say the dashboard check is pending. They are planning files outside this plan's list; P9.2 names them for the 09-07 gate (OD-9-5). The dashboard roadmap block marking Phase 3 active belongs to 09-06.
- The Phase 9 part of the record refers to `docs/part-b-prd.md` (exists, from 09-01) and `docs/knowledge-runbook.md` (written by 09-05). If 09-05 does not produce that file at that path, the reference needs a fix at 09-07. The PB path guard does not check the Phase 9 part.
- The pinned email count (1, the owner's address in P7.4) is measured at b765d6c in the test comment.

## Known Stubs

None.

## Threat Flags

None. No endpoint, auth path, file access or schema change; documentation and one test module only. T-09-09, T-09-10 and T-09-11 are mitigated by tests (pending-wording kept, compliance-claim regex with negation, distinct-email count pinned).

## Requirements

KDOC-01 is not marked complete here (OD-9-5, owner directive); the verifier ticks it at 09-07.

## Self-Check: PASSED

- FOUND: tests/docs/test_part_b_decision_record.py, docs/knowledge-retrieval-decisions.md, docs/knowledge-nfr.md
- FOUND commits 220af65 and 4eac7c3; `git rev-list --count b765d6c..HEAD` = 2 at SUMMARY time
- Task acceptance criteria re-run: JSON files unchanged, NFR diff limited to the clause, KNFR row diff empty, pytest green (329 passed)
