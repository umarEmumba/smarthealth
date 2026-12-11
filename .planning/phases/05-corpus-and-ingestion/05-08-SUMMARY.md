---
phase: 05-corpus-and-ingestion
plan: 08
subsystem: knowledge
tags: [temporal, worker, cli, compose, prometheus, seed, e2e, ingestion, ing-04, ing-05, ing-03]

requires:
  - phase: 05-corpus-and-ingestion
    provides: ingestion workflows and activities (05-07), chunk store and generation repository (05-06), catalog and availability export routes (05-10), corpus and manifest (05-01)
provides:
  - "services/knowledge/worker.py: knowledge-tq Temporal worker (parse pool as activity_executor, max_concurrent_activities equal to the pool, heartbeat file, quiet third-party loggers)"
  - "services/knowledge/ingest_cli.py: admin CLI that starts ingest-corpus and prints one JSON object (statuses, counts, record_failures, catalog_counts); exit 0, 1, 3, 4"
  - "Compose service knowledge-worker (384m = memswap, scope all, staging timeout 300), connection budget 256 of 297, Prometheus job on 9100 and 9464, corpus baked into the knowledge image"
  - "scripts/seed_corpus_clinics.py: idempotent seed of the two corpus clinics through the gateway"
  - "tests/e2e/test_knowledge_ingest.py: real-stack Temporal visibility, store contents and no-op repeat runs"
  - "Live store: 244 document chunks and 28,614 catalog chunks, all embedded by the real embedder"
affects: [05-09 kill test and PHI canary, 06 retrieval]

actuals:
  tokens: 24000
  tasks: 3
  commits: 4

plan_head_before: a31a5c2287c0591d1c207bfa5e58bf67b14e85e5
plan_head_after: dfa3db03d37d0168758ebaba35ba1b639988a039

tech-stack:
  added: []
  patterns:
    - "A worker is the API image with a command override; shared Compose pins are parametrised over both services, worker-only pins sit beside them"
    - "CLI prints exactly one JSON object on stdout (ids, statuses, counts, error-type strings); logs go to stderr"
    - "Timeouts that bound a live job are derived from a recorded measurement and pinned by a test that holds the rule"

key-files:
  created:
    - services/knowledge/worker.py
    - services/knowledge/ingest_cli.py
    - scripts/seed_corpus_clinics.py
    - tests/knowledge/test_worker_config.py
    - tests/knowledge/test_seed_corpus_clinics.py
    - tests/e2e/test_knowledge_ingest.py
    - .planning/phases/05-corpus-and-ingestion/05-DOCKER-STATS-BEFORE.json
    - .planning/phases/05-corpus-and-ingestion/05-DOCKER-STATS-AFTER.json
  modified:
    - services/knowledge/Dockerfile
    - infra/docker-compose.yml
    - infra/prometheus.yml
    - tests/knowledge/test_compose_knowledge.py
    - tests/infra/test_prometheus_config.py

key-decisions:
  - "Task 2 (D-18 waiver): owner answered all; KNOWLEDGE_CATALOG_SCOPE stays all, no waiver, no deviation"
  - "KNOWLEDGE_CATALOG_STAGE_TIMEOUT_SECONDS is 300, derived from the measured 13.03 s stage_catalog by the A21 rule"
  - "ING-04 closed here; ING-05 stays pending because its killed-run clause is the 05-09 kill test (05-09 lists ING-05)"

requirements-completed: [ING-04, ING-03]
requirements-advanced: [ING-05]

duration: 25min
completed: 2026-12-11
status: complete
---

# Phase 5 Plan 08: Worker, CLI, Compose and Real-Stack Ingestion Summary

**The knowledge worker runs in Compose on the real Temporal server and embedder; one CLI run ingested the 13 corpus PDFs and every active clinic, department and provider (28,858 embedded chunks) in 318 s, and repeat runs write nothing.**

## Task 2 answer (D-18 waiver checkpoint)

The owner's reply, recorded verbatim: `all`. Recorded as **D-18 kept (default)**: KNOWLEDGE_CATALOG_SCOPE is "all" on the knowledge-worker in Compose and pinned by `test_worker_catalog_scope_is_all_unless_the_owner_waived_d18`. No waiver, no deviation against D-18, and no run-time estimate was offered as a reason to change scope.

## Accomplishments

- **Task 1 (tracer, `bdfa962`):** worker.py (visit-worker structure: eager connect retry, heartbeat file, signal stop, metrics server, `ServiceTokenUnavailable` exit 1, PDF and HTTP loggers pinned to WARNING, parse pool shut down after the Worker exits), ingest_cli.py, `COPY data/corpus ./data/corpus` in the Dockerfile, Compose service, budget comment 251 to 256 of 297, Prometheus job, and the pin tests, in one commit. The tracer ran `--document network-faq` through the CLI on the live stack (status completed, 13 chunks created); the plan's automated verify passed end to end (compose config, 95 tests, CLI JSON assertion) before any expansion.
- **Task 3a (`93825c6`):** idempotent seed. First live run created 2 clinics, 6 departments, 10 providers, 33 templates; the second created 0.
- **Task 3b (`7b946ba`):** staging timeout set from measurement (below) and the worker rolled.
- **Task 3c (`dfa3db0`):** e2e and the after snapshot.

## Live catalog counts (read-only, at Task 1)

| Entity | Active | Total |
|--------|--------|-------|
| clinics | 12,406 | 12,594 |
| departments | 8,772 | 8,918 |
| providers | 8,942 | 9,126 |
| availability templates | n/a | 46,787 |

The two corpus clinics did not exist before the seed (checked by exact name), so the seed created them; the counts above are before the seed.

## First full run, measured (scope all)

| Measure | Value |
|---------|-------|
| Duration (UTC 10:12:27 to 10:17:45, `docker compose exec` CLI) | **318 s** (5 min 18 s), exit 0 |
| Per-source statuses | 12 documents created, network-faq unchanged (ingested by the tracer), clinics, departments, providers created; no failed source |
| Active document chunks | 244 (network-service-catalogue 72, network-appointment-policy 24, network-billing-cancellation-policy 17, network-faq 13, clinic-a-policies 28, clinic-a-provider-bios 6, clinic-a-faq 9, clinic-b-policies 16, clinic-b-provider-bios 6, clinic-b-billing-cancellation-override 12, clinic-b-front-desk-procedures 14, staff-escalation-refund-procedure 14, admin-records-access-review 13) |
| Active catalog chunks | 28,614 (clinics 11,921, departments 8,277, providers 8,416) |
| Multi-part entities | 0 stored as more than one part; largest part count 1 (SQL over the active catalog generations) |
| Worker peak memory | **326.8 MiB** of 384 MiB (29 samples at 10 s); idle 139.7 MiB before the run, 218.8 MiB after it |
| OOM check | `false 0` after the measured run and after the e2e: **Step R not needed** |

### Stored versus active per entity type (A23)

| Type | Active | Stored | Failed (active minus stored) |
|------|--------|--------|------------------------------|
| clinics | 12,408 | 11,921 | 487 |
| departments | 8,682 | 8,277 | 405 |
| providers | 8,912 | 8,416 | 496 |

Active departments are the 8,772 active rows minus those under an inactive clinic (8,682); the e2e recomputes all three sets from `organization_db` and `provider_db` independently and asserts they equal the CLI's counts. **record_failures: 1,388, all `UnsafeField`** (the throwaway rows with long hex or 6+ digit run names, refused per record by the name bounds, A9 and A23); sample of 20 printed, every entry an active entity with no stored chunk outside the corpus clinics. No `PatientShapedText` failure.

### stage_catalog timing and the derived timeout (A21)

- Measured from the `ingest-corpus` history (ActivityTaskStarted to ActivityTaskCompleted, `knowledge.stage_catalog`): **13.03 s** for 28,614 records (log `duration_ms` 12,992, `render_duration_ms` 2,207). The run did not hit the 1800 s default.
- Rule: max(300, 60 x ceil(3 x 13.03 / 60)) = max(300, 60) = **300**. `KNOWLEDGE_CATALOG_STAGE_TIMEOUT_SECONDS` is "300" in Compose, pinned by `test_worker_catalog_staging_timeout_pin`, which holds the rule and the measured number; the worker was rolled. Heartbeat timeout stays 120 s.
- The embed phase (28,858 chunks) dominates the 318 s, not staging.

## Verification

- Task 1 verify: compose config ok; 95 tests passed; CLI output asserted (`network-faq` created, then unchanged on a repeat).
- Wave sampling: `pytest tests/knowledge tests/infra tests/libs/test_postgres_registry.py::test_compose_connection_budget tests/libs/test_multiprocess_metrics.py tests/libs/test_dependency_extras.py -m "not e2e"`: **590 passed, 1 skipped** in 160 s.
- Phase gate on the real stack: `SMARTHEALTH_E2E_REQUIRE_STACK=1 pytest tests/e2e/test_knowledge_ingest.py tests/e2e/test_knowledge_stack.py -m e2e`: **10 passed** (90 s). The ingest e2e proves: seed idempotent; `ingest-corpus`, all 13 `ingest-document-*` and 3 `ingest-catalog-*` COMPLETED in Temporal; every active chunk embedded, `token_count <= 200`, model `sentence-transformers/all-MiniLM-L6-v2`, dimension 384, 64-hex hash, current chunker version; A19 page rule (document chunks page >= 1 with a section, catalog chunks page NULL); every seeded entity stored with a gapless ordinal run and none among the failed records; stored subset of active and counts equal; scope all stores chunks of clinics outside the corpus clinics; no `patient`, `appointment` or `slot` column in `generations`, `documents`, `chunks`; no active chunk trips `find_patient_shaped`; seeded clinic chunks carry no slot word or ISO date; runs B and C leave chunks, generations and documents byte-identical (id, xmin).
- Prometheus (reloaded with SIGHUP): both `knowledge-worker:9100` and `:9464` targets `up`.

## Success criteria reading (A19)

Criterion 2: every document chunk carries a non-null page (244 of 244), every catalog chunk stores page NULL (28,614 of 28,614), no page fabricated; owner-confirmed amendment A19. Criterion 3 with scope "all" per A23: one logical record per active entity, stored whole; only 1,388 entities failing the name safety checks are absent and are reported per id. Criterion 4: every run is a Temporal workflow with per-document status; a repeat run writes nothing.

## Docker memory and images

| Snapshot | Containers | Total | VM share |
|----------|-----------|-------|----------|
| Before (`05-DOCKER-STATS-BEFORE.json`) | 29 | 6.02 GB | 73.22 percent |
| After full run, worker idle (`05-DOCKER-STATS-AFTER.json`) | 30 | 6.32 GB | **76.85 percent** (under the Phase 4 rule of about 85 percent) |

knowledge-worker final `mem_limit` = `memswap_limit` = **384m** (peak 326.8 MiB, no raise). Image sizes: smarthealth-knowledge and smarthealth-knowledge-worker 1.16 GB each (same layers; was 1.15 GB, the corpus adds 208 KB), provider 1.04 GB.

## Deviations from Plan

### Auto-fixed or adapted

1. **[Rule 3 - Blocking] `format_result` signature.** The plan lists only `format_result(result)` but its output needs `run_id` and `status`, which a `CorpusResult` does not carry. Signature is `format_result(result, *, run_id="", status="completed")`, plus `format_failure(error, *, run_id)` for a failed run (the 7 published keys plus `error_type`). Tests pin the exact key set.
2. **[Rule 2 - Missing critical functionality] `ensure_audit_indexes` in the worker.** `audit_run` writes to Mongo with a dedupe key; the visit worker ensures the audit indexes at start-up and the knowledge worker needed the same so the run-audit dedupe index exists even when no API replica has started first. Idempotent; the plan's `depends_on` already includes mongo.
3. **Seed script: 429 handling.** The gateway limits 300 requests a minute and the seed pages through about 62 clinic pages; `_send` waits and retries a 429 up to 6 times rather than failing (the loadtest seed fails with a hint).
4. **e2e run reuse.** The repeat test uses the full-run test's settled run as run A when it exists (saves one full run); run B must be all-unchanged and snapshots equal, run C equal on all three tables, as the plan requires.

### Environment observations (not defects)

- Jaeger is not running in the local stack (`jaeger:4317` does not resolve); the OpenTelemetry exporter logs a retry warning from every service. Pre-existing and out of scope.

## Step R

Not needed: `false 0` after the measured run at 384m.

## Semgrep

**Passed.** `semgrep --config p/python --metrics=off services/knowledge/worker.py services/knowledge/ingest_cli.py scripts/seed_corpus_clinics.py infra/docker-compose.yml`: 151 rules on 3 Python targets, 0 findings (the plan's literal `--config auto` is rejected together with `--metrics=off`; Compose YAML has no Python rules). No action needed.

## Rollback

- Remove the worker: `docker compose -f infra/docker-compose.yml rm -sf knowledge-worker`; `git revert dfa3db0 7b946ba bdfa962` restores Compose, Prometheus, the Dockerfile and the pins (the budget returns to 251 of 297); the seed commit `93825c6` is additive.
- Data: the generation swap is reversible by re-running ingestion with another scope; to drop the live index, retire the sources (the repository `retire_source`) rather than deleting rows. No migration was made in this plan, so no schema rollback exists. The seeded clinics are ordinary catalog rows; deactivate through the admin API if unwanted (no row delete).
- Prometheus: revert `infra/prometheus.yml` and send SIGHUP.

## Known Stubs

None.

## Threat Surface

T-05-29 mitigated (secret mounted only in identity, knowledge, knowledge-worker; test pins the set; no published port). T-05-30 mitigated (3 + 2 pool, budget 256 of 297 derived by test). T-05-31 mitigated (384m, peak 326.8 MiB, `false 0`). T-05-45 mitigated (measured 13.03 s, 300 s start-to-close, 120 s heartbeat). T-05-43 mitigated (scope all pinned; e2e proves a non-corpus clinic is stored). T-05-32 mitigated (CLI prints ids and counts; key set pinned). T-05-34 mitigated (quiet-logger test). T-05-SC: no package added. No new threat flags: the only new network surface is the internal worker with no port.

## Self-Check: PASSED

- Files exist: worker.py, ingest_cli.py, seed_corpus_clinics.py, the three test files, both stats snapshots.
- Commits found: bdfa962, 93825c6, 7b946ba, dfa3db0 (`git rev-list --count` from the persisted ledger: 4).
