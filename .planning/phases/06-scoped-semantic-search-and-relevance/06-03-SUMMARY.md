---
phase: 06-scoped-semantic-search-and-relevance
plan: 03
subsystem: testing
tags: [relevance-evaluation, bm25, mrr, hit-at-k, abstain-calibration, golden-set]
status: complete

requires:
  - phase: 05-ingestion-and-chunk-store
    provides: reviewed golden query set (GoldenQuery, ExpectedDocument, ExpectedEntity, load_golden)
provides:
  - relevance judgement of a ranked chunk against a golden query (document id plus section segment, entity type plus record head)
  - first-relevant rank, hit@1/3/5, reciprocal rank and per-bucket aggregation excluding out-of-scope queries
  - BM25 keyword baseline, seeded random baseline and evaluation-only RRF fusion over the same candidate set
  - single-sourced quality bar data/golden/relevance_bar.json with strict schema, meets_bar, abstain-threshold sweep, choice, apply and write
affects: [06-08, 06-09, 06-10, phase-08-RET-06]

actuals:
  tokens: 14500
  tasks: 3
  commits: 5
plan_head_before: 9d74b5c548c2d6ed8b424c8624574688ff348ad4
plan_head_after: d816b143152e78b5321bfb321be8a3accd43bf15
commits: 5

tech-stack:
  added: []
  patterns:
    - "pure scoring core: standard library plus pydantic only, enforced by an AST import test"
    - "bar file with extra=forbid schema and a status/calibration coherence validator; calibration rewrites only threshold, calibrated_on and calibration"
    - "TDD gate sequence per task: failing test commit then feature commit"

key-files:
  created:
    - services/knowledge/evaluation/__init__.py
    - services/knowledge/evaluation/relevance.py
    - services/knowledge/evaluation/metrics.py
    - services/knowledge/evaluation/baselines.py
    - services/knowledge/evaluation/bar.py
    - data/golden/relevance_bar.json
    - tests/knowledge/relevance/__init__.py
    - tests/knowledge/relevance/test_metrics.py
    - tests/knowledge/relevance/test_baselines.py
    - tests/knowledge/relevance/test_bar.py
  modified: []

key-decisions:
  - "choose_threshold adds a 1e-9 guard before flooring so a maximum sitting on the 0.01 grid (0.29) lands strictly above it, not on it"
  - "BM25 uses the non-negative idf ln(1 + (N - df + 0.5) / (df + 0.5)) over statistics of the given candidates"
  - "Entities and RRF items are keyed by (document_id, ordinal); ties everywhere break on that key"

requirements-completed: [RET-04]

duration: 12min
completed: 2026-12-12
---

# Phase 6 Plan 03: Relevance scoring core Summary

**Hand-verified hit@k/MRR scoring of golden queries with BM25, seeded-random and evaluation-only RRF baselines, plus one committed bar file (floors 0.85/0.90/0.75, dense >= BM25) and the abstain-threshold calibration procedure that 06-08 and 06-09 only have to feed real numbers.**

## Accomplishments

- Task 1 (tracer, `b86eee2`): `is_relevant` (document id plus ` > `-segment match, or entity type plus `"Type: Name"` head followed by comma or period), `first_relevant_rank` to depth 10, `hit_at_k`, `reciprocal_rank`, `aggregate` over the four scored buckets only, the `RelevanceBar` schema with `load_relevance_bar` and `meets_bar`, and the committed `data/golden/relevance_bar.json`. Proven on para-001 and a catalog-expectation query (rank 2 and rank None) end to end against the committed bar.
- Task 2 (`1815b5f` RED, `0c339e8` GREEN): `tokenize`, `BM25` (k1 1.2, b 0.75), `random_rank` (seeded by seed and query id on a pre-sorted candidate list), `rrf_fuse` (k 60), with an AST test that nothing under `services/knowledge/search` or `services/knowledge/api` imports the evaluation package.
- Task 3 (`506d4a6` RED, `d816b14` GREEN): `ThresholdPoint`, `sweep_thresholds`, `choose_threshold`, `apply_calibration`, `write_relevance_bar`. On the research lists the chosen threshold is 0.55 with out-of-scope abstain rate 1.0 and in-scope false-abstain rate 5/36.

## Verification

- `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/relevance tests/knowledge/test_golden_set.py -q`: 51 passed (30 in `tests/knowledge/relevance`: 11 metrics, 8 baselines, 11 bar).
- Task 1 acceptance command (`load_relevance_bar` status, floors, threshold) exits 0; `git diff --stat data/golden/golden_queries_v0.yaml` prints nothing (D-36).
- test_baselines.py has 8 tests (>= 6), test_bar.py has 11 (>= 8); the committed bar file is unmodified by the test run (tests write to `tmp_path` only).
- Tracer feedback gate: the Task 1 `<verify>` carries only an automated command and passed before expansion.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] choose_threshold floor guarded against float representation**
- **Found during:** Task 3 design
- **Issue:** The contract formula `floor(max(oos_top) * 100) / 100 + 0.01` mis-floors values on the 0.01 grid (`0.29 * 100 == 28.999999999999996`), yielding a threshold equal to, not strictly above, the out-of-scope maximum, which breaks the "every out-of-scope query abstains" guarantee.
- **Fix:** `floor(max * 100 + 1e-9)` then round to 2 decimals. Identical to the contract for every research value (0.545 gives 0.55; 0.55 gives 0.56); `test_choose_threshold_is_strictly_above_an_exact_grid_maximum` pins 0.29 to 0.30.
- **Files modified:** services/knowledge/evaluation/bar.py
- **Commit:** d816b14

**2. [Test correction] Hand-computed sweep value at 0.45**
- **Found during:** Task 3 GREEN run
- **Issue:** My hand value for the in-scope false-abstain count at 0.45 was 2/36; three in-scope tops (0.325, 0.385, 0.449) fall below 0.45, so the correct value is 3/36. The implementation was right.
- **Fix:** corrected the expected value in the test, in the GREEN commit.
- **Commit:** d816b14

**Total deviations:** 2 auto-fixed (1 bug-class guard, 1 test arithmetic correction). **Impact:** none on interfaces or on the research-list results.

## Known Stubs

None. `data/golden/relevance_bar.json` is deliberately `status: uncalibrated` with the 0.55 operating point from research; 06-09 replaces `abstain_threshold`, `calibrated_on` and `calibration` from the real-model run.

## Threat Flags

None beyond the plan's threat model. T-6-10: D-36 restated in the bar notes, golden YAML untouched. T-6-11: strict `extra=forbid` schema, a test pins the floors, `apply_calibration` never writes floors. T-6-12: `BarVerdict` failures carry metric names and numbers only. T-6-SC: no installs.

## Notes for later plans

- `ruff` is not installed in `.venv`, so lint was not run on the new files; they follow the existing module style.
- Semgrep was not run in this plan (06-10 owns it).

## Self-Check: PASSED

- All ten created files exist on disk.
- Commits `b86eee2`, `1815b5f`, `0c339e8`, `506d4a6`, `d816b14` exist in `git log`.
