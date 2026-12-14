---
phase: 08-retrieval-observability-and-measured-nfrs
plan: 02
subsystem: knowledge retrieval measurement tooling
tags: [nfr, measurement, latency, golden, live-index, prometheus, knfr, ret-06]
requires:
  - phase: 08-retrieval-observability-and-measured-nfrs
    provides: "loadtest/knowledge_nfr.json registry (08-01)"
  - phase: 06-retrieval
    provides: "principal_for, first_relevant_rank, aggregate, relevance_bar.json, SearchService"
provides:
  - "scripts/measure_knowledge_nfr.py: search (open-loop gateway latency, KNFR-01) and prom (Prometheus history, KNFR-03) subcommands"
  - "scripts/live_golden_score.py: read-only live-index golden scorer (KNFR-02, D-11), runnable inside the knowledge container via stdin"
  - "unit tests for both with httpx.MockTransport, a fake Prometheus fetch and a fake search callable"
affects: [08-07]

actuals:
  tokens: 13500
  tasks: 2
  commits: 2

plan_head_before: 6c54e1980aee4d71679368a6c6d8c6aa1c4ee8db
plan_head_after: 23f22a27d6091b893b75a4f4de10a789d3cb509a

tech-stack:
  added: []
  patterns:
    - "Open-loop load: request i is scheduled at start + i/rate as an asyncio task, so a slow response never lowers offered load"
    - "Nearest-rank percentiles over every request; a timeout counts as the timeout value; a 429 invalidates the run instead of being counted as latency"
    - "Script piped through stdin into the container; the multiprocess-metrics guard runs before any service module is imported"
    - "Private NullPool engine with default_transaction_read_only on, so Postgres rejects writes"

key-files:
  created:
    - scripts/measure_knowledge_nfr.py
    - tests/loadtest/test_measure_knowledge_nfr.py
    - scripts/live_golden_score.py
    - tests/knowledge/relevance/test_live_golden_score.py
  modified: []

key-decisions:
  - "The PROMETHEUS_MULTIPROC_DIR guard runs at module level (when the file is the entry point) before the service imports, because importing the metric modules would already create files in that directory; main() checks it again for in-process callers"
  - "Latency percentiles count a timeout as the 10 s timeout value rather than dropping it, so a timeout cannot flatter p95 or p99"
  - "An invalid (429) run prints met null and exits 3; the other exit codes keep the plan's mapping (SearchUnavailable database reason maps to 2, embedder reason to 3)"

requirements-completed: [RET-06]

status: complete
---

# Phase 8 Plan 02: Measurement tools Summary

**Two tested measurement tools for RET-06: a through-gateway open-loop search latency runner plus a read-only Prometheus-history reader, and a live-index golden scorer that judges the Phase 6 floors against the production search path.**

## Accomplishments

- `scripts/measure_knowledge_nfr.py search`: golden queries sent open-loop through the gateway at `targets.search_rate_rps` with `targets.search_k`, duration capped at `targets.search_duration_s`; there is no rate or k option. One JSON line with request count, status counts, error rate, nearest-rank p50/p95/p99/max, the targets and `met` flags. A 429 gives status invalid, reason rate_limited, exit 3. Missing credentials, registry, registry key or login failure exit 2 before any search.
- `scripts/measure_knowledge_nfr.py prom`: instant, read-only queries for chunks embedded, embed-stage seconds, chunks per embed second, and per sync mode (full, drain) the rounds timed, the share within `ROUND_ALLOWANCE_S` (bucket picked by numeric `le`, so `60` and `60.0` both work), p95 and the last day's outcomes. Null (not a division error) when there is no data.
- `scripts/live_golden_score.py`: scores the 43 golden queries through the production `SearchService` on the live `knowledge_db` with `principal_for`, `first_relevant_rank` and `aggregate`; reports hit@3, hit@5, MRR, per-floor `met`, `all_floors_met`, in-scope abstentions and ranks per query id. Read-only through a private engine with `default_transaction_read_only=on`; refuses to run with `PROMETHEUS_MULTIPROC_DIR` set.
- Outputs carry ids, counts, ranks and timings only; tests assert no golden query text, password or token reaches stdout.

## Task Commits

1. Task 1 (tracer): search latency and Prometheus history tool: `ba4810b`
2. Task 2: read-only live-index golden scorer: `23f22a2`

## Verification

- `.venv/bin/python -m pytest tests/loadtest/test_measure_knowledge_nfr.py tests/knowledge/relevance/test_live_golden_score.py -q`: 39 passed (22 + 17). Tests were written first and run red (collection error: script missing; then 6 failed on a test-helper issue with out-of-scope queries, fixed in the test) before going green. Targeted tests only (D-15); no full suite run.
- Task 1 verify: `search --label quiet --nfr /nonexistent.json` exits 2 (fails closed before any request). `grep -c -- "--rate"` is 0; `search_rate_rps` appears 3 times in the script. Tracer gate: the offline pytest verify was re-run and passed before Task 2.
- Task 2 acceptance: `PROMETHEUS_MULTIPROC_DIR` appears 3 times in the scorer; no import from scripts or tests.
- Read-only in-container smoke (hash control, NOT a KNFR-02 measurement): `docker compose -f infra/docker-compose.yml exec -T knowledge env -u PROMETHEUS_MULTIPROC_DIR python - --embedder hash --format json < scripts/live_golden_score.py` exited 1 (the hash control is expected to miss the floors, so this is a pass), `mode` live, **`active_chunks` 38361**, 43 queries reported, no query text in the output, report keys exactly as specified. No embedder call, no gateway call, no restart, no image rebuild.

## Deviations from Plan

None - plan executed as written. One note: the live index holds 38,361 active chunks, not the roughly 35,000 the plan and registry justification cite (07-RECALL-AFTER.json had 35,160). The ingest throughput justification in `loadtest/knowledge_nfr.json` ("about 35,160 active live chunks", 9.8 chunks per second rounded to 10) still holds: 38,361 / 3,600 s is about 10.7, so the 10 chunks per second floor is slightly below a full re-embed in one hour. The registry was not edited here (not in this plan's files, and a target is never changed to fit); 08-07 should record the figure.

## Known Stubs

None.

## Threat Flags

None. No new endpoint, auth path or schema. Mitigations from the plan's threat model are in place: T-08-04 (no query text, password or token in output, tested), T-08-05 (credentials only from two environment variables, fail closed), T-08-06 (scorer refuses with `PROMETHEUS_MULTIPROC_DIR` set, tested through a subprocess that leaves the directory empty), T-08-07 (rate, k and duration ceiling come from the registry; a 429 invalidates the run).

## Issues Encountered

None.

## Self-Check: PASSED

- FOUND: scripts/measure_knowledge_nfr.py, tests/loadtest/test_measure_knowledge_nfr.py, scripts/live_golden_score.py, tests/knowledge/relevance/test_live_golden_score.py
- FOUND commits: ba4810b, 23f22a2
