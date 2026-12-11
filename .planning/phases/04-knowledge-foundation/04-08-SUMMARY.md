---
phase: 04-knowledge-foundation
plan: 08
subsystem: knowledge
tags: [knowledge, compose, jwks, gateway, prometheus, catalog-client, d-08, knw-02, knw-04, knw-05]
status: complete
requires:
  - phase: 04-knowledge-foundation
    provides: 04-03/04-04 Organization and Provider catalog exports and the knowledge Identity client; 04-05 knowledge extra and approved pins; 04-06 knowledge API and gateway route; 04-07 knowledge_db ownership and image
provides:
  - 04-DOCKER-STATS-PRE-ADD.json and 04-D08-PROJECTION.json (outcome separate-container), recorded before any Compose or image work
  - knowledge service on the live Compose stack (mem_limit 384m, pool 3 + 2, no host port, knowledge client secret)
  - connection budget 251 of 297, CMD-contract entry for knowledge, D-12 dependency guard, Prometheus job smarthealth-knowledge
  - services/knowledge/catalog_client.py (CatalogClient keyset walker and the counts CLI)
  - tests/e2e/test_knowledge_stack.py
affects: [04-09, 04-10, 04-11]
actuals:
  tokens: 11000
  tasks: 4
  commits: 4
plan_head_before: 1a96f36e5c3d6932fadb88f0e71cbdca4641bd9d
plan_head_after: 0ec303e79585371a5ea3a860f55f4016d6818344
tech-stack:
  added: []
  patterns: [pre-add snapshot then amended-rule projection before any container, one-image-at-a-time roll with a health gate, token passed to docker exec through the subprocess environment, stdout reserved for counts while logs go to stderr]
key-files:
  created:
    - .planning/phases/04-knowledge-foundation/04-DOCKER-STATS-PRE-ADD.json
    - .planning/phases/04-knowledge-foundation/04-D08-PROJECTION.json
    - services/knowledge/catalog_client.py
    - tests/knowledge/test_compose_knowledge.py
    - tests/knowledge/test_catalog_client.py
    - tests/libs/test_dependency_extras.py
    - tests/e2e/test_knowledge_stack.py
  modified:
    - infra/docker-compose.yml
    - infra/prometheus.yml
    - tests/infra/test_prometheus_config.py
    - tests/libs/test_multiprocess_metrics.py
key-decisions:
  - "knowledge keeps mem_limit and memswap_limit 384m: measured idle use 204.8 MiB (53.3 percent of the limit) two minutes after start, under the 75 percent trigger, so no change and no second projection"
  - "The catalog CLI keeps stdout for the counts only: structlog output is redirected to stderr for the walk and the httpx and httpcore loggers are held at WARNING (their stdlib handler is bound to the original stdout)"
requirements-completed: [KNW-02, KNW-04]
requirements-partial: [KNW-03, KNW-05]  # embedder container (04-09/04-10) and the final full-suite proof (04-11) remain
duration: "about 40 min of execution (2026-12-08T06:10Z to 06:30Z, builds included)"
completed: 2026-12-08
---

# Phase 4 Plan 08: Knowledge on the live stack Summary

The knowledge container now runs on the live Compose stack, verifying tokens against Identity's JWKS, reached through the rolled gateway and scraped by Prometheus, and from inside its container it mints its own service token and walks 11,589 clinics, 8,321 departments and 8,560 providers through the export routes.

## D-08 projection (Task 1, recorded before any Compose or image work)

| Item | Value |
|------|-------|
| Pre-add snapshot | 04-DOCKER-STATS-PRE-ADD.json, label `pre-add`, 28 containers, no knowledge or embedder, captured 2026-12-08T06:11:07Z |
| Idle total | 4,782,439,795 bytes = **idle_pct 58.2** of the 8,217,665,536-byte VM |
| 04-01 "before" total | 5,754,511,689 bytes = 70.03 percent (taken 2026-12-07; the stack is lighter now) |
| Added limits | knowledge 402,653,184 (384 MiB) + embedder 805,306,368 (768 MiB) = 1,207,959,552 |
| Projected | 5,990,399,347 bytes = **projected_pct 72.9** |
| Bands | at or under 83, borderline 83 to 87, fallback above 87 |
| **Outcome** | **separate-container** (clear, not borderline). Recorded only; the owner confirms the topology at 04-09. |
| Total CPU | 56.42 percent of 800, under 100, so no top-consumers list is needed |
| Superseded value | none: the knowledge limit was not changed |

Ordering evidence: projection `computed_at` 2026-12-08T06:11:07+00:00; the first knowledge container was created 06:12:55Z (`docker inspect -f '{{.Created}}'`), so the projection is the earlier one. The knowledge container was recreated twice later (about 06:25:2xZ with the first Task 4 build and 06:27:36Z with the stdout fix), so `smarthealth-knowledge-1` now shows 06:27:36Z. Nothing was stopped to lower the reading (D-09).

Post-add reading for comparison (not a gate): 29 containers, 4,854,015,591 bytes = 59.07 percent of the VM; knowledge 188 MiB to 205 MiB, i.e. about 49 to 53 percent of its 384 MiB limit.

## Commits

| Task | Commit | Content |
|------|--------|---------|
| 1 | 8943aa0 | pre-add snapshot and D-08 projection |
| 2 (tracer) | 25f267e | knowledge Compose service, identity secret mount, budget comment, static Compose pins, CMD contract entry, D-12 guard, e2e file |
| 3 | 5c6f092 | gateway depends_on knowledge, Prometheus job and test, gateway-wait pin |
| 4 | 0ec303e | catalog client and tests |

## What was built

- **Compose (Task 2):** secret `knowledge_client_secret` (file `infra/secrets/service-clients/knowledge.secret`, created with `generate_service_secrets.py --only-missing`: the other three were reported "Kept existing"; mode 0600; `git status --porcelain infra/secrets` empty); mounted only in identity and knowledge. Service `knowledge` after the analytics pair: same `env_file` and `app-env` merge as analytics, `DB_POOL_SIZE` 3, `DB_MAX_OVERFLOW` 2, `KNOWLEDGE_DATABASE_URL`, `KNOWLEDGE_EMBEDDER_URL http://embedder:8000`, `KNOWLEDGE_CLIENT_SECRET_PATH`, explicit `depends_on` db-init, postgres, redis (not the embedder, Pitfall 12), `mem_limit` and `memswap_limit` 384m, no ports. Budget comment now states "Worst-case connection total: 251 of 297"; `test_compose_connection_budget` derives the same.
- **Guards:** `tests/knowledge/test_compose_knowledge.py` (10 tests: limits, no port, depends_on, pool, secret mounts, no Patient name or value in the environment, gateway waits for knowledge); `tests/libs/test_multiprocess_metrics.py` parametrizes knowledge; `tests/libs/test_dependency_extras.py` (D-12: base has no fastembed, pgvector, onnxruntime or numpy; extras exactly `pgvector==0.5.1` and `fastembed==0.9.1`; ten existing Dockerfiles install bare `.`; embedder and knowledge install their own extra and run non-root).
- **Gateway and Prometheus (Task 3):** gateway `depends_on` knowledge `service_healthy`; job `smarthealth-knowledge` on `knowledge:8000`, test expectation added plus an exact-target test.
- **Catalog client (Task 4):** `CatalogClient.iter_pages` and `fetch_all` over `CATALOG_ROUTES`, token per owner audience from `ServiceTokenProvider`, calls through `internal_request`. It raises `CatalogPagingError` on a body without an items list, a non-string cursor, a cursor equal to the one sent or already seen, and on `max_pages` with more pages pending. `build_catalog_client` reads the secret with `load_client_secret`. Logs carry entity, pages, count and outcome only.

## Image roll (Task 3), strictly one at a time (UTC, 2026-12-08)

| Order | Service | Build duration | Healthy at |
|-------|---------|----------------|------------|
| 1 | identity | 90 s | 06:17:17 |
| 2 | organization | 88 s | 06:18:55 |
| 3 | provider | 90 s | 06:20:33 |
| 4 | gateway | 88 s | 06:22:17 |

Each build was followed by `up -d --no-deps <service>` and a poll for "healthy" before the next build started; no retries. Final check: `docker compose ps --format '{{.Service}} {{.Health}}'` prints healthy for identity, organization, provider, gateway and knowledge. No other service was stopped or restarted. Kafka showed `OOMKilled=false`, `RestartCount=0` after the roll.

**Prometheus reload:** one `docker compose restart prometheus` at 06:22:24Z to load the new job (a configuration reload, the plan's only non-rebuilt restart). `http://localhost:9090/api/v1/targets` at 06:23:35Z: `smarthealth-knowledge` health `up`, 18 of 18 active targets up.

Builds of the knowledge image: the first (06:12:49Z, 3 s, all layers cached from 04-07) and two more (about 90 s each) to carry the Task 4 code; all single builds, one after another, healthy before the next step.

## Verification evidence

- Static suite (plan verification): `tests/knowledge tests/infra tests/gateway/test_routing.py tests/libs/test_postgres_registry.py::test_compose_connection_budget tests/libs/test_multiprocess_metrics.py tests/libs/test_dependency_extras.py`: 294 passed, 1 skipped (the pgvector probe that needs its env variable).
- Task 2 verify: 181 passed, 1 skipped; in-network e2e `inside_compose_network` passed (health 200, ready 200, status 401 without a token, 200 with an admin token, `database` ok, `vector_extension` 0.8.7, token only in the subprocess environment).
- Task 3 verify: `tests/e2e/test_knowledge_stack.py tests/e2e/test_gateway_smoke.py -m e2e -k "not embedder"` with `SMARTHEALTH_E2E_REQUIRE_STACK=1`: 7 passed, 1 deselected (embedder). Status 401 without and 200 with an admin token through `localhost:8000`; `/internal/catalog/clinics`, `/departments`, `/providers` 404 at the gateway; the v1.0 gateway smoke passes on the rolled gateway.
- `docker port smarthealth-knowledge-1` prints nothing; `HostConfig.Memory` and `MemorySwap` both 402,653,184.
- **Knowledge idle memory and final limit:** `docker stats --no-stream` two minutes after the first start: 204.8 MiB of 384 MiB (53.34 percent); after the later rebuild and a full catalog walk 188 MiB (48.96 percent). Trigger was above 75 percent (288 MiB), not reached, so the limit stays **384 MiB** (mem_limit and memswap_limit).
- **Catalog walk (counts only, from `docker compose exec -T knowledge python -m services.knowledge.catalog_client`, exit 0, stdout one JSON object):** clinics 11,589, departments 8,321, providers 8,560; inactive: clinics 173, departments 136, providers 171. (The live tables hold many rows from earlier load and e2e runs.)
- `tests/knowledge/test_catalog_client.py`: 21 tests (19 plain, 2 mesh), plus `test_no_patient_client.py` still passes with the new module in the scanned package.

## Semgrep status

Command: `semgrep --config auto services/knowledge infra/docker-compose.yml tests/knowledge tests/e2e/test_knowledge_stack.py tests/libs/test_dependency_extras.py` (329 rules, 18 files) and, after the final commit, `semgrep --config auto services/knowledge/catalog_client.py tests/knowledge/test_catalog_client.py` (290 rules, 2 files). Status: **Passed**, 0 findings, no action needed.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Catalog CLI stdout polluted by log lines**
- **Found during:** Task 4 live run. The plan's verify pipes the whole stdout into `json.load`, but httpx logs one INFO line per request through a stdlib handler bound to the original stdout, so stdout was many lines plus the JSON.
- **Fix:** `_main` redirects stdout to stderr for the walk (structlog) and holds the `httpx` and `httpcore` loggers at WARNING during it, restoring them afterwards; a test installs a root stdout handler and asserts stdout is exactly one JSON object.
- **Files modified:** services/knowledge/catalog_client.py, tests/knowledge/test_catalog_client.py
- **Commit:** 0ec303e

**2. [Rule 3 - Blocking] Gateway-wait pin moved to Task 3**
- The static check that the gateway depends on knowledge belongs with the gateway change (Task 3); it was drafted in Task 2 and held back so the Task 2 commit stayed green.

### Observations (no code change)

- **Gunicorn control-server log line:** the non-root knowledge container logs `[ERROR] Control server error: [Errno 13] Permission denied: '/home/knowledge'` once at start. It is non-fatal (the container serves and is healthy); the other images run as root and do not hit it. A fix needs a Dockerfile or gunicorn-config change (`services/knowledge/Dockerfile` is outside this plan's file list), so it is left for the owner or a later plan; see Deferred below.
- The knowledge client secret (mode 0600 on the host) was readable by the non-root uid 10001 in the container on this Docker Desktop mount; the mint succeeded.
- The `-k inside_compose_network` selection and the Task 3 run matched the plan's commands; the e2e file defines the three catalog paths as one parametrized test (`test_internal_catalog_is_not_routed`).

## Deferred Issues

- Silence or resolve the gunicorn control-server `/home/knowledge` permission error in the knowledge image (low severity, cosmetic log line).

## Requirements

Marked complete (this plan together with earlier summaries fully evidences them):

- **KNW-02:** own database role and Alembic migrations (04-02, 04-07), behind the gateway with JWKS verification and health (04-06 code, live here: gateway 401 without and 200 with an admin token, in-network `/health`, `/ready` and status with `vector_extension` 0.8.7), and no other role can connect to `knowledge_db` (04-07 isolation in both directions).
- **KNW-04:** Organization and Provider export routes guarded by audience and allowed-caller checks (04-03, 04-04; 401 without a token and for a wrong audience per the owner's 2026-12-07 amendment, 403 for other callers), no Patient client enforced by a test (04-07), and the live proof that the deployed knowledge service reads all three catalogs with its own minted token (this plan).

Left open:

- **KNW-03:** the embedder container, memory limit, thread caps and measurements are 04-09/04-10/04-11.
- **KNW-05:** the connection-budget, CMD-contract, D-12 and Prometheus configuration tests now pass with the new container, but the requirement closes only with the final full-suite run in the later plans.

## Threat model

T-04-33 mitigated (secret generated with `--only-missing`, untracked, mounted in identity and knowledge only, static test, never printed). T-04-34 mitigated (live 404 for all three internal catalog paths at the gateway). T-04-35 mitigated (snapshot and projection before any Compose or image work; limits on knowledge; images built one at a time; no OOM). T-04-37 mitigated (paging guards tested). T-04-38 mitigated (budget 251 of 297 derived). T-04-39 mitigated (counts only). T-04-47 mitigated (D-12 guard). T-04-48 mitigated (projection committed first, `computed_at` earlier than the container's creation time). T-04-SC mitigated: no package was installed beyond the already approved pins.

## Authentication Gates

None.

## Known Stubs

None.

## Threat Flags

None beyond the plan's register. The knowledge container is a new network service but reachable only through the gateway.

## Self-Check: PASSED

Created files exist (both D-08 JSON files, catalog_client.py, the four new test files); commits 8943aa0, 25f267e, 5c6f092 and 0ec303e found; `docker compose ps` shows knowledge healthy.
