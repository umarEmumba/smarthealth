---
phase: "5"
slug: "corpus-and-ingestion"
status: draft
nyquist_compliant: false
wave_0_complete: false
created: "2026-12-08"
---

# Phase 5 — Validation Strategy

> Per-phase validation contract for feedback sampling during execution. Source: `05-RESEARCH.md` section "Validation Architecture".

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | pytest 9.1.1 + pytest-asyncio 1.4.0 (`asyncio_mode = "auto"`) |
| **Config file** | `pyproject.toml` (`[tool.pytest.ini_options]`, markers `integration`, `e2e`) |
| **Quick run command** | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge -q -x -m "not e2e"` |
| **Full suite command** | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest -q -m "not e2e"`, then `python scripts/compare_test_outcomes.py .planning/phases/04-knowledge-foundation/04-TEST-FINAL.txt <new>` |
| **Estimated runtime** | Half A sub-packages under 30 s each; `tests/knowledge` about 75 s at the Phase 4 baseline |

---

## Sampling Rate

- **After every task commit:** the quick command for the touched package (`tests/knowledge/<subpackage>`)
- **After every plan wave:** `pytest tests/knowledge tests/provider/test_availability_export.py tests/libs/test_dependency_extras.py tests/libs/test_postgres_registry.py tests/libs/test_service_isolation.py tests/infra -q -m "not e2e"`
- **Before `/gsd-verify-work`:** full non-e2e suite and the e2e selection green, "no new failures" against `04-TEST-FINAL.txt`; Semgrep and `atlas-code-reviewer-agent` gate
- **Max feedback latency:** 30 seconds for Half A tasks; 120 seconds for Half B

---

## Per-Task Verification Map

Filled in by the planner from the plans' `<automated>` commands. Requirement-level map:

| Requirement | Behavior | Test Type | Automated Command | File Exists |
|-------------|----------|-----------|-------------------|-------------|
| ING-01 | Two-process byte-identical PDFs; four hard cases; strict manifest; coverage of clinic A / B / network / staff / admin | unit + subprocess | `pytest tests/knowledge/corpus -x` | ❌ W0 |
| ING-02 | Column order, table header joined once, furniture dropped (incl. 2-page doc), hidden text, `OcrRequiredError` with id and page, no text | unit (named fixtures) | `pytest tests/knowledge/parsing -x` | ❌ W0 |
| ING-03 | Real-tokenizer budget, zero truncated, chunk shapes, stable keys, hash covers audience and clinic, tokenizer asset sha256 | unit + integration | `pytest tests/knowledge/chunking -x` | ❌ W0 |
| ING-04 | Allow-list renderer, decoy fields absent, one record per active entity, new Provider route caller matrix | unit + integration | `pytest tests/knowledge/records tests/provider/test_availability_export.py -x` | ❌ W0 |
| ING-05 | Migration, idempotent re-run (xmin), partial change, kill recovery, workflow ids, per-document status, worker config, Compose budget | integration | `pytest tests/knowledge/ingest tests/knowledge/test_migrations.py tests/knowledge/test_worker_config.py -x` | ❌ W0 |
| ING-06 | Canary absent from store, logs, metrics and Temporal history; architecture and Half A purity tests | integration (default run) | `pytest tests/knowledge/test_phi_canary.py tests/knowledge/test_no_patient_client.py tests/knowledge/test_half_a_purity.py -x` | partly |
| Golden set | Schema, bucket minimums, expected documents exist, marked for human review | unit | `pytest tests/knowledge/test_golden_set.py -x` | ❌ W0 |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

- [ ] Legitimacy checkpoint, then `pip install -e ".[knowledge,corpus,dev]"` into `.venv` (none of pgvector, pdfplumber, semchunk, tokenizers, reportlab is installed yet)
- [ ] `tests/knowledge/{corpus,parsing,chunking,records,ingest}/` packages with `__init__.py`; shared fixtures: fake token counter, fake embedder, per-test schema fixture, log and Temporal-history capture fixture
- [ ] Named hard-case fixtures built by the generator (two-column, table-span, furniture, image-only incl. header/footer, hidden-text incl. render mode 3)
- [ ] Vendored `services/knowledge/assets/minilm-l6-v2/tokenizer.json` with its sha256 test
- [ ] Update the eight existing tests named in research Pitfall 11 in the same commits as their production changes
- [ ] Catalog seed script and its e2e use

---

## Manual-Only Verifications

| Behavior | Requirement | Why Manual | Test Instructions |
|----------|-------------|------------|-------------------|
| Golden-query set v0 reviewed by a human before Phase 6 scores it | RET-04 input (D-36) | The expected answers must not be written or tuned by the embedder or its author | Owner reads `data/golden/golden_queries_v0.yaml` against the corpus and signs off in the plan summary |
| Package legitimacy for reportlab, pdfplumber, semchunk, tokenizers | ING-01..03 | Owner approval gate (precedent 04-05) | `checkpoint:human-verify` before install |

---

## Validation Sign-Off

- [ ] All tasks have `<automated>` verify or Wave 0 dependencies
- [ ] Sampling continuity: no 3 consecutive tasks without automated verify
- [ ] Wave 0 covers all MISSING references
- [ ] No watch-mode flags
- [ ] Feedback latency under 30 s (Half A)
- [ ] `nyquist_compliant: true` set in frontmatter

**Approval:** pending
