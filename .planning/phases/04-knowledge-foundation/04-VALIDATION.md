---
phase: "04"
slug: "knowledge-foundation"
status: draft
nyquist_compliant: false
wave_0_complete: false
created: "2026-12-07"
---

# Phase 04 — Validation Strategy

> Per-phase validation contract for feedback sampling during execution. Source: `04-RESEARCH.md` § Validation Architecture.

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | pytest 9.1.1, pytest-asyncio (`asyncio_mode = "auto"`), pyyaml; markers `integration`, `e2e` |
| **Config file** | `pyproject.toml` `[tool.pytest.ini_options]`, `testpaths = ["tests"]` |
| **Quick run command** | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge tests/embedder tests/infra tests/gateway/test_routing.py tests/libs/test_postgres_registry.py::test_compose_connection_budget -x -q` |
| **Full suite command** | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/ -x -m "not e2e"` (needs live Postgres, Mongo, Redis) |
| **Estimated runtime** | quick ~5 s (static); full depends on stack state |

---

## Sampling Rate

- **After every task commit:** Run the quick run command
- **After every plan wave:** Run the full suite command with the stack up and idle
- **Before `/gsd-verify-work`:** Full suite green, or identical to the recorded pre-swap baseline (known caveats: macOS fork SIGTRAP class; deselected `tests/provider/test_provider_tracer.py::test_admin_registers_provider_through_gateway`), plus data-intact diff and recorded benchmark file
- **Max feedback latency:** 10 seconds for quick run

---

## Per-Task Verification Map

| Req | Behavior | Test Type | Automated Command | File Exists |
|-----|----------|-----------|-------------------|-------------|
| KNW-01 | Compose pins exact image; `db-init` stays stock; no `bookworm`/`latest`/`down -v` in infra files | static | `pytest tests/infra/test_pgvector_bootstrap.py -k static` | ❌ W0 |
| KNW-01 | Bootstrap lists `knowledge`, creates extension; db-init has password env; migration has no `CREATE EXTENSION` | static | same file | ❌ W0 |
| KNW-01 | `knowledge_db` has `vector`; every old DB keeps its tables | integration + script | `pytest tests/infra/test_pgvector_bootstrap.py -m integration`; integrity snapshot diff | ❌ W0 |
| KNW-02 | 401 without token, 200 with valid token through gateway | integration | `pytest tests/knowledge/test_status.py` | ❌ W0 |
| KNW-02 | Own Alembic revision applies under `knowledge_svc`, idempotent | integration | `pytest tests/knowledge/test_migrations.py` | ❌ W0 |
| KNW-02 | Other roles refused on `knowledge_db`; knowledge role refused elsewhere | integration | `pytest tests/libs/test_service_isolation.py::test_database_roles_are_isolated` | edit existing |
| KNW-02 | Gateway route row, `/internal` absent, Dockerfile CMD contract | static | `pytest tests/gateway/test_routing.py tests/libs/test_multiprocess_metrics.py` | edit existing |
| KNW-03 | `/embed` contract (modes, limits, 422/413, 503, no text in logs) | unit (fake backend) | `pytest tests/embedder/test_api.py` | ❌ W0 |
| KNW-03 | Real model: dim 384, unit norm, query instruction, truncated flag | unit (`importorskip`) | `pytest tests/embedder/test_model.py` | ❌ W0 |
| KNW-03 | Compose declares mem/cpu limits, thread env, offline flags, no ports | static | `pytest tests/embedder/test_compose_limits.py` | ❌ W0 |
| KNW-03 | Offline start and benchmark numbers recorded | operational | `docker run --rm --network none <embedder image> python -m services.embedder.selfcheck`; `scripts/embedder_bench.py` | ❌ W0 |
| KNW-04 | 401 none / 401 wrong audience / 403 other service / 403 user / 200 knowledge on all export routes | integration | `pytest tests/organization/test_catalog_export.py tests/provider/test_catalog_export.py` | ❌ W0 |
| KNW-04 | Identity mint: knowledge may get `organization`, `provider`; `patient` 403 | integration | `pytest tests/identity/test_knowledge_client.py` | ❌ W0 |
| KNW-04 | Knowledge has no Patient client (AST, Compose env, audiences) | static | `pytest tests/knowledge/test_no_patient_client.py` | ❌ W0 |
| KNW-05 | Connection budget 251 of 297, comment matches | static | `pytest tests/libs/test_postgres_registry.py::test_compose_connection_budget -s` | edit existing |
| KNW-05 | Prometheus jobs and ports | static | `pytest tests/infra/test_prometheus_config.py tests/infra/test_compose_ports.py` | edit existing |
| KNW-05 | Whole suite green vs recorded baseline | full | full suite command | existing |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

- [ ] Baseline: stack brought to idle, `docker stats` "before" snapshot, full non-e2e suite run recorded, DB integrity snapshot, cold volume backup
- [ ] `tests/knowledge/__init__.py` and conftest; `tests/embedder/__init__.py` and a `FakeBackend`
- [ ] `tests/conftest.py`: add `knowledge` to `HARNESS_SERVICES` and `SERVICE_CLIENTS`
- [ ] `libs/config.py`: `knowledge_service_url`
- [ ] `scripts/generate_service_secrets.py`: skip-existing mode, then `knowledge.secret`
- [ ] No pytest install needed; real-model tests import `fastembed` lazily with `importorskip`

---

## Manual-Only Verifications

| Behavior | Requirement | Why Manual | Test Instructions |
|----------|-------------|------------|-------------------|
| Embedder throughput and peak RSS on a quiet VM | KNW-03 | Depends on host load; research numbers were taken under Kafka Connect CPU contention | Bring stack to idle, run `scripts/embedder_bench.py`, record JSON and fallback decision |
| Image swap rehearsal on a volume clone, then live swap | KNW-01 | Destructive on live volume; needs cold tarball first | Follow plan runbook; compare integrity snapshots |

---

## Validation Sign-Off

- [ ] All tasks have `<automated>` verify or Wave 0 dependencies
- [ ] Sampling continuity: no 3 consecutive tasks without automated verify
- [ ] Wave 0 covers all MISSING references
- [ ] No watch-mode flags
- [ ] Feedback latency < 10s
- [ ] `nyquist_compliant: true` set in frontmatter

**Approval:** pending
