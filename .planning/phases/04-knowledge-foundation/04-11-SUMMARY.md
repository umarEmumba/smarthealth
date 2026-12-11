---
phase: 04-knowledge-foundation
plan: 11
subsystem: knowledge
tags: [embedder, benchmark, d-07, d-08, minilm, regression-gate, semgrep, code-review, knw-03, knw-05]
status: complete
requires:
  - phase: 04-knowledge-foundation
    provides: 04-05 embedder image and build args; 04-09 embedder on the live stack and 04-TOPOLOGY.json; 04-01 baselines and compare_test_outcomes.py
provides:
  - benchmark harness (host orchestrator, in-container worker, hand-written sanity set) with unit tests
  - 04-EMBEDDER-BENCH.json (measured, confirmed with the owner decision "accept")
  - the embedder running all-MiniLM-L6-v2 on the live stack (pinned revision, Compose build args)
  - 04-DOCKER-STATS-AFTER.json and the realized D-08 reading
  - 04-TEST-FINAL.txt (no new failure in either section against 04-TEST-BASELINE.txt)
  - PROJECT.md Key Decisions rows for Phase 4
  - 04-SECURITY-GATE.json (Semgrep Passed, atlas-code-reviewer-agent APPROVED)
affects: [05-ingestion, phase-close]
actuals:
  tokens: 23100
  tasks: 4
  commits: 5
plan_head_before: c757ac13ba49352306b8acaaa7da14056f0aeb34
plan_head_after: 4c69eba9d7383812b4a021e91a4ecd93a198606f
tech-stack:
  added: []
  patterns: [tracer-first measurement with a provisional record confirmed by an owner checkpoint, amended D-07 rule coded before any number was read, per-run contention flag, regression gate by test id against a recorded baseline]
key-files:
  created:
    - scripts/embedder_bench.py
    - scripts/embedder_bench_worker.py
    - scripts/embedder_sanity_set.json
    - tests/embedder/test_bench.py
    - .planning/phases/04-knowledge-foundation/04-EMBEDDER-BENCH.json
    - .planning/phases/04-knowledge-foundation/04-DOCKER-STATS-AFTER.json
    - .planning/phases/04-knowledge-foundation/04-TEST-FINAL.txt
    - .planning/phases/04-knowledge-foundation/04-SECURITY-GATE.json
  modified:
    - infra/docker-compose.yml
    - .planning/PROJECT.md
key-decisions:
  - "Embedder model switched to all-MiniLM-L6-v2 (owner answer accept = computed D-07 outcome switch-minilm, not an override); Phase 5 caps chunks near 200 tokens"
  - "Topology stays separate-container (04-TOPOLOGY.json); realized memory 61.16 percent against the 72.9 percent projection, informational only"
requirements-completed: [KNW-03, KNW-05]
duration: "about 5 hours wall time, most of it two long regression runs and one aborted attempt"
completed: 2026-12-08
---

# Phase 4 Plan 11: Embedder benchmark, model decision, regression gate and security gate Summary

**Measured both embedding models at the container's real limits, applied the amended D-07 rule (switch to all-MiniLM-L6-v2, confirmed by the owner), proved no new test failure in either section against the baseline, and closed the phase through Semgrep and an APPROVED code-review gate.**

## Benchmark (04-EMBEDDER-BENCH.json, status confirmed)

Each run was a fresh container: `--network none --memory 768m --memory-swap 768m --cpus 2`, 2 threads, batch 8, 128 chunks of mean 244.98 tokens (range 240 to 260), 200 warm single-query embeds. Three runs per model, medians. The embedder was the only container stopped during the runs (D-09) and was healthy again afterwards.

| Measure | bge-small-en-v1.5 (int8) | all-MiniLM-L6-v2 (fp32) | D-07 threshold |
|---|---|---|---|
| Peak RSS median (MiB) | 298.59 | 346.49 | at most 600 |
| cgroup memory.peak median (MiB) | 295.50 | 361.39 | informational |
| Throughput median (chunks/s) | **14.80** | 25.54 | at least 15 |
| Query p50 median (ms) | 7.67 | 2.51 | n/a |
| Query p95 median (ms) | 12.49 | 3.78 | at most 50 |
| Dim and norm | 384, unit | 384, unit | 384, unit |
| Offline start (selfcheck and runs under `--network none`) | pass | pass | required |
| Sanity hit@1, with / without instruction (of 20) | 17 / 17 | 18 / 18 | bge no more than 1 below MiniLM |
| Load plus warm-up (s) | 0.38 | 0.38 | n/a |

Per-run throughput (chunks/s) and other-container CPU just before each run: bge 14.52 (119.18 percent, contended), 14.98 (33.28), 14.80 (56.37); MiniLM 25.88 (52.67), 25.54 (102.14, contended), 21.15 (38.62). Contended runs: 1 of 3 for each model, both only just over the 100 percent line. bge-small's two uncontended runs (14.98 and 14.80) are also under 15, so contention does not explain the miss.

### Threshold verdicts (value, limit, relative miss)

- **bge-small:** fails throughput only (14.80 against 15, relative miss 0.0133, 1.3 percent). Passes peak RSS 298.6 of 600, p95 12.49 of 50, dim and norm, offline start, and hit@1 (17 against a floor of 17).
- **MiniLM:** passes every threshold (no failures, summed miss 0).
- **d07_outcome: switch-minilm. better_measured: minilm.** Workload threshold (Phase 5 inputs recorded for correction): 600 chunks in 180 s is 3.3333 chunks/s; both models clear it.
- Rule line recorded in the JSON: "rule: D-07 as amended by owner decision 3 (2026-12-07)".

### MiniLM build record

`minilm_build`: ok true, no retry. The plan's MODEL_FILES list (config.json, model.onnx, special_tokens_map.json, tokenizer.json, tokenizer_config.json) matched the pinned revision d13954661f83248295ba75c1ed411eef3b7b936e, as a read-only Hub listing confirmed beforehand. The image passed the selfcheck under `--network none`.

## Owner decision (Task 2)

Answer **accept** (equivalent to switch-minilm; equals the computed outcome, not an override), recorded in 04-EMBEDDER-BENCH.json with `status: confirmed` and decided_at 2026-12-08T06:55:16+00:00. Numbers it rests on: the table above. Cost accepted: a 256-token window, so Phase 5 caps chunks near 200 tokens. Reversible until Phase 5 stores vectors (both models are 384-dim); revert by deleting the four build args on the embedder service. Under accept there are no `gaps`.

## Task 3: switch applied

Compose `embedder.build.args` now pin MiniLM (comment cites D-07 and the numbers). Only the embedder was rebuilt and recreated. In-container selfcheck exit 0 with model sentence-transformers/all-MiniLM-L6-v2, revision d13954661f83, dim 384. The default-CMD probe (`docker run --network none --memory 768m --memory-swap 768m --cpus 2`, then `docker exec ... selfcheck --probe`) exited 0 (200 on /health and a 384-float vector); the probe container was stopped by name and is gone. Idle memory 220 MiB of 768 MiB, OOMKilled false, RestartCount 0.

## D-08 memory totals (informational; the topology is not re-decided)

| Reading | Containers | Bytes | Percent of VM (8,217,665,536) |
|---|---|---|---|
| Before new containers (04-01) | 28 | 5,754,511,689 | 70.03 |
| Pre-add idle (04-D08-PROJECTION) | 28 | 4,782,439,795 | 58.2 |
| Projection (idle plus declared limits 384m + 768m) | n/a | 5,990,399,347 | 72.9 (outcome separate-container) |
| After (04-DOCKER-STATS-AFTER, embedder on MiniLM idle, knowledge idle) | 30 | 5,025,753,464 | **61.16** (11.74 points under the projection) |

Confirmed topology: separate-container (04-TOPOLOGY.json); embedder 217,474,662 bytes and knowledge 197,027,430 bytes in the after snapshot. The PROJECT.md topology row says separate-container and cites 04-TOPOLOGY.json.

## Regression gate (KNW-05, owner decision 4)

Both baseline commands run with the full stack up (every Phase 4 container, embedder on MiniLM), `caffeinate -i`, AC power. `scripts/compare_test_outcomes.py 04-TEST-BASELINE.txt 04-TEST-FINAL.txt` prints "no new failures" (exit 0). No id needed re-running, so there are no flake classifications.

| Section | Baseline failures | Final failures | Pass counts |
|---|---|---|---|
| non-e2e | 18 in the pytest summary line (16 listed ids; the other 2 were 04-01's own mid-edit tests, see the baseline file note) | 15 failed (15 ids) | baseline 2126 passed; final 2353 passed, 13 skipped, 105 deselected, 1955.91 s |
| e2e (SMARTHEALTH_E2E_REQUIRE_STACK=1) | 28 failed + 30 errors (58 ids) | 34 failed + 20 errors (54 ids) | baseline 39 passed; final 50 passed, 2488.71 s |

Also: VALIDATION quick run 317 passed, 2 skipped; `tests/e2e/test_knowledge_stack.py` 7 passed after the model switch (the embedder reports ok).

## Security (phase level, copied from 04-SECURITY-GATE.json)

- **Semgrep status: Passed.** Command: `semgrep --config auto` over the production files named in the plan (47 files, 302 rules, 1 finding) and over all 68 existing Phase 4 source, test and script files (336 rules, 2 findings, 0 scan errors).
- **Reason if not run:** not applicable.
- **Findings:** 2, both on lines that predate Phase 4: `insecure-file-permissions` at scripts/generate_service_secrets.py:67 (`os.chmod` of the secrets directory to 0700, the exec bit is required for a directory, the secret files are 0600) and `non-literal-import` at tests/conftest.py:157 (importlib over a fixed constant, test-only).
- **Action taken:** both accepted with the reason recorded; no code change.
- **Code review gate:** atlas-code-reviewer-agent, verdict **APPROVED**, no critical, high or medium findings. **Files reviewed: 32 of the 70 files in scope** (every production-code and infra file plus a test slice), not all 70. HIPAA, HITRUST, Semgrep and test coverage: PASS or adequate. Diff reviewed: `git diff d171051..03241dc -- . ':!.planning'`.
- **Six minor follow-ups (not fixed in this plan):**
  1. services/embedder/app.py:217 `get_logger("embedder")` is created per request; hoist to module scope.
  2. services/embedder/app.py:92 duplicate Content-Length headers: the last value wins; refuse on disagreement.
  3. services/knowledge/catalog_client.py:162 imports the private `libs.http._get_default_client`; expose a public helper.
  4. services/knowledge/catalog_client.py:107 the page-shape check iterates every item (bounded by the 500-row limit); add a comment.
  5. services/knowledge/catalog_client.py:103 builds the URL string then passes it back to httpx; pass params directly.
  6. services/knowledge/api/status.py:89 the /ready 503 log line has no correlation id (covered by HTTP instrumentation).
- **Reviewer note for Phase 5:** when ingestion tables are added, re-verify the audit-event posture for writes.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking, no install] No `huggingface_hub` on the host**
- **Found during:** Task 1 harness design.
- **Issue:** `resolve_model_files` is meant to call `huggingface_hub.list_repo_files`, but the package is not in the host `.venv` and installing it is forbidden.
- **Fix:** the lister falls back to the Hub REST tree via stdlib `urllib` (https, fixed host, build time only). It was never exercised because the original MODEL_FILES list built first time.
- **Files modified:** scripts/embedder_bench.py. **Commit:** 9207569.

### Other deviations and notes

- **Aborted regression attempt:** the first non-e2e run (started on AC power, `caffeinate -i`) was killed at about 54 percent when `pmset` flipped to Battery Power. Nothing from it was recorded. After the owner reconnected the charger the full gate was rerun from scratch, and 04-TEST-FINAL.txt comes only from that rerun.
- **PROJECT.md rows:** the plan says "eight new rows" but names seven items (Postgres image, embedder model, topology, catalog export contract, wrong-audience 401, knowledge pools, regression gate). Seven rows were written.
- **Contention rule:** "contended above 100 percent of the VM's 800" was implemented as the other containers' summed `docker stats` CPU percent above 100. bge-small's hit@1 for the rule is taken in its better setting (with or without instruction); both were 17, so it has no effect.
- **Progress bar:** `state.update-progress` kept reporting 0 percent for this milestone; see Issues Encountered.

## Issues Encountered

- **STATE.md progress shows 0 percent** although plans 04-01 to 04-10 have summaries. STATE.md frontmatter has `total_phases: 6, completed_phases: 0, total_plans: 11, completed_plans: 10, percent: 0`, so the percent comes from completed phases (0 of 6), not completed plans (10 of 11, now 11 of 11). The milestone is v2.0 with six phases and Phase 4 only closes at phase transition. This is not a defect in this plan, and I did not hand-edit the bar.
- The e2e section took 41 minutes and the non-e2e 33 minutes, in line with the baseline. Known earlier flakes in `test_phase3_metrics.py` did not need re-verification, since no new id appeared.

## Known Stubs

None.

## Threat Flags

None. The benchmark containers ran `--network none`, printed numbers only, and no package was installed (T-04-SC).

## Requirements

- **KNW-03 complete:** the separate embedder serves from a locally baked pinned model with no network at runtime, under a 768 MiB limit with swap equal to it and thread caps; peak memory, throughput and query latency were measured on this machine and recorded (04-EMBEDDER-BENCH.json) with the fallback model measured and the owner's confirmed decision.
- **KNW-05 complete, accepted as "no worse than baseline" (owner decision "accept-baseline", 2026-12-08):** the suite is not green; the v1.0 e2e section is still red (54 ids) because the Phase 3 Debezium slots are lost, which predates Phase 4 and is a Phase 3 carry-over. After all Phase 4 changes there is no new failure in either section against the 04-TEST-BASELINE failure list (per-section counts above), including the Compose connection-budget and Prometheus configuration tests (quick run and full suite).

## Self-Check: PASSED

- FOUND: scripts/embedder_bench.py, scripts/embedder_bench_worker.py, scripts/embedder_sanity_set.json, tests/embedder/test_bench.py
- FOUND: 04-EMBEDDER-BENCH.json (confirmed), 04-DOCKER-STATS-AFTER.json, 04-TEST-FINAL.txt, 04-SECURITY-GATE.json (APPROVED)
- Commits 9207569, 095c756, c96372b, 03241dc, 4c69eba exist on the current branch.

---
*Phase: 04-knowledge-foundation*
*Completed: 2026-12-08*
