---
phase: 261202-udk-record-2026-12-02-sustained-re-run-resul
plan: 01
subsystem: docs
tags: [nfr, loadtest, docs]
requires: []
provides:
  - "2026-12-02 sustained re-run recorded in docs/nfr.md and loadtest/README.md"
affects: [docs/nfr.md, loadtest/README.md]
key-files:
  modified: [docs/nfr.md, loadtest/README.md]
decisions:
  - "Saga-throughput explanation recorded as an unproven hypothesis; the three-replica experiment is recorded as not run"
status: complete
actuals:
  tasks: 2
  commits: 2
plan_head_before: ad352559119ccc4ec14d0fab7c907ff0c34145e9
plan_head_after: 621b81d9adf7756cefe68a36fe81f3a9ad124ff7
completed: 2026-12-02
---

# Quick 261202-udk: Record the 2026-12-02 sustained re-run Summary

Docs-only record of the 2026-12-02 quiet-host re-run: intake and latency about an order of magnitude better than 2026-11-26, but NFR-01, NFR-03, NFR-04 and NFR-05 are still not met and saga completion is the remaining limit.

## Tasks

| Task | Commit | Files |
|------|--------|-------|
| 1. docs/nfr.md: status cells, smoke history row, new `## Sustained re-run (2026-12-02)` section | 1df7b23 | docs/nfr.md |
| 2. loadtest/README.md: intro, smoke counts and row, mirrored section, operational note on the throwaway admin account | 621b81d | loadtest/README.md |

## Verification

- The four named pytest files (test_nfr_consistency, test_phase3_docs, test_loadtest_assets, test_phase21_traceability): 162 passed, 0 failed, after each task.
- Grep gates for all required figures and phrases in both files: no misses.
- NFR-01/03/04/05 rows carry both dates and both sets of figures; NFR-02 and NFR-07 say "not re-run"; NFR-06 and NFR-08 rows are unchanged in the diff.
- No-leak check (Python, in-process, printed nothing): the content of loadtest/data/admin.pw does not appear in either file. The file was never opened or printed outside that check.
- Outside `.planning/`, the only changed files are docs/nfr.md and loadtest/README.md; loadtest/nfr.json and .planning/REQUIREMENTS.md are unchanged.

## Deviations from Plan

None - plan executed exactly as written. The tracer gate's automated verify passed before Task 2.

## Known Stubs

None.

## Threat Flags

None.

## Self-Check: PASSED

Commits 1df7b23 and 621b81d exist; both files exist.
