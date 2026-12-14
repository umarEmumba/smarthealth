# SmartHealth Part B PRD: knowledge retrieval (Week 4)

This is the Part B product requirements document that the Part B problem statement (`docs/smarthealth_part_b.md`, "Expected Outcomes") asks for: AI use cases, functional and non-functional requirements, delivery milestones and feature traceability. It covers the Week 4 milestone (v2.0): data preparation and retrieval. It states what the code does and what was measured, and it lists every unverified item next to the claim it qualifies.

## Summary

- Week 4 built the Content / Data Preparation Workflow: synthetic clinic PDFs and operational catalog records are parsed, chunked, embedded by a local model, stored in pgvector and searchable through `POST /api/knowledge/search`, with role and clinic scope applied in the same SQL statement as the vector search.
- Changed operational data reaches the index by two routes: a scheduled catalog sync that re-embeds only records whose content hash changed, and an idempotent consumer of `provider.schedule_changed`.
- Measured on 2026-12-14 on one developer host: KNFR-01 and KNFR-03 are met; KNFR-02 and KNFR-04 are not met. A missed target is recorded as missed and no floor was lowered.
- Not done in Week 4: the embedder outage and slow-stage drills were not run, the full regression (D-15) was not run, the Debezium leg is unverified and Phase 7 verification is human_needed. Each is stated again under "Limits of this document".
- Week 5 is not built: the assistant (contextual Q&A), engagement and recommendation support, report and summary generation, and streaming responses.
- Evidence lives in `docs/knowledge-nfr.md` (numbers and verdicts), `docs/knowledge-retrieval-decisions.md` (decisions) and the traceability table below.

## AI use cases

The five use cases of the Part B problem statement and where each stands. Only the data preparation workflow and the retrieval foundation exist; everything that generates text is Week 5.

| Use case | Source heading | Status | Requirements |
|----------|----------------|--------|--------------|
| Content / Data Preparation Workflow | Content / Data Preparation Workflow | Built in Week 4 | ING-01 to ING-06, FRESH-01, FRESH-02, KNW-01 to KNW-05 |
| Contextual Patient Q&A | Contextual Patient Q&A | Not built (Week 5); the retrieval foundation (scoped search) and the LangChain adapter are built | RET-01 to RET-05, RET-07 and RET-08 for retrieval; the assistant itself is AST-01.. (Week 5, not in v2.0) |
| Engagement & Recommendation Support | Engagement & Recommendation Support | Not built (Week 5) | AST-01.. (Week 5, not in v2.0) |
| Report & Summary Generation | Report & Summary Generation | Not built (Week 5) | AST-01.. (Week 5, not in v2.0) |
| Smooth Real-Time Interactions (streaming) | Smooth Real-Time Interactions | Not built (Week 5) | AST-01.. (Week 5, not in v2.0) |

## Functional requirements

One line per v2.0 requirement with its status. The status is the same as in the traceability table, where the code and test paths are.

### Foundation

- KNW-01 Complete. The shared Postgres runs the pgvector image; `knowledge_db` exists with the `vector` extension created at bootstrap.
- KNW-02 Complete. A `knowledge` service with its own database role and migrations runs behind the gateway and verifies JWTs from the JWKS.
- KNW-03 Complete. A separate `embedder` container serves a locally baked model under a memory limit and thread caps.
- KNW-04 Complete. The knowledge service reads clinic, department and provider data only through guarded internal export routes and has no Patient service client.
- KNW-05 Complete: accepted as no worse than baseline (v1.0 e2e suite still red at 54 ids).

### Ingestion

- ING-01 Complete. A seeded generator produces synthetic clinic PDFs with hard cases.
- ING-02 Complete. PDFs are parsed with structure kept and page furniture stripped; an image-only page fails loudly.
- ING-03 Complete. Chunking is by document type within a token budget, with provenance on every chunk.
- ING-04 Complete. Clinics, departments, providers and availability templates are rendered to one text record per entity; no appointment, slot or patient-linked field is embedded.
- ING-05 Complete. Ingestion is idempotent and recoverable, with a generation swap in one transaction, run as Temporal workflows.
- ING-06 Complete. A PHI canary test covers the vector store and the logs.

### Freshness

- FRESH-01 Complete: Phase 7 verification is human_needed. A scheduled catalog sync re-embeds only changed records and hides deactivated ones.
- FRESH-02 Complete: Phase 7 verification is human_needed, and the Provider-outbox-to-Kafka (Debezium) leg is unverified. An idempotent consumer of `provider.schedule_changed` with a dead-letter topic marks providers for re-embedding.

### Retrieval

- RET-01 Complete. `POST /api/knowledge/search` returns scored, cited chunks and never the vectors.
- RET-02 Complete. Role visibility and clinic scope come from the token and are applied in the same SQL statement as the vector search.
- RET-03 Complete. A filtered search returns k results whenever k matching chunks exist; the live HNSW recall limit is open (see KNFR-02).
- RET-04 Complete. A golden-query set is scored against keyword and random baselines, with a calibrated abstain threshold; the real-model gate needs the Compose stack.
- RET-05 Complete. Request size and query length are bounded and an unavailable embedder answers 503.
- RET-06 Complete as defined; KNFR-02 and KNFR-04 not met. Each retrieval NFR is defined, single-sourced and measured, and recorded as met or not met.
- RET-07 Complete. Search is also exposed as a `langchain-core` retriever adapter over the same scoped code.
- RET-08 Complete: passed on one live run. One end-to-end test returns cited, correctly scoped answers through the gateway for a staff user and a public user; the staff assertion depends on live ANN recall.

### Observability

- KOBS-01 Complete: drills not run (diagnosis of an induced failure not shown). Metrics and spans exist and were seen on the live stack.
- KOBS-02 Complete: owner checked the rendered dashboard, recorded in 08-VERIFICATION.

### Documentation

- KDOC-01, KDOC-02 and KDOC-03: Phase 9 verified 2026-12-14. KDOC-02 carries an accepted deviation: the rollback half of ROADMAP criterion 2 is met only as a documented revert-and-re-ingest (no re-activation tool, no live rehearsal), accepted by the owner. The full regression (D-15) was not run (OD-9-4). This PRD is KDOC-03.

## Non-functional requirements (measured 2026-12-14)

The four retrieval NFRs, with the numbers copied from `docs/knowledge-nfr.md`. The verdict is the one on that page; a test compares the two.

| KNFR id | Requirement | Target | Measured | Verdict |
|---------|-------------|--------|----------|---------|
| KNFR-01 | Search latency | p95 at most 200 ms, p99 at most 500 ms, error rate at most 1 percent, at 4 requests per second | p95 67.8, 53.2 and 51.0 ms; p99 245.2, 284.5 and 152.5 ms; error rate 0 in 3 runs of 480 requests | met |
| KNFR-02 | Golden relevance on the live index | hit@3 0.85, hit@5 0.9, MRR 0.75 | hit@3 0.6389, hit@5 0.6944, MRR 0.5542 on the live index | not met |
| KNFR-03 | Ingest throughput | embed stage at least 10 chunks per embed-second; full sync rounds within 60 s | 55.1 chunks per embed-second; 98.5 percent of full sync rounds within the allowance | met |
| KNFR-04 | Freshness delay | event path within 120 s; scheduled path within 960 s | event path 43.8 s and overlap case 13.8 s (single samples); 68 ok full rounds in 24 h against 90 of 96 required; the 900 s wait was never observed end to end | not met |

`loadtest/knowledge_nfr.json` is the single source of the targets. Every measurement is from one developer host (a laptop-class Docker Desktop VM with the load generator on the same host), so the figures say how the service behaved there and are not a production claim. KNFR-04 is not met on the 24 h cadence rule because the full Schedule had run for about 14 h; the event path and overlap case are single samples inside 120 s.

## Delivery milestones

Dates are the completion dates in the ROADMAP Progress table.

| Phase | Scope | Requirements | Status | Completed |
|-------|-------|--------------|--------|-----------|
| 4 | Knowledge foundation: pgvector image, `knowledge_db`, knowledge service, embedder, catalog export routes | KNW-01 to KNW-05 | Complete (KNW-05 accepted as no worse than baseline) | 2026-12-08 |
| 5 | Corpus and ingestion: synthetic PDFs, parsing, chunking, catalog records, Temporal ingestion, PHI canary | ING-01 to ING-06 | Complete | 2026-12-11 |
| 6 | Scoped semantic search and relevance: cited search, filtered HNSW, golden set, bounds, LangChain adapter | RET-01 to RET-05, RET-07 | Complete | 2026-12-13 |
| 7 | Index freshness: scheduled catalog sync and the `provider.schedule_changed` consumer | FRESH-01, FRESH-02 | Executed; verification human_needed | - |
| 8 | Retrieval observability and measured NFRs: metrics, traces, dashboard, NFR measurements, end-to-end test | KOBS-01, KOBS-02, RET-06, RET-08 | Complete, with caveats: KNFR-02 and KNFR-04 not met, drills not run | 2026-12-14 |
| 9 | Part B documentation and decision record: architecture docs, README, ERD, dashboard, runbook, this PRD | KDOC-01 to KDOC-03 | Verified 2026-12-14, with an accepted deviation: criterion 2 rollback half (no re-activation tool, no live rehearsal); D-15 not run; ROADMAP completion pending | - |

## Part B decisions

The nine Week 4 decisions, each justified with its alternatives, assumptions and tradeoffs in `docs/knowledge-retrieval-decisions.md`. Some of the later items in that record (OD-7-2 to OD-7-8 and the Phase 8 list) are pending owner acceptance.

- PB-1 pgvector as the vector store: vectors live in the existing Postgres in their own database, so there is no extra service to run, back up or secure.
- PB-2 Local embedding model: a small open model is baked into the embedder image, so no text leaves the machine and no hosted API is called.
- PB-3 Own retrieval code with a LangChain adapter: retrieval is our own SQL and pgvector code; a thin `langchain-core` retriever adapter sits over it for Week 5, which adds LangGraph and the LLM provider.
- PB-4 Temporal over Celery for ingestion and sync: ingestion and sync are long, multi-step and must be resumable, so they run as Temporal workflows; Celery stays with notifications.
- PB-5 Separate memory-capped embedder: the model runs in its own container with a memory limit and thread caps so it cannot starve the other services.
- PB-6 De-identification and the appointment interpretation: appointments are treated as policy and vocabulary only; no appointment, slot or patient-linked field is embedded.
- PB-7 Availability as templates: provider availability is embedded as template text, not as slot rows, so live availability stays an API call at answer time.
- PB-8 SQL-level authorization: role visibility and clinic scope are applied in the same SQL statement as the vector search, so a result outside the caller's scope is never read.
- PB-9 Sync-plus-event freshness: a scheduled catalog sync is the backstop and a `provider.schedule_changed` consumer is the fast path; events carry ids and content is re-read from the export routes.

## Feature traceability

Each row maps one v2.0 requirement to the code that implements it and to the tests that cover it. Tests that need the Compose stack are listed in their own column so that a missing stack is not read as a failure. The ids are the 26 requirements of the "v2.0 Requirements" section of `.planning/REQUIREMENTS.md`; RET-09 and RET-10 are deferred and are not listed. Status cells carry their caveat in words: a requirement with an open gap is never shown as a plain Complete.

The traceability gate checks that each mapped path exists and that each test file defines tests; it does not prove that any test passes.

| ID | Status | Code | Tests (offline) | Tests (live stack) |
|----|--------|------|-----------------|--------------------|
| KNW-01 | Complete | `infra/postgres-init/create-service-databases.sh`, `infra/docker-compose.yml`, `scripts/pg_backup.sh`, `scripts/pg_restore_volume.sh` | `tests/infra/test_pgvector_bootstrap.py`, `tests/infra/test_pg_backup_scripts.py`, `tests/infra/test_db_integrity_snapshot.py` | `tests/e2e/test_knowledge_stack.py` |
| KNW-02 | Complete | `services/knowledge/app.py`, `services/knowledge/db.py`, `services/knowledge/api/status.py`, `services/knowledge/migrations/versions/knowledge_0001_baseline.py`, `services/gateway/routing.py` | `tests/knowledge/test_status.py`, `tests/knowledge/test_migrations.py`, `tests/knowledge/test_compose_knowledge.py`, `tests/libs/test_service_isolation.py`, `tests/gateway/test_routing.py` | `tests/e2e/test_knowledge_stack.py` |
| KNW-03 | Complete | `services/embedder/app.py`, `services/embedder/Dockerfile`, `libs/embedding.py`, `scripts/embedder_bench.py` | `tests/embedder/test_api.py`, `tests/embedder/test_model.py`, `tests/embedder/test_bench.py`, `tests/embedder/test_compose_limits.py` | none |
| KNW-04 | Complete | `services/organization/api/internal.py`, `services/provider/api/internal.py`, `services/knowledge/catalog_client.py`, `libs/auth/internal.py` | `tests/organization/test_catalog_export.py`, `tests/provider/test_catalog_export.py`, `tests/knowledge/test_catalog_client.py`, `tests/knowledge/test_no_patient_client.py`, `tests/identity/test_knowledge_client.py` | none |
| KNW-05 | Complete: accepted as no worse than baseline (v1.0 e2e suite still red at 54 ids) | `infra/docker-compose.yml`, `infra/prometheus.yml`, `scripts/compare_test_outcomes.py` | `tests/libs/test_postgres_registry.py`, `tests/infra/test_prometheus_config.py`, `tests/knowledge/test_compose_knowledge.py` | none |
| ING-01 | Complete | `scripts/generate_corpus.py`, `scripts/corpus_content.py`, `services/knowledge/corpus/manifest.py`, `data/corpus/manifest.json` | `tests/knowledge/corpus/test_generator_determinism.py`, `tests/knowledge/corpus/test_manifest.py` | none |
| ING-02 | Complete | `services/knowledge/parsing/pdf_parser.py` | `tests/knowledge/parsing/test_corpus_parse.py`, `tests/knowledge/parsing/test_hard_cases.py` | none |
| ING-03 | Complete | `services/knowledge/chunking/chunker.py`, `services/knowledge/chunking/tokens.py` | `tests/knowledge/chunking/test_chunker.py`, `tests/knowledge/chunking/test_corpus_budget.py`, `tests/knowledge/chunking/test_tokenizer_asset.py` | none |
| ING-04 | Complete | `services/knowledge/records/renderers.py`, `services/knowledge/phi_guard.py`, `services/knowledge/catalog_client.py` | `tests/knowledge/records/test_renderers.py`, `tests/knowledge/test_phi_guard.py`, `tests/knowledge/test_no_patient_client.py` | `tests/e2e/test_knowledge_ingest.py` |
| ING-05 | Complete | `services/knowledge/workflows/ingest.py`, `services/knowledge/activities/ingest.py`, `services/knowledge/repository/generations.py`, `services/knowledge/ingest_cli.py` | `tests/knowledge/ingest/test_document_ingest.py`, `tests/knowledge/ingest/test_corpus_workflow.py`, `tests/knowledge/ingest/test_kill_recovery.py`, `tests/knowledge/store/test_generations.py` | `tests/e2e/test_knowledge_ingest.py` |
| ING-06 | Complete | `services/knowledge/phi_guard.py`, `services/knowledge/activities/ingest.py` | `tests/knowledge/ingest/test_phi_canary.py`, `tests/knowledge/test_phi_guard.py` | none |
| FRESH-01 | Complete: Phase 7 verification is human_needed | `services/knowledge/workflows/sync.py`, `services/knowledge/activities/sync.py`, `services/knowledge/schedules.py`, `services/knowledge/worker.py` | `tests/knowledge/sync/test_catalog_sync.py`, `tests/knowledge/sync/test_deactivation_hidden.py`, `tests/knowledge/sync/test_schedules.py`, `tests/knowledge/sync/test_single_writer.py` | `tests/e2e/test_knowledge_freshness.py` |
| FRESH-02 | Complete: Phase 7 verification is human_needed; the Provider-outbox-to-Kafka (Debezium) leg is unverified | `services/knowledge/consumer.py`, `services/knowledge/repository/dirty.py`, `services/knowledge/migrations/versions/knowledge_0003_freshness.py`, `libs/events/catalog.py` | `tests/knowledge/consumer/test_consumer.py`, `tests/knowledge/consumer/test_consumer_dlq.py`, `tests/knowledge/store/test_dirty_queue.py`, `tests/knowledge/sync/test_burst_coalescing.py`, `tests/knowledge/sync/test_drain_rules.py` | `tests/e2e/test_knowledge_freshness.py` |
| RET-01 | Complete | `services/knowledge/api/search.py`, `services/knowledge/search/service.py`, `services/knowledge/search/models.py` | `tests/knowledge/search/test_search_api.py`, `tests/knowledge/search/test_query_canary.py` | none |
| RET-02 | Complete | `services/knowledge/scope.py`, `services/knowledge/search/repository.py` | `tests/knowledge/search/test_scope_matrix.py`, `tests/knowledge/test_scope.py` | none |
| RET-03 | Complete | `services/knowledge/search/repository.py`, `services/knowledge/search/service.py` | `tests/knowledge/search/test_filtered_hnsw.py`, `tests/knowledge/relevance/test_ann_diagnostic.py` | none (the live HNSW recall limit is open, see KNFR-02) |
| RET-04 | Complete | `services/knowledge/evaluate.py`, `services/knowledge/evaluation/runner.py`, `services/knowledge/evaluation/bar.py`, `data/golden/golden_queries_v0.yaml`, `data/golden/relevance_bar.json` | `tests/knowledge/relevance/test_broken_embedders.py`, `tests/knowledge/relevance/test_bar_pins.py`, `tests/knowledge/test_golden_set.py` | `tests/knowledge/relevance/test_real_model_bar.py` |
| RET-05 | Complete | `libs/body_limit.py`, `services/knowledge/app.py`, `services/knowledge/search/service.py` | `tests/knowledge/search/test_search_bounds.py` | none |
| RET-06 | Complete as defined; KNFR-02 and KNFR-04 not met | `loadtest/knowledge_nfr.json`, `scripts/measure_knowledge_nfr.py`, `scripts/live_golden_score.py`, `docs/knowledge-nfr.md` | `tests/loadtest/test_knowledge_nfr_consistency.py`, `tests/loadtest/test_measure_knowledge_nfr.py`, `tests/knowledge/relevance/test_live_golden_score.py` | none |
| RET-07 | Complete | `services/knowledge/retriever.py` | `tests/knowledge/search/test_retriever_adapter.py` | none |
| RET-08 | Complete: passed on one live run | `services/knowledge/api/search.py`, `services/knowledge/scope.py`, `services/gateway/routing.py` | none | `tests/e2e/test_knowledge_ingest.py::test_staff_and_public_users_get_cited_correctly_scoped_answers_through_the_gateway` |
| KOBS-01 | Complete: drills not run (diagnosis of an induced failure not shown) | `services/knowledge/search/metrics.py`, `services/embedder/app.py`, `infra/prometheus.yml`, `scripts/knowledge_drill.py` | `tests/knowledge/test_metric_labels.py`, `tests/infra/test_prometheus_config.py`, `tests/knowledge/test_knowledge_drill_script.py` | `tests/e2e/test_knowledge_metrics.py`, `tests/e2e/test_knowledge_trace.py` |
| KOBS-02 | Complete: owner checked the rendered dashboard, recorded in 08-VERIFICATION | `infra/grafana/dashboards/smarthealth-knowledge-retrieval.json` | `tests/infra/test_grafana_provisioning.py` | none |
| KDOC-01 | Phase 9: verified 2026-12-14; planner resolutions OD-9-2, OD-9-3 and OD-9-5 accepted by the owner; D-15 not run (OD-9-4) | `docs/architecture.md`, `docs/architecture.html`, `README.md`, `docs/erd.md`, `docs/erd.html`, `docs/knowledge-retrieval-decisions.md` | `tests/docs/test_phase3_docs.py`, `tests/docs/test_part_b_docs.py`, `tests/docs/test_part_b_readme_erd.py`, `tests/docs/test_part_b_decision_record.py`, `tests/docs/test_part_b_consistency.py` | none |
| KDOC-02 | Phase 9: verified 2026-12-14; criterion 2 rollback half accepted as a documented deviation (OD-9-1): no re-activation tool, no live rehearsal; D-15 not run (OD-9-4) | `docs/architecture-dashboard.html`, `docs/knowledge-runbook.md` | `tests/docs/test_dashboard.py`, `tests/docs/test_knowledge_runbook.py`, `tests/knowledge/chunking/test_model_change_hash.py` | none |
| KDOC-03 | Phase 9: verified 2026-12-14; planner resolutions OD-9-2 and OD-9-5 accepted by the owner; D-15 not run (OD-9-4) | `docs/part-b-prd.md` | `tests/docs/test_part_b_traceability.py` | none |

## Limits of this document

Each limit is stated next to the claim it qualifies above.

- The full non-e2e and e2e regression (D-15) was not run in Phase 8 or Phase 9 (OD-9-4); the owner runs it after the Week 5 work.
- The v1.0 e2e suite is still red at 54 ids because the Phase 3 Debezium slots are lost; KNW-05 was accepted as no worse than baseline, not as a green suite.
- The real-model relevance gate and the end-to-end tests need the Compose stack; none of them was run to produce this document.
- The embedder outage and slow-stage drills were not run (owner no-go in 08-08; the Phase 8 verification applied an owner override), so diagnosis of an induced failure is not shown.
- The Debezium (Provider-outbox-to-Kafka) leg of the freshness path is unverified (OD-7-3); the event path was measured from the Kafka produce.
- Phase 7 verification is human_needed, and test_deactivated_clinic_leaves_search is a carried flaky test.
- RET-08 passed on one live run, and its staff assertion depends on live ANN recall, so one pass does not show stability.
- The cause of the KNFR-02 miss is unproven; the live ANN overlap of about 0.614 is the leading suspect, and choosing exact mode or a REINDEX is an owner decision.
- OD-7-2 to OD-7-8 and the Phase 8 open-decision list remain pending owner acceptance; this document does not turn any of them into an accepted decision.
- This document records design intent on synthetic data only. It is not assessed against HIPAA or ISO/IEC 27001:2022 Annex A, and any such mapping is to be verified with the control owner against the official text.
