---
phase: "7"
slug: "index-freshness"
# status lifecycle: draft (seeded by plan-phase) → validated (set by validate-phase §6)
# audit-milestone §5.5 distinguishes NOT-VALIDATED (draft) from PARTIAL (validated + nyquist_compliant: false) (#2117)
status: draft
nyquist_compliant: true
wave_0_complete: false
created: "2026-12-13"
---

# Phase 7 — Validation Strategy

> Per-phase validation contract for feedback sampling during execution. Derived from the Validation Architecture section of 07-RESEARCH.md and the automated commands in plans 07-01 to 07-10.

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | pytest with `asyncio_mode = "auto"`; markers `integration` (live Postgres and Mongo) and `e2e` (full stack) |
| **Config file** | `pyproject.toml` `[tool.pytest.ini_options]` |
| **Quick run command** | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/sync tests/knowledge/consumer -q -m "not e2e"` |
| **Full suite command** | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge tests/infra tests/docs tests/events tests/libs/test_postgres_registry.py::test_compose_connection_budget -q -m "not e2e"` |
| **Estimated runtime** | quick ~60 seconds, full ~10 minutes |

---

## Sampling Rate

- **After every task commit:** Run the task's own `<automated>` command (each is a scoped pytest invocation, or the quick run command)
- **After every plan wave:** Run the full suite command plus `tests/knowledge/ingest tests/knowledge/store` (retention rule and worker wiring change)
- **Before `/gsd-verify-work`:** Full suite green, live e2e green on the stack, Semgrep and the code-review gate recorded
- **Max feedback latency:** 120 seconds for per-task commands. The live e2e suite (polls up to 240 s per test) is a wave/phase gate, not a per-task command; use `-k` subsets for per-task smoke.

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Threat Ref | Secure Behavior | Test Type | Automated Command | File Exists | Status |
|---------|------|------|-------------|------------|-----------------|-----------|-------------------|-------------|--------|
| 7-01-01 | 01 | 1 | FRESH-02 | T-07 | Claim and dirty marker in one transaction; replay is a no-op; extra payload fields never reach the marker | integration | `pytest tests/knowledge/consumer/test_consumer.py -q` | ❌ W0 | ⬜ pending |
| 7-01-02 | 01 | 1 | FRESH-02 | T-07 | Group and DLQ topic registered in catalog, script and docs | static | `pytest tests/docs/test_phase3_docs.py tests/docs/test_dashboard.py tests/infra/test_cdc_config.py tests/events/test_replay_dlq.py tests/knowledge/consumer/test_consumer.py -q` | ✅ edit | ⬜ pending |
| 7-01-03 | 01 | 1 | FRESH-02 | T-07 | Additive migration `knowledge_0003` with downgrade, applied on a scratch schema only (live store untouched until 07-07) | integration | `pytest tests/knowledge/store/test_dirty_queue.py tests/knowledge/test_migrations.py -q` | ❌ W0 | ⬜ pending |
| 7-02-01 | 02 | 1 | FRESH-01 | T-07 | Changed record re-embedded, searchable after sync | integration | `pytest tests/knowledge/sync/test_catalog_sync.py -q` | ❌ W0 | ⬜ pending |
| 7-02-02 | 02 | 1 | FRESH-01 | T-07 | No-change round embeds nothing; clinic name, time zone and department name edits searchable after one round; deactivated entities leave search | integration | `pytest tests/knowledge/sync/test_catalog_sync.py tests/knowledge/sync/test_deactivation_hidden.py -q` | ❌ W0 | ⬜ pending |
| 7-02-03 | 02 | 1 | FRESH-01 | T-07 | Single catalog writer; busy round is a skip | time-skipping Temporal | `pytest tests/knowledge/sync tests/knowledge/test_worker_config.py -q` | ❌ W0 | ⬜ pending |
| 7-03-01 | 03 | 1 | FRESH-01 | T-07 | Retention rule (catalog 0, document 1) | integration | `pytest tests/knowledge/store/test_generations.py tests/knowledge/ingest/test_corpus_workflow.py tests/knowledge/ingest/test_kill_recovery.py -q` | ✅ edit | ⬜ pending |
| 7-03-02 | 03 | 1 | FRESH-01 | T-07 | Purge tool with mandatory archive and executable restore (rollback script); recall script; BEFORE records captured at head knowledge_0002 | unit + script | `pytest tests/knowledge/test_maintenance.py tests/knowledge/test_recall_script.py -q` | ❌ W0 | ⬜ pending |
| 7-04-01 | 04 | 2 | FRESH-02 | T-07 | Malformed message dead-lettered, consumer carries on | unit | `pytest tests/knowledge/consumer -q` | ❌ W0 | ⬜ pending |
| 7-04-02 | 04 | 2 | FRESH-02 | — | "Not consumed" claims removed and guarded | static | `pytest tests/docs/test_phase3_docs.py tests/docs/test_dashboard.py -q` | ✅ edit | ⬜ pending |
| 7-05-01 | 05 | 2 | FRESH-02 | T-07 | Burst of events becomes one round and one embed | time-skipping Temporal | `pytest tests/knowledge/sync/test_burst_coalescing.py tests/knowledge/sync/test_catalog_sync.py tests/knowledge/sync/test_single_writer.py -q` | ❌ W0 | ⬜ pending |
| 7-05-02 | 05 | 2 | FRESH-02 | T-07 | Debounce, max wait, t0 clear rule | integration | `pytest tests/knowledge/sync/test_drain_rules.py -q` | ❌ W0 | ⬜ pending |
| 7-05-03 | 05 | 2 | FRESH-01, FRESH-02 | T-07 | Failed and busy rounds keep markers | time-skipping Temporal | `pytest tests/knowledge/sync -q` | ❌ W0 | ⬜ pending |
| 7-06-01 | 06 | 3 | FRESH-01, FRESH-02 | T-07 | Drain and full Schedules registered with pinned inputs | integration | `pytest tests/knowledge/sync/test_schedules.py tests/knowledge/test_worker_config.py -q` | ❌ W0 | ⬜ pending |
| 7-06-02 | 06 | 3 | FRESH-01, FRESH-02 | T-07 | Consumer in Compose and Prometheus within connection budget | static | `pytest tests/knowledge/test_compose_knowledge.py tests/infra/test_prometheus_config.py tests/libs/test_postgres_registry.py::test_compose_connection_budget -q` | ✅ edit | ⬜ pending |
| 7-07-01 | 07 | 4 | FRESH-01, FRESH-02 | T-07 | Backup and restorable pre-roll archive before the roll; live rollout; tracer event clears within promise | live | `pytest tests/events/test_emit_provider_schedule_changed.py -q` plus the plan's live checks (head, `07-ROLLOUT.json` restore dry run) | ❌ W0 | ⬜ pending |
| 7-07-02 | 07 | 4 | FRESH-01, FRESH-02 | T-07 | Worker memory over three rounds stays under limit | live | plan script over `07-ROUNDS.json`, then `pytest tests/knowledge/test_compose_knowledge.py -q` | ❌ W0 | ⬜ pending |
| 7-08-01 | 08 | 5 | FRESH-01 | T-07 | Backup, purge retired catalog generations only with an archive, restore dry run proves the rollback, AFTER state recorded | live | plan scripts over `07-PURGE.json` (including the `restore-purged-catalog` dry run) | ❌ W0 | ⬜ pending |
| 7-09-01 | 09 | 6 | FRESH-01, FRESH-02 | T-07 | Event path, replay and burst through the gateway; each dirty_sources assertion starts from a settled, snapshotted marker state | e2e | `SMARTHEALTH_E2E_REQUIRE_STACK=1 pytest tests/e2e/test_knowledge_freshness.py -m e2e -q -s -k "template_edit or replaying or burst"` | ❌ W0 | ⬜ pending |
| 7-09-02 | 09 | 6 | FRESH-01, FRESH-02 | T-07 | Scheduled path, deactivation, DLQ on per-test topics | e2e | per task (smoke): `SMARTHEALTH_E2E_REQUIRE_STACK=1 pytest tests/e2e/test_knowledge_freshness.py -m e2e -q -s -k "malformed_message"` plus `--collect-only` of both modules; wave gate: `SMARTHEALTH_E2E_REQUIRE_STACK=1 pytest tests/e2e/test_knowledge_freshness.py tests/e2e/test_knowledge_ingest.py -m e2e -q -s` | ❌ W0 | ⬜ pending |
| 7-09-03 | 09 | 6 | FRESH-01, FRESH-02 | — | Decision record and Key Decisions written (including idle drain cost and search latency during sync as Phase 8 measurements) | static | plan script over `docs/knowledge-retrieval-decisions.md` | ✅ edit | ⬜ pending |
| 7-10-01 | 10 | 7 | FRESH-01, FRESH-02 | T-07 | Regression against Phase 6 baseline; Semgrep | regression | `python scripts/compare_test_outcomes.py` (06-TEST-FINAL.txt vs 07-TEST-FINAL.txt) | ✅ | ⬜ pending |
| 7-10-02 | 10 | 7 | FRESH-01, FRESH-02 | T-07 | Code-review gate APPROVED | gate | plan script over `07-SECURITY-GATE.json` | ❌ W0 | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

- [ ] `tests/knowledge/sync/` package with `conftest.py` (reuse `ingest_env`, `FakeEmbedder`, `FakeCatalog`)
- [ ] `tests/knowledge/consumer/` package with a Kafka-free fixture over `tests/events/standins.py`
- [ ] ORM models for `dirty_sources` and `processed_events` and the `knowledge_0003` migration
- [ ] Committed recall measurement script under `scripts/` so before/after use the same method
- [ ] No new framework install

---

## Manual-Only Verifications

| Behavior | Requirement | Why Manual | Test Instructions |
|----------|-------------|------------|-------------------|
| OD-7-1 retired-row retention policy | FRESH-01 | Amends locked Phase 5 decision D-25 | Answer the 07-03 Task 0 checkpoint |
| Live purge go/no-go | FRESH-01 | Deletes live data | Answer the 07-08 Task 0 checkpoint after reviewing the backup |
| Provider outbox to Kafka leg | FRESH-02 | Debezium is down on this stack (OD-7-3) | Recorded as unverified in the decision record, pending owner acceptance (with OD-7-4 and the other unanswered open questions) |

---

## Validation Sign-Off

- [ ] All tasks have `<automated>` verify or Wave 0 dependencies
- [ ] Sampling continuity: no 3 consecutive tasks without automated verify
- [ ] Wave 0 covers all MISSING references
- [ ] No watch-mode flags
- [ ] Feedback latency < 120s per task (e2e is a wave gate)
- [ ] `nyquist_compliant: true` set in frontmatter

**Approval:** pending
