---
phase: 04-knowledge-foundation
plan: 09
subsystem: knowledge
tags: [embedder, compose, prometheus, d-08, d-09, topology, knw-03, knw-05]
status: complete
requires:
  - phase: 04-knowledge-foundation
    provides: 04-05 embedder service and image; 04-08 knowledge on the live stack, 04-D08-PROJECTION.json, test_status_reports_embedder_ok
provides:
  - 04-TOPOLOGY.json (owner-confirmed topology: separate-container)
  - embedder service on the live Compose stack (mem_limit and memswap_limit 768m, cpus 2, thread caps, offline flag, no host port), healthy
  - Prometheus job smarthealth-embedder (embedder:8000), target up
  - tests/embedder/test_compose_limits.py (static pins)
affects: [04-10, 04-11]
actuals:
  tokens: 6000
  tasks: 2
  commits: 1
plan_head_before: 6adfe99ed055429e0639efc9e567a453524de47d
plan_head_after: 2602f4e43d8da4b8e5f2419f85e82de9c060f4e5
tech-stack:
  added: []
  patterns: [owner topology checkpoint from a pre-container projection, one new container added with --no-deps and one Prometheus restart, static yaml pins for limits and isolation]
key-files:
  created:
    - .planning/phases/04-knowledge-foundation/04-TOPOLOGY.json
    - tests/embedder/test_compose_limits.py
  modified:
    - infra/docker-compose.yml
    - infra/prometheus.yml
    - tests/infra/test_prometheus_config.py
key-decisions:
  - "Topology is separate-container, confirmed by the owner from the D-08 projection; it equals the computed outcome, so it is not an override"
requirements-completed: []
requirements-partial: [KNW-03, KNW-05]
duration: "about 5 min of execution (2026-12-08T06:36Z to 06:42Z; the image was fully cached from 04-05)"
completed: 2026-12-08
---

# Phase 4 Plan 09: Embedder topology and the separate container Summary

The owner confirmed the separate-container topology from the D-08 projection, and the embedder now runs on the live stack at 252 MiB of its 768 MiB cap with no host port, scraped by Prometheus, and the knowledge status reports it ok.

## Task 1: topology decision (owner checkpoint, answered in the live session)

- **Owner answer (verbatim):** `separate-container`
- **Projection it rests on (04-D08-PROJECTION.json, computed 2026-12-08T06:11:07Z, before any Phase 4 container existed):** idle 58.2 percent of the 8,217,665,536-byte VM (4,782,439,795 bytes); added limits knowledge 384 MiB plus embedder 768 MiB = 1,207,959,552 bytes; projected 72.9 percent (5,990,399,347 bytes); bands at or under 83 separate container, 83 to 87 borderline, above 87 in-process fallback.
- **Computed outcome:** separate-container (clear, not borderline).
- **Knowledge measured idle use (04-08):** 204.8 MiB of its 384 MiB limit (53.3 percent), below the 75 percent trigger, so the limit was not changed.
- **Override:** no. The answer equals the computed outcome, so `overrides_computed_outcome` is `false`. Recorded in 04-TOPOLOGY.json.
- **Branch taken:** separate-container (Task 2 deployed the embedder). The in-process fallback (04-10) is the branch not taken; it stays executable from the plan set.

## Task 2: what was done (commit 2602f4e)

- `04-TOPOLOGY.json` written first (topology, d08_outcome, idle_pct 58.2, projected_pct 72.9, owner_answer, overrides_computed_outcome false, reason, decided_at 2026-12-08T06:37:00Z, plus the projection inputs).
- `infra/docker-compose.yml`: service `embedder` after knowledge, with the D-06/KNW-03 comment. Build context `..`, dockerfile `services/embedder/Dockerfile`; environment OTLP_ENDPOINT, HF_HUB_OFFLINE "1", EMBEDDER_THREADS "2", OMP_NUM_THREADS "2", TOKENIZERS_PARALLELISM "false", EMBEDDER_BATCH_SIZE "8"; mem_limit 768m, memswap_limit 768m, cpus 2; healthcheck `*app-healthcheck`; restart unless-stopped; no ports. No WEB_CONCURRENCY and no multiprocess-metrics variable.
- `infra/prometheus.yml`: job `smarthealth-embedder` on `embedder:8000` under a Phase 4 (plan 04-09) comment; `tests/infra/test_prometheus_config.py` EXPECTED_JOBS gained it.
- `tests/embedder/test_compose_limits.py`: 12 tests (limits, cpus, five env pins, no ports, healthcheck and restart, single process, knowledge does not depend on the embedder, both Phase 4 services have mem_limit).

## Live-stack evidence (UTC, 2026-12-08)

| Item | Result |
|------|--------|
| Build | `docker compose build embedder` 06:37:39 to 06:37:42, every layer cached from the 04-05 build (so no network or package install in this plan) |
| Image | smarthealth-embedder:latest, 262,388,566 bytes of content (`docker image inspect`), shown as 1.02 GB by `docker images` (uncompressed on-disk view) |
| Start | `up -d --no-deps embedder` at 06:37:45; healthy on the third 5-second poll (about 15 s: model load and warm-up) |
| Limits | `docker inspect` Memory 805306368, MemorySwap 805306368, NanoCpus 2000000000 (the acceptance values) |
| Ports | `docker port smarthealth-embedder-1` prints nothing |
| **Idle memory** | **251.7 MiB of 768 MiB (32.8 percent)** one minute after healthy, 0.21 percent CPU; 252.7 MiB after the e2e run. Well under the 768 MiB cap; OOMKilled false, RestartCount 0 |
| Other services | knowledge 188.2 MiB of 384 MiB; no container OOM-killed or restarted (every running container oom=false, restarts 0). The only exited container is `connect-init-1` (exit 1, 17 hours before this plan, unrelated and untouched) |
| VM memory after add | 29 -> 30 containers, 5,152,348,045 bytes = 62.7 percent of the VM (projection was 72.9 percent; the actual limits are not all in use) |
| Prometheus | One `docker compose restart prometheus` 06:39:04 to 06:39:05 to load the job (recorded, as in 04-08); 45 s later `/api/v1/targets`: 22 of 22 active targets up, `smarthealth-knowledge` up and `smarthealth-embedder` up |
| Static + infra tests | `tests/embedder/test_compose_limits.py tests/infra tests/libs/test_multiprocess_metrics.py tests/libs/test_postgres_registry.py::test_compose_connection_budget`: 168 passed, 1 skipped |
| e2e | `SMARTHEALTH_E2E_REQUIRE_STACK=1 ... tests/e2e/test_knowledge_stack.py -m e2e`: 7 passed, including `test_status_reports_embedder_ok` (the plan text says five; the file now holds seven) |

Nothing existing was stopped, recreated or removed (D-09): Postgres and its volume untouched, only the embedder was added with `--no-deps`, and Prometheus was restarted once as in 04-08. The host stayed awake (AC power); no sleep was noticed during the run.

## Semgrep status

Command: `semgrep --config auto infra/docker-compose.yml infra/prometheus.yml tests/embedder/test_compose_limits.py tests/infra/test_prometheus_config.py` (324 rules, 4 files). Status: **Passed**, 0 findings, no action needed.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Compose comment tripped an existing raw-text guard**
- **Found during:** Task 2 static run.
- **Issue:** My embedder comment named `PROMETHEUS_MULTIPROC_DIR`, and `tests/libs/test_multiprocess_metrics.py::test_the_variable_is_exported_only_by_image_commands_never_in_compose` asserts that string is absent from the whole Compose file.
- **Fix:** reworded the comment to "no worker-count or multiprocess-metrics variable here". The real pin (neither variable in the embedder environment) is in `tests/embedder/test_compose_limits.py`.
- **Files modified:** infra/docker-compose.yml
- **Commit:** 2602f4e

Otherwise the plan was executed as written.

## Known Stubs

None.

## Threat surface

No new surface beyond the plan's threat model: no host port (T-04-36, static test plus the empty `docker port`), memory and swap capped at 768m, cpus 2 and thread caps (T-04-49, deployed only after the owner confirmed from the pre-embedder projection), and no package was installed (T-04-SC, the image was entirely cached from 04-05).

## Requirements

Marked complete: none.

- **KNW-03** stays open: the container, its limit, thread caps, offline runtime and idle memory are evidenced here, but the requirement also needs the measured peak memory, throughput and query latency recorded and the documented fallback (04-10/04-11).
- **KNW-05** stays open: the connection-budget and Prometheus configuration tests pass with both new containers, but the requirement closes only with the final full-suite run in 04-11.

## Runbook note for the owner (D-09)

Nothing was stopped to make room. If the owner wants headroom for demos, candidates are `connect-init-1` (already exited) or pausing Grafana; that is a runbook choice for the owner, not done here.

## Self-Check: PASSED

- 04-TOPOLOGY.json, tests/embedder/test_compose_limits.py, infra/docker-compose.yml, infra/prometheus.yml: present and committed.
- Commit 2602f4e exists on the current branch.
