---
phase: 06-scoped-semantic-search-and-relevance
plan: 08
subsystem: testing
tags: [relevance-evaluation, eval-store, golden-set, bm25, rrf, hnsw, cli, broken-embedder-controls]
status: complete

requires:
  - phase: 06-scoped-semantic-search-and-relevance
    provides: "06-03 scoring core and bar, 06-05 scoped_search with exact mode and allow_fallback, 06-01 SearchService and scope"
provides:
  - "eval_store: an isolated eval_<hex> schema copied from the live store (13 manifest documents plus the two corpus clinics' catalog chunks, embeddings included), dropped afterwards"
  - "run_evaluation: 43 golden queries through the production SearchService with BM25, seeded random, evaluation-only RRF and exact baselines, ANN-vs-exact overlap, abstain block and optional live diagnostic"
  - "hash and constant embedder controls that fail the committed bar"
  - "python -m services.knowledge.evaluate with a one-line JSON contract and exit codes 0/1/2/3"
  - "data/golden shipped in the knowledge image (OD-3, used by 06-09)"
affects: [06-09, 06-10, phase-08-RET-06]

actuals:
  tokens: 15900
  tasks: 3
  commits: 3
plan_head_before: e0dfa1dd05c387c5570a491b63201023949617c0
plan_head_after: a362643b57dc266251f7b3d311b5381c23b61497
commits: 3

tech-stack:
  added: []
  patterns:
    - "eval schema with search_path eval_x,public so the production SQL resolves unqualified table names to the copy; every write names the generated schema, every read of live data names public"
    - "CLI: logs forced to stderr (stdlib handler, structlog factory, redirect_stdout), stdout carries one line; run raises, main maps to exit codes"
    - "controls replace both stored chunk vectors and query vectors with the same broken function"

key-files:
  created:
    - services/knowledge/evaluation/store.py
    - services/knowledge/evaluation/runner.py
    - services/knowledge/evaluate.py
    - tests/knowledge/relevance/conftest.py
    - tests/knowledge/relevance/test_broken_embedders.py
    - tests/knowledge/relevance/test_evaluate_cli.py
  modified:
    - services/knowledge/Dockerfile
    - tests/knowledge/test_worker_config.py

key-decisions:
  - "run_evaluation gained two optional keywords beyond the plan signature, model_revision (default 'control') and corpus_root, so the header contract is filled without a second pass and the manifest pin has a source"
  - "The manifest pin is the SHA-256 of data/corpus/manifest.json, the same instrument tests/knowledge/test_golden_set.py uses"
  - "check_golden_pin is also called by the CLI before the embedder health call and before the store is built, so a pin mismatch costs nothing"
  - "SearchUnavailable('embedder') maps to exit 3 (SearchService converts EmbedderUnavailable and contract errors), SearchUnavailable('database') to exit 2"

patterns-established:
  - "relevance tests fail, never skip, when the live corpus is missing (live_eval_store fixture calls pytest.fail with the ingest instruction)"

requirements-completed: [RET-04]

duration: ~75min (interrupted once by an API rate limit)
completed: 2026-12-12
---

# Phase 6 Plan 08: Evaluation harness on a clean eval store Summary

**The 43 golden queries are scored through the production SearchService on an isolated copy of the corpus (244 document chunks plus 18 catalog chunks of the two corpus clinics), side by side with BM25, seeded random, RRF and exact baselines; a hash embedder and a constant embedder both fail the committed bar; the whole thing runs as `python -m services.knowledge.evaluate` with a one-line JSON contract.**

## Accomplishments

- Task 1 (tracer, `ab99c18`): `evaluation/store.py` (read-only preconditions on `public`, `CREATE SCHEMA eval_<12 hex>`, `create_all(checkfirst=False)` on a `search_path=eval_x,public` engine, one-transaction copy with `max_parallel_maintenance_workers=0`, `DROP SCHEMA ... CASCADE` in `finally`, `replace_embeddings` refusing non-`eval_` schemas) and `evaluation/runner.py` (`principal_for`, `candidates_for`, `CachingEmbedder`, `HashEmbedder`, `ConstantEmbedder`, `GoldenPinMismatch`, `run_evaluation`). Proven: snapshots of `public.chunks/generations/documents` (count, sum of `hashtext(id)`, max xmin) are identical before and after, the eval store holds all 13 manifest documents and catalog chunks only for the two corpus clinics, the schema no longer exists afterwards, 43 queries are scored with n == 36 in the aggregate. The tracer's `<verify>` is automated-only and passed before expansion.
- Task 2 (`5e2bbe8`): behavior tests. Hash and constant controls fail with at least two floor failures; bm25, random, rrf and exact each aggregate over the same 36 queries; the abstain block lists the 7 out-of-scope top-1 scores with the 0.30..0.60 sweep and a proposed threshold; the report holds no golden query text; a wrong manifest pin raises `GoldenPinMismatch` with zero embed calls; the random baseline is identical across runs. The runner already implemented all of this in Task 1's commit (the Task 1 and 2 implementation was written as one module), so Task 2's commit carries the tests only.
- Task 3 (`a362643`): `evaluate.py` (`parse_args`, `format_report`, `run`, `main`), the `COPY data/golden ./data/golden` Dockerfile line directly after the corpus copy, the extended Dockerfile test and `test_evaluate_cli.py`.

## Numbers (hash and constant controls on the clean store, for the record)

| control | dense hit@3 | dense hit@5 | dense MRR | BM25 MRR | verdict |
|---------|-------------|-------------|-----------|----------|---------|
| hash | 0.1667 | 0.3333 | 0.1519 | 0.7529 | failed, 3 floors plus both relative bars |
| constant | 0.0 | 0.0278 | 0.0418 | 0.7529 | failed, 3 floors plus both relative bars |

BM25 on the same candidate set reaches hit@3 0.75, hit@5 0.8611, MRR 0.7529, which already shows the keyword baseline sits near the floors; the real-model run in 06-09 decides the verdict for the actual embedder. ANN-vs-exact overlap on the 262-row eval store was reported as 1.0. **Correction (06-REVIEW CR-01):** that 1.0 was vacuous. The runner ran the exact and "ann" searches in one transaction, and the exact path's transaction-local `enable_indexscan=off` stayed in force, so the "ann" statement was an exact scan and the overlap was 1.0 by construction (the explanation given here, a planner sequential scan, was not the cause; the planner at this size picks the `generation_id` index plus a sort). Fixed: each mode now runs in its own transaction and the ann leg is forced onto HNSW; see `docs/knowledge-retrieval-decisions.md` section 3 for the corrected numbers.

## Verification

- `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/relevance -q`: 38 passed (30 from 06-03 plus 8 in `test_broken_embedders.py`).
- `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/relevance/test_evaluate_cli.py tests/knowledge/test_worker_config.py tests/libs/test_dependency_extras.py -q`: 58 passed.
- Acceptance: `grep -c "COPY data/golden ./data/golden" services/knowledge/Dockerfile` prints 1; the `--embedder hash --format json | tail -n 1` assertion exits 0; `--embedder constant` exits 1; after every run `select count(*) from pg_namespace where nspname like 'eval_%'` in knowledge_db prints 0.
- Not run: Semgrep (06-10 owns it), ruff and mypy (not installed in the project venv), the image build (06-09 rebuilds the knowledge image and runs the real-model gate).

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] `run_evaluation` needs a manifest source and a revision channel the plan signature lacked**
- **Found during:** Task 1 design
- **Issue:** the plan's signature has no manifest, yet the pin (D-36) must be checked inside `run_evaluation`, and the report header needs `model_revision`, which only the CLI knows.
- **Fix:** two optional keywords, `corpus_root: Path | None = None` (default `settings.corpus_root`, hash of `manifest.json`) and `model_revision: str = "control"`. Positional and required arguments are exactly the plan's.
- **Commit:** ab99c18

**2. [Plan wording] Task 1 and Task 2 implementation landed in one commit**
- `run_evaluation` was written complete (baselines, diagnostics, abstain, live diagnostic) in Task 1's commit because the report contract is one function; Task 2's commit adds only the behavior tests. No behavior is missing from either task.

**3. [Rule 2 - Robustness] stdout hygiene in the CLI**
- The search service logs through structlog's `PrintLogger` (stdout) and `configure_logging` binds the stdlib root handler to stdout at import time. Redirecting `sys.stdout` alone would not reach them, so `main` also moves the root handler and the structlog factory to stderr before running. Verified: stdout of a `--format json` run is exactly one line; the search log lines appear on stderr.

**Total deviations:** 3, none changing an interface in the plan's Artifacts table.

## Known Stubs

None.

## Threat Flags

None beyond the plan's threat model. T-6-30 mitigated and proven (snapshot test, explicit `public.` reads, explicit schema writes, prefix guard in `replace_embeddings`); T-6-31 (no query text in the report, stdout or stderr, tested for the report and the subprocess run); T-6-32 (schema dropped in `finally`, acceptance count 0); T-6-33 (the only interpolated identifier is `eval_` plus hex; column lists come from the ORM metadata); T-6-34 (`GoldenPinMismatch` before any embed call, tested with a call counter); T-6-SC (no installs).

## Notes for later plans

- 06-09: rebuild the knowledge image (it now carries `data/golden`), then run `python -m services.knowledge.evaluate --format json --live-diagnostic` inside the container. Exit 3 means the embedder container is unreachable or answers with another model; exit 2 means the live store lacks the corpus or the golden pin moved.
- The report's `abstain.proposed` and `abstain.sweep` are the inputs for `apply_calibration` in 06-09; this plan never writes `relevance_bar.json`.
- A crashed run can leave an `eval_*` schema behind (the `finally` cannot run on SIGKILL); `DROP SCHEMA eval_xxx CASCADE` is safe to do by hand.
- The eval store is about 262 rows, so the graph is close to exact there; do not read the overlap of 1.0 as evidence about HNSW recall on the live store. (Correction, CR-01: the 1.0 originally reported was also an artefact of running both searches in one transaction; fixed, see the decision record.)

## Self-Check: PASSED

- Created files exist: store.py, runner.py, evaluate.py, relevance/conftest.py, test_broken_embedders.py, test_evaluate_cli.py.
- Commits `ab99c18`, `5e2bbe8`, `a362643` exist in `git log`.
