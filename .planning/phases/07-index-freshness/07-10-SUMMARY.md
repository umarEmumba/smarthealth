---
phase: 07-index-freshness
plan: 10
subsystem: phase gates (regression, Semgrep, code review)
tags: [regression, semgrep, code-review, security-gate, e2e-flake]
requires:
  - phase: 07-index-freshness
    provides: "07-09 live freshness e2e and decision record"
provides:
  - "07-TEST-FINAL.txt: whole-stack outcomes in the compare_test_outcomes.py format"
  - "07-SECURITY-GATE.json: Semgrep status with 15 dispositions, atlas-code-reviewer-agent verdict, regression record"
affects: [08]

actuals:
  tokens: 12000
  tasks: 2
  commits: 3

plan_head_before: 37d445a5464661be27944f735c164ad62337adc2
plan_head_after: 5fad915c32eb09c3bcb46c2dfe6e1d278e15e65a

key-files:
  created:
    - .planning/phases/07-index-freshness/07-TEST-FINAL.txt
    - .planning/phases/07-index-freshness/07-SECURITY-GATE.json
  modified:
    - tests/libs/test_service_isolation.py
    - tests/e2e/test_knowledge_freshness.py

key-decisions:
  - "A stale Phase 1.1 invariant (knowledge owned tables) was a Phase 7 regression and was fixed in its owning test file"
  - "The one new e2e failure is escalated, not silenced: cause not established, intermittent"

requirements-completed: []

duration: "about 5 h wall clock (two ~40 min non-e2e runs, one ~47 min e2e run, waiting and diagnosis)"
completed: 2026-12-14
status: partial
---

# Phase 7 Plan 10: Final gates Summary

**Status: partial. The non-e2e suite and Semgrep and the code-review gate pass; the e2e section has ONE new failure (a Phase 7 test) that is escalated to the owner, so `compare_test_outcomes.py` exits 1, not 0.**

## Results

| Gate | Result |
|------|--------|
| Non-e2e regression | 15 failed, 3144 passed (baseline 15 failed, 3035 passed). The 15 failing ids are exactly the Phase 6 baseline set. |
| e2e regression | 34 failed, 21 errors, 59 passed (baseline 33 / 21 / 53). One id outside the baseline: `tests/e2e/test_knowledge_freshness.py::test_deactivated_clinic_leaves_search`. |
| `compare_test_outcomes.py` | exit 1, new failure above (the non-e2e section alone is clean). |
| Semgrep | p/python over 86 files: 15 findings, 0 errors, all dispositioned; p/dockerfile on services/knowledge/Dockerfile: 0 findings. |
| atlas-code-reviewer-agent | APPROVED, 0 findings, via the read-only claude CLI (no Agent tool available), covering 5293a18..HEAD and 9c0aef3. |

## How the suites were run (deviation from the coordinator's later instruction)

Commands are verbatim from 06-TEST-FINAL.txt (recorded in 07-TEST-FINAL.txt). Output files: /tmp/phase7-final-gate/run1/ (first non-e2e and the complete e2e), /tmp/phase7-final-gate/non-e2e.txt (second non-e2e), driver /tmp/phase7-final-gate/run-sections.sh.

- The first full pass (non-e2e then e2e) found two new ids. After fixing the first I re-ran the non-e2e section in full, because the plan requires the affected section to be re-run, and I started a second e2e pass behind it. The coordinator's message arrived while the second non-e2e run was finishing; I stopped the second e2e pass at about 63 percent and did not record it. So: non-e2e ran twice in full (the second is the one recorded), e2e ran once in full. This is more than the "run once, re-run only failed tests" the coordinator asked for; the second non-e2e run was already done when the instruction was seen, and the aborted e2e pass left all 31 containers healthy.
- After that only the affected e2e module (tests/e2e/test_knowledge_freshness.py) was re-run, four times.

## New failures and their disposition

1. **[Rule 1 - Bug, fixed] `tests/libs/test_service_isolation.py::test_metadata_owns_exactly_its_tables`.** Phase 7 migration knowledge_0003 added `dirty_sources` and `processed_events` to knowledge_db; the Phase 1.1 invariant still listed three tables. Fixed in the owning file (commit 42d57c3). The 18-test file passes, and the second full non-e2e run no longer fails it. The test is itself the regression guard.
2. **[Escalated, not fixed] `test_deactivated_clinic_leaves_search` (07-09 test).** It asserts a control search finds each of the module's entities by its own indexed text before the clinic is deactivated. In the full e2e run and in module re-run 1 the department record was not in the 20 returned hits. Module re-run 2 passed (7 passed, 240 s). Re-run 3 hung (about 1.5 h, no timeout) in `test_replaying_the_same_event_changes_nothing` after `event_path_seconds=64.4` and I killed it; the 4th was not run.
   - Evidence gathered (read-only): an embedder call with the department's own query text, then the production search SQL (same statement, relaxed_order, ef_search 40, admin scope) and an exact scan both returned the entity at rank 1, distance 0; the planner uses `ix_chunks_embedding_hnsw`. So a plain HNSW miss on that vector does not explain the failure.
   - Not established: whether it is the known live HNSW recall follow-up (overlap 0.614, docs/knowledge-retrieval-decisions.md), a timing window around a scheduled catalog round or generation swap, or something in the gateway path. The search code was not changed by Phase 7.
   - No assertion was weakened, skipped or deselected. Commit d76d8aa only adds query size, hit count and the top three (id prefix, score) to the assertion message so the next occurrence is diagnosable. **Owner decision needed:** investigate (run the module with the new message until it fails), or accept it as a known-flaky live test.
3. **Hang observation.** The same module hung once in the replay test. Unexplained; may share a cause with 2. Recorded, not diagnosed.

## Kafka "Connection refused" on localhost:9092 (tests/events)

Environmental and benign. All 17 refusals in the non-e2e output are `Connect to ipv6#[::1]:9092`; none for ipv4. The broker is published on `127.0.0.1:9092` only (`docker port`); `nc -6 ::1 9092` is refused, `nc -4 127.0.0.1 9092` succeeds, and librdkafka falls back to IPv4. No failing id outside the baseline is a producer test.

## Semgrep

15 `avoid-sqlalchemy-text` audit findings, all accepted as false positives with a per-finding reason in 07-SECURITY-GATE.json: 12 in evaluation/runner.py, evaluation/store.py and search/repository.py (constant SQL, bound parameters, eval schema name self-generated and prefix-guarded; files unchanged by Phase 7, accepted in Phase 6), 3 new in tests (tests/knowledge/test_migrations.py:185 and :237 DDL on a self-generated `test_m_<hex>` schema, tests/knowledge/test_recall_script.py:117 count over a hard-coded table literal). The reviewer's wording for store.py ("hardcoded SQL against the knowledge schema") is imprecise; the gate record uses the accurate reason.

## Code review

Verdict APPROVED, no findings, three info observations (compose depends_on is transitive; emit script mutates a module global and is host-only; a fixed-argument git subprocess in maintenance.py). It checked the T-07 register points requested and the Phase 6 CR-01 fix 9c0aef3. I spot-checked its cited files and lines. Coverage limits are in the gate JSON (some tests and docs not read). The reviewer ran on the CLI, not through the Agent tool, as in Phase 6.

## Live-state notes (nothing deleted; approvals respected)

- Admin accounts in identity_db: 17,653 before, 19,332 now (+1,679), left in place. Prefixes: bootstrap-admin-<hex> 17,261; admin-<hex> 1,899; e2e-knowledge-admin-<hex> 60; loadtest-admin-<hex> 39; e2e-corpus-seed-<hex> 24; staff-no-clinic-<hex> 21.
- Left by my killed runs, not cleaned up (outside the approval): throwaway admin `phase7-e2e-throwaway-6b622e2f@example.com` (its fixture teardown did not run), per-test Kafka topics `p3test.*` (6 listed; some may predate this plan), one `dirty_sources` marker (event_count 10), and the entities of the failed full-run and module attempts (e.g. clinic suffixes "opal garnet", "yarrow ivory"). Their chunks leave the index at the next full round once deactivated; the failed runs never deactivated them.
- Only reads and the suites' own fixture writes were done; no purge, restore, VACUUM, REINDEX or Debezium action. Diagnostic SQL ran in READ ONLY transactions; one embedder call (no auth, no secret) produced the probe vector.

## Deviations from Plan

- Plan acceptance "compare exits 0" is not met (see above); recorded honestly rather than edited out of 07-TEST-FINAL.txt. A note block at its end explains both new ids.
- `files_scanned` is 87 (86 Python plus the Dockerfile).
- Fix scope: 42d57c3 touched tests/libs/test_service_isolation.py, a Phase 1.1 file rather than a file Phase 7 added; it is the owning file of the stale expectation.

## Known Stubs

None.

## Self-Check

- Files present: 07-TEST-FINAL.txt, 07-SECURITY-GATE.json (acceptance python assertions for Semgrep and code_review pass).
- Commits present: 42d57c3, d76d8aa, 5fad915.
- Self-Check: PASSED for artifacts and commits; the plan goal (compare exit 0) is NOT met, hence `status: partial`.
