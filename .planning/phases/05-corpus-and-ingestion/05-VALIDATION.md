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

- **After every task commit:** the task's own targeted `<automated>` command (the touched test modules), never the full suite; the full non-e2e suite and the e2e selection run only in the two tasks labelled "phase gate" (05-08 Task 3 real stack, 05-09 Task 3)
- **After every plan wave:** `pytest tests/knowledge tests/provider/test_availability_export.py tests/libs/test_dependency_extras.py tests/libs/test_postgres_registry.py tests/libs/test_service_isolation.py tests/infra -q -m "not e2e"`
- **Before `/gsd-verify-work`:** full non-e2e suite and the e2e selection green, "no new failures" against `04-TEST-FINAL.txt`; Semgrep and `atlas-code-reviewer-agent` gate
- **Max feedback latency:** 30 seconds for Half A tasks; 120 seconds for Half B

---

## Per-Task Verification Map

Filled in by the planner from the plans' `<automated>` commands (all prefixed `OTEL_SDK_DISABLED=true .venv/bin/python -m`, run from the repository root). Requirement-level map:

| Requirement | Behavior | Test Type | Automated Command | File Exists |
|-------------|----------|-----------|-------------------|-------------|
| ING-01 | Two-process byte-identical PDFs; four hard cases; strict manifest; coverage of clinic A / B / network / staff / admin | unit + subprocess | `pytest tests/knowledge/corpus -q` | ❌ W0 (05-01) |
| ING-02 | Column order, table header joined once, furniture dropped (incl. 2-page doc), hidden text, `OcrRequiredError` with id and page, no text | unit (named fixtures) | `pytest tests/knowledge/parsing -q` | ❌ W0 (05-02) |
| ING-03 | Real-tokenizer budget, zero truncated, chunk shapes, stable keys unique by construction (occurrence suffix ~n, part suffix ~pk, A26b), hash covers audience and clinic, tokenizer asset sha256; page per A19 (documents non-null, records NULL for record and record-N parts per A23, enforced by Chunk and ck_chunks_page_a19) | unit + integration | `pytest tests/knowledge/chunking tests/knowledge/store -q` | ❌ W0 (05-03, 05-06) |
| ING-04 | Allow-list renderer, decoy fields absent, one logical record per active entity split into budget-sized parts with every name and window kept (A23, worst case 120-character names and 21 windows), name bounds in characters and tokens, per-record safety-failure isolation, new Provider route caller matrix | unit + integration | `pytest tests/knowledge/records tests/knowledge/test_phi_guard.py tests/provider/test_availability_export.py -q` | ❌ W0 (05-04, 05-10) |
| ING-05 | Migration, swap invariants (xmin), partial change, removal recomputed at activation from stored candidate keys (A26c), multi-part records diffed as one unit (A23), workflows, per-document status, one error-type table (A26a), worker config, Compose budget, kill recovery | integration | `pytest tests/knowledge/test_migrations.py tests/knowledge/store tests/knowledge/ingest tests/knowledge/test_worker_config.py -q` | ❌ W0 (05-06..05-09) |
| ING-05 (real stack) | Full run visible in Temporal with child statuses; scope "all" (A14); stored-versus-active counts per entity type with active minus stored equal to failed safety records (A23); repeat run writes nothing | e2e (phase gate) | `SMARTHEALTH_E2E_REQUIRE_STACK=1 pytest tests/e2e/test_knowledge_ingest.py -m e2e -q` | ❌ W0 (05-08) |
| ING-06 | Canary absent from store, logs, metrics and Temporal history over six channels including a manifest-pinned PDF refused by the staging detector (A16); architecture and Half A purity tests | default run (no marker) | `pytest tests/knowledge/ingest/test_phi_canary.py tests/knowledge/ingest/test_activities.py tests/knowledge/test_no_patient_client.py tests/knowledge/test_half_a_purity.py -q` | partly (05-03, 05-07, 05-09) |
| Golden set (D-35, RET-04 input) | Schema, bucket minimums, expected documents exist, role-to-audience table checked for every role (A18), manifest pin, human review recorded | unit + checkpoint | `pytest tests/knowledge/test_golden_set.py -q` | ❌ W0 (05-05) |

Per-task map:

| Task | Plan | Wave | Requirement | Threat Ref | Automated Command | Status |
|------|------|------|-------------|------------|-------------------|--------|
| 05-01-T1 | 05-01 | 1 | ING-01 | T-05-SC | checkpoint (blocking-human legitimacy, one verdict per package, A17) | ⬜ pending |
| 05-01-T2 | 05-01 | 1 | ING-01 | T-05-01, T-05-SC | `python scripts/generate_corpus.py --check && pytest tests/knowledge/corpus/test_generator_determinism.py tests/libs/test_dependency_extras.py -q` | ⬜ pending |
| 05-01-T3 | 05-01 | 1 | ING-01 | T-05-01..04 | `python scripts/generate_corpus.py --check && pytest tests/knowledge/corpus -q` | ⬜ pending |
| 05-04-T1 | 05-04 | 1 | ING-04, ING-06 | T-05-14, T-05-15 | `pytest tests/knowledge/test_phi_guard.py tests/knowledge/records -q` (includes the long-provider split into parts, A23) | ⬜ pending |
| 05-04-T2 | 05-04 | 1 | ING-04, ING-06 | T-05-14..16, T-05-40 | `pytest tests/knowledge/records -q` (split without dropping items, worst case, name token bound, safety-only failures, A23) | ⬜ pending |
| 05-02-T1 | 05-02 | 2 | ING-02 | T-05-06 | `pytest tests/knowledge/parsing/test_hard_cases.py -q` | ⬜ pending |
| 05-02-T2 | 05-02 | 2 | ING-02 | T-05-05, T-05-08 | `pytest tests/knowledge/parsing/test_hard_cases.py -q` | ⬜ pending |
| 05-02-T3 | 05-02 | 2 | ING-02 | T-05-05 | `pytest tests/knowledge/parsing -q` | ⬜ pending |
| 05-05-T1 | 05-05 | 2 | RET-04 input (D-35, A18) | T-05-17, T-05-18 | `pytest tests/knowledge/test_golden_set.py -q` | ⬜ pending |
| 05-05-T2 | 05-05 | 2 | golden set (D-36) | T-05-17 | checkpoint (blocking-human review) | ⬜ pending |
| 05-05-T3 | 05-05 | 2 | golden set (D-36) | T-05-17 | `pytest tests/knowledge/test_golden_set.py -q` plus the reviewed-status check | ⬜ pending |
| 05-06-T1 | 05-06 | 2 | ING-05 | T-05-22 | checkpoint (one-way decision, vector(384)) | ⬜ pending |
| 05-06-T2 | 05-06 | 2 | ING-05, ING-03 | T-05-21, T-05-22 | `pytest tests/knowledge/test_migrations.py tests/knowledge/store/test_generations.py tests/libs/test_service_isolation.py -q` and `alembic current` in the live container | ⬜ pending |
| 05-06-T3 | 05-06 | 2 | ING-05, ING-03 | T-05-19, T-05-20 | `pytest tests/knowledge/store -q` (includes test_page_round_trip_follows_a19 with record-N parts, test_removed_keys_are_recomputed_at_activation, test_record_parts_are_diffed_as_one_unit and the on_batch callback; A19, A21, A23, A26c) | ⬜ pending |
| 05-10-T1 | 05-10 | 2 | ING-04 | T-05-12, T-05-13 | `pytest tests/provider/test_availability_export.py tests/knowledge/test_catalog_client.py -q` | ⬜ pending |
| 05-10-T2 | 05-10 | 2 | ING-04 | T-05-12, T-05-13 | `pytest tests/provider/test_availability_export.py tests/provider/test_catalog_export.py -q` | ⬜ pending |
| 05-03-T1 | 05-03 | 3 | ING-03 | T-05-09 | `pytest tests/knowledge/chunking/test_tokenizer_asset.py tests/knowledge/chunking/test_corpus_budget.py tests/embedder/test_api.py -q` | ⬜ pending |
| 05-03-T2 | 05-03 | 3 | ING-03, ING-04 | T-05-10, T-05-11, T-05-40 | `pytest tests/knowledge/chunking -q` (unique ordinals by construction, A26b; one chunk per record part, real-tokenizer worst case and minimal part, A23) | ⬜ pending |
| 05-03-T3 | 05-03 | 3 | ING-03 (D-01) | n/a | `pytest tests/knowledge/test_half_a_purity.py tests/knowledge/test_no_patient_client.py -q` | ⬜ pending |
| 05-07-T1 | 05-07 | 4 | ING-05, ING-06 | T-05-23, T-05-27, T-05-41 | `pytest tests/knowledge/ingest/test_activities.py -q` | ⬜ pending |
| 05-07-T2 | 05-07 | 4 | ING-05 | T-05-25, T-05-26 | `pytest tests/knowledge/ingest/test_document_ingest.py -q` (workflow and embedder-client contract tests in one module, A22; test_error_type_table_is_the_single_source, A26a) | ⬜ pending |
| 05-07-T3 | 05-07 | 4 | ING-05, ING-04, ING-02, ING-03 | T-05-24, T-05-28, T-05-42, T-05-44, T-05-46 | `pytest tests/knowledge/ingest/test_corpus_workflow.py -q` (includes A21 heartbeat, failure-cap, once-per-run and timeout-from-input tests, the A19 page assertions, test_oversized_entity_is_stored_whole_as_parts and test_bad_catalog_records_fail_alone with safety-only failures and stored-versus-active counts, A23) | ⬜ pending |
| 05-08-T1 | 05-08 | 5 | ING-05 | T-05-29, T-05-30, T-05-32, T-05-34, T-05-43 | `docker compose -f infra/docker-compose.yml config -q && pytest tests/knowledge/test_compose_knowledge.py tests/knowledge/test_worker_config.py tests/infra/test_prometheus_config.py tests/libs/test_postgres_registry.py::test_compose_connection_budget tests/libs/test_multiprocess_metrics.py tests/libs/test_dependency_extras.py -q` plus the one-document CLI run (format_result carries catalog_counts, A23, and ERROR_TYPES strings, A26a) | ⬜ pending |
| 05-08-T2 | 05-08 | 5 | ING-04 | T-05-43 | checkpoint (D-18 waiver, defaults to all, A14; never auto-resolved, A26f) | ⬜ pending |
| 05-08-T3 | 05-08 | 5 | ING-05, ING-04, ING-03 | T-05-31, T-05-32, T-05-43, T-05-45 | phase gate (real stack): `pytest tests/knowledge/test_seed_corpus_clinics.py tests/knowledge/test_compose_knowledge.py -q && SMARTHEALTH_E2E_REQUIRE_STACK=1 pytest tests/e2e/test_knowledge_ingest.py tests/e2e/test_knowledge_stack.py -m e2e -q` (A19 page assertions, A21 measured catalog-staging timeout pin, A23 every seeded entity stored and active minus stored equal to failed per entity type) | ⬜ pending |
| 05-08-R | 05-08 | 5 | ING-05 | T-05-31 | conditional Step R (only on OOM, A22): `pytest tests/knowledge/test_compose_knowledge.py -q && docker inspect --format '{{.State.OOMKilled}} {{.RestartCount}}' smarthealth-knowledge-worker-1` prints `false 0` | ⬜ pending (skipped when not needed) |
| 05-09-T1 | 05-09 | 6 | ING-06 | T-05-35, T-05-36 | `pytest tests/knowledge/ingest/test_phi_canary.py -q` | ⬜ pending |
| 05-09-T2 | 05-09 | 6 | ING-05, ING-06 | T-05-37, T-05-38 | `pytest tests/knowledge/ingest/test_kill_recovery.py tests/knowledge/test_no_patient_client.py tests/knowledge/test_compose_knowledge.py tests/knowledge/ingest/test_activities.py -q` | ⬜ pending |
| 05-09-T3 | 05-09 | 6 | all (phase gate) | T-05-39 | phase gate: `python scripts/compare_test_outcomes.py .planning/phases/04-knowledge-foundation/04-TEST-FINAL.txt .planning/phases/05-corpus-and-ingestion/05-TEST-FINAL.txt` plus the 05-SECURITY-GATE.json check (fixes only inside the listed fix scope, A26d) | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

- [ ] Legitimacy checkpoint with one verdict per package (A17), then one `pip install "<package>==<pin>"` per approved package plus `pgvector==0.5.1` into `.venv`, never an extras install (none of pgvector, pdfplumber, semchunk, tokenizers, reportlab is installed yet)
- [ ] `tests/knowledge/{corpus,parsing,chunking,records,ingest}/` packages with `__init__.py`; shared fixtures: fake token counter, fake embedder, per-test schema fixture, log and Temporal-history capture fixture
- [ ] Named hard-case fixtures built by the generator (two-column, table-span, furniture, image-only incl. header/footer, hidden-text incl. render mode 3)
- [ ] Vendored `services/knowledge/assets/minilm-l6-v2/tokenizer.json` with its sha256 test
- [ ] Update the eight existing tests named in research Pitfall 11 in the same commits as their production changes
- [ ] Catalog seed script and its e2e use
- [ ] `services/knowledge/phi_guard.py` with its test (05-04), shared by the name bounds and the staging detector (A16)

---

## Manual-Only Verifications

| Behavior | Requirement | Why Manual | Test Instructions |
|----------|-------------|------------|-------------------|
| Golden-query set v0 reviewed by a human before Phase 6 scores it, including the ROLE_AUDIENCES stand-in (A18) | RET-04 input (D-35, D-36) | The expected answers must not be written or tuned by the embedder or its author | Owner reads `data/golden/golden_queries_v0.yaml` against the corpus and signs off in the plan summary |
| Package legitimacy for reportlab, pdfplumber, semchunk, tokenizers | ING-01..03 | Owner approval gate (precedent 04-05), one verdict per package (A17) | `checkpoint:human-verify` before install (05-01 Task 1); only approved packages are installed, each by its pin |
| One-way vector(384) column | ING-05 (D-23) | One-way door rated in CONTEXT, taken in auto mode | `checkpoint:decision` before the migration (05-06 Task 1) |
| Live catalog scope waiver | ING-04 (D-18, SC3) | Scope is "all" by default (A14); only the owner may waive D-18, and run time is not a justification | `checkpoint:decision` defaulting to "all" and never auto-resolved (05-08 Task 2, A26f); the first full run is measured and its duration and stored-versus-active counts recorded (05-08 Task 3) |

---

## Validation Sign-Off

- [ ] All tasks have `<automated>` verify or Wave 0 dependencies
- [ ] Sampling continuity: no 3 consecutive tasks without automated verify
- [ ] Wave 0 covers all MISSING references
- [ ] No watch-mode flags
- [ ] Feedback latency under 30 s (Half A)
- [ ] `nyquist_compliant: true` set in frontmatter

**Approval:** pending
