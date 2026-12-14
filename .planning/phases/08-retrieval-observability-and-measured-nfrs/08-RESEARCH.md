# Phase 8: Retrieval Observability and Measured NFRs - Research

**Researched:** 2026-12-14
**Domain:** Prometheus/OpenTelemetry/Grafana observability of the knowledge retrieval layer, single-sourced NFR measurement, one real-stack e2e
**Confidence:** HIGH for what exists in code and on the live stack (read this session); MEDIUM for the proposed NFR targets and drill design (proposals, `[ASSUMED]`)

Owner instruction honored (2026-12-14): read-only research. No suite was run, nothing was written to a live store, no account was created, no service was restarted. Live checks were read-only HTTP queries to Prometheus (`localhost:9090`), `docker ps`, `docker exec ... grep`, and `curl` to Jaeger (not running).

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions
- **D-01:** Prometheus already has scrape jobs for the knowledge API, the embedder, the knowledge worker and the knowledge consumer (`infra/prometheus.yml`, Phases 4, 5, 7). This phase VERIFIES all four are `up` and ADDS only missing metrics; it does not re-create jobs. Gaps to close are the metrics the roadmap names that do not exist yet: search latency by stage, top-score distribution, empty-result rate (a `knowledge_search_empty_total` counter exists, so only the rate view is new), ingest stage time, dirty-queue backlog, index freshness, embedder latency (only `embedder_requests_total` and `embedder_texts_total` counters were found, so a latency histogram is needed).
- **D-02:** Label sets stay bounded: stage, outcome, mode, source_kind, audience class. Never a provider id, query text, user id, document id or chunk text as a label or span attribute. Spans carry counts and ids only (consistent with the Phase 4 to 7 PHI rule: no chunk text in logs, spans or metrics).
- **D-03:** One search produces one connected trace across gateway, knowledge and embedder using the existing OpenTelemetry/W3C propagation that Phase 3 proved (`tests/e2e/test_trace_propagation.py`, `test_phase3_trace.py`). Reuse that mechanism; add stage child spans inside knowledge search.
- **D-04:** Jaeger was NOT running on the stack during Phase 7 (OTLP export errors to `jaeger:4317`). The plan must treat "Jaeger up and the trace queryable" as a prerequisite check, bring it up through the existing Compose service if that is all it takes, and report plainly if it cannot be done. Do not claim trace proof from unit tests alone. Reversibility: reversible, starting a Compose service.
- **D-05:** Index freshness metric is derived from the dirty-queue data Phase 7 added (`dirty_sources`: oldest unflushed marker age, backlog count) and the last successful sync round time, exposed as gauges by the worker or consumer, not computed by a Prometheus recording rule from SQL.
- **D-06:** One new dashboard JSON `infra/grafana/dashboards/smarthealth-knowledge-retrieval.json`, provisioned from files through the existing provisioning directory like the four Part A dashboards. Rows follow the pipeline: Up/health, Search (latency by stage p50/p95/p99, empty rate, top-score distribution), Embedder (latency, request rate, errors), Ingest (stage time, throughput), Freshness (dirty backlog, oldest marker age, last round outcome).
- **D-07:** Diagnosability is demonstrated, not asserted: the plan includes a live drill that stops the embedder and shows the dashboard and a trace pointing at the embedder stage, and a slow-stage drill (induced delay or a measured naturally slow stage). Record what was seen; if a drill cannot be run, say so. The embedder stop/start is a Compose action on the dev stack and is within scope; do not stop any other service.
- **D-08:** Single source: a new JSON, `loadtest/knowledge_nfr.json`, in the same shape and with the same consistency test pattern as `loadtest/nfr.json` (a test fails if the docs table or any threshold drifts from the JSON). Docs read it; the measurement script and the tests read it; nothing copies a number.
- **D-09:** NFRs and starting targets (each with a one-line justification in the JSON; targets are proposals to be defended by measurement, not promises): search p95 and p99 latency on the real stack under a defined concurrency; golden-set hit@k and MRR floors (the Phase 5 golden set, scored by the Phase 6 evaluator); ingest throughput (chunks per second or documents per minute for a full corpus round, from the 07-07 and 07-09 rounds as a starting point); freshness delay (event path 120 s promise, scheduled path about 960 s derived; include the Phase 7 unmeasured overlap case where a drain tick finds `ingest-corpus` busy, measured once with Schedules unpaused).
- **D-10:** Each NFR is recorded as met or not met in `docs/knowledge-nfr.md` in the same plain style as `docs/nfr.md` ("not met" is an acceptable, honest outcome with the number). Measurement runs on the real Compose stack, with the host state noted (quiet or contended), repeated enough to give a stable number (at least 3 runs for latency; state the sample size).
- **D-11:** Known limits from earlier phases must be stated, not hidden: the Phase 6 live HNSW recall limit (live overlap about 0.614 after Phase 7, ann mode), the 1,691 catalog entities that fail the name-safety render rule (predates Phase 7), and the Phase 7 flaky control search. The hit@k floor must be set from a measurement against the live index, and if it is not met the doc says not met rather than lowering the bar to fit.
- **D-12:** Extend the existing real-stack e2e pattern (`tests/e2e/test_knowledge_ingest.py`, `test_knowledge_stack.py`) with one test: ingest the synthetic corpus, then through the gateway get a cited, correctly scoped answer for a staff user and for a public user, and assert the public user never receives a staff-only chunk (assert on the known staff-only document ids/chunk markers, not on counts).
- **D-13:** Test users: reuse the project's existing e2e user/token seeding exactly as it works today. The suites' fixtures insert uuid-suffixed users into the live identity_db (established convention). Any new account creation beyond what existing fixtures do is a live identity write: the plan must stop and ask the owner (as in Phases 7's 07-09/07-10) rather than create accounts on its own. Prefer env-supplied credentials (`SMARTHEALTH_E2E_ADMIN_EMAIL` / `_PASSWORD` already exist for the ingest e2e) where available.
- **D-14:** The e2e must pause or account for the knowledge Schedules the way 07-09's `knowledge_schedules_paused` fixture does, so a scheduled round cannot change the corpus mid-test.
- **D-15:** Do not run the full non-e2e and e2e suites after each plan or at the end of this phase. Per plan, run only the targeted tests for the files it touched. The owner will run one full-suite regression once all remaining work is finished. Record this as a known deviation in the phase verification, not a gap. Live measurements for RET-06 and the RET-08 e2e are phase deliverables and DO run.
- **D-16:** Carry-forward items from Phase 7 that touch this phase and are not to be silently fixed here: the flaky `test_deactivated_clinic_leaves_search` (owner chose carry forward), and Phase 7's status `human_needed`. If the new measurements show the live HNSW recall limit hurts a floor, record it; deciding exact mode, REINDEX or a live-recall gate is an owner decision.

### Claude's Discretion
- Exact metric names and bucket boundaries (follow the existing `knowledge_*` and `embedder_*` naming and the Part A dashboards' panel conventions).
- Dashboard panel layout details and thresholds colors.
- Test fixtures and helper structure, as long as D-12 to D-14 hold.
- How to induce a slow search stage for the drill (a test-only delay hook that is off by default, or a measured naturally slow stage).

### Deferred Ideas (OUT OF SCOPE)
- Choosing exact search mode, REINDEX CONCURRENTLY, or a live-recall gate for the HNSW limit (owner decision; Phase 7 human item).
- Repairing Debezium and proving the Provider-outbox-to-Kafka leg (Phase 3 carry-over, OD-7-3).
- Fixing the flaky `test_deactivated_clinic_leaves_search` (carried forward by the owner).
- Cleanup of Phase 7 leftovers (p3test.* topics, one dirty_sources marker, active "Freshness ..." entities).
- Alerting rules for the retrieval layer (not in the roadmap criteria).
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|------------------|
| KOBS-01 | Prometheus scrapes knowledge API, worker, embedder; metrics for search latency by stage, top-score, empty rate, ingest stage time, dirty backlog, index freshness, embedder latency; spans counts and ids only | Almost every metric ALREADY EXISTS and is live in Prometheus (see Finding 1). Real gaps: the `smarthealth-knowledge-consumer` job is in the file but NOT loaded by the running Prometheus; Jaeger is not running so no trace has been exported; no real-stack trace test for the search path; no knowledge-specific cardinality test. |
| KOBS-02 | Provisioned Grafana dashboard shows those metrics | One new JSON in `infra/grafana/dashboards/`; `tests/infra/test_grafana_provisioning.py` hard-codes "exactly four dashboards" and must be updated in the same plan (Finding 4). |
| RET-06 | Retrieval NFRs defined, single-sourced, measured, recorded met/not met | `loadtest/knowledge_nfr.json` + `docs/knowledge-nfr.md` + consistency test mirroring `tests/loadtest/test_nfr_consistency.py`. The relevance floors already live in `data/golden/relevance_bar.json` and the 120 s promise in `services/knowledge/schedules.py`: reference, do not copy (Finding 5). Live-index hit@k tooling does NOT exist yet. |
| RET-08 | One real-stack e2e: cited, correctly scoped answer for staff and public user via gateway | No test today logs in as a non-admin knowledge user. Fixtures, corpus audience labels, golden queries `filt-003` and `filt-005` exist; two non-admin accounts are a live identity write needing owner approval (Finding 6). |
</phase_requirements>

## Summary

The phase is mostly assembly and measurement, not new instrumentation. Reading `services/knowledge/search/metrics.py`, `services/knowledge/activities/sync.py`, `services/knowledge/activities/ingest.py` and `services/embedder/app.py` shows every metric family the roadmap names already exists, and the live Prometheus (queried read-only) already holds series for all of them: `knowledge_search_stage_seconds_*`, `knowledge_search_top_score_*`, `knowledge_search_empty_total`, `knowledge_ingest_stage_seconds_*`, `knowledge_sync_dirty_backlog`, `knowledge_sync_dirty_oldest_seconds`, `knowledge_sync_last_success_timestamp_seconds`, `embedder_embed_seconds_*`. CONTEXT D-01's claim that "embedder latency histogram is needed" is out of date: `embedder_embed_seconds` was added in Phase 4. The search path is also already traced with stage child spans (`knowledge.search`, `knowledge.search.embed`, `knowledge.search.db`) and an allow-listed attribute test. So the plan should not invent metrics; it should (a) close the three real gaps below, (b) build the dashboard on the existing names, and (c) prove it live.

The real gaps are: (1) the running Prometheus (started 2026-12-08) has no `smarthealth-knowledge-consumer` job even though `infra/prometheus.yml` and the container's mounted copy both contain it; it needs a config reload (lifecycle API is not enabled, so SIGHUP or restart), which is a live-stack action; (2) Jaeger is defined in Compose but is not running, so no span from Phases 4 to 7 has ever been exported or queried, and no real-stack test exists for a gateway -> knowledge -> embedder trace; (3) there is no live-index golden scoring (the Phase 6 evaluator scores a clean copy "eval store", with only a vacuous-until-fixed overlap diagnostic on live), so D-11's "hit@k floor measured against the live index" needs a small read-only extension.

Measurement caveats the planner must carry: the gateway rate limit is 300 requests per minute per client IP (about 5 per second), so a through-gateway load measurement above that needs either a budget change (a gateway recreate, owner approval, as in the Part A load tests) or a direct-to-knowledge measurement from inside the Compose network; k6 is not installed on the host (it runs from the pinned `grafana/k6:1.8.2` image via `loadtest/run.sh`, only `ab` exists on the host); and any live-store write (two non-admin accounts for RET-08, the freshness-overlap measurement's catalog edit and Kafka produce) needs owner confirmation per D-13.

**Primary recommendation:** Reuse every existing metric and span name; add the dashboard JSON, `loadtest/knowledge_nfr.json` (referencing `relevance_bar.json` and `schedules.py` rather than copying them), a read-only live golden scorer, a Jaeger-backed search trace e2e, and one RET-08 e2e placed inside `tests/e2e/test_knowledge_ingest.py` so it inherits the schedule-pausing fixture; gate all live identity writes behind an owner checkpoint.

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| Search stage timing, top-score, empty counters | API / Backend (knowledge API, `search/service.py`) | — | Observed where the work happens; labels are constants (`STAGES`, `OUTCOMES`, `ROLES`). |
| Embedder latency / request outcome | API / Backend (embedder service) | knowledge API (client-side embed stage) | Server-side `embedder_embed_seconds` excludes network; client-side stage `embed` includes it. Both are needed to localise an outage. |
| Ingest stage time, dirty backlog, index freshness | API / Backend (knowledge worker, Temporal activities, port 9100) | Database (`dirty_sources`) | Gauges are set in the worker's `begin` activity from the dirty queue; not a Prometheus recording rule (D-05). |
| Trace propagation gateway -> knowledge -> embedder | API / Backend (W3C via `libs/http.outgoing_headers` and httpx instrumentation) | Gateway (re-injects context, drops client `traceparent`) | Proven pattern since Phase 1.1/3; Jaeger is the store. |
| Dashboard and datasource | Observability stack (Grafana file provisioning) | — | Dashboards are code; datasource uid `prometheus` already provisioned. |
| NFR numbers | Repo files (`loadtest/knowledge_nfr.json`) | docs, tests | Single source; docs and tests derive from it. |
| Scoped answer (RET-08) | API / Backend (knowledge scope SQL, `scope.py`) | Gateway, Identity (token claims) | Scope derived only from verified token role and clinic claim. |

## Standard Stack

No new libraries are needed. Everything is already in `pyproject.toml` and the images.

### Core (already in use, versions not changed by this phase)
| Library | Purpose | Where used |
|---------|---------|-----------|
| `prometheus_client` | Counters, Histograms, Gauges on the default registry | `services/knowledge/search/metrics.py`, `services/knowledge/activities/{sync,ingest}.py`, `services/embedder/app.py` [VERIFIED: files read this session] |
| `prometheus-fastapi-instrumentator` via `libs/observability/http_metrics.py::instrument_http` | HTTP histogram with edges on NFR thresholds, `/metrics` on :8000 | knowledge API and embedder `create_app` [VERIFIED: `services/knowledge/app.py:72-74`, `services/embedder/app.py:185-186` by grep] |
| OpenTelemetry SDK + OTLP gRPC exporter (`libs/observability/otel.py`) | Spans to Jaeger at `OTLP_ENDPOINT` | `setup_tracing` (API, embedder), `configure_tracer_provider` (worker, consumer) [VERIFIED: grep] |
| Grafana 13.0.8 file provisioning, Prometheus uid `prometheus`, Jaeger uid `jaeger` | Dashboard as code | `infra/grafana/provisioning/datasources/datasources.yml` [VERIFIED: read] |
| `grafana/k6:1.8.2` (via `loadtest/run.sh`) | Load generator, pinned image, not on host | Part A NFR runs [VERIFIED: `loadtest/run.sh` read] |

### Alternatives Considered
| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| k6 for search latency | a small `httpx`/`asyncio` script run inside the Compose network, or `ab` (present on host: `/usr/sbin/ab`) | k6 needs a new script and the gateway budget raised; an in-network script avoids the 300/min per-IP gateway limit but then measures the knowledge API, not the gateway path. State which one the number is for. |

**Installation:** none. **Package legitimacy:** no external package is added, so no `package-legitimacy check` run is needed. [VERIFIED: nothing in this research requires an install]

## Package Legitimacy Audit

No packages are installed by this phase. Packages removed (SLOP): none. Packages flagged (SUS): none. If the planner later adds a Grafana plugin or Python dependency, run the legitimacy gate first.

## Finding 1: Existing metrics, exact names, where registered (question 1)

Quotes are verbatim from the files read this session.

| Roadmap metric | Exists? | Exact name and labels | Registered at |
|---|---|---|---|
| Search latency by stage | YES | `knowledge_search_stage_seconds` labels `["stage", "outcome"]`, `buckets=_STAGE_BUCKETS` = `(0.005, 0.01, 0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 0.8, 1.0, 2.5, 5.0)`; `STAGES: frozenset[str] = frozenset({"embed", "db", "total"})`; `OUTCOMES: frozenset[str] = frozenset({"ok", "empty", "denied", "unavailable", "query_too_long"})` | `services/knowledge/search/metrics.py:25-30` and `:20-22` |
| Requests by outcome and role | YES | `knowledge_search_requests_total` labels `["outcome", "role"]` (`ROLES` = values of `libs.auth.roles.Role`) | `search/metrics.py:31-35` |
| Top-score distribution | YES | `knowledge_search_top_score` histogram, buckets `(0.1, 0.2, ..., 1.0)`, no labels; top-1 cosine similarity | `search/metrics.py:36-40` |
| Empty-result rate | counter YES, rate view is new | `knowledge_search_empty_total` (also `knowledge_search_fallback_total`) | `search/metrics.py:41-45` |
| Ingest stage time | YES | `knowledge_ingest_stage_seconds` labels `["stage", "outcome"]`, buckets `(0.01, 0.05, 0.1, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300, 900, 1800)`; stages used: `plan`, `prepare`, `stage_document`, `embed`, `activate`, `stage_catalog` (outcomes `ok`, `error`, `staged`, `unchanged`, and the activate/prepare `status` values) | `activities/ingest.py:145-150`; observe calls at `:458-461`, `:526-902` |
| Ingest throughput inputs | YES | `knowledge_ingest_chunks_embedded_total`, `knowledge_ingest_documents_total{status}`, `knowledge_ingest_records_failed_total{entity_type,error_type}` | `activities/ingest.py:151-160` |
| Dirty-queue backlog | YES | `knowledge_sync_dirty_backlog` (gauge, no labels), `knowledge_sync_dirty_oldest_seconds` (gauge), set at the start of every round in `begin` (`SYNC_DIRTY_BACKLOG.set(queue.rows)`) | `activities/sync.py:55-61`, set at `:103-104` |
| Index freshness | YES (as a timestamp gauge) | `knowledge_sync_last_success_timestamp_seconds{mode}` = Unix time of the last successful round's `t0` ("everything marked before it is indexed"); freshness age on a panel is `time() - knowledge_sync_last_success_timestamp_seconds{mode="drain"}` (PromQL over a gauge, not a recording rule from SQL, so D-05 holds) | `activities/sync.py:62-66`, set at `:125` |
| Round time and outcome | YES | `knowledge_sync_round_seconds{mode}` (buckets `(1, 2.5, 5, 10, 20, 30, 60, 120, 300, 600, 1800)`), `knowledge_sync_rounds_total{mode,outcome}` (ok, idle, busy, failed), `knowledge_sync_cleared_total` | `activities/sync.py:44-54, 67-69` |
| Embedder latency | YES (CONTEXT D-01 is stale) | `embedder_embed_seconds` labels `["mode"]`, buckets `(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0)`; `embedder_requests_total{mode,outcome}` with outcomes `ok`, `error`, `not_ready`; `embedder_texts_total{mode}`, `embedder_truncated_total{mode}`, `embedder_model_info` | `services/embedder/app.py:52-65`; outcome increments at `:132, :146, :161` |
| Consumer metrics | YES (shared lib) | `events_consumed_total`, `event_processing_seconds`, `event_end_to_end_lag_seconds`, `dlq_events_total`, `kafka_consumer_lag` (labelled by group) | `libs/events/consumer.py:81-108`; knowledge-index group, port from `settings.consumer_metrics_port` (`consumer.py:134`) |

[VERIFIED: live Prometheus query 2026-12-14] The following names returned series: `knowledge_search_stage_seconds_count` (e.g. `outcome="ok"`, `stage="embed"` = 629), `knowledge_search_top_score_count` (629), `knowledge_sync_dirty_backlog` (0, instance `knowledge-worker:9100`), `knowledge_ingest_stage_seconds_count` (plan = 90), `embedder_embed_seconds_count` (document 2299, query 1891), `knowledge_sync_last_success_timestamp_seconds` (modes `drain` and `full`).

Pattern the services use: metrics are created at module import on the default `prometheus_client` registry, with a small guard function that raises `ValueError` for a label outside a frozen set (`record_outcome`, `observe_stage`, `record_round`). The API serves them with `instrument_http(app).expose(app)` on :8000 (gunicorn multiprocess, `PROMETHEUS_MULTIPROC_DIR`; only counters and histograms are safe there, a plain `Gauge` created in an API process would need an explicit `multiprocess_mode`). The worker and consumers call `prometheus_client.start_http_server(port)` (`libs/events/consumer.py:182`); the worker serves application metrics on :9100 and Temporal SDK metrics on :9464. [CITED: `infra/prometheus.yml` header comments]

Part A exposure map (from `infra/prometheus.yml`): HTTP APIs `/metrics` on `:8000`; gateway on internal `:9100` (a 404 on :8000); Temporal workers `:9100` (application) and `:9464` (SDK); Kafka consumers and the Celery worker `:9100`; RabbitMQ `:15692`. None of these is published to the host (`tests/infra/test_prometheus_config.py` enforces it). Knowledge API `knowledge:8000`, embedder `embedder:8000`, knowledge-worker `knowledge-worker:9100` and `:9464`, knowledge-consumer `knowledge-consumer:9100`.

**What is genuinely missing (small):**
1. The live Prometheus has no `smarthealth-knowledge-consumer` job. [VERIFIED: `GET /api/v1/status/config` lists only `smarthealth-knowledge`, `smarthealth-embedder`, `smarthealth-knowledge-worker`; `docker exec smarthealth-prometheus-1 grep -c knowledge-consumer /etc/prometheus/prometheus.yml` = 2, and the repo file also 2; the container started 2026-12-08, Phase 7 edited the file later; Cmd is `--config.file=/etc/prometheus/prometheus.yml --storage.tsdb.path=/prometheus` with no `--web.enable-lifecycle`]. Fix: a config reload by `docker kill -s HUP smarthealth-prometheus-1` (SIGHUP reload, not a restart) or a restart of the prometheus container. Either is a live-stack action: record it as an owner-noted step.
2. Series that disappear when a target is down: when the embedder is stopped the `embedder_*` series vanish (target `up == 0`), so the "embedder outage" panels must lean on `up{job="smarthealth-embedder"}`, `knowledge_search_requests_total{outcome="unavailable"}` and `knowledge_search_stage_seconds{stage="embed",outcome="unavailable"}` (client-side), not on embedder-side counters.
3. Gauges update only at round start (a `begin` activity), at most 30 s stale for the drain round and up to 900 s only if the drain Schedule stops. A freshness panel must also show `up{job="smarthealth-knowledge-worker"}` so a dead worker is not read as "backlog 0".
4. Optional, only if the owner wants an in-process "index freshness seconds" gauge: derive from `knowledge_sync_last_success_timestamp_seconds` in PromQL instead; adding a new gauge is not required for KOBS-01.

## Finding 2: Tracing today and what is missing (question 2)

**The search path is already traced.** `services/knowledge/search/service.py` starts `knowledge.search` (root), `knowledge.search.embed` and `knowledge.search.db` via `self._tracer.start_as_current_span(name, record_exception=False, set_status_on_exception=False)`. [VERIFIED: file read in full] Span attributes set: `search.k`, `search.role` (role label or "unknown"), `search.result_count`, `search.mode`, `search.fallback`, `search.outcome`, and on failure `error.type` (class name) and span status ERROR. No query, vector, clinic id, document id or chunk text is ever set; `record_exception=False` keeps exception messages (which can embed a DSN) off the span.

**Attribute allow-list is already tested.** `tests/knowledge/search/test_filtered_hnsw.py::test_spans_carry_only_allowed_attributes_and_no_query` asserts `set(span.attributes) <= ALLOWED_SPAN_KEYS` (the set begins `{"search.k", "search.result_count", "search.mode", "search.fallback", "search.role", "search.outcome", ...}`; read lines 374-380, the tail of the set was not read) and `not span.events`; `tests/knowledge/search/test_query_canary.py` greps spans, logs, stdout and stderr for a canary query across 200/401/403/413/422/503. [VERIFIED: read] The rule for any new span in this phase: attributes limited to the allow-list plus counts (integers) and fixed enum strings; extend `ALLOWED_SPAN_KEYS` in the same test if a key is added.

**Propagation mechanism.** Gateway: `services/gateway/proxy.py::_forward_headers` drops any inbound `traceparent`/`tracestate` and re-injects from the current span with `outgoing_headers()`, so the gateway span is the parent of the upstream server span and a client cannot splice a foreign parent. [VERIFIED: lines 50-95 read] Knowledge: `setup_tracing(app, service_name="smarthealth-knowledge")` configures the provider, `FastAPIInstrumentor.instrument_app` and `instrument_httpx_client_spans()` (global `HTTPXClientInstrumentor`, no hooks, so no headers or bodies on spans) [VERIFIED: `libs/observability/otel.py` read]. The embedder client uses its own `httpx.AsyncClient` (`services/knowledge/embedder_client.py:156,166`); the instrumentor patches at class level, so it injects `traceparent` and the embedder's `setup_tracing(app, service_name="smarthealth-embedder")` extracts it. [ASSUMED: that the client-created-after-instrumentation path yields a CHILD_OF embedder server span; nothing in the repo asserts it, see below]

**What Phase 3 tests prove, and the gap.** `tests/e2e/test_trace_propagation.py` is an in-process harness test (InMemorySpanExporter on the shared provider) of gateway -> organization -> identity. `tests/e2e/test_phase3_trace.py` is the real-stack pattern: send a request to the published gateway with a test-generated `traceparent` (`00-{trace_id}-{parent_span}-01`), then poll Jaeger's query API `GET {JAEGER_URL}/api/traces/{trace_id}` (default `http://localhost:16686`, env `SMARTHEALTH_JAEGER_URL`), map `span["processID"]` to `trace["processes"][pid]["serviceName"]`, require services, and require `CHILD_OF` references (a `FOLLOWS_FROM` link does not count). It fails (or skips) if Jaeger is unreachable (`SMARTHEALTH_E2E_REQUIRE_STACK=1` makes it fail). [VERIFIED: read] No test anywhere asserts a search trace across `smarthealth-gateway`, `smarthealth-knowledge` and `smarthealth-embedder`. [VERIFIED: grep for `smarthealth-embedder|knowledge.search.embed|knowledge.search.db` in `tests/` found only `tests/infra/test_prometheus_config.py`, `tests/embedder/test_bench.py`, `tests/knowledge/search/test_filtered_hnsw.py`]

**What to add (small):**
- A new real-stack e2e (for example `tests/e2e/test_knowledge_trace.py`) copying the `test_phase3_trace.py` helpers: POST `/api/knowledge/search` through the gateway with a fresh `traceparent`, poll Jaeger for the trace, assert services `smarthealth-gateway`, `smarthealth-knowledge`, `smarthealth-embedder` are present, operation names `knowledge.search`, `knowledge.search.embed`, `knowledge.search.db` are present, each non-root span has a `CHILD_OF` reference inside the trace, and, as the PHI check, that no span tag value contains the query text (the test knows the query it sent; compare against tag values only, never print them).
- Stage child spans already exist for embed and db; the missing stage is none for the trace. If the owner wants "scope" as a stage, it is not timed in metrics either (`STAGES` is `embed, db, total`); do not add it, keep metric and span stages aligned.
- Add an embedder-side span attribute only as counts (for example `embed.batch_size`) if wanted; not required.

**Jaeger readiness note:** spans are exported with `BatchSpanProcessor(OTLPSpanExporter(endpoint=shared_settings.otlp_endpoint, insecure=True))` to `http://jaeger:4317` (`OTLP_ENDPOINT` at `infra/docker-compose.yml:23` and `:952`). Spans emitted while Jaeger was down are dropped, so the trace test must send its search after Jaeger is up.

## Finding 3: Jaeger (question 3)

- Defined at `infra/docker-compose.yml:396-401`: `image: jaegertracing/all-in-one:1.76.0`, ports `127.0.0.1:${JAEGER_UI_HOST_PORT:-16686}:16686`, `4317`, `4318` (OTLP), no `depends_on` from any service, no healthcheck, no volume (all-in-one default in-memory storage, so traces are lost on restart). [VERIFIED: grep and read]
- NOT running now. [VERIFIED: `docker ps` lists no jaeger container; `curl localhost:16686/api/services` returned nothing]
- Bringing it up is `docker compose -f infra/docker-compose.yml up -d jaeger` (reversible, within D-04). The other services already point at `http://jaeger:4317`; the gRPC exporter reconnects on the next batch, so no restart of knowledge, gateway or embedder should be needed [ASSUMED: gRPC channel reconnect behaviour; confirm by sending one search and polling Jaeger, and if no spans arrive, report plainly rather than restarting other services without owner approval].
- Grafana already has the Jaeger datasource `uid: jaeger`, `url: http://jaeger:16686` (`datasources.yml`), pinned by `tests/infra/test_grafana_provisioning.py::test_the_datasources_are_prometheus_analytics_postgres_and_jaeger`. A trace-link panel is therefore possible without provisioning changes.
- Existing e2e query pattern: see Finding 2 (`/api/traces/{trace_id}`, `/api/services`). Useful extra: `GET /api/traces?service=smarthealth-knowledge&limit=20&lookback=1h` and `/api/services` to confirm the three services registered.

## Finding 4: Grafana provisioning and tests (question 4)

- Datasources: `infra/grafana/provisioning/datasources/datasources.yml` provisions `uid: prometheus` (default, `url: http://prometheus:9090`, `timeInterval: 15s`), `uid: analytics-pg`, `uid: jaeger`. [VERIFIED: read]
- Dashboards provider: `infra/grafana/provisioning/dashboards/smarthealth.yml` is a file provider, `path: /var/lib/grafana/dashboards`, `allowUiUpdates: false`, `updateIntervalSeconds: 30`, mounted read-only from `./grafana/dashboards`. A new JSON dropped in `infra/grafana/dashboards/` is picked up within about 30 s with no Grafana restart. [VERIFIED: read]
- Existing four: `smarthealth-booking-nfr.json`, `smarthealth-events.json`, `smarthealth-notifications.json`, `smarthealth-operations.json`. Structure (read `smarthealth-events.json`): top-level `uid` (`smarthealth-events`), `title` (`SmartHealth · Events`), `description`, `tags`, `timezone: browser`, `editable: false`, `graphTooltip: 1`, `schemaVersion: 39`, `version: 1`, `refresh: 30s`, `time: now-1h..now`, `templating: {"list": []}`, `annotations`, `links`, `panels`. Each panel: unique int `id`, `type: timeseries`, `title`, `description` (defines the metric), `datasource: {"type": "prometheus", "uid": "prometheus"}`, `gridPos {x,y,w,h}`, `targets[] {datasource, expr, legendFormat, refId, range: true}`, `fieldConfig.defaults {min: 0, custom {lineWidth: 2, fillOpacity: 8, spanNulls: false}, unit}`, `options {legend {displayMode: list, placement: bottom}, tooltip {mode: multi}}`. Quantile pattern: `histogram_quantile(0.95, sum by (le, group) (rate(<metric>_bucket[5m])))`. Threshold panels use `fieldConfig.defaults.thresholds.steps` with exactly two steps (null base + limit) which `tests/infra/test_grafana_provisioning.py::_limit` reads. [VERIFIED: read]
- **Tests that a new dashboard must satisfy or update** (`tests/infra/test_grafana_provisioning.py`, read in full):
  - `test_there_are_exactly_the_four_expected_dashboards` hard-codes `EXPECTED_DASHBOARD_UIDS` (four uids) and `assert len(DASHBOARD_FILES) == 4`. Adding the fifth dashboard breaks this test: update the set (add the new uid) and the count in the same plan. This is the single most likely "surprise failure".
  - Parametrized over `DASHBOARD_FILES` automatically: unique uid and title, `editable is False`, unique panel ids, every panel/target/variable `datasource.uid` in the provisioned set (text panels exempt; `templating.list` must exist), and `test_every_prometheus_metric_in_a_panel_is_one_this_codebase_emits`.
  - The metric-existence test builds its emitted-name set by regex over `libs/` and `services/` for `Counter|Histogram|Gauge|Summary(\s*"name"` (histogram adds `_bucket/_count/_sum`, Counter adds `_total` if missing). All names in Finding 1 are declared as string literals directly after the constructor paren, so they are accepted. A PromQL `up{...}` is not in the emitted set; check `_is_known_metric` (it allows `temporal_`/`rabbitmq_` prefixes only) and the `_promql_metrics` extractor: a bare `up` would be flagged unknown. Either extend `_is_known_metric` to allow `up` (and add a test of it) or avoid `up` in panel expressions and use a `count(...)` over an emitted metric; the first is cleaner and is a one-line test change. [ASSUMED: derived from reading the extractor; confirm by running only this one test file, which is fast and static]
  - `smarthealth-booking-nfr.json` thresholds are pinned to `loadtest/nfr.json` by `test_threshold_lines_equal_loadtest_nfr_json`. Mirror that for the new dashboard: panel threshold lines for search p95/p99 should equal `loadtest/knowledge_nfr.json`, with a parametrized test of the same shape.
- `tests/e2e/test_phase3_metrics.py::test_every_job_and_target_is_up` reads Prometheus targets via helper `prom_targets()`; `EXPECTED_JOBS` is defined near line 190 (not read). A new small live check for KOBS-01 SC1 "four jobs up" can reuse `prom_targets` / `prom_query` / `wait_until` from that module. `test_no_worker_consumer_or_celery_series_is_labelled_by_an_entity_id` covers cardinality by label name for Part A jobs only (`appointment_id`, `patient_id`, `visit_id`, `provider_id`, `clinic_id`), not the knowledge jobs: add the knowledge jobs and `document_id`, `user_id`, `chunk_id`, `query` to a knowledge variant. [VERIFIED: read lines 196-296]

## Finding 5: NFR single-source pattern and measurement tooling (question 5)

**Pattern to mirror** (all read this session):
- `loadtest/nfr.json` is a FLAT object of numbers only: `sustained_rps, sustained_seconds, burst_rps, burst_seconds, contention_requests, book_p95_ms, book_p99_ms, read_p95_ms, read_p99_ms, confirm_p95_s, confirm_p99_s, error_rate_max, availability_pct`.
- `docs/nfr.md` carries (a) a requirements table with per-NFR "Status" cells stated plainly ("Measured 2026-12-02, not met on the local stack": number vs target) and (b) a machine-readable table `| key | value | unit |` whose keys equal the JSON keys.
- `tests/loadtest/test_nfr_consistency.py`: regex `TABLE_ROW` = `^\|\s*`?(?P<key>[a-z0-9_]+)`?\s*\|\s*(?P<value>-?\d+(?:\.\d+)?)\s*\|\s*(?P<unit>[^|]+?)\s*\|\s*$`; `_table(path)` keeps only rows whose key is in the JSON and fails on duplicates; tests: JSON is flat numbers (`isinstance(value,(int,float))` and not bool), table keys equal JSON keys and values `approx` equal for both the PRD and the doc, headline numbers pinned, every NFR id named in the doc, the doc states the demand model and that targets are not measured (this last one must NOT be copied: the knowledge doc will say measured).

**What `knowledge_nfr.json` and its test must mirror, and where it must differ:**
1. D-08 wants "one-line justification in the JSON". The Part A test requires flat numbers, so a justification string breaks a literal copy. Recommended shape: `{"targets": {"<key>": <number>, ...}, "units": {"<key>": "ms"}, "justification": {"<key>": "<one line>"}}` and a test that (i) `targets` is flat numbers, (ii) every key has a unit and a non-empty justification, (iii) the machine-readable table in `docs/knowledge-nfr.md` equals `targets` key for key (same `TABLE_ROW` regex, so keys must not collide with `nfr.json` keys: prefix with `search_`, `ingest_`, `freshness_`, `golden_`). [ASSUMED: shape is a recommendation; the Part A shape is flat]
2. Do not copy numbers that already have a source. Floors: `data/golden/relevance_bar.json` already holds `"floors": {"hit_at_3": 0.85, "hit_at_5": 0.9, "mrr": 0.75}` and its `notes` say "Phase 8 RET-06 reads this file". The consistency test should assert the doc's golden floors equal `load_relevance_bar().floors` (`services/knowledge/evaluation/bar.py`) rather than carrying a second copy; `knowledge_nfr.json` may hold a pointer key. The freshness promise: `services/knowledge/schedules.py` has `EVENT_DELAY_PROMISE_SECONDS = 120` and derived `event_delay_bound_seconds` (5+20+30+60 = 115 s default), `starvation_bound_seconds` (215 s), `scheduled_delay_bound_seconds` (900+60 = 960 s); its docstring says Phase 8 "measures and single-sources these with the other NFRs". Test: JSON `freshness_event_promise_s == EVENT_DELAY_PROMISE_SECONDS` and `freshness_scheduled_bound_s == scheduled_delay_bound_seconds(settings)`. [VERIFIED: docstring lines 22-32 and constants read]
3. The dashboard threshold test (Finding 4) is the same "number only in JSON" idea applied to Grafana.

**Measurement tooling that exists:**
- Golden-set hit@k, MRR: `python -m services.knowledge.evaluate [--format json|table] [--embedder service|hash|constant] [--live-diagnostic] [--bar PATH] [--seed INT]`, run inside the `knowledge` container (`docker compose -f infra/docker-compose.yml exec -T knowledge ...`); exit codes 0 passed, 1 bar failed, 2 store/pin, 3 embedder unavailable; stdout is exactly one JSON line. It scores 43 golden queries (`data/golden/golden_queries_v0.yaml`, `status: reviewed`, 36 in-scope and 7 out-of-scope per the calibration) through the production `SearchService` against an isolated "clean eval store" (a copy, about 262 chunks), NOT the live 35k-chunk index. [VERIFIED: `evaluate.py` and `runner.py` read] Its `--live-diagnostic` measures only ANN-vs-exact overlap on the live store, not hit@k.
- Therefore **live-index hit@k and MRR have no tool today.** Smallest safe addition: a read-only `--live-score` mode (or a sibling script) that runs the same golden loop with `principal_for(query, clinic_ids)` and `SearchService` over the live session factory (as `_live_diagnostic` already builds `resolve_scope(principal_for(query, store.clinic_ids), None)`), using the same `first_relevant_rank`/`aggregate` code, printing ids and ranks only. It reads the live store, writes nothing, needs no account, no gateway. [ASSUMED: feasibility; `principal_for` needs the clinic ids of the corpus clinics, which the eval store resolves from the manifest names]
- HNSW recall: `scripts/hnsw_retired_recall.py` (80 queries, k=10). Records `07-RECALL-AFTER.json`: `recall_active_only 0.7075`, `recall_all_rows 0.6312`, `rows_active 35160`, `rows_all 35404` (2026-12-13T18:14:21Z). The 0.614 live ANN-vs-exact overlap is from `07-VERIFICATION.md` line 215 (a single read-only measurement). [VERIFIED: both read]
- Search latency: nothing exists for the knowledge search. Embedder bench `04-EMBEDDER-BENCH.json`: MiniLM `query_p95_ms` values in the low ms (the threshold was `query_p95_ms_max: 50.0`, `throughput_min: 15.0`, `peak_rss_mib: 600`; the file lists values 3.2-15 ms depending on build). [VERIFIED: grep of the file; per-build attribution not read, do not quote a specific figure without reading it]. Part A load tooling: k6 from `grafana/k6:1.8.2` via `loadtest/run.sh`, k6 NOT on the host; `ab` is. Gateway rate limit is per client IP, fixed window, default 300/min and auth group 20/min (`services/gateway/ratelimit.py` header, `infra/docker-compose.yml:527-528`), so a search load through the gateway above about 5 requests per second returns 429 unless the budget is raised (a gateway recreate: owner approval, and it must be restored).
- Ingest throughput starting points (derived by me from cited records, tag `[ASSUMED]` until re-measured): 05-08 first full run 318 s for 244 document chunks + 28,614 catalog chunks (about 90 chunks/s); 07-07 drain round embedded 1,649 chunks in 33.8 s (about 49 chunks/s); unchanged full rounds 10.6 to 11.6 s embedding 0 (`07-ROUNDS.json`). Throughput must be defined on a stated workload (a full re-embed vs a no-change round), otherwise the number is meaningless; the embedder container is `mem_limit: 768m`, `cpus: 2`, `EMBEDDER_THREADS: 2`, `EMBEDDER_BATCH_SIZE: 8` (compose lines 950-961), so it is CPU-bound and sensitive to a contended host.
- Freshness numbers so far (single samples): event path 59 s (07-07 tracer), 54.4 s and 51.7 s (07-09 e2e), 64.4 s (07-10), against the 120 s promise; scheduled path 54.8 s and 79.4 s measured from a manually triggered Schedule, never the 900 s wait; deactivation round 22.0 s. [CITED: 07-VERIFICATION.md and 07-09-SUMMARY.md]

**Proposed starting targets (proposals to be defended by measurement, `[ASSUMED]`):**
| Key | Proposal | One-line justification |
|---|---|---|
| `search_p95_ms`, `search_p99_ms` | 200, 500, same as Part A `read_p95_ms`/`read_p99_ms` | a search is a read; embed p95 is low ms per the Phase 4 bench; defend or revise from measured numbers |
| `search_concurrency` | choose from the gateway budget: 4 req/s through the gateway (240/min < 300/min) or a larger in-network figure | state which path |
| hit@3, hit@5, MRR | reference `relevance_bar.json` floors (0.85 / 0.90 / 0.75); live measurement may fail them (D-11): record "not met" | floors already owner-reviewed on the clean store |
| `ingest_chunks_per_s_min` | set after measurement; do not pre-commit above the observed 49 to 90 chunks/s range | derived from 05-08 and 07-07 |
| `freshness_event_promise_s` | 120 (equals `EVENT_DELAY_PROMISE_SECONDS`) | already the shipped promise |
| `freshness_scheduled_bound_s` | 960 (derived) | full interval 900 s + round allowance 60 s |

## Finding 6: RET-08 e2e building blocks (question 6)

**What the three existing e2e modules prove:**
- `tests/e2e/test_knowledge_stack.py` (168 lines): status route inside the Compose network via `docker compose exec` probe (token only in the subprocess environment), 401 without token, 200 with admin token, `/internal/catalog/*` not routed by the gateway, status reports embedder ok. Admin account via `insert_admin_user(unique_email("e2e-knowledge-admin"), PASSWORD)` (a direct committed insert into identity_db, uuid-suffixed, never cleaned up: the "established suite convention").
- `tests/e2e/test_knowledge_ingest.py` (499 lines): `_ensure_seed(gateway)` (uses `SMARTHEALTH_E2E_ADMIN_EMAIL`/`_PASSWORD` if both set, else `insert_admin_user`), `_run_cli()` (a full corpus run in the worker via `docker compose exec -T knowledge-worker python -m services.knowledge.ingest_cli`, one JSON line), `_psql(database, sql)` read-only helper, `_active_entity_ids`, `MANIFEST` loaded from `data/corpus/manifest.json`, `CORPUS_CLINIC_NAMES`, `DOCUMENT_IDS`, and the module-scoped autouse fixture `knowledge_schedules_paused` (pause `knowledge-catalog-sync-drain` and `knowledge-catalog-sync-full` through Temporal, wait for `ingest-corpus` to close, unpause in teardown even on failure). Tests: seed idempotent; full run visible in Temporal and the store; repeat runs write nothing. [VERIFIED: read]
- `tests/e2e/test_knowledge_freshness.py` (692 lines): `AdminSession` (token refresh every 240 s from env-supplied or throwaway admin; the throwaway is created with `insert_admin_user` and deleted afterwards via `_delete_admin`), `_search(admin, query, k)` through the gateway (`POST /api/knowledge/search`, asserts 200, returns `results`), `_cited_ids(hits)` (set of `hit["citation"]["document_id"]`), `_text_for`, `_trigger(schedule_id)`, `_set_paused`, `_schedules_paused`, `_open_sync_rounds`, `_wait_for_idle_rounds`, `_marker`, `_wait_for_no_marker`, `_poll`, `_temporal_run`. `test_gateway_search_answers_200_with_results` is the existing gateway search smoke (admin only). [VERIFIED: grep of definitions and read of fixtures]
- **Nothing logs in as a non-admin and searches.** Role scoping is proven only by DB-level integration tests (`tests/knowledge/search/test_scope_matrix.py`, `test_filtered_hnsw.py`), not through the gateway with real tokens.

**Corpus audience labels** (`data/corpus/manifest.json`, read; Phase 5 D-04): public: `network-service-catalogue`, `network-appointment-policy`, `network-billing-cancellation-policy`, `network-faq` (network-wide); `clinic-a-policies`, `clinic-a-provider-bios`, `clinic-a-faq`; `clinic-b-policies`, `clinic-b-provider-bios`, `clinic-b-billing-cancellation-override`. **staff:** `clinic-b-front-desk-procedures` (clinic-b) and `staff-escalation-refund-procedure` (network-wide). **admin:** `admin-records-access-review` (network-wide). Clinic names: clinic-a "Northbridge Family Clinic", clinic-b "Riverside Diagnostic Centre".

**Role to audience** (`services/knowledge/scope.py`, read): `ROLE_AUDIENCES = {"patient": {"public"}, "provider": {"public","staff"}, "front_desk": {"public","staff"}, "admin": {"public","staff","admin"}}`. Non-admin with a clinic claim: that clinic plus network-wide rows; request for another clinic is `ScopeDenied` (403 `clinic not in scope`); patient with an absent claim: public rows across clinics; provider/front_desk with an absent claim: network-wide only. So "staff user" = `front_desk` (or `provider`), "public user" = `patient`.

**Ready-made golden queries** (`data/golden/golden_queries_v0.yaml`, reviewed): `filt-003` (role front_desk, clinic-b; expected `clinic-b-front-desk-procedures`, `clinic-b-billing-cancellation-override`), `filt-005` (role provider, network; expected `staff-escalation-refund-procedure`), `exact-005` and `filt-007` (admin; `admin-records-access-review`), plus many patient queries. They are synthetic corpus text and may be loaded with `services.knowledge.golden.load_golden()` so the e2e carries no hand-copied query strings.

**How accounts are created today:** `POST /api/auth/register` (unauthenticated; always `Role.PATIENT`; payload `email`, `password` min 8, optional `clinic_id`) and `POST /api/auth/admin/users` (admin token; payload `email, password, role, clinic_id`; used by `tests/scheduling/seed.py::_staff`) [VERIFIED: `services/identity/domain/schemas.py:31-45`, `tests/scheduling/seed.py:84-93`]. Both are writes to the live identity_db (plus an audit entry in Mongo). They are the same class of write the existing fixtures make, but D-13 says anything beyond what existing fixtures do requires an owner stop. A front_desk and a patient account are new to the knowledge e2es, so: **owner checkpoint before the first live run, or env-supplied credentials** (propose `SMARTHEALTH_E2E_STAFF_EMAIL/_PASSWORD` and `SMARTHEALTH_E2E_PUBLIC_EMAIL/_PASSWORD` that, if all set, skip account creation entirely).

**Recommended e2e shape (one test, D-12 to D-14):**
1. Put it inside `tests/e2e/test_knowledge_ingest.py` so the module autouse `knowledge_schedules_paused` fixture, `_ensure_seed`, `_run_cli`, `gateway`, `MANIFEST` apply without a second pausing implementation (a copied fixture in a new module is the alternative; a shared helper module is better but touches more).
2. Ingest: `_ensure_seed` then `_run_cli()`; assert `status == "completed"` and `failures == []` (the pattern at lines 288-300 of that file).
3. Resolve the corpus clinic ids by name through the gateway as admin (`GET /api/clinics`, filter by `MANIFEST["clinics"]` names) to put clinic-b's id in the front_desk's `clinic_id` claim.
4. Staff (front_desk, clinic-b): search `filt-003` and `filt-005` text; assert the cited document ids include `clinic-b-front-desk-procedures` and `staff-escalation-refund-procedure` (this proves the staff-only content is present and searchable, so the public absence is not vacuous); assert every hit has a non-empty `citation` and `score`; assert no `clinic-a-*` document id appears (clinic scope).
5. Public (patient; a patient with a clinic-b claim also lets you assert no clinic-a ids): run the same two queries plus `exact-005`; assert the cited set is disjoint from `{clinic-b-front-desk-procedures, staff-escalation-refund-procedure, admin-records-access-review}` and, belt and braces, assert no returned `text` contains a distinctive marker string taken from those three documents (read the marker from the corpus at test time from the corpus generator `scripts/corpus_content.py`, not hard-coded, and never print it). Assert on ids and markers, not counts (D-12).
6. Never assert on global counts (project pattern: assert on the test's own ids). Add a hard timeout to every Temporal call: Phase 7 saw an unexplained 1.5 h hang in `test_replaying_the_same_event_changes_nothing` where `_temporal_run` has no timeout. [CITED: 07-VERIFICATION.md Open item 3]
7. The flaky control search in `test_deactivated_clinic_leaves_search` is an ANN miss candidate on a near-duplicate-polluted live index. The RET-08 assertions on staff content use distinctive golden queries whose targets are 244 document chunks, not catalog entities, but an ANN miss can still hide one: if the staff control cannot be found, report it (do not retry until green) and cross-reference D-16.

## Finding 7: Pitfalls (question 7)

1. **Cardinality.** Labels must come from fixed sets (stage, outcome, mode, role, source_kind). Never document id, provider id, user id, clinic id, query text. The existing guard functions raise `ValueError` for out-of-set labels; reuse them for anything new. `knowledge_search_requests_total` is labelled by role (4 values): fine. Add a knowledge cardinality check to Prometheus-side e2e (Finding 4) and a static assertion that no new `labels=[...]`/`["..."]` list in `services/knowledge`/`services/embedder` contains an id-like name.
2. **PHI / chunk text.** No chunk text, query, vector, or document title in span attributes, metric labels, logs. A new dashboard description must not quote golden query text (the decision record names queries by id only). The gateway forwards `traceparent` only; httpx instrumentation records URL, not bodies. Do not enable body capture hooks.
3. **Phase 6 HNSW recall limit and hit@k floors.** The evaluator's floors (0.85/0.90/0.75) were set on a clean 262-chunk eval store. The live index holds about 35k active chunks (`07-RECALL-AFTER.json`: `rows_active 35160`), `KNOWLEDGE_SEARCH_MODE=ann`, live overlap about 0.614, with near-duplicate and 1,691 unsafe-name catalog entities (592 clinics, 492 departments, 607 providers, from `07-VERIFICATION.md`). Live hit@k can legitimately fall below the floors. Per D-11, record "not met" with the number; do not lower the floor or switch mode (owner decision, D-16). Also record which mode and `ef_search` (40) the numbers used.
4. **Flaky control search (Phase 7).** `test_deactivated_clinic_leaves_search` fails intermittently at the control search before deactivation (cause not established). Any new test that depends on a catalog entity being found in the live ANN index inherits that risk; prefer corpus-document targets for RET-08, and for latency/hit@k runs use at least three repetitions and report the spread.
5. **Embedder-outage drill.** Stopping the embedder removes `embedder_*` series (target down) and makes `knowledge.search` return 503 with `Retry-After: 5` after one attempt at the search timeout (`embedder_timeout_seconds`, 2 s). Expected diagnostics: `up{job="smarthealth-embedder"} == 0`; `knowledge_search_requests_total{outcome="unavailable"}` rising; `knowledge_search_stage_seconds{stage="embed",outcome="unavailable"}` showing about the timeout; a Jaeger trace whose `knowledge.search.embed` span has status ERROR and `error.type` `EmbedderUnavailable`-class name (the root span has `search.outcome=unavailable`). The ingest side: a full round (every 900 s) that starts during the outage fails (`knowledge_sync_rounds_total{outcome="failed"}`) and its markers are kept, harmless but visible; keep the outage to a minute or two and record it. Restore with `docker compose start embedder` and wait for healthy; do not stop any other service (D-07).
6. **Slow-stage drill.** The embedder container can be frozen without stopping it (`docker pause` / `docker unpause`), which makes the embed stage slow up to the 2 s timeout and then 503: a naturally induced slow stage with no code hook. This is not named in D-07 ("stop/start"), so confirm with the owner; the alternative is a default-off, env-gated delay hook in `search/service.py`, which puts test-only code on the production path (prefer not). A db-stage slowdown has no safe non-code lever (do not change mode or `ef_search`). [ASSUMED: drill design]
7. **Gateway rate limit** (Finding 5): per-IP 300/min default; load beyond about 5 req/s through the gateway returns 429 and will be mistaken for knowledge errors. Check `http_requests_total` 429 share on the gateway job during a run. Do not change the budget without owner approval; if changed, restore it.
8. **Host contention.** The embedder is capped at 2 CPUs and 768 MiB; the Docker VM has about 7.65 GiB total and Kafka alone holds about 1.1 GiB (observed `docker stats`). Record host state (quiet or contended) for every number, run latency/hit@k measurements sequentially (never in parallel with each other or with a drill or an ingest run), and put drills last.
9. **Freshness measurement and the overlap case (Phase 7 human item).** The existing event-path e2e pauses the full Schedule and waits for idle rounds, so it never exercises the case where a drain tick finds `ingest-corpus` busy; `event_delay_bound_seconds` (115 s) has no term for it (`07-VERIFICATION.md` `coincidental_reliance_items`). To measure it once with Schedules unpaused: trigger the full Schedule (`_trigger(FULL_ID)` helper), immediately perform the availability-template edit and produce the id-only event (`scripts/emit_provider_schedule_changed.py`), and record `knowledge_sync_rounds_total{mode="drain",outcome="busy"}` movement plus the seconds until the edit is searchable. Both the catalog edit (provider API through the gateway) and the Kafka produce are live writes already done by Phase 7's e2e on its own "Freshness ..." entities; leftovers from earlier failed runs still exist (active near-duplicate entities, one marker, p3test.* topics). The Provider-outbox-to-Kafka leg is unverified because Debezium is down (OD-7-3): state that the measured event path starts at the Kafka produce, not at the provider PATCH. Treat as owner-approval for the live writes. The unmeasured scheduled-path wait (900 s) can be sampled passively from `knowledge_sync_round_seconds` and `rounds_total` over a quiet period, or reported as "derived, not observed".
10. **Gauge staleness vs dashboards.** `knowledge_sync_dirty_*` are set only in `begin`. Use `time() - knowledge_sync_last_success_timestamp_seconds` and the worker `up` panel together; a Grafana "stat" of the gauge alone can lie.
11. **Single-sample honesty.** Mark each NFR number with its sample size and whether single (the Phase 7 59 s event delay was a single sample); `docs/knowledge-nfr.md` should carry a "Samples" column.
12. **Provisioning refresh.** `updateIntervalSeconds: 30` means a new dashboard appears without a restart, but `allowUiUpdates: false` means UI edits are discarded: iterate on the JSON.

## Don't Hand-Roll

| Problem | Don't build | Use instead | Why |
|---------|-------------|-------------|-----|
| New metrics | New counters/histograms that duplicate Finding 1 | The existing families | Names are live; the metric-name test and Phase 6/7 tests pin them |
| W3C propagation | Custom header code | `libs/http.outgoing_headers`, httpx instrumentation, `FastAPIInstrumentor` | Already proven; the gateway deliberately replaces client trace headers |
| Trace assertions | Own Jaeger client | The `_fetch_trace`/`_complete_trace`/`_references` helpers pattern from `tests/e2e/test_phase3_trace.py` | CHILD_OF vs FOLLOWS_FROM semantics are subtle |
| Schedule pausing | A second pause implementation | `knowledge_schedules_paused` in `tests/e2e/test_knowledge_ingest.py` (or lift it into a shared helper) | Includes waiting for the open `ingest-corpus` run and teardown unpause on failure |
| Quantiles | Client-side percentile maths for Prometheus panels | `histogram_quantile` over `_bucket` | Standard; note bucket edges limit resolution |
| Golden scoring | A second scorer | `first_relevant_rank`, `aggregate`, `principal_for` from `services/knowledge/evaluation` | Same relevance rules as the 06 gate |
| NFR doc/JSON sync | Manual copying | A consistency test with the same `TABLE_ROW` regex | Drift is caught mechanically |

## Architecture Patterns

### System Architecture Diagram

```
client (k6 / httpx / e2e)
   |  POST /api/knowledge/search  (+ test traceparent)
   v
gateway :8000 (published)  --span--> OTLP -> jaeger:4317   (rate limit 300/min per IP)
   |  re-injects traceparent from its own span
   v
knowledge API :8000 (gunicorn x2, multiprocess metrics)
   |-- knowledge.search (root span; outcome, mode, role, k, result_count)
   |     |-- resolve_scope  (no span, no stage metric)
   |     |-- knowledge.search.embed  --httpx client span--> embedder :8000 (server span, embedder_embed_seconds)
   |     '-- knowledge.search.db     --> Postgres knowledge_db (scoped SQL, HNSW or exact)
   '-- metrics: knowledge_search_{stage_seconds,requests_total,top_score,empty_total,fallback_total}
Prometheus scrape (15 s):  knowledge:8000, embedder:8000, knowledge-worker:9100 + :9464, knowledge-consumer:9100 (job not yet loaded live)
knowledge-worker (Temporal): ingest activities -> knowledge_ingest_*; CatalogSyncWorkflow begin/finish -> knowledge_sync_*
knowledge-consumer (Kafka knowledge-index group): dirty_sources markers; libs/events consumer metrics
Prometheus -> Grafana (uid prometheus) -> smarthealth-knowledge-retrieval.json ; Jaeger datasource (uid jaeger) for trace links
```

### Recommended file layout for this phase
```
infra/grafana/dashboards/smarthealth-knowledge-retrieval.json   # new, uid smarthealth-knowledge-retrieval
loadtest/knowledge_nfr.json                                      # new single source
docs/knowledge-nfr.md                                            # new: requirements table, machine-readable table, measured status
tests/loadtest/test_knowledge_nfr_consistency.py                 # new (or tests/knowledge/)
tests/infra/test_grafana_provisioning.py                         # edit: five dashboards, new uid, threshold pin
tests/e2e/test_knowledge_trace.py                                # new: gateway->knowledge->embedder in Jaeger
tests/e2e/test_knowledge_ingest.py                               # add the RET-08 test here
scripts/ or services/knowledge/evaluate.py                       # read-only live golden scoring
```

### Pattern: bounded-label metric with guard (existing)
```python
# Source: services/knowledge/search/metrics.py (read this session)
def observe_stage(stage: str, outcome: str, seconds: float) -> None:
    if stage not in STAGES:
        raise ValueError("unknown search stage label")
    if outcome not in OUTCOMES:
        raise ValueError("unknown search outcome label")
    SEARCH_STAGE_SECONDS.labels(stage=stage, outcome=outcome).observe(seconds)
```

### Pattern: dashboard queries to use (all names verified in Finding 1)
```
histogram_quantile(0.95, sum by (le, stage) (rate(knowledge_search_stage_seconds_bucket{outcome="ok"}[5m])))
sum(rate(knowledge_search_empty_total[5m])) / sum(rate(knowledge_search_requests_total[5m]))
histogram_quantile(0.5, sum by (le) (rate(knowledge_search_top_score_bucket[15m])))
histogram_quantile(0.95, sum by (le, mode) (rate(embedder_embed_seconds_bucket[5m])))
sum by (mode, outcome) (rate(embedder_requests_total[5m]))
histogram_quantile(0.95, sum by (le, stage) (rate(knowledge_ingest_stage_seconds_bucket[15m])))
knowledge_sync_dirty_backlog ; knowledge_sync_dirty_oldest_seconds
time() - knowledge_sync_last_success_timestamp_seconds{mode="drain"}
sum by (mode, outcome) (increase(knowledge_sync_rounds_total[1h]))
```
Dashboard unit pitfalls: histograms are seconds (`unit: s`), top score is a 0..1 ratio, with sparse low-rate histograms `rate(...[5m])` returns no data between searches (use a wider window for top-score and ingest, as above, and `spanNulls: false` matches the Part A convention).

## Common Pitfalls

See Finding 7 (cardinality, PHI, HNSW floors, flaky control, outage drill, slow-stage drill, rate limit, host contention, overlap measurement, gauge staleness, sampling honesty, provisioning refresh). Additional planning-level traps:

- **`test_there_are_exactly_the_four_expected_dashboards` will fail** the moment the fifth JSON lands (Finding 4).
- **Prometheus reload is a live-stack action**, not a repo change: the plan must include it as an explicit, owner-noted step, then verify `up{job="smarthealth-knowledge-consumer"} == 1` and that `knowledge-consumer:9100` serves `/metrics` (the consumer has `metrics_port` from `settings.consumer_metrics_port`).
- **Docs tests**: `tests/docs/test_phase3_docs.py` and `tests/docs/test_dashboard.py` mention `knowledge-index`; adding docs does not trip them, but adding a new docs/ file listing dashboards could; run only those two modules after editing docs.

## Runtime State Inventory

Not a rename/refactor/migration phase: omitted. The live-state items that matter are listed under Environment Availability and Open Questions.

## State of the Art

| Old approach | Current | Impact |
|---|---|---|
| CONTEXT D-01 expects an embedder latency histogram to be added | `embedder_embed_seconds` already exists and is scraped | Do not add a duplicate |
| Phase 6 "overlap 1.0" on live | Corrected (06-REVIEW CR-01): about 0.45 forced ANN, 0.614 after Phase 7 | Use corrected numbers only |

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A1 | The embedder client's httpx call yields a CHILD_OF span in the embedder trace (instrumented at class level before client creation) | Finding 2 | Embedder spans appear in a separate trace; the connected-trace criterion fails and `outgoing_headers` must be injected explicitly in `embedder_client.py` |
| A2 | After `up -d jaeger`, running services' OTLP gRPC exporters reconnect without a restart | Finding 3 | Spans missing; would need rolling restarts (owner approval) |
| A3 | `knowledge_nfr.json` should be `{targets, units, justification}` rather than flat | Finding 5 | A flat copy of Part A shape would lose the per-target justification D-08 requires; low risk |
| A4 | Proposed targets (search p95 200 ms / p99 500 ms, ingest range) | Finding 5 | Targets are proposals; measurement decides met/not met |
| A5 | Live hit@k scoring can reuse `principal_for`/runner code over the live session factory with a small read-only extension | Finding 5 | May need more work if corpus clinic ids cannot be resolved without the eval store |
| A6 | `docker pause`/`unpause` of the embedder is an acceptable slow-stage drill | Finding 7 | Owner may restrict to stop/start only (D-07); fallback is a default-off delay hook or reporting "not run" |
| A7 | A bare `up` in a panel expression is rejected by `_is_known_metric` unless extended | Finding 4 | Dashboard metric test fails; one-line test change |
| A8 | Ingest throughput figures (about 90 and 49 chunks/s) | Finding 5 | They are my arithmetic on SUMMARY numbers, not recorded values |
| A9 | Kafka-produce start of the event path is the only measurable start while Debezium is down | Finding 7 | Statement of the freshness NFR must say so |

## Open Questions

1. **Search load path and rate budget.** Measure through the gateway at no more than about 4 req/s (within 300/min per IP), or raise the gateway budget (recreate, restore) for a higher concurrency, or measure the knowledge API directly from inside the network? Recommendation: measure through the gateway within budget as the headline NFR number, plus an in-network higher-concurrency run labelled as knowledge-API-only; ask the owner before touching the gateway budget.
2. **Non-admin accounts for RET-08.** Allow two new uuid-suffixed accounts in identity_db (front_desk with a corpus clinic claim, patient), or supply env credentials? Needs an owner answer (D-13). Do not create them without it.
3. **Prometheus reload.** SIGHUP reload vs container restart for the missing consumer job. Recommend SIGHUP (no restart); owner to note/approve.
4. **Slow-stage drill method** (A6). Owner to choose pause, delay hook, or "measured naturally slow stage / not run".
5. **Overlap freshness measurement writes.** Needs a provider availability edit and a Kafka produce on live; reuse Phase 7 entities or create new "Freshness ..." entities? Owner approval, and cleanup of leftovers remains deferred.
6. **Live HNSW recall vs floors.** If live hit@k misses a floor, the doc says not met; the owner decides REINDEX/exact (deferred).

## Environment Availability

| Dependency | Required By | Available | Version / State | Fallback |
|------------|------------|-----------|-----------------|----------|
| Docker + Compose stack | all live work | yes | 30 containers up (gateway, knowledge, knowledge-worker, knowledge-consumer, embedder, postgres, kafka, temporal, grafana, prometheus ...) | none |
| Prometheus | KOBS-01 | yes | up 5 days, started 2026-12-08; loaded jobs lack `knowledge-consumer` | SIGHUP reload |
| Grafana | KOBS-02 | yes | up 6 days; no healthcheck | file provisioning refreshes every 30 s |
| Jaeger | KOBS-01 trace proof | NO | defined, not running | `docker compose -f infra/docker-compose.yml up -d jaeger`; if it cannot start, report plainly (D-04) |
| k6 on host | latency load | NO | not installed | `loadtest/run.sh` uses pinned image `grafana/k6:1.8.2` (needs a seeded plan file for the booking script, so a new search script would be needed), or an `httpx`/`ab` script (`/usr/sbin/ab` present) |
| Temporal (localhost:7233) | schedule pause, trigger | yes | up 6 days | none |
| Admin credentials | gateway search | env `SMARTHEALTH_E2E_ADMIN_EMAIL/_PASSWORD` (not checked whether set) | prefer env-supplied | `insert_admin_user` (live identity write, owner note) |

**Blocking with no fallback:** none. **With fallback:** Jaeger start, Prometheus reload, k6.

## Validation Architecture

`workflow.nyquist_validation` is `true` in `.planning/config.json`. [VERIFIED: file read]

### Test Framework
| Property | Value |
|----------|-------|
| Framework | pytest + pytest-asyncio (`asyncio_mode = "auto"`), markers `integration` (live Postgres/Mongo/Redis) and `e2e` (full stack) [VERIFIED: `pyproject.toml:84-90`] |
| Quick run | targeted modules only (D-15), for example `pytest tests/infra/test_grafana_provisioning.py tests/infra/test_prometheus_config.py tests/loadtest/test_knowledge_nfr_consistency.py -q` (static, no stack) |
| Full suite | NOT run by this phase (D-15); the owner runs one full regression at the end |

### Phase Requirements -> Test Map
| Req ID | Behavior | Test Type | Automated Command | File Exists? |
|--------|----------|-----------|-------------------|--------------|
| KOBS-01 | knowledge, worker, embedder, consumer jobs configured | static | `pytest tests/infra/test_prometheus_config.py -q` | yes |
| KOBS-01 | four targets `up` live; knowledge series present; no id-like labels | e2e (read-only Prometheus) | `SMARTHEALTH_E2E_REQUIRE_STACK=1 pytest tests/e2e/test_knowledge_metrics.py -m e2e` | Wave 0 (new) |
| KOBS-01 | span attributes allow-list, no query text | integration | `pytest tests/knowledge/search/test_filtered_hnsw.py::test_spans_carry_only_allowed_attributes_and_no_query -q` | yes |
| KOBS-01 | one connected trace gateway->knowledge->embedder in Jaeger | e2e | `SMARTHEALTH_E2E_REQUIRE_STACK=1 pytest tests/e2e/test_knowledge_trace.py -m e2e` | Wave 0 (new) |
| KOBS-02 | dashboard valid, datasource uids, metric names emitted, five dashboards | static | `pytest tests/infra/test_grafana_provisioning.py -q` | yes (needs edit) |
| RET-06 | JSON/doc/threshold consistency, links to `relevance_bar.json` and `schedules.py` | static | `pytest tests/loadtest/test_knowledge_nfr_consistency.py -q` | Wave 0 (new) |
| RET-06 | measurements recorded | live scripts, manual evidence in docs | see measurement plans | n/a |
| RET-08 | cited, scoped answers for staff and public; no staff-only leak | e2e | `SMARTHEALTH_E2E_REQUIRE_STACK=1 pytest tests/e2e/test_knowledge_ingest.py -m e2e -k scoped` | Wave 0 (new test) |

### Sampling Rate
- Per task commit: the static modules above that the task touched.
- Per wave: targeted e2e for that wave only, never the full suite (D-15).
- Phase gate: the new live e2e tests and the recorded measurements; full-suite regression is the owner's, recorded as a known deviation.

### Wave 0 Gaps
- [ ] `tests/loadtest/test_knowledge_nfr_consistency.py`
- [ ] `tests/e2e/test_knowledge_trace.py`
- [ ] `tests/e2e/test_knowledge_metrics.py` (or extend `tests/e2e/test_phase3_metrics.py` `EXPECTED_JOBS`)
- [ ] edit `tests/infra/test_grafana_provisioning.py` (five dashboards, threshold pin, `up` allowance)
- [ ] read-only live golden scoring plus a unit test with fakes (pattern: `tests/knowledge/relevance/`)

## Security Domain

`security_enforcement` is not set to false (key absent), so it applies. [VERIFIED: grep of `.planning/config.json` found no such key]

### Applicable ASVS Categories
| ASVS Category | Applies | Standard Control |
|---------------|---------|-----------------|
| V2 Authentication | yes (e2e accounts, tokens) | Existing identity login; tokens only in process env or headers, never printed; env-supplied credentials preferred |
| V3 Session Management | limited | Short-lived access token refreshed by `AdminSession` (240 s) |
| V4 Access Control | yes (core of RET-08) | `services/knowledge/scope.py` role/clinic scope in the same SQL; the e2e asserts no staff/admin document reaches a patient |
| V5 Input Validation | existing | `SearchRequest` bounds (query 500 chars, k max 20, body 8 KiB); not changed here |
| V6 Cryptography | no | none added |
| V7/V8 Logging and data protection | yes | No chunk text, query or ids-as-labels in metrics, spans, logs, dashboard descriptions |

### Known Threat Patterns
| Pattern | STRIDE | Standard Mitigation |
|---------|--------|---------------------|
| Metric label cardinality explosion from user-controlled values | DoS | Fixed label sets with `ValueError` guard; knowledge cardinality e2e |
| Query text or chunk text leaking into spans/Jaeger | Information disclosure | `record_exception=False`, attribute allow-list test, query canary test; Jaeger UI has no auth but is bound to `127.0.0.1` |
| Staff/admin chunk shown to a public user | Information disclosure | Scope in SQL; RET-08 asserts on document ids and markers |
| Test accounts left in identity_db | Elevation of privilege | Owner-approved creation, uuid-suffixed, record emails; removal via the IT/security channel (SolarWinds Service Desk `emumba.samanage.com` or it.ops@emumba.com) as Phase 7 noted for its throwaway admin |
| Raising gateway rate limit and leaving it raised | Availability/Abuse | Owner approval and explicit restore step |
| Credentials in plan or doc text | Information disclosure | Never write passwords or tokens to docs, summaries or commits |

## Recommended Plan Decomposition

Constraints: owner says be quick; no full suites (D-15); live identity writes and service actions need owner approval (D-13, D-07). Plans 1 to 4 are static and parallelisable; live work is serialized after them.

**Wave 1 (parallel, repo-only, no live stack):**
- **08-01 Metrics and trace code audit**: confirm no missing metric (Finding 1); add only what the dashboard needs (likely nothing); extend `ALLOWED_SPAN_KEYS` test only if a span key is added; add `tests/e2e/test_knowledge_metrics.py` and `tests/e2e/test_knowledge_trace.py` (written, collect-only here). Touches: `tests/`, maybe `services/knowledge/search/service.py`.
- **08-02 Dashboard**: `smarthealth-knowledge-retrieval.json` (rows per D-06) + update `tests/infra/test_grafana_provisioning.py` (five dashboards, new uid, threshold pin to `knowledge_nfr.json`, `up` allowance). Depends on 08-03 only for the threshold keys: agree key names first, or let 08-03 land in the same wave with the key names fixed in the plan.
- **08-03 NFR source**: `loadtest/knowledge_nfr.json`, `docs/knowledge-nfr.md` skeleton (status "not yet measured"), consistency test (links to `relevance_bar.json`, `schedules.py`).
- **08-04 Live golden scorer and RET-08 test code**: read-only `--live-score`; RET-08 test added to `tests/e2e/test_knowledge_ingest.py` (collect-only), env-credential support for staff/public.

**Wave 2 (live, serialized, light):**
- **08-05 Live prerequisites and proof** (touches live stack): `up -d jaeger` (reversible, D-04), Prometheus SIGHUP reload (owner-noted), verify four jobs up, run metrics and trace e2e. No identity write if the admin is env-supplied.
- **08-06 RET-08 live run** (live identity writes: front_desk + patient, OR env-supplied): **owner checkpoint first**. Also runs the corpus CLI (live store writes through the existing idempotent path, schedules paused/unpaused by the fixture).

**Wave 3 (live, strictly sequential, quiet host, one at a time):**
- **08-07 Measurements**: search latency (>= 3 runs, state sample size and path, gateway budget decision), live golden hit@k/MRR/overlap, ingest throughput (state workload), freshness including the overlap case (owner-approved live edit and Kafka produce).
- **08-08 Drills (last)**: embedder stop/start with dashboard and trace evidence; slow-stage drill per owner choice.
- **08-09 Close-out**: fill `docs/knowledge-nfr.md` statuses (met/not met with numbers, host state, samples, single-sample flags, known limits D-11), update ROADMAP/REQUIREMENTS status, 08 SUMMARY, record the D-15 deviation and the carried-forward Phase 7 items (D-16).

**Owner-approval gates:** (a) two non-admin accounts or env credentials (08-06); (b) Prometheus reload (08-05); (c) gateway rate-limit change if chosen (08-07); (d) overlap-case live edit and Kafka produce (08-07); (e) slow-stage drill method (08-08).

## Sources

### Primary (HIGH confidence, read in this session)
- `services/knowledge/search/metrics.py`, `search/service.py`, `api/search.py`, `scope.py`, `activities/sync.py` (lines 35-135), `activities/ingest.py` (lines 135-175, 440-465), `services/embedder/app.py` (40-80), `libs/observability/{otel,http_metrics}.py`, `services/gateway/proxy.py` (50-125)
- `infra/prometheus.yml`, `infra/docker-compose.yml` (jaeger, embedder, rate limits), `infra/grafana/provisioning/*`, `infra/grafana/dashboards/smarthealth-events.json`
- `tests/infra/test_grafana_provisioning.py`, `tests/loadtest/test_nfr_consistency.py`, `tests/e2e/{test_phase3_trace,test_phase3_metrics,test_knowledge_stack}.py`, parts of `test_knowledge_ingest.py` and `test_knowledge_freshness.py`, `tests/knowledge/search/test_filtered_hnsw.py` (spans), `tests/conftest.py`, `tests/scheduling/seed.py`
- `loadtest/nfr.json`, `docs/nfr.md`, `data/golden/relevance_bar.json`, `data/golden/golden_queries_v0.yaml`, `data/corpus/manifest.json`, `services/knowledge/{evaluate,evaluation/runner,evaluation/bar,schedules,golden}.py`
- `.planning/phases/07-index-freshness/07-VERIFICATION.md`, `07-ROUNDS.json`, `07-RECALL-AFTER.json`, `05-corpus-and-ingestion/05-08-SUMMARY.md`, `06-.../06-VERIFICATION.md`, `06-09-SUMMARY.md`, `.planning/REQUIREMENTS.md`, `.planning/config.json`
- Live read-only checks: Prometheus `/api/v1/targets`, `/api/v1/query`, `/api/v1/status/config`; `docker ps`; `docker inspect` and `docker exec grep` on the prometheus container; `curl` to Jaeger (no answer)

### Secondary (MEDIUM)
- None used; no web search was needed (everything is in-repo).

### Tertiary (LOW)
- Assumptions A1 to A9 above.

## Metadata

**Confidence breakdown:**
- Existing metrics and spans: HIGH, files read and live Prometheus queried.
- Dashboard and provisioning conventions: HIGH, files and tests read.
- NFR pattern: HIGH for the Part A mirror; MEDIUM for the knowledge JSON shape and the target values (proposals).
- RET-08 building blocks: HIGH for fixtures and corpus labels; MEDIUM for the exact account-creation path being needed (depends on the owner's answer).
- Trace connectedness across the embedder hop: MEDIUM until proven live (A1, A2).

**Research date:** 2026-12-14
**Valid until:** about 2026-12-21 (the stack state, Prometheus/Jaeger status and Phase 7 open items can change quickly)
