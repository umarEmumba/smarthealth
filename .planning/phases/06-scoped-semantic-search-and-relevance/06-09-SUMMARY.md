---
phase: 06-scoped-semantic-search-and-relevance
plan: 09
subsystem: testing
tags: [relevance-evaluation, real-model-gate, abstain-calibration, hnsw, decision-record, ret-09]
status: complete

requires:
  - phase: 06-scoped-semantic-search-and-relevance
    provides: "06-08 evaluation CLI and clean eval store, 06-03 bar and calibration helpers, 06-05 scoped_search, 06-07 retriever adapter"
provides:
  - "non-skippable pytest that runs the evaluation CLI inside the knowledge container with the real embedder (OD-3)"
  - "abstain threshold calibrated on the real model (0.55) and pinned to model, revision, golden version, manifest and the code default"
  - "docs/knowledge-retrieval-decisions.md with the RET-09 decision and every Phase 6 decision with measured numbers"
affects: [06-10, phase-08-RET-06, phase-09-KDOC-01]

actuals:
  tokens: 21000
  tasks: 3
  commits: 3
plan_head_before: b114b867ffe49444d88eac2ee66148c1f4ce19ea
plan_head_after: 9918a678ad23cc7cf0ce0dd51355479ff85d6055
commits: 3

tech-stack:
  added: []
  patterns:
    - "gate test shells `docker compose exec -T knowledge`, fails (never skips) on a missing stack or a stale image via bar_sha256"
    - "calibration is a recorded operating point; pure pin tests fail when model, manifest, golden version or code default drift"

key-files:
  created:
    - tests/knowledge/relevance/test_real_model_bar.py
    - tests/knowledge/relevance/test_bar_pins.py
    - docs/knowledge-retrieval-decisions.md
  modified:
    - data/golden/relevance_bar.json
    - services/knowledge/config.py
    - tests/knowledge/relevance/test_bar.py

key-decisions:
  - "RET-09 hybrid: recommendation stays defer, but the measured RRF gain (MRR +0.054, hit@3 +0.083) is larger than the research preview, so the decision is flagged for the owner"
  - "Calibrated abstain threshold is 0.55 (unchanged from the research default): 7 of 7 out-of-scope below it, 8 of 36 in-scope (0.2222) also below it"
  - "CORRECTED (06-REVIEW CR-01): the live diagnostic's overlap 1.0 was invalid (exact and ann ran in one transaction with index scans off). The corrected diagnostic reproduces recall loss on the live store: overlap@10 mean about 0.45 with the ann leg forced onto HNSW, 1 short result; see the decision record"

patterns-established:
  - "knowledge image refreshed by overlaying the working tree onto the existing image when the in-container pip install cannot complete"

requirements-completed: [RET-04]

duration: ~3h wall clock (about 1h of it lost to four failed image builds and one network interruption)
completed: 2026-12-13
---

# Phase 6 Plan 09: Real-model gate, calibration and decision record Summary

**The real MiniLM model, served by the real embedder container, clears the committed bar from inside the knowledge container (dense hit@3 0.8889, hit@5 0.9722, MRR 0.8003 against floors 0.85, 0.90, 0.75), the abstain threshold is calibrated and pinned at 0.55, and the Phase 6 decisions are on record with the measured numbers.**

## Accomplishments

- Task 1 (tracer, `72b2ce4`): `test_real_model_bar.py` runs `docker compose -f infra/docker-compose.yml exec -T knowledge python -m services.knowledge.evaluate --format json --live-diagnostic` with no marker and no bypass. It fails with an instruction when docker or the container is missing, when stdout is not exactly one JSON line, when the CLI exits 2 or 3, and when the report's `bar_sha256` differs from the working-tree bar file ("rebuild the knowledge image"). Tests: floors read from `load_relevance_bar()`, dense above BM25 and strictly above random, ANN-vs-exact overlap (A27), model identity and golden pin, no golden query text in stdout or stderr. The tracer's `<verify>` is automated-only and passed (44 passed with the two compose no-port tests) before expansion.
- Task 2 (`5a5c1d3`): `apply_calibration` and `write_relevance_bar` applied from the run: status `calibrated`, `calibrated_on` {model `sentence-transformers/all-MiniLM-L6-v2`, revision `d13954661f83248295ba75c1ed411eef3b7b936e`, golden version 0, manifest SHA-256 `4aa963b9...8864`}, `calibration` {oos_abstain_rate 1.0, in_scope_false_abstain_rate 0.2222, 7 and 36}. Floors unchanged, golden set untouched, `abstain_threshold` default in `config.py` equals the bar (0.55). `test_bar_pins.py` (four pure tests) and `test_out_of_scope_falls_below_the_calibrated_threshold` added. The container was refreshed with the new bar and the gate re-run green.
- Task 3 (`9918a67`): `docs/knowledge-retrieval-decisions.md`, 11 sections, numbers sourced to the run, the research preview or a plan summary; no golden query text.

## Real-model run (2026-12-13, clean eval store of 244 document and 18 catalog chunks, 36 scored queries)

| Ranker | hit@1 | hit@3 | hit@5 | MRR |
|--------|-------|-------|-------|-----|
| dense (= exact) | 0.6667 | 0.8889 | 0.9722 | 0.8003 |
| BM25 | 0.6944 | 0.7500 | 0.8611 | 0.7529 |
| RRF | 0.7500 | 0.9722 | 1.0000 | 0.8542 |
| random | 0.1389 | 0.1944 | 0.2778 | 0.1944 |

Bar passed (exit 0). The ANN-vs-exact figures first recorded here (eval store 1.0 and 1.0, live diagnostic overlap@10 mean 1.0, 0 short results, 0 fallbacks) are **invalid** (06-REVIEW CR-01: the ann leg ran with index scans off, so it was an exact scan). After the fix, 2026-12-13: eval store 1.0 and 1.0 with the ann leg on HNSW (262 chunks, weak guard); live diagnostic overlap@10 mean 0.4465 to 0.4488 across three runs with the ann leg forced onto HNSW, 1 short result, 1 fallback needed (0.9465 when the planner chose the plan, single run). The relevance metrics (hit@k, MRR, verdict) do not depend on this diagnostic and are unchanged.

## Verification

- `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/relevance -q`: 60 passed (stack up).
- `pytest tests/knowledge/test_worker_config.py tests/libs/test_dependency_extras.py tests/embedder/test_compose_limits.py tests/knowledge/test_compose_knowledge.py`: 85 passed.
- Task 2 acceptance (`status == calibrated` and code default equals bar) exits 0; `git diff` of `data/golden/golden_queries_v0.yaml` and `infra/docker-compose.yml` is empty; no `eval_*` schema remains in `knowledge_db`.
- Task 3 required-term check prints ok; no golden query string occurs in the document.
- Not run: Semgrep (06-10 owns it), ruff and mypy (not installed in the project venv).

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] `docker compose build knowledge` could not complete, so the image was refreshed by overlay**
- **Found during:** Task 1
- **Issue:** four consecutive builds failed inside `pip install ".[knowledge]"` because of Docker network trouble: one download was cut to an empty body (the reported hash `e3b0c442...` is the SHA-256 of zero bytes, i.e. a truncated download, not a tampered package), two runs lost DNS or got no version list, one got a truncated PyPI index response. Later probes showed about 50 KB/s with long stalls. No package was substituted or added.
- **Fix:** a throwaway Dockerfile in the scratchpad (`FROM` the existing images, `COPY libs`, `services/knowledge`, `data/corpus`, `data/golden`) was built over the existing `smarthealth-knowledge` and `smarthealth-knowledge-worker` images one at a time (A28), and `docker compose up -d --no-build knowledge knowledge-worker` recreated the containers. The knowledge extra in `pyproject.toml` has not changed since the base image was built (last change 05-03, the 06-02 change adds only the separate `retriever` extra, installed in no image), so the dependency set equals a clean rebuild. The stale-image guard is still real: the gate compares the bar file hash. A genuine clean rebuild of the Dockerfile was therefore not exercised in this plan; the owner may want to run `docker compose build knowledge knowledge-worker` once the network is stable.
- **Files modified:** none in the repository.

**2. [Rule 1 - Bug, test-only] 06-03 and 06-08 tests assumed the committed bar stays uncalibrated**
- **Found during:** Task 2
- **Issue:** `test_committed_bar_file_validates_and_pins_the_floors` asserted `status == "uncalibrated"`, and `test_schema_rejects_calibrated_without_calibration_record` set the status on the (now calibrated) committed file and expected a failure.
- **Fix:** the first now asserts `calibrated`; the second also nulls `calibrated_on` and `calibration` before expecting the validation error. `tests/knowledge/relevance/test_bar.py` was not in the plan's file list.
- **Commit:** 5a5c1d3

**3. [Plan wording] `relevance_bar.json` notes and the `config.py` comment updated**
- The note said 06-09 "replaces" the calibration and the comment said 06-09 "recalibrates"; both now describe the done state. Floors untouched.

**Total deviations:** 3, none changing an interface in the plan's Artifacts table.

## Findings for the owner (no autonomous action taken)

- **RET-09:** the run contradicts the preview's size of the RRF gain (see the decision record, section 2). Recommendation remains "defer" because dense already clears the bar and paraphrase hit@1 regresses (0.8333 to 0.5833), but the decision is explicitly marked for the owner.
- **Live recall:** the original claim, no ANN recall loss on 43 queries, was wrong: the diagnostic never exercised HNSW (06-REVIEW CR-01, fixed). The corrected diagnostic reproduces the research preview's loss on the live store (overlap@10 mean about 0.45 with the ann leg forced onto HNSW; 1 short result), so the research finding stands. Which production statements the planner sends through the index is still not recorded. The shipped default stays `KNOWLEDGE_SEARCH_MODE=ann`; the decision record tells operators to use `exact` when exact recall matters.
- **Abstain:** the 0.55 operating point costs 8 of 36 in-scope queries; it is fitted on the same 43 queries.

## Known Stubs

None.

## Threat Flags

None beyond the plan's threat model. T-6-35 (stale image detected by `bar_sha256`, message names the rebuild), T-6-36 (both rates and the overfit caveat recorded in the bar notes and the decision record), T-6-37 (no marker, no bypass, `pytest.fail`), T-6-38 (`docker compose exec`, compose no-port tests green, compose file untouched), T-6-SC (no installs, no package substituted after the build failures).

## Self-Check: PASSED

- Created files exist: test_real_model_bar.py, test_bar_pins.py, docs/knowledge-retrieval-decisions.md.
- Commits `72b2ce4`, `5a5c1d3`, `9918a67` exist in `git log`.
