---
phase: 09-part-b-documentation-and-decision-record
plan: 05
subsystem: documentation
tags: [runbook, re-embed, rollback, drift-guards, pytest, honesty]
status: complete

requires:
  - phase: 09-part-b-documentation-and-decision-record
    provides: OD-9-1 owner decision (document what exists, build no tool, run no rehearsal), decision record Phase 9 part (09-04)
provides:
  - "docs/knowledge-runbook.md: re-embed after a model change, rollback as it exists today, other operations, known deviation from ROADMAP Phase 9 criterion 2"
  - "tests/knowledge/chunking/test_model_change_hash.py: a model change changes every content hash and document hash (10 pure tests)"
  - "tests/docs/test_knowledge_runbook.py: 33 drift and honesty guards for the runbook"
affects: [09-07]

requirements-completed: []
requirements-deferred-to-verifier: [KDOC-02]

actuals:
  tokens: 10000
  tasks: 2
  commits: 2
plan_head_before: 28c869a6da456b4cc7ea8eccb7ecac7f1b7643bf
plan_head_after: 9428c249576f216cebd5ddb4954d42caec7631ec

tech-stack:
  added: []
  patterns:
    - "CLI flags, subcommands and Schedule ids read with ast from the source, so the guards import nothing from the service"
    - "Destructive-step guards are line-based: every down -v line says never, every --apply line names a dry run, an archive or a filter"

key-files:
  created:
    - docs/knowledge-runbook.md
    - tests/docs/test_knowledge_runbook.py
    - tests/knowledge/chunking/test_model_change_hash.py
  modified: []

key-decisions:
  - "Runbook states rollback exactly as OD-9-1 allows: automatic for a failed or killed run, revert-and-re-ingest after activation, no tool re-activates a retired generation, not rehearsed"
  - "The criterion-2 gap is recorded inside the runbook as a known deviation for the owner to accept at 09-07; ROADMAP text is untouched"

duration: about 30 min
completed: 2026-12-14
---

# Phase 9 Plan 05: Knowledge Runbook Summary

An operator runbook for re-embedding the knowledge index after a model change and for rolling back, written against only what exists, with its central claim (the model is inside every hash) proven by a pure test and every name, flag, Schedule id and retention value held to the code by a 33-test guard.

## Accomplishments

- **Re-embed section.** What must change together (the four embedder build args, `KNOWLEDGE_EMBEDDING_MODEL` on the worker and on the API, a `SUPPORTED_MODELS` entry of dimension 384, the relevance pins), prerequisites (logical backup outside the repository, never `down -v`, never the bookworm tag), steps, why every chunk is re-embedded, the mixed-vector window, the 696 s figure labelled derived and not measured, and the vector dimension as a one-way door with no procedure.
- **Why the API needs the same model.** The search embedder client is built with the setting as `expected_model` and rejects a reply from another model; the consumer never calls the embedder. Compose sets the variable only on the worker today, so the runbook tells the operator to add it to `knowledge`.
- **Roll back section.** Three cases: a failed or killed run rolls back by itself (`test_kill_recovery.py`); after activation, revert the build args and setting and re-ingest (a second full re-embed, builds a new generation); retention table equal to `RETIRED_KEEP` (document 1, catalog 0) with the plain statement that no tool re-activates a retired generation. `restore-purged-catalog` is a dry run by default and was never applied; a `knowledge_db`-only restore is unverified.
- **Known deviation from ROADMAP Phase 9 criterion 2.** Own section quoting the criterion and stating what is met and what is not; left to the owner at the 09-07 review. No edit to `.planning/ROADMAP.md`.
- **Header.** Purpose, Objectives, Scope first; Scope lists HR, Admin, Finance, and IT & Cyber Security and says only IT & Cyber Security has steps. States it is a draft engineering runbook, not an approved Emumba SOP, and claims no control.

## Task Commits

| Task | Name | Commit | Files |
|------|------|--------|-------|
| 1 | Hash test, runbook re-embed section, existence guard (tracer, TDD) | 9157b27 | docs/knowledge-runbook.md, tests/docs/test_knowledge_runbook.py, tests/knowledge/chunking/test_model_change_hash.py |
| 2 | Rollback, other operations, header, deviation, honesty and safety guards (TDD) | 9428c24 | docs/knowledge-runbook.md, tests/docs/test_knowledge_runbook.py |

RED was shown before GREEN for the runbook guards (11 failed with no runbook file; 14 failed before the Task 2 text); the RED state was not committed separately because the plan asks for one commit per task. The hash test passed on first run because it documents behaviour the pure functions already have.

## Verification Run (fast tests only, per the owner directive)

| Command | Result |
|---------|--------|
| `.venv/bin/python -m pytest tests/knowledge/chunking/test_model_change_hash.py tests/docs/test_knowledge_runbook.py -q` | 21 passed after Task 1 (tracer re-run); 43 passed after Task 2 |
| `.venv/bin/python -m pytest tests/docs tests/loadtest/test_knowledge_nfr_consistency.py tests/knowledge/chunking/test_model_change_hash.py -q` | 372 passed in 1.6 s |
| `git diff --stat services/ .planning/ROADMAP.md` | empty (no product code, no ROADMAP edit) |

### Skipped (owner directive, OD-9-1 and OD-9-4)

- No live rehearsal of the runbook, no docker compose, no re-embed, no e2e, no full suite, no load test. The runbook says it was not rehearsed.
- Semgrep and the atlas-code-reviewer review of the two new Python test modules were not run here; the plan set assigns that gate to 09-07.
- `.planning/WINDOWS.md` not touched (no stubs).

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Estimate sentence lacked its own label**
- **Found during:** Task 1 (first GREEN run)
- **Issue:** the sentence carrying "696 s" did not itself say derived and not measured; the guard checks the sentence, as the plan asks.
- **Fix:** reworded the sentence to "a derived estimate and not measured".
- **Commit:** 9157b27.

**2. [Rule 1 - Bug] Guard checks were line-wrapping sensitive**
- **Found during:** Task 2 (GREEN run)
- **Issue:** phrase checks for the Scope sentence, the subcommand names and the deviation section failed on text wrapped across lines; one subcommand name sat inside a longer backticked command.
- **Fix:** the tests normalise whitespace for section phrase checks and find subcommand names by pattern; the runbook also now names `archive-retired-catalog`. The guard-word rules (`down -v`, `--apply`) stay strictly line-based as the plan specifies, so those sentences are written on one line each.
- **Commit:** 9428c24.

**Total deviations:** 2 auto-fixed (both Rule 1, in my own new text or test). **Impact:** none on scope.

## Notes for Later Plans

- The Phase 9 part of the decision record refers to `docs/knowledge-runbook.md`; that path now exists.
- `tests/docs/test_phase3_docs.py::documents()` was not extended (plan says one plan edits it; not this one). The runbook guard applies the exactly-once, stale-claim, topic, compliance and secret checks to the runbook itself via imported helpers.
- The runbook tells the operator to add `KNOWLEDGE_EMBEDDING_MODEL` to the `knowledge` service in Compose; that Compose edit was not made here (no product or infra change in this plan).
- Accepting the criterion-2 deviation is the owner's call at the 09-07 review.

## Known Stubs

None.

## Threat Flags

None. Documentation and test modules only. T-09-12 (destructive steps), T-09-13 (promised rollback that does not exist) and T-09-14 (credentials and backup paths) are mitigated by tests: `down -v` and `--apply` line guards, the retention table equal to `RETIRED_KEEP`, the no-re-activation, not-rehearsed, unverified and dry-run sentences, and the email, PEM header and placeholder-password checks.

## Requirements

KDOC-02 is not marked complete here (OD-9-5, owner directive); 09-07 owns it. The dashboard half of KDOC-02 belongs to 09-06.

## Self-Check: PASSED

- FOUND: docs/knowledge-runbook.md, tests/docs/test_knowledge_runbook.py, tests/knowledge/chunking/test_model_change_hash.py
- FOUND commits 9157b27 and 9428c24; `git rev-list --count 28c869a..HEAD` = 2 at SUMMARY time
- Acceptance re-run: `git diff --stat services/` and `.planning/ROADMAP.md` empty; pytest green (372 passed)
