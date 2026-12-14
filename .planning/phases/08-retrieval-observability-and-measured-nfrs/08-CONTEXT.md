# Phase 8: Retrieval Observability and Measured NFRs - Context

**Gathered:** 2026-12-14
**Status:** Ready for planning
**Mode:** Auto (`--auto`): recommended defaults selected without asking; every default is reversible and listed so the owner can override before or after planning.

<domain>
## Phase Boundary

Make a failure anywhere in the retrieval pipeline diagnosable from metrics, traces and a provisioned Grafana dashboard (KOBS-01, KOBS-02); define the retrieval NFRs in one source the docs and tests read, measure each on the real Compose stack and record it plainly as met or not met (RET-06); and add one end-to-end test through the gateway that proves a cited, correctly scoped answer for a staff user and a public user, with no staff-only chunk ever shown to the public user (RET-08).

Not in scope: changing search ranking or the index (Phase 6 and Phase 7 own those), repairing Debezium, the Part B documentation set (Phase 9).

</domain>

<decisions>
## Implementation Decisions

### Metrics and tracing (KOBS-01)
- **D-01:** Prometheus already has scrape jobs for the knowledge API, the embedder, the knowledge worker and the knowledge consumer (`infra/prometheus.yml`, Phases 4, 5, 7). This phase VERIFIES all four are `up` and ADDS only missing metrics; it does not re-create jobs. Gaps to close are the metrics the roadmap names that do not exist yet: search latency by stage, top-score distribution, empty-result rate (a `knowledge_search_empty_total` counter exists, so only the rate view is new), ingest stage time, dirty-queue backlog, index freshness, embedder latency (only `embedder_requests_total` and `embedder_texts_total` counters were found, so a latency histogram is needed).
- **D-02:** Label sets stay bounded: stage, outcome, mode, source_kind, audience class. Never a provider id, query text, user id, document id or chunk text as a label or span attribute. Spans carry counts and ids only (consistent with the Phase 4 to 7 PHI rule: no chunk text in logs, spans or metrics).
- **D-03:** One search produces one connected trace across gateway, knowledge and embedder using the existing OpenTelemetry/W3C propagation that Phase 3 proved (`tests/e2e/test_trace_propagation.py`, `test_phase3_trace.py`). Reuse that mechanism; add stage child spans inside knowledge search.
- **D-04:** Jaeger was NOT running on the stack during Phase 7 (OTLP export errors to `jaeger:4317`). The plan must treat "Jaeger up and the trace queryable" as a prerequisite check, bring it up through the existing Compose service if that is all it takes, and report plainly if it cannot be done. Do not claim trace proof from unit tests alone. — **Reversibility:** reversible — starting a Compose service.
- **D-05:** Index freshness metric is derived from the dirty-queue data Phase 7 added (`dirty_sources`: oldest unflushed marker age, backlog count) and the last successful sync round time, exposed as gauges by the worker or consumer, not computed by a Prometheus recording rule from SQL.

### Grafana dashboard (KOBS-02)
- **D-06:** One new dashboard JSON `infra/grafana/dashboards/smarthealth-knowledge-retrieval.json`, provisioned from files through the existing provisioning directory like the four Part A dashboards. Rows follow the pipeline: Up/health, Search (latency by stage p50/p95/p99, empty rate, top-score distribution), Embedder (latency, request rate, errors), Ingest (stage time, throughput), Freshness (dirty backlog, oldest marker age, last round outcome).
- **D-07:** Diagnosability is demonstrated, not asserted: the plan includes a live drill that stops the embedder and shows the dashboard and a trace pointing at the embedder stage, and a slow-stage drill (induced delay or a measured naturally slow stage). Record what was seen; if a drill cannot be run, say so. The embedder stop/start is a Compose action on the dev stack and is within scope; do not stop any other service.

### NFR definition and measurement (RET-06)
- **D-08:** Single source: a new JSON, `loadtest/knowledge_nfr.json`, in the same shape and with the same consistency test pattern as `loadtest/nfr.json` (a test fails if the docs table or any threshold drifts from the JSON). Docs read it; the measurement script and the tests read it; nothing copies a number.
- **D-09:** NFRs and starting targets (each with a one-line justification in the JSON; targets are proposals to be defended by measurement, not promises): search p95 and p99 latency on the real stack under a defined concurrency; golden-set hit@k and MRR floors (the Phase 5 golden set, scored by the Phase 6 evaluator); ingest throughput (chunks per second or documents per minute for a full corpus round, from the 07-07 and 07-09 rounds as a starting point); freshness delay (event path 120 s promise, scheduled path about 960 s derived; include the Phase 7 unmeasured overlap case where a drain tick finds `ingest-corpus` busy, measured once with Schedules unpaused).
- **D-10:** Each NFR is recorded as met or not met in `docs/knowledge-nfr.md` in the same plain style as `docs/nfr.md` ("not met" is an acceptable, honest outcome with the number). Measurement runs on the real Compose stack, with the host state noted (quiet or contended), repeated enough to give a stable number (at least 3 runs for latency; state the sample size).
- **D-11:** Known limits from earlier phases must be stated, not hidden: the Phase 6 live HNSW recall limit (live overlap about 0.614 after Phase 7, ann mode), the 1,691 catalog entities that fail the name-safety render rule (predates Phase 7), and the Phase 7 flaky control search. The hit@k floor must be set from a measurement against the live index, and if it is not met the doc says not met rather than lowering the bar to fit.

### End-to-end test through the gateway (RET-08)
- **D-12:** Extend the existing real-stack e2e pattern (`tests/e2e/test_knowledge_ingest.py`, `test_knowledge_stack.py`) with one test: ingest the synthetic corpus, then through the gateway get a cited, correctly scoped answer for a staff user and for a public user, and assert the public user never receives a staff-only chunk (assert on the known staff-only document ids/chunk markers, not on counts).
- **D-13:** Test users: reuse the project's existing e2e user/token seeding exactly as it works today. The suites' fixtures insert uuid-suffixed users into the live identity_db (established convention). Any new account creation beyond what existing fixtures do is a live identity write: the plan must stop and ask the owner (as in Phases 7's 07-09/07-10) rather than create accounts on its own. Prefer env-supplied credentials (`SMARTHEALTH_E2E_ADMIN_EMAIL` / `_PASSWORD` already exist for the ingest e2e) where available.
- **D-14:** The e2e must pause or account for the knowledge Schedules the way 07-09's `knowledge_schedules_paused` fixture does, so a scheduled round cannot change the corpus mid-test.

### Execution constraints (owner instruction, 2026-12-14)
- **D-15:** Do not run the full non-e2e and e2e suites after each plan or at the end of this phase. Per plan, run only the targeted tests for the files it touched. The owner will run one full-suite regression once all remaining work is finished. Record this as a known deviation in the phase verification, not a gap. Live measurements for RET-06 and the RET-08 e2e are phase deliverables and DO run.
- **D-16:** Carry-forward items from Phase 7 that touch this phase and are not to be silently fixed here: the flaky `test_deactivated_clinic_leaves_search` (owner chose carry forward), and Phase 7's status `human_needed`. If the new measurements show the live HNSW recall limit hurts a floor, record it; deciding exact mode, REINDEX or a live-recall gate is an owner decision.

### Claude's Discretion
- Exact metric names and bucket boundaries (follow the existing `knowledge_*` and `embedder_*` naming and the Part A dashboards' panel conventions).
- Dashboard panel layout details and thresholds colors.
- Test fixtures and helper structure, as long as D-12 to D-14 hold.
- How to induce a slow search stage for the drill (a test-only delay hook that is off by default, or a measured naturally slow stage).

</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Requirements and roadmap
- `.planning/ROADMAP.md` Phase 8 section: goal and four success criteria
- `.planning/REQUIREMENTS.md`: KOBS-01, KOBS-02, RET-06, RET-08 (and RET-03/RET-04 for the golden set and scoped search)

### NFR single-source pattern
- `loadtest/nfr.json` and `docs/nfr.md`: the one-source-of-truth pattern and plain "measured, not met" wording
- `tests/loadtest/test_nfr_consistency.py`: the drift test to mirror

### Existing observability
- `infra/prometheus.yml`: knowledge API, embedder, knowledge worker, knowledge consumer jobs already present
- `infra/grafana/dashboards/*.json` and `infra/grafana/provisioning/`: provisioning pattern
- `tests/e2e/test_trace_propagation.py`, `tests/e2e/test_phase3_trace.py`, `tests/e2e/test_phase3_metrics.py`: how trace and metrics are verified on the real stack

### Prior knowledge-layer phases (decisions that constrain this one)
- `.planning/phases/04-knowledge-foundation/04-CONTEXT.md`, `.planning/phases/05-corpus-and-ingestion/05-CONTEXT.md` (D-04 audience labels, D-05 clinic scope, D-06 no patient data in the corpus)
- `.planning/phases/06-scoped-semantic-search-and-relevance/` (search, evaluator, 06-TEST-FINAL.txt)
- `.planning/phases/07-index-freshness/07-VERIFICATION.md`, `07-UAT.md`, `07-09-SUMMARY.md`, `07-07-SUMMARY.md`: freshness numbers, the overlap case, the HNSW recall limit, the flaky e2e
- `docs/knowledge-retrieval-decisions.md`: decision record and pending owner acceptances

### Live-stack e2e
- `tests/e2e/test_knowledge_ingest.py`, `tests/e2e/test_knowledge_stack.py`, `tests/e2e/test_knowledge_freshness.py` (the `knowledge_schedules_paused` fixture)
- `scripts/generate_corpus.py`, `scripts/seed_corpus_clinics.py`, `scripts/emit_provider_schedule_changed.py`

</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets
- Prometheus scrape jobs for knowledge, embedder, knowledge-worker, knowledge-consumer already exist.
- Four provisioned Grafana dashboards define the panel and provisioning conventions.
- `knowledge_search_empty_total`, `embedder_requests_total`, `embedder_texts_total` and the Phase 5/7 `knowledge_sync_*` metrics exist; Phase 7's sync metrics use bounded labels.
- Phase 6 evaluator (golden set, hit@k, MRR) and `scripts/hnsw_retired_recall.py`.
- Phase 7 emit script and e2e helpers (`knowledge_schedules_paused`, gateway search helper, env-supplied admin).

### Established Patterns
- Counts and ids only in logs, spans and metric labels; no chunk text.
- NFR numbers live in one JSON; docs and tests derive from it.
- Real-stack e2e tests assert on the test's own entity ids, never global counts.

### Integration Points
- Knowledge API search path (stage spans and timing), the embedder client, the worker/consumer gauges, `infra/prometheus.yml`, `infra/grafana/dashboards/`, `docs/`, `loadtest/`, `tests/e2e/`.

</code_context>

<specifics>
## Specific Ideas

- State "not met" plainly if a measurement misses; no lowering a target to pass.
- Keep a short list of which numbers are single samples (as Phase 7's 59 s event delay was).

</specifics>

<deferred>
## Deferred Ideas

- Choosing exact search mode, REINDEX CONCURRENTLY, or a live-recall gate for the HNSW limit (owner decision; Phase 7 human item).
- Repairing Debezium and proving the Provider-outbox-to-Kafka leg (Phase 3 carry-over, OD-7-3).
- Fixing the flaky `test_deactivated_clinic_leaves_search` (carried forward by the owner).
- Cleanup of Phase 7 leftovers (p3test.* topics, one dirty_sources marker, active "Freshness ..." entities).
- Alerting rules for the retrieval layer (not in the roadmap criteria).

</deferred>

---

*Phase: 08-retrieval-observability-and-measured-nfrs*
*Context gathered: 2026-12-14*
