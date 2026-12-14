---
phase: 10-assistant-core-and-streaming
plan: 05
subsystem: assistant
tags: [docker, compose, deployment, isolation, prometheus, graceful-shutdown, secrets]

requires:
  - phase: 10-assistant-core-and-streaming
    provides: assistant app, ResilientProvider with aclose, AssistantSettings (10-01, 10-03)
provides:
  - services/knowledge/Dockerfile.assistant (knowledge, retriever and assistant extras, non-root, one gunicorn worker, no migration)
  - Compose service `assistant` (pool 2 + 1, 320m cap with equal swap, key via empty-default interpolation, no port, nothing depends on it)
  - Postgres connection budget comment and pin 260 -> 263 of 297
  - Prometheus job smarthealth-assistant on assistant:8000
  - EmbedderClient.aclose, SearchService.aclose and a lifespan that closes both the search service and the provider
affects: [10-06, phase-11, phase-12]

actuals:
  tokens: 11500
  tasks: 3
  commits: 3

plan_head_before: 1f7387b45d76a1e1def90b6733d515b47e67942a
plan_head_after: ffb484aac5687fc8808ac654cdd6ed268a15b9c1

tech-stack:
  added: []
  patterns:
    - "second Dockerfile in a service directory so one image never gains another image's extras; exclusivity of the AI extras pinned by a scan over Dockerfile and Dockerfile.*"
    - "provider key enters one container only, through ${ANTHROPIC_API_KEY:-}; .env.example carries the name with an empty value"
    - "lifespan closes outbound resources through a helper that contains a failing closer and logs only the class name"

key-files:
  created:
    - services/knowledge/Dockerfile.assistant
    - tests/knowledge/assistant/test_compose_assistant.py
    - tests/knowledge/assistant/test_shutdown.py
  modified:
    - infra/docker-compose.yml
    - infra/prometheus.yml
    - .env.example
    - tests/knowledge/test_compose_knowledge.py
    - tests/libs/test_dependency_extras.py
    - tests/infra/test_prometheus_config.py
    - services/knowledge/embedder_client.py
    - services/knowledge/search/service.py
    - services/knowledge/assistant/app.py

key-decisions:
  - "OD-10-1 deployment part (pending owner acceptance): separate container `assistant` on its own Dockerfile, one gunicorn worker (in-process bulkhead, per-user counters and tickets must be exact), pool 2 + 1 = 3 connections, budget 263 of 297, no gateway dependency, `docker compose stop assistant` removes the feature alone"
  - "OD-10-9 test strategy (pending owner acceptance): every Phase 10 test runs against the fake provider and stub or seeded search; real LangGraph in every test; one DB-backed canary lands in 10-06"
  - "OD-10-10 observability scope (pending owner acceptance): no custom Prometheus metrics in Phase 10 (AIOBS-01 to AIOBS-03 are Phase 12); the assistant is scraped for the shared HTTP metrics only"
  - "A-10-5: mem_limit 320m is unmeasured, a starting value; Phase 12 measures idle and peak use"
  - "A-10-9: with ANTHROPIC_API_KEY absent the container starts and chats return provider_not_configured"

requirements-completed: [ASST-03]

duration: about 15 min
completed: 2026-12-14
status: complete

coverage:
  - id: D1
    description: "The assistant is its own non-root container with no published port, no secret, no command override, a memory cap with equal swap, a restart policy and the default one-worker gunicorn command without a migration step"
    requirement: ASST-03
    verification:
      - kind: unit
        ref: "tests/knowledge/assistant/test_compose_assistant.py#test_it_publishes_no_port_mounts_no_secret_and_overrides_no_command"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_compose_assistant.py#test_the_default_command_runs_the_assistant_app_with_one_worker_and_no_migration"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_compose_assistant.py#test_the_image_runs_as_a_non_root_user_last"
        status: pass
    human_judgment: false
  - id: D2
    description: "Only Dockerfile.assistant installs the retriever and assistant extras, and it installs exactly the three-extra form; the other images are unchanged"
    requirement: ASST-03
    verification:
      - kind: unit
        ref: "tests/libs/test_dependency_extras.py#test_only_the_assistant_dockerfile_installs_the_assistant_extra"
        status: pass
      - kind: unit
        ref: "tests/libs/test_dependency_extras.py#test_only_the_assistant_dockerfile_installs_the_retriever_extra"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_compose_assistant.py#test_the_image_has_exactly_one_pip_install_with_the_three_extras"
        status: pass
    human_judgment: false
  - id: D3
    description: "The Postgres budget derives to 263 of 297 and the Compose comment and its pinned total agree; the pool is 2 + 1 for one worker"
    requirement: ASST-03
    verification:
      - kind: unit
        ref: "tests/libs/test_postgres_registry.py#test_compose_connection_budget"
        status: pass
      - kind: unit
        ref: "tests/knowledge/test_compose_knowledge.py#test_the_budget_comment_names_the_consumer_term"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_compose_assistant.py#test_the_pool_is_two_plus_one_and_costs_three_connections"
        status: pass
    human_judgment: false
  - id: D4
    description: "ANTHROPIC_API_KEY reaches only the assistant, through the empty-default interpolation; .env.example has the name with an empty value; no key-shaped value or tracing key anywhere"
    requirement: ASST-03
    verification:
      - kind: unit
        ref: "tests/knowledge/assistant/test_compose_assistant.py#test_only_the_assistant_service_has_the_provider_key"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_compose_assistant.py#test_the_key_value_is_exactly_the_empty_default_interpolation"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_compose_assistant.py#test_env_example_has_the_key_name_empty_and_no_key_shaped_value"
        status: pass
    human_judgment: false
  - id: D5
    description: "No service depends on the assistant (the gateway included); the assistant waits only for db-init, postgres, redis and knowledge, never the embedder"
    requirement: ASST-03
    verification:
      - kind: unit
        ref: "tests/knowledge/assistant/test_compose_assistant.py#test_no_service_depends_on_the_assistant"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_compose_assistant.py#test_it_waits_for_the_stores_and_the_knowledge_api_never_for_the_embedder"
        status: pass
    human_judgment: false
  - id: D6
    description: "Prometheus scrapes the assistant on assistant:8000 inside the Compose network; the port is not published"
    requirement: ASST-03
    verification:
      - kind: unit
        ref: "tests/infra/test_prometheus_config.py#test_the_assistant_api_is_scraped_on_its_application_port"
        status: pass
    human_judgment: false
  - id: D7
    description: "The lifespan closes the search embedder client and the provider on shutdown, tolerating a failing closer and logging only its class name; shutdown works when no search service was built"
    requirement: ASST-03
    verification:
      - kind: unit
        ref: "tests/knowledge/assistant/test_shutdown.py#test_leaving_the_lifespan_awaits_both_closers"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_shutdown.py#test_a_failing_closer_does_not_stop_the_other_nor_escape_and_only_the_class_is_logged"
        status: pass
      - kind: unit
        ref: "tests/knowledge/assistant/test_shutdown.py#test_shutdown_succeeds_when_no_search_service_was_ever_built"
        status: pass
    human_judgment: false
  - id: D8
    description: "docker compose build and up of the assistant, health green, idle and peak memory against the 320m cap, the Prometheus target up"
    verification: []
    human_judgment: true
    rationale: "Deferred to Phase 12 (AIE2E-01) by LD-4; no Docker start, image build or live measurement in this phase"
---

# Phase 10 Plan 05: Assistant Deployment and Shutdown Summary

**The assistant is now a separate, memory-capped, non-root Compose container with a derived 3-connection cost (budget 263 of 297), a single path for the provider key, a Prometheus scrape job and graceful shutdown, all guarded by static tests; nothing was built or started.**

## Performance

- **Duration:** about 15 min
- **Completed:** 2026-12-14
- **Tasks:** 3 of 3
- **Files modified:** 12 (3 created, 9 modified)

## Accomplishments

- `Dockerfile.assistant`: copies `libs`, `services/__init__.py` and `services/knowledge` only (no corpus, no golden set), installs `.[knowledge,retriever,assistant]`, user `assistant` (uid 10002), default command exports the multiprocess directory then `exec gunicorn ... -w ${WEB_CONCURRENCY:-1} ... services.knowledge.assistant.app:app`, no migration.
- Compose `assistant` service after `knowledge-consumer`: same `knowledge_svc` database URL as the knowledge API, embedder URL, provider and model defaults, `ANTHROPIC_API_KEY: ${ANTHROPIC_API_KEY:-}`, depends on db-init, postgres, redis and knowledge only, shared health check, `mem_limit` and `memswap_limit` 320m, `restart: unless-stopped`. The gateway has no dependency on it.
- Budget comment gains `assistant API, 1 gunicorn worker x (2 + 1) = 3` and the total moves from 260 to 263 of 297; the derivation test and the comment pin agree.
- `infra/prometheus.yml` job `smarthealth-assistant` on `assistant:8000`; `.env.example` has `ANTHROPIC_API_KEY=` (empty), `ASSISTANT_PROVIDER` and `ASSISTANT_MODEL`.
- `EmbedderClient.aclose` and `SearchService.aclose` (no-op for embedders without one, never touches the session factory); the assistant lifespan closes `search_service` then `llm_provider` in a `finally`, each through a helper that contains a failing closer and logs `assistant.shutdown.close_failed` with the resource name and exception class only.
- Tests: 24 in `test_compose_assistant.py`, 8 in `test_shutdown.py`, one updated and one new in `test_dependency_extras.py`, one new in `test_prometheus_config.py`. Mutation check: publishing a port and mounting the knowledge secret on the assistant fails 5 tests across the new and existing guards.

## Task Commits

1. **Task 1: Image recipe, Compose service, budget comment, scrape job, key plumbing** - `99d6a37` (feat)
2. **Task 2: Static guards for the container, image and key handling** - `a69d636` (test)
3. **Task 3: Graceful shutdown (embedder client, search service, lifespan)** - `ffb484a` (feat)

**Plan metadata:** the docs commit following this summary.

## Decisions Made

OD-10-1 (deployment part), OD-10-9 and OD-10-10 are written in the plan and implemented here; all three are **pending owner acceptance**. Assumptions A-10-5 (320m is unmeasured) and A-10-9 (empty key still starts the container) are recorded in the Compose comment.

## Deviations from Plan

None - plan executed exactly as written. Two small local choices inside the plan's latitude: the old `test_no_service_dockerfile_installs_the_assistant_extra` was replaced (not kept alongside) by `test_only_the_assistant_dockerfile_installs_the_assistant_extra`, because the two assert opposite things about the same scan; and the lifespan closes inside a `finally` so a failing shutdown path still releases the clients.

## Issues Encountered

- Running `tests/libs` with `OTEL_SDK_DISABLED=true` (the plan's verify prefix) fails four tracing tests (`test_internal_client`, `test_observability` x2, `test_service_client`) because they need a live tracer. They are unrelated to this plan and pass without that variable; not touched.
- A-10-9 caveat for Phase 12: Compose reads `.env` for interpolation from the project directory, which is `infra/` when the file is run as `-f infra/docker-compose.yml`, so the key must be exported in the host shell, placed in `infra/.env`, or passed with `--env-file`. The plan and `.env.example` say "the git-ignored .env"; the live run in Phase 12 will settle which file. No code depends on it.
- `ruff` is not installed in `.venv`, so no lint run was possible.

## Verification Results

- `tests/libs/test_postgres_registry.py -k "compose_connection_budget or gunicorn_worker_default or templated_pool"`: 3 passed, derived total 263 of 297
- `tests/knowledge/test_compose_knowledge.py test_multiprocess_metrics.py tests/infra`: passed
- `tests/knowledge/assistant tests/knowledge/test_compose_knowledge.py tests/libs/test_dependency_extras.py tests/infra tests/libs/test_postgres_registry.py tests/libs/test_multiprocess_metrics.py`: 592 passed, 1 skipped
- `tests/knowledge/test_catalog_client.py`, `tests/knowledge/search`, `tests/knowledge/ingest` (non-integration): 110 passed
- Both YAML files parse
- Deferred to Phase 12 (AIE2E-01): `docker compose build assistant`, `docker compose up -d assistant`, health green, `docker stats` idle and peak memory against 320m, the Prometheus target up, the whole-VM memory band check.

## Known Stubs

None.

## Threat Flags

None beyond the plan's register (T-10-26 to T-10-31 and T-10-SC are covered by the static tests above). No new endpoint: the assistant has no published port.

## Open items for the owner

- OD-10-1 (deployment part), OD-10-9, OD-10-10: pending owner acceptance.
- The 320m cap is a guess until Phase 12 measures it (A-10-5); the container can be stopped alone if the Docker VM runs short.
- Set `ANTHROPIC_API_KEY` in the host shell or the git-ignored `.env` only when running against the real API; review the provider's retention and agreement terms before any real patient data (user_setup in the plan).

## Self-Check: PASSED

- Created files verified on disk; commits `99d6a37`, `a69d636` and `ffb484a` present in `git log`; plan verification commands re-run and green.
