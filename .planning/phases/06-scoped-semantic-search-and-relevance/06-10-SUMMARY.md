---
phase: 06-scoped-semantic-search-and-relevance
plan: 10
subsystem: testing
tags: [regression-gate, semgrep, code-review, hipaa, security-gate, structlog, test-isolation]
status: complete

requires:
  - phase: 06-scoped-semantic-search-and-relevance
    provides: "06-04 scope matrix and 06-09 real-model gate, calibration and decision record"
  - phase: 05-corpus-and-ingestion
    provides: "05-TEST-FINAL.txt baseline and the 05-SECURITY-GATE.json record shape"
provides:
  - "06-TEST-FINAL.txt: both suites recorded in the compare format, no new failure against the Phase 5 baseline"
  - "06-SECURITY-GATE.json: Semgrep status and the atlas-code-reviewer-agent verdict (APPROVED, no findings)"
  - "test-isolation fix so in-process evaluate.main() tests cannot break later structlog users"
affects: [phase-07, phase-08-RET-06, phase-09-KDOC-01]

actuals:
  tokens: 2500
  tasks: 2
  commits: 2
plan_head_before: 267ded98a5143998857663cfa9bbe848bc887c71
plan_head_after: 4a887504278e1f7c76a8dfdfce41135169f30b84
commits: 2

tech-stack:
  added: []
  patterns:
    - "tests that call a CLI main() in-process which reconfigures global logging restore structlog and logger levels per test"

key-files:
  created:
    - .planning/phases/06-scoped-semantic-search-and-relevance/06-TEST-FINAL.txt
    - .planning/phases/06-scoped-semantic-search-and-relevance/06-SECURITY-GATE.json
  modified:
    - tests/knowledge/relevance/test_evaluate_cli.py

key-decisions:
  - "The 12 Semgrep avoid-sqlalchemy-text findings are accepted false positives: constant SQL with bound parameters, the only interpolated identifier is the uuid-derived eval_ schema name"
  - "The structlog pollution was fixed in the test (restore fixture), not in evaluate.py, because repointing logging at stderr is correct for the real CLI process"

requirements-completed: [RET-01, RET-02, RET-03, RET-04, RET-05, RET-07]

duration: ~5h wall clock (about 4h of it waiting on three full-suite runs)
completed: 2026-12-13
---

# Phase 6 Plan 10: Regression, Semgrep and code-review gate Summary

**Phase 6 closes with the whole stack no worse than the Phase 5 baseline (non-e2e 15 failed and 3035 passed against 2748 passed before, e2e identical), Semgrep recorded, and the atlas-code-reviewer-agent verdict APPROVED with no findings.**

## Accomplishments

- **Regression (Task 1, tracer):** the two section commands of 05-TEST-FINAL.txt were run verbatim (A29). Final recorded outcome: non-e2e `15 failed, 3035 passed, 13 skipped, 108 deselected` (the 15 failures are the same ids as the baseline), e2e `33 failed, 53 passed, 5 deselected, 21 errors` with ids identical to the baseline. `scripts/compare_test_outcomes.py` exits 0 ("no new failures"). Passed count is above the baseline 2748.
- **Semgrep (Task 1):** semgrep 1.178.0, `--config p/python --metrics=off` over 55 Python files (services/knowledge, libs/body_limit.py, services/embedder/app.py, the Phase 6 tests): 12 findings, 0 errors, all `avoid-sqlalchemy-text` (evaluation/runner.py:90, evaluation/store.py x10, search/repository.py:65). `p/dockerfile` over services/knowledge/Dockerfile: 0 findings. Status recorded as "Findings recorded"; each finding has the disposition "accepted: false positive" with the reason in the JSON: the SQL text is constant, every request-derived value is a bound parameter, and the single interpolated identifier is the schema name built as `eval_<uuid4 hex>` and guarded by the `eval_` prefix check.
- **Code review (Task 2):** atlas-code-reviewer-agent, run through the read-only CLI fallback (`claude -p --agent atlas-code-reviewer-agent`, Read plus read-only git/grep/cat/ls/wc, Write and Edit disallowed) because this executor had no Agent tool. Verdict APPROVED, 45 files reviewed, 0 findings of any severity. It checked the T-6 register: scope derived only from the verified token before any embed or SQL, fail-closed on a malformed clinic claim, active-generation join, bound parameters only, no query text in logs, spans, metrics, error bodies or the report (canary), 8 KiB body cap, k and query bounds, evaluation confined to a throwaway `eval_` schema with cleanup on failure, langchain-core extra out of every image and the API process, non-root image. The review ran over the tree at 267ded9, before the test-only fix below; that fix touches no production file.

## Task Commits

1. Fix of a Phase 6 test-isolation regression found by Task 1 (`0051c8d`).
2. Task 1 and Task 2 artifacts, 06-TEST-FINAL.txt and 06-SECURITY-GATE.json (`4a88750`).

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug, test-only] In-process `evaluate.main()` tests broke every later structlog user in the session**
- **Found during:** Task 1, first full non-e2e run (194 failed, 340 errors, 519 ids not in the baseline)
- **Issue:** `evaluate.main()` calls `structlog.configure(logger_factory=PrintLoggerFactory(file=sys.stderr))`. Called in-process by tests in `tests/knowledge/relevance/test_evaluate_cli.py`, it left structlog writing to pytest's per-test capture file, which is closed afterwards, so every later test that logs through structlog failed with `ValueError: I/O operation on closed file` (the first collateral failures are in `tests/knowledge/test_catalog_client.py`). Reproduced: that file alone passes (21), after `tests/knowledge/relevance` it fails (18), after `tests/knowledge/search` it passes.
- **Fix:** an autouse fixture in the test file restores the structlog config and the httpx/httpcore log levels after each test, plus a guard test asserting the configured factory is not bound to a closed stream. The guard fails with the fixture disabled and passes with it. `evaluate.py` is unchanged because repointing logging at stderr is correct for the real CLI process.
- **Files modified:** tests/knowledge/relevance/test_evaluate_cli.py
- **Commit:** 0051c8d
- **Verification:** the non-e2e section was re-run in full after the fix: 15 failed, 3035 passed, no "closed file" errors, compare exit 0.

**2. [Rule 3 - Blocking, scratchpad only] A shell word-splitting slip in the first Semgrep invocation (zsh did not split a variable) produced "Invalid scanning root"; rerun with explicit paths.** No repository effect.

**Total deviations:** 2 (one test-only fix, one tooling slip). No production file changed in this plan.

## Verification

- `.venv/bin/python scripts/compare_test_outcomes.py .planning/phases/05-corpus-and-ingestion/05-TEST-FINAL.txt .planning/phases/06-scoped-semantic-search-and-relevance/06-TEST-FINAL.txt`: "no new failures", exit 0.
- The plan's Task 1 and Task 2 JSON assertions on 06-SECURITY-GATE.json both print ok (semgrep status "Findings recorded", verdict APPROVED, no unfixed high or critical).
- 06-TEST-FINAL.txt contains the "# section non-e2e:", "SUMMARY non-e2e:", "# section e2e:" and "SUMMARY e2e:" lines.

## Notes for the owner

- The pre-existing baseline failures (15 non-e2e, 33 failed and 21 errors in e2e, mostly trace, Kafka heartbeat, Grafana and k6 tests against an environment where Jaeger and connect-init are not running) are unchanged and not Phase 6 regressions; they stay out of scope. Jaeger exited with 137 two days ago and connect-init exited 1 five days ago; I did not tie specific e2e failures to them.
- The 06-09 open item stands: the knowledge image was refreshed by overlay, not a clean `docker compose build`.
- The code review ran through a CLI fallback, not the Agent tool, as in Phase 5.

## Known Stubs

None.

## Threat Flags

None. T-6-39 (review gate passed, no findings), T-6-40 (both sections recorded verbatim, compare exits 0), T-6-41 (Semgrep p/python and p/dockerfile recorded), T-6-SC (no installs).

## Self-Check: PASSED

- Created files exist: 06-TEST-FINAL.txt, 06-SECURITY-GATE.json.
- Commits `0051c8d` and `4a88750` exist in `git log`.
