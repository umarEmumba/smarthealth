# Phase 7: Index Freshness - Research

**Researched:** 2026-12-13
**Domain:** Keeping a pgvector chunk store current: scheduled hash-diff catalog sync on Temporal, an idempotent Kafka change-signal consumer with a dead-letter topic, burst coalescing, and what that does to the HNSW index
**Confidence:** HIGH on the codebase mechanics and on the two live measurements; MEDIUM on the interval and delay numbers (to be measured in Phase 8); every owner decision is flagged below

## Summary

The Phase 5 pipeline already does most of FRESH-01. `IngestCorpusWorkflow` with `document_ids=[]` and `include_catalog=True` is a catalog-only run: it re-renders every active clinic, department and provider from the export routes, diffs content hashes per entity (`diff_chunks(..., by_unit=True)`), embeds only changed chunks, drops entities that are no longer rendered (deactivated, or under a deactivated parent) at activation, and writes nothing when nothing changed. What is missing is a trigger (the knowledge worker has no Schedules, by design in Phase 5), a single-writer rule so a scheduled run, a consumer-driven run and the admin CLI cannot clobber one another's `building` generation, and a decision about what retirement does to the index.

FRESH-02 should follow the milestone architecture that was already researched (`.planning/research/ARCHITECTURE.md`, Pattern 3): the consumer (group `knowledge-index`, topic `smarthealth.provider.events`) does only a cheap database write, `claim_event` plus an upsert into a `dirty_sources` table in the same transaction. A Temporal Schedule tick drains due rows after a debounce window and runs one catalog round. A burst of N events for one provider therefore costs one round and one embed call carrying that provider's one changed chunk. The round re-walks the exports (about 13 s on this stack, measured in 05-08), which is why no new export route is needed. A per-provider fetch path is possible but needs new routes in two services and is not recommended for this phase.

Two findings need the owner before planning is final. First, retired chunk rows are the likely main cause of the Phase 6 recall loss, and this session measured it: on a throwaway copy of the live store, HNSW over all rows gave mean recall of the exact top 10 of 0.49 (unscoped) while HNSW over active rows only gave 0.79. Second, the Debezium connectors are down on the live stack (all four tasks FAILED, all slots lost), so a `provider.schedule_changed` event written by Provider never reaches Kafka today. Neither blocks planning, but each changes what the plan can honestly promise and prove.

**Primary recommendation:** Add one Temporal Schedule that ticks a `CatalogSyncWorkflow` (drain due dirty rows every 30 s, full hash-diff sync every 15 min), executed through the existing `IngestCorpusWorkflow` under its fixed id `ingest-corpus` so only one catalog writer can run; add a `knowledge-index` consumer that only claims events and marks `dirty_sources`; make catalog sources keep zero retired generations (owner decision OD-7-1) and purge the current 31.8k retired catalog rows once, with the owner's go.

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| Detect "something changed" for provider availability | Event tier (Kafka consumer `knowledge-index`) | Provider outbox (producer, exists) | Events carry ids only; the consumer records a marker and never embeds, so Kafka lag never depends on the embedder |
| Coalesce a burst into one unit of work | Database (`dirty_sources` with a debounce rule) | Temporal Schedule tick | A PK-deduplicated row plus "due" predicate survives restarts and gives the dirty-backlog metric KOBS-01 asks for |
| Re-read current content | Owners' export routes (Organization, Provider) | Knowledge catalog client | Kafka is a signal; content comes from the source of truth with a service token (Phase 4 contract) |
| Hash diff, re-embed changed chunks, hide deactivated entities | Knowledge Temporal worker (existing Phase 5 pipeline) | Embedder container, `knowledge_db` | Already built, idempotent and tested; reuse, do not fork |
| Single-writer rule for catalog generations | Temporal (fixed workflow id `ingest-corpus`) | Postgres unique index `uq_generations_one_building` | The index is a loud backstop only; it does not prevent one run from deleting another's building generation |
| Search visibility of retired or deactivated rows | Database (active-generation join in the search statement) | HNSW index (does not know status) | The join hides rows but HNSW still traverses them; this is the Phase 6 recall issue |
| Freshness and backlog numbers | Worker and consumer metrics (Prometheus) | Phase 8 dashboard | Metrics are added in Phase 7, completed in Phase 8 per the roadmap |

## User Constraints (from CONTEXT.md)

No CONTEXT.md exists for this phase; the owner chose to plan without a discuss step. The binding inputs are therefore ROADMAP.md (Phase 7 section), REQUIREMENTS.md, the Phase 5 decisions in `05-CONTEXT.md` that the code implements (D-24 carry-over, D-25 retention, D-18 inactive entities not rendered), the project CLAUDE.md, and the roadmap note that the owner approves moving FRESH-02 out of v2.0.

### Locked Decisions
- None captured in a CONTEXT.md. Roadmap notes treated as locked: Kafka is a change signal only; content is re-read from the Phase 4 export routes and goes through the Phase 5 hash-diff pipeline; appointment events are not consumed; clinic, department and provider-profile edits emit no events, so the scheduled sync covers them; reuse the v1.0 shared consumer base (`claim_event` in the same transaction as the effect, DLQ conventions, start-offset pinning); register the new topic and consumer group in the event catalog.

### Claude's Discretion
- Sync interval, debounce, tick interval and the documented delay numbers; group id; migration shape; metric names; test layout.

### Deferred Ideas (OUT OF SCOPE)
- RET-09 hybrid search, appointment events, per-appointment or slot embedding, a hosted embedder, an admin upload endpoint. Week 5 assistant work.

## Project Constraints (from CLAUDE.md)

- Mandated stack: Python 3.12, FastAPI, Postgres, Kafka plus Schema Registry, Temporal, Celery plus RabbitMQ. Kafka consumers are plain synchronous `confluent-kafka` poll loops in their own process; the Temporal saga/ingestion work stays on Temporal, not Celery.
- Reliability: partial failures must not corrupt state; workflows idempotent, recoverable, no double processing.
- Deviations from the mandated stack must be justified. This phase adds none.
- Atlas global rules: never log PHI (events and logs carry ids, hashes, counts only), never weaken auth, document Semgrep status for BE changes, run the `atlas-code-reviewer-agent` gate, never skip the review gate, destructive database changes need a rollback path (relevant to the retired-row purge, OD-7-1).
- Work starts through a GSD command (this research is part of `/gsd-plan-phase`).
- Project skills: none found. Images run as a non-root user (the knowledge Dockerfile already does).

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|------------------|
| FRESH-01 | A scheduled catalog sync re-renders clinic, department and provider records, compares content hashes, re-embeds only what changed, and removes or hides deactivated entities | Section "Standard Stack / existing pipeline": catalog-only `IngestCorpusWorkflow` already does all four; Phase 7 adds the Schedule, single-writer rule, metrics, retention decision and tests |
| FRESH-02 | A `knowledge-consumer` handles `provider.schedule_changed` idempotently (claim in the same transaction, dead-letter topic for poison messages), reaching the index within a documented delay without one embed call per event | Consumer design, `dirty_sources` coalescing, drain tick, freshness-delay table, validation map |
</phase_requirements>

## Standard Stack

### Core (all already in the repo; no new packages)

| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| confluent-kafka[avro,schemaregistry] | 2.15.0 | Consumer base `libs.events.consumer.EventConsumer`, Avro deserializer | [VERIFIED: pyproject.toml:37] `"confluent-kafka[avro,schemaregistry]==2.15.0"`; already in the knowledge image because it is a base dependency |
| temporalio | 1.34.0 | Schedules, workflows, activities | [VERIFIED: pyproject.toml:34] `"temporalio==1.34.0"` |
| SQLAlchemy asyncio / asyncpg / Alembic | 2.0.52 / 0.31.0 / 1.19.2 | `dirty_sources`, `processed_events`, migration `knowledge_0003` | [VERIFIED: pyproject.toml:14-16] |
| prometheus-client | 0.26.0 | Sync and dirty-queue metrics | [VERIFIED: pyproject.toml:42] |

### Supporting (in-repo seams to reuse, not libraries)

| Seam | Path | Use |
|------|------|-----|
| Consumer base | `libs/events/consumer.py` | `EventConsumer(group_id, topics, handlers, dlq_topic, heartbeat_path, metrics_port, consumer_overrides)`; `NonRetryableEventError` dead-letters after one attempt, `TransientEventError` retries with a bounded cap |
| Claim table helper | `libs/events/idempotency.py` | `claim_event(db, event_id=, consumer=)` and `create_processed_events_table(op)` for the migration |
| Failure classifier | `libs/events/classify.py` | `classify.is_transient(exc, temporal=...)` decides transient versus poison; no consumer keeps its own copy (an AST guard enforces it) |
| Start-offset pin | `libs/events/start_offsets.py` | `pin_start_offsets(group, topics, start)` |
| Schedule registration | `services/scheduling/schedules.py` | Pattern to copy: `ensure_schedules(client)` creates unless `ScheduleAlreadyRunningError`, `ScheduleOverlapPolicy.SKIP` |
| Test stand-ins | `tests/events/standins.py` | `FakeMessage`, `StandInKafkaConsumer`, `install`, `stub_decoder`, `event_record` drive the real `_handle_message` without a broker |
| Ingestion test harness | `tests/knowledge/ingest/conftest.py` | `FakeEmbedder` (`embedder.calls` records texts per call), mutable `FakeCatalog`, `knowledge_schema` per-test schema, `ingest_env` over `WorkflowEnvironment.start_time_skipping()` |

### Alternatives Considered

| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| Schedule tick plus DB dirty queue | Long-lived singleton workflow with `signal_with_start` and its own timer | Fewer tables, but not a Temporal Schedule (no UI pause or trigger), history growth needs continue-as-new, and the consumer needs a Temporal client. The dirty table also gives the KOBS-01 "dirty-queue backlog" metric for free. Not recommended. |
| Re-using the full export walk per drain | New single-record export routes (Provider `GET /internal/catalog/providers/{id}`, Organization department and clinic single routes) | O(1) fetch, but touches two v1.0 services and still has to re-render the department and clinic records (see Pitfall 2). Defer unless Phase 8 shows the walk is too costly. |

**Installation:** none. **Package Legitimacy Audit:** this phase installs no external packages, so no legitimacy check applies. The `knowledge` image already contains every library listed above.

## Package Legitimacy Audit

No new packages. Packages removed (SLOP): none. Packages flagged (SUS): none.

## Architecture Patterns

### System Architecture Diagram

```
Provider API (admin edits template / deactivates provider)
   | same DB transaction
   v
provider_db outbox --Debezium (DOWN on live stack)--> Kafka smarthealth.provider.events (key = provider id)
                                                         |
                                                         v
                                   knowledge-consumer (group knowledge-index, Avro via Schema Registry)
                                     handler: validate -> BEGIN
                                       claim_event(event_id, "knowledge-index")   -- False => replay, stop
                                       upsert dirty_sources(provider_availability, provider_id)
                                     COMMIT, then offset commit
                                     malformed / undecodable --> smarthealth.dlq.knowledge-index, move on
                                                         |
                                       dirty_sources (PK dedupe, first/last_marked_at)
                                                         |
Temporal Schedule  --every 30 s (SKIP)--> CatalogSyncWorkflow(mode=drain)
Temporal Schedule  --every 15 min (SKIP)-> CatalogSyncWorkflow(mode=full)
   drain: any row due? (last_marked_at <= now-debounce OR first_marked_at <= now-max_wait) no -> idle, no walk
   both:  T0 = db clock; child IngestCorpusWorkflow(document_ids=[], include_catalog=True) with fixed id ingest-corpus
            plan_run -> stage_catalog (walk exports, render, hash diff, stage changed) -> embed changed -> activate
            child id already running (CLI or other tick) -> "busy": leave dirty rows, try next tick
   on success: DELETE dirty_sources WHERE last_marked_at <= T0 (newer marks stay), set freshness gauges
                                                         |
Organization / Provider export routes (service token)    v
                                          knowledge_db: chunks (HNSW) joined to active generations <- search
```

### Recommended Project Structure

```
services/knowledge/
├── consumer.py                      # GROUP_ID = "knowledge-index"; handle_event, build_consumer, main
├── schedules.py                     # ensure_schedules(client): drain and full Schedules
├── repository/dirty.py              # mark_dirty, due_rows, clear_up_to, counts (asyncpg/SQLAlchemy text)
├── repository/models.py             # + DirtySource, ProcessedEvent (tests build the schema from metadata)
├── activities/sync.py               # SyncActivities: begin (due count + DB clock T0), finish (clear + gauges)
├── workflows/sync.py                # CatalogSyncWorkflow (sandbox-safe like workflows/ingest.py)
├── workflows/contracts.py           # + SyncInput/SyncResult, ACT_SYNC_*, SCHEDULE ids
├── migrations/versions/knowledge_0003_freshness.py
└── config.py                        # + consumer_*, sync_* settings
```

### Pattern 1: Consumer = claim plus marker, nothing else

**What:** The handler opens one transaction, claims the event id for the consumer name, and upserts the dirty row. A redelivered event finds the claim and changes nothing. A failing effect rolls the claim back with it.
**When to use:** Always for a database effect (the v1.0 rule: Temporal effects use deterministic workflow ids, database effects use `claim_event`).
**Example (mirrors the analytics handler):**
```python
# Source: services/analytics/consumer.py (handle_event) and libs/events/idempotency.py
async with factory() as db, db.begin():
    if not await claim_event(db, event_id=envelope.event_id, consumer=CONSUMER_NAME):
        return
    await mark_dirty(db, "provider_availability", provider_id)   # INSERT .. ON CONFLICT DO UPDATE
# KeyError / ValueError / TypeError (missing or non-uuid provider_id) -> NonRetryableEventError("InvalidEvent")
# classify.is_transient(exc) -> TransientEventError ; anything else -> the base's bounded retries
```

### Pattern 2: Debounce with a maximum wait, drained by a Schedule tick

**What:** `dirty_sources(source_type, source_id, first_marked_at, last_marked_at, event_count)`. A row is due when `last_marked_at <= now() - debounce` OR `first_marked_at <= now() - max_wait`. The max-wait clause prevents a provider that keeps changing from never becoming due.
**Clear rule (the invariant the test must pin):** take `T0` from the database clock before the round starts, run the round, then `DELETE ... WHERE last_marked_at <= T0`. Every change that produced a marker at or before `T0` was committed before the exports were read, so the round saw it. A marker written during the round has `last_marked_at > T0` and stays for the next tick. A failed or busy round clears nothing.
**Why a row per provider and not per event:** N events for one provider are one row, so one round, and hash diff embeds the one changed chunk once.

### Pattern 3: One writer, enforced by the workflow id the CLI already uses

**What:** The sync tick starts `IngestCorpusWorkflow` as a CHILD with id `ingest-corpus` (the value of `CORPUS_WORKFLOW_ID`), catalog-only input, and the stage timeout passed in the Schedule's action input. The admin CLI already starts the same id with a `FAIL` conflict policy and reports exit 3 when a run is open, so CLI and sync exclude each other with no new mechanism.
**Why it matters:** see Pitfall 1. `stage_generation` deletes any existing `building` generation of the source before inserting its own, so two catalog runs that are not serialised destroy each other's work.
**Handle both failure shapes:** a child start for an id that is already running (the SDK raises `WorkflowAlreadyStartedError`, or a `ChildWorkflowError` whose cause is that error) is "busy", not "failed" [ASSUMED: exact exception shape; the plan must pin it with a time-skipping test].

### Anti-Patterns to Avoid
- **One embed or one run per event:** the consumer must never call the embedder or Temporal; it writes a row.
- **Two Schedules that both write the catalog without a shared guard:** they overlap each other (overlap policy only protects a Schedule from itself).
- **Deleting dirty rows by key after the round:** loses a marker that arrived mid-round. Use the `last_marked_at <= T0` rule.
- **A DLQ topic created by the broker's auto-create:** one partition and default retention (create-topics.sh header documents this). Create it in `create-topics.sh` and run `kafka-init` on the live stack first.
- **Reading `PROMETHEUS_MULTIPROC_DIR` or settings inside workflow code:** keep the sandbox rules of `workflows/ingest.py`; pass timeouts through the Schedule input.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Kafka loop, DLQ copy with `dlq.*` headers, bounded transient retry, commit-after-effect | A new poll loop | `libs.events.consumer.EventConsumer` | Already handles poison bytes, `TransientExhausted`, tracing, lag and DLQ metrics |
| Same-transaction idempotency | A custom dedupe column | `claim_event` plus `create_processed_events_table(op)` | Race-safe on the caller's session |
| Transient versus poison decisions | An exception list | `libs.events.classify` | An AST test fails the build if a consumer keeps its own |
| Hash diff, staging, embedding, activation, deactivation | A second ingestion path for the sync | `IngestCorpusWorkflow` catalog-only input | Idempotent, crash-tested (05-09) and already proves deactivation |
| Debounce | `asyncio.sleep` in the consumer, or an in-memory set | `dirty_sources` plus the due predicate | Survives restarts; in-memory state is lost and a sleeping consumer stalls its partition |
| Schedule creation | A cron container | Temporal Schedule via the `ensure_schedules` pattern | v1.0 convention; visible, pausable, SKIP overlap |

**Key insight:** the expensive, risky parts (generations, hash diff, activation) are done. Phase 7 is mostly coordination, so the failure modes live at the seams: concurrent writers, marker loss, retention and index health.

## Findings by Question

### Q1. How the existing pipeline does hash diff, generations and deactivation

- A source is a corpus document or one catalog entity type; the catalog sources are `clinics`, `departments`, `providers` [VERIFIED: services/knowledge/workflows/contracts.py:24] `CATALOG_ENTITY_TYPES: tuple[str, ...] = ("clinics", "departments", "providers")`. A source has at most one `active` and one `building` generation [VERIFIED: migrations/versions/knowledge_0002_chunks.py:77] index name `uq_generations_one_building`.
- `stage_catalog` fetches the four exports once, renders every record, chunks, then per entity type runs `diff_chunks(active_hashes, staged, by_unit=True)` and stages only new or changed units (a unit is all parts of one entity). `activate_generation` carries unchanged rows with `UPDATE chunks SET generation_id`, retires the old generation and prunes. A deactivated entity is not rendered (`render_catalog` keeps only active entities whose ancestors are active), so its key is absent from `candidate_keys`, is not carried, and stays only in the retired generation. `tests/knowledge/ingest/test_corpus_workflow.py::test_deactivated_provider_disappears` already proves this at the repository level.
- A catalog-only run is `IngestCorpusInput(document_ids=[], include_catalog=True, catalog_stage_timeout_seconds=...)`. The CLI cannot express `document_ids=[]` today (`--document` absent means a full run including documents), so add a small `--catalog-only` flag for demos.
- What must change for a scheduled sync: the worker docstring says "there are no Schedules (ingestion is started by the admin CLI only, D-31)" [VERIFIED: services/knowledge/worker.py:6]; the worker must call `ensure_schedules(client)` after connecting and register the new workflow and activities in `worker_kwargs` and `activities.all()`. Existing Schedules are left as created (v1.0 convention), so an interval change needs a one-time schedule update; pin the intervals in a test.
- **A single-record re-embed is not available without new routes.** The Provider export is whole-catalog keyset paging. `/internal/providers/{id}/availability` is open to knowledge but returns templates only, and `/internal/providers/{id}` returns `{id, department_id, is_active}` and is not open to knowledge. There is no Organization single-record route for knowledge. This is why the recommended design re-walks the exports and relies on hash diff, which still embeds exactly one chunk for one changed provider (providers are one chunk each on the live store: 9,691 distinct provider ids, 9,691 chunks, none multi-part [VERIFIED: live knowledge_db query this session]).

### Q2. The shared consumer base and where a new group registers

Extension points (every one is a file that a test pins):

| Change | File | Note |
|--------|------|------|
| Add the group | `libs/events/catalog.py:85` `CONSUMER_GROUPS: Final = ("visit-downstream", "notification-trigger", "analytics-projection")` | `DLQ_TOPICS` at line 86 is derived: `{group: f"smarthealth.dlq.{group}" for group in CONSUMER_GROUPS}` |
| Create the DLQ topic | `infra/kafka/create-topics.sh` (`TOPICS=(...)`, `PARTITIONS=3`) | `tests/infra/test_cdc_config.py` checks every `DLQ_TOPICS` value appears in the script |
| Declare the group in code | `services/knowledge/consumer.py` with `GROUP_ID = "knowledge-index"` at column 0 | `tests/docs/test_phase3_docs.py::code_groups()` globs `services/*/consumer.py` for `^GROUP_ID\s*=\s*"..."` and asserts it equals `CONSUMER_GROUPS` |
| Document it | `docs/architecture.md` Phase 3 sections: the group in backticks, `smarthealth.dlq.knowledge-index` in the topic table, the `knowledge-consumer` row in the "Compose service" table | `test_every_consumer_group_is_documented_in_the_architecture_doc` and `test_every_real_topic_is_documented_in_the_architecture_doc` fail otherwise; keep the edit minimal, Phase 9 owns the full docs |
| Prometheus | `infra/prometheus.yml` job `smarthealth-knowledge-consumer`, target `knowledge-consumer:9100`; add to `EXPECTED_JOBS` in `tests/infra/test_prometheus_config.py` | The consumer base already exports `events_consumed_total`, `event_processing_seconds`, `event_end_to_end_lag_seconds`, `dlq_events_total`, `kafka_consumer_lag` |
| Compose | `knowledge-consumer`: same image, `command: ["python", "-m", "services.knowledge.consumer"]`, pool 2+2, heartbeat healthcheck `/tmp/knowledge-consumer.alive`, depends on `knowledge`, `kafka`, `schema-registry` | Copy `analytics-consumer`. It needs no client secret (database and Kafka only), so `test_only_identity_knowledge_and_the_worker_mount_the_knowledge_secret` keeps passing, which is the least-privilege outcome. Add 2+2 to the budget comment: [VERIFIED: infra/docker-compose.yml:42] "Worst-case connection total: 256 of 297" becomes 260 of 297 (derived 256 plus 4; `test_compose_connection_budget` derives and compares the comment) |
| Migration | `knowledge_0003` creating `processed_events` (via `create_processed_events_table`) and `dirty_sources` | `tests/knowledge/test_migrations.py` asserts the head is `["knowledge_0002"]` and runs the 0001:0002 SQL; update both. Tests build schemas from `KnowledgeBase.metadata`, so add ORM models too |
| Schema | none | `ProviderScheduleChanged.avsc` is already registered; the Avro record has `provider_id`, `change_type` ("template_updated, template_deactivated or provider_deactivated"), `template_id`, `change_event_id` |
| Start position | `pin_start_offsets(GROUP_ID, topics, start)` in `main()` | Compose `latest` (v1.0 D-13 convention) or `earliest` (milestone research recommended it); see OD-7-6 |

Unknown event types on the provider topic are acknowledged and ignored by the base (no handler means commit, `Outcome.IGNORED`). Messages that fail to decode, and handler `NonRetryableEventError`, are copied to the group's DLQ with `dlq.error_type`, `dlq.original_*` headers (never exception text), and the partition moves on.

### Q3. Burst coalescing

Design above (Pattern 2). Numbers: with defaults `debounce 20 s`, `max_wait 120 s`, `tick 30 s` [ASSUMED], a burst of any size for one provider produces one dirty row, one due tick, one round, and `FakeEmbedder.calls` shows a single call with one text. A burst across many providers shares one round and embeds only the providers whose rendered text actually changed. Events whose edit does not change the rendered text (an edit that restores the same window set) embed nothing.

Which events alter which records (do not assume "provider only"):

| Change type | Provider record | Department record | Clinic record |
|-------------|-----------------|-------------------|---------------|
| template_updated / template_deactivated | changes (weekly windows) | no | no |
| provider_deactivated | removed | provider and specialties listed there change | provider and specialties listed there change |
| provider profile edit (name, specialties; no event) | changes | changes | changes |

[VERIFIED: services/knowledge/records/renderers.py render_catalog: department and clinic records list `_names_list("Providers", ...)` and specialties; provider records use `weekly_windows`.] Because one round covers all three entity types, this is correct without special casing. A single-record re-embed of just the provider would be wrong for `provider_deactivated`.

### Q4. Retired rows, the HNSW recall issue, and what Phase 7 should do (OPEN DECISION OD-7-1)

**Mechanics (read from code):** activation retires the old active generation and `prune_retired` keeps the active generation plus the single most recent retired one [VERIFIED: services/knowledge/repository/generations.py:570-595] docstring "Delete retired generations beyond the most recent one (D-25)". Because unchanged rows are carried to the new generation by `UPDATE`, a retired generation normally holds only changed or removed rows. The live store holds a full retired set because the last restage changed every hash [VERIFIED: live query this session]: catalog clinics 13,974 active and 13,318 retired, departments 9,602 and 9,190, providers 9,691 and 9,314 (retired total 31,822), documents 244 active and 244 retired. HNSW indexes every row, active or not, because a partial index cannot reference another table's `status`, and the search statement filters with an active-generation join after the index returns rows.

**Self-healing, but only on a change:** the next activation of each catalog source deletes the older retired generation (the 2026-12-11 one) by cascade, and the generation it retires holds only that run's changed rows. A sync that finds nothing to change never prunes, so the pollution stays until something changes. [VERIFIED by reading activate_generation and prune_retired; not executed.]

**Measurement 1 (this session, throwaway temp tables, nothing persisted):** I copied all 65,577 live chunk vectors (33,511 active, 32,066 retired) into temp tables, built HNSW with the production parameters (`m` 16, `ef_construction` 64, cosine), and ran 80 query-by-example vectors (40 catalog, 40 document chunks) at k 10 with `hnsw.iterative_scan = relaxed_order`, `ef_search` 40, forcing the index path. Recall is |ANN and exact| divided by |exact|, where exact is the active-only exact scan.

| Scope | HNSW over all rows (production shape) | Same, `hnsw.max_scan_tuples` 100000 | HNSW over active rows only |
|-------|-------------------------------------|-------------------------------------|----------------------------|
| admin, unscoped | 0.4925 | 0.4925 | 0.7913 |
| patient, no clinic | 0.4888 | 0.4888 | 0.7988 |
| patient, clinic-bound | 0.3800 | 0.5488 | 0.6988 |
| staff, unbound | 0.2963 | 0.5400 | 0.5988 |

Reading: removing retired rows from the graph lifts recall by about 0.30 for unscoped scopes, which matches the unproven suspicion in STATE.md and the 0.45 figure in the Phase 6 diagnostic. It does not restore recall to 1.0: even an active-only graph loses 20 to 40 percent on this corpus, plausibly because the fixture records are near-duplicate clusters with ties and because selective filters need the iterative scan to run long. Caveats: query-by-example on a fixture-polluted corpus, one run, 80 queries, a temp-table copy rather than the live index (whose dead entries are not reproduced). Treat the direction and the size of the retired-row effect as measured and the absolute values as indicative. The Phase 6 `--live-diagnostic` remains the gate after any change.

**Measurement 2 (write amplification of carry-over):** on a temp copy of the 9,691 provider rows with an HNSW index, one carry-over `UPDATE chunks SET generation_id` took 5.27 s and a second 5.01 s; 0 of 9,691 updates were HOT; the HNSW index grew 16 MB to 17 MB to 18 MB. [VERIFIED: experiment this session; the live table shows the same shape: `n_tup_upd` 124,395 with `n_tup_hot_upd` 0 in `pg_stat_user_tables`.] So any sync round that changes even one provider rewrites every provider row and adds about 9.7k index entries that autovacuum must clean. At a 15-minute cadence this is fine; if rounds ran every 30 s during an editing session it would not be.

**Options for the owner (this touches Phase 5 decisions D-24 and D-25, so it needs approval):**

| Option | What | Effect | Cost and risk |
|--------|------|--------|---------------|
| A. Do nothing | Keep carry-over and one retired generation | Pollution self-heals on the next change per source, but any forced full restage (chunker version bump, model change, the KDOC-02 re-embed) recreates the full retired twin set | Zero work; recall stays degraded until then; the live diagnostic keeps showing about 0.45 |
| B. Retain zero retired generations for catalog sources | `prune_retired` takes a keep count; catalog activation passes 0, documents keep 1 | No retired twins ever accumulate for catalog; the retired generation holds only changed rows anyway, so little is lost | Amends D-25 for catalog only; catalog rollback becomes "re-sync" (the catalog is fully derivable). KDOC-02's rollback runbook must say documents roll back by generation, catalog by re-sync. Small code change, one test |
| C. One-time purge now | Delete retired catalog generations (cascade) then `VACUUM (ANALYZE) chunks`, optionally `REINDEX INDEX CONCURRENTLY ix_chunks_embedding_hnsw` | Removes the existing 31.8k twins immediately | A destructive live-data operation: needs the owner's explicit go, a before and after `evaluate --live-diagnostic`, and a recorded rollback (re-run the catalog ingest; the data is derivable). OD-1 in Phase 6 forbade this in Phase 6; Phase 7 is the planned place |
| D. Delta activation | Move only staged rows into the active generation and delete superseded or removed rows in one transaction, no carry-over | Write cost O(changed) instead of about 5 s per change-bearing round, and no retired rows at all | Rewrites a verified Phase 5 invariant (D-24); needs its own tests; larger scope. Optional later optimisation |
| E. `is_active` column plus partial HNSW index | Denormalise status onto chunks | Index holds active rows only | Retire becomes an UPDATE of every old row (more amplification), needs a migration and index rebuild. Not recommended |

**Recommendation:** B plus C in this phase, in that order (B first so the purge does not recur), with a before and after live diagnostic recorded. Leave D as a documented follow-up unless Phase 8 measures a problem. Also tune autovacuum for `chunks` (for example a small `autovacuum_vacuum_scale_factor`) so dead entries from carry-over and deletes are cleaned promptly. Separately, `KNOWLEDGE_SEARCH_MODE=exact` (measured 18 to 102 ms at 32k rows, Phase 6 record) remains the exactness lever and is a Phase 6 owner decision, not a Phase 7 one. Pre-existing fixture pollution (about 21.7k test records that are legitimately active in Organization and Provider) is a different issue and is not removed by any option above.

### Q5. The delay that can honestly be documented

Components that are measured or can be bounded, each tagged:

| Path | What changes | Bound | Source |
|------|--------------|-------|--------|
| Event path (template update or deactivation, provider deactivation) | Kafka relay plus consumer | about 2 to 3 s p95 on v1.0 consumers | [CITED: docs/nfr.md:114] "end-to-end event lag p95 about 2.1 s for `analytics-projection` and 2.9 s for `notification-trigger`" (not measured for this topic) |
| | Debounce window D | 20 s | [ASSUMED] setting |
| | Wait for the next tick, at most T | 30 s | [ASSUMED] setting |
| | One round R: walk plus render about 13 s, embed of one changed chunk well under 1 s, activate | about 15 to 20 s on this stack | [CITED: 05-08-SUMMARY.md] "stage_catalog ... 13.03 s for 28,614 records"; embedder 25.54 chunks/s [CITED: 04-11-SUMMARY.md] |
| | Total upper estimate | lag + D + T + R about 70 to 75 s typical; the max-wait clause caps starvation at 120 s plus T plus R | derived |
| Scheduled path (clinic, department, provider edits, template creation, effective-date changes) | Next full sync plus one round | up to I + R = 15 min + about 20 s | [ASSUMED] I = 900 s |

**Promise to document (to be measured and recorded in Phase 8, RET-06):** an availability-template edit or deactivation, or a provider deactivation, is searchable within 2 minutes; any other catalog edit within one sync interval plus one round (15 minutes by default). State plainly what is not covered:
- **Template creation emits no event.** `create_availability_template` writes the row and commits without calling `record_schedule_change`; only update and deactivate do [VERIFIED: services/provider/repository/provider_repo.py:286-319 (create, no `record_schedule_change`) versus 392 and 418 (update and deactivate call it)]. A new template reaches the index only through the scheduled sync. This is a real gap against the roadmap sentence "an edit to an availability template"; the plan should document it, not hide it (OD-7-4 offers an event as a Provider change).
- **Provider profile edits emit no event** (`update_provider` has no call to `record_schedule_change`), as the roadmap already states.
- **Time alone changes records.** `weekly_windows` filters templates by an injected `as_of` date against `effective_from` and `effective_to`, so a template that starts or ends changes the rendered text with no event; the scheduled sync catches it (the date is the UTC date of the workflow clock).
- If a round takes longer than the interval, `SKIP` overlap stretches the effective interval to the round time.

### Q6. Validation architecture and risks: see the sections below

## Common Pitfalls

### Pitfall 1: Two catalog writers destroy each other's work
**What goes wrong:** `stage_generation` deletes any existing `building` generation of the source inside its transaction and then inserts its own. A second run that stages while the first is embedding deletes the first's staged rows by cascade; the first then fails at activation with `GenerationState` (`row is None` branch of `activate_generation`), a non-retryable error that fails the run.
**Why it happens:** the unique index only rejects two concurrent inserts; it does not stop a later run from replacing an earlier one's building generation. Overlap policy `SKIP` only protects one Schedule from itself.
**How to avoid:** every catalog writer (CLI, drain tick, full tick) goes through the fixed child id `ingest-corpus`; a busy start is a skip, never a failure.
**Warning signs:** `IngestRunFailed` with `GenerationState` in a sync run; two `ingest-corpus` histories overlapping in time.

### Pitfall 2: Treating a provider event as a provider-only change
**What goes wrong:** re-embedding only the provider's chunk leaves the department and clinic records listing a deactivated provider or stale specialties.
**How to avoid:** one round covers all three entity types (see the table in Q3).

### Pitfall 3: Debounce starvation and lost markers
**What goes wrong:** a trailing-edge debounce never fires for a provider that keeps changing; deleting markers by key after the round drops a mark that arrived mid-round.
**How to avoid:** the max-wait clause and the `last_marked_at <= T0` clear rule, each with a test.

### Pitfall 4: Carry-over write amplification and HNSW bloat from frequent rounds
**What goes wrong:** every change-bearing round rewrites every row of the changed entity type (about 5 s and about 9.7k dead index entries for providers).
**How to avoid:** the drain tick runs a round only when a row is due; keep the full-sync interval at minutes, not seconds; tune autovacuum on `chunks`; consider Option D if Phase 8 shows a problem. Do not shorten the tick to chase freshness without re-measuring.

### Pitfall 5: Catalog-only input is not what the CLI sends
**What goes wrong:** the CLI's `--catalog` is only meaningful together with `--document`; no flag produces `document_ids=[]`. Calling the workflow with `document_ids=None` re-ingests all documents too.
**How to avoid:** build the input in the sync workflow (`document_ids=[]`) and add `--catalog-only` to the CLI.

### Pitfall 6: Worker memory headroom
**What goes wrong:** the worker peaked at 326.8 MiB of its 384 MiB limit during the first full catalog run [CITED: 05-08-SUMMARY.md, "Worker peak memory 326.8 MiB of 384 MiB"]. Repeating a full walk every 15 minutes inside the same process is unmeasured; Python may not return memory between rounds. An OOM kill mid-embed is recoverable (every activity is idempotent) but noisy.
**How to avoid:** measure peak memory and `OOMKilled` over several consecutive rounds before closing the phase; raise the limit only with a fresh docker stats snapshot (Phase 4 D-08 rule).

### Pitfall 7: The embedder is shared with search
A large delta (for example after another test suite creates thousands of throwaway clinics and providers, which this dev database already shows) embeds at about 25 chunks/s while query embedding has a 2 s timeout. A sync storm can turn searches into 503s. Keep embed batches bounded (they are: 50 batches per activity call) and record the interaction as a Phase 8 measurement; do not add a second embedder client.

### Pitfall 8: Contract tests that turn red when a group is added
Adding the group fails `tests/docs/test_phase3_docs.py`, `tests/infra/test_cdc_config.py`, `tests/infra/test_prometheus_config.py`, `tests/libs/test_postgres_registry.py::test_compose_connection_budget`, `tests/knowledge/test_migrations.py` and possibly `tests/docs/test_dashboard.py` until each is updated together with the change (table in Q2). Plan these updates inside the plan that causes them.

### Pitfall 9: Schedule drift
`ensure_schedules` leaves an existing Schedule as it is, so changing an interval or the stage-timeout argument in settings has no effect on a live Schedule. Pin the values in a test and document the one-time update command.

### Pitfall 10: Name-safety failures in test data
The renderer refuses names with long hex runs or 6 or more digits (`UnsafeField`, 1,388 failures in the first live run). E2E entities must use plain names or the "edit" will silently never be indexed.

## Code Examples

### The Schedule registration shape (copy of the v1.0 pattern)
```python
# Source: services/scheduling/schedules.py (idempotent create, SKIP overlap)
Schedule(
    action=ScheduleActionStartWorkflow(
        CATALOG_SYNC_WORKFLOW, SyncInput(mode="drain", stage_timeout_seconds=settings.catalog_stage_timeout_seconds, ...),
        id="knowledge-catalog-sync-run", task_queue=KNOWLEDGE_TASK_QUEUE,
    ),
    spec=ScheduleSpec(intervals=[ScheduleIntervalSpec(every=timedelta(seconds=30))]),
    policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
)
# ensure_schedules: create_schedule(...); except ScheduleAlreadyRunningError: continue
```

### Marker upsert and clear (the invariant)
```sql
-- mark (consumer, inside the claim transaction)
INSERT INTO dirty_sources (source_type, source_id, first_marked_at, last_marked_at, event_count)
VALUES (:t, :id, now(), now(), 1)
ON CONFLICT (source_type, source_id)
DO UPDATE SET last_marked_at = now(), event_count = dirty_sources.event_count + 1;

-- due (tick)
SELECT count(*) FROM dirty_sources
WHERE last_marked_at <= now() - make_interval(secs => :debounce)
   OR first_marked_at <= now() - make_interval(secs => :max_wait);

-- clear (after a SUCCESSFUL round; T0 read from the DB clock before the round)
DELETE FROM dirty_sources WHERE last_marked_at <= :t0;
```

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| Ingestion started only by the admin CLI (Phase 5 D-31) | CLI plus a Schedule, same workflow id guard | Phase 7 | The worker docstring and `test_worker_config.py` expectations that "no Schedules" exist must be updated together |
| Retain one retired generation for every source (D-25) | Zero for catalog sources (proposed, OD-7-1) | Phase 7 | Removes duplicate vectors from HNSW |
| Provider events published but consumed by nobody (`docs/architecture.md` 10.9) | Consumed by `knowledge-index` | Phase 7 | Docs sentence "nobody (published, not consumed)" becomes false and the docs tests read it |

**Deprecated/outdated:** the Provider docstring in `services/provider/events.py` says Scheduling does not act on the event and nothing consumes it; keep it accurate when the consumer lands.

## Runtime State Inventory

Not a rename or migration phase, but it does change live data and live infrastructure state:

| Category | Items Found | Action Required |
|----------|-------------|------------------|
| Stored data | 31,822 retired catalog chunks (and 244 retired document chunks) in the live `knowledge_db` | OD-7-1: policy change (code) plus owner-approved one-time purge (data operation) |
| Live service config | Temporal Schedules for knowledge do not exist; the live Kafka has no `smarthealth.dlq.knowledge-index` topic; Debezium connectors are FAILED | Register the Schedules at worker start; run `kafka-init` before the consumer starts; see OD-7-3 for Debezium |
| OS-registered state | None | None |
| Secrets/env vars | New env vars only (`KNOWLEDGE_CONSUMER_*`, `KNOWLEDGE_SYNC_*`); no new secret (consumer needs none) | Add to Compose and `.env.example` pins |
| Build artifacts | The knowledge image holds the code for the API, worker and consumer; Phase 6 needed an overlay refresh when `docker compose build knowledge` could not finish (network) | Roll order: API first (runs migration 0003), then worker, then consumer; build one image at a time (A28) |

## Environment Availability

| Dependency | Required By | Available | Version | Fallback |
|------------|------------|-----------|---------|----------|
| Docker Compose stack | live checks and e2e | yes | 30 containers up at probe time (knowledge, worker, embedder, Kafka, Schema Registry, Temporal healthy) | none needed |
| Temporal server | Schedules, workflow tests | yes (healthy); tests use `WorkflowEnvironment.start_time_skipping()` | server 1.29.7 per STATE.md, SDK 1.34.0 | none |
| Kafka and Schema Registry | consumer | yes (healthy) | not probed for version | none |
| Postgres with pgvector | store | yes | pgvector 0.8.7 [VERIFIED: live `pg_extension` query] | none |
| Embedder | embeds in the round | yes (healthy) | MiniLM, 292 MiB of 768 MiB | none |
| Debezium CDC (outbox to Kafka) | a real Provider edit reaching the consumer | **no** | connectors RUNNING but every task FAILED ("Unable to obtain valid replication slot"); all four `dbz_*` slots inactive with `wal_status` lost (known baseline from 04-01) | publish the event to Kafka directly in tests (OD-7-3) |
| `.venv` with pytest, alembic | tests | yes | Python 3.12.15 | none |

**Missing dependencies with no fallback:** none that block planning.
**Missing with fallback:** Debezium. Without it the Provider outbox rows (provider_db outbox holds 1,213; the provider topic holds 333 messages) are not relayed; the phase must prove FRESH-02 by producing the Avro event itself, and must not claim an end-to-end proof from the Provider API.

## Validation Architecture

`workflow.nyquist_validation` is true in `.planning/config.json`, so this section applies.

### Test Framework
| Property | Value |
|----------|-------|
| Framework | pytest with `asyncio_mode = "auto"`; markers `integration` (live Postgres and Mongo) and `e2e` (full stack) |
| Config file | `pyproject.toml` `[tool.pytest.ini_options]` |
| Quick run command | `.venv/bin/pytest tests/knowledge/sync tests/events -q -m "not e2e"` |
| Full suite command | `.venv/bin/pytest tests/knowledge tests/infra tests/docs tests/libs/test_postgres_registry.py::test_compose_connection_budget -q -m "not e2e"` |

### Phase Requirements to Test Map

| Req ID | Behavior | Test Type | Automated Command | File Exists? |
|--------|----------|-----------|-------------------|-------------|
| FRESH-01 | A provider specialty edit re-embeds exactly that provider's chunk; nothing changed embeds nothing and rewrites no row (xmin equal) | integration over `ingest_env` | `pytest tests/knowledge/sync/test_catalog_sync.py -x` | no, Wave 0 (builds on existing `test_one_edit_replaces_only_changed_chunks` and `test_second_and_third_runs_write_nothing`) |
| FRESH-01 | Deactivated clinic, department and provider stop appearing in the scoped search statement after a sync, including children of a deactivated parent | integration (repository plus `search_statement()` on the test schema) | `pytest tests/knowledge/sync/test_deactivation_hidden.py -x` | no, Wave 0 (existing `test_deactivated_provider_disappears` stops at the chunk table) |
| FRESH-01 | `ensure_schedules` creates the drain and full Schedules with SKIP overlap, is a no-op the second time, and pins intervals and the stage-timeout argument | integration against Compose Temporal with a test id prefix | `pytest tests/knowledge/sync/test_schedules.py -x` | no, Wave 0 (copy `tests/workflows/test_schedules.py`) |
| FRESH-01 | Single writer: a sync tick while `ingest-corpus` is running reports busy, leaves dirty rows, and does not delete the other run's building generation | time-skipping Temporal | `pytest tests/knowledge/sync/test_single_writer.py -x` | no, Wave 0 |
| FRESH-02 | Replaying the same event id changes nothing (one claim row, one dirty row, event_count 1) | integration | `pytest tests/knowledge/sync/test_consumer.py::test_replay_is_a_no_op -x` | no, Wave 0 |
| FRESH-02 | Claim and marker are one transaction: a failing marker write rolls the claim back so the retry re-applies it | integration | `pytest tests/knowledge/sync/test_consumer.py::test_failed_effect_rolls_back_the_claim -x` | no, Wave 0 (pattern: `tests/events/test_consumer_idempotency.py`) |
| FRESH-02 | A malformed message (undecodable bytes; decoded record with a missing or non-uuid `provider_id`) is dead-lettered to `smarthealth.dlq.knowledge-index` with `dlq.error_type`, the offset advances, and the next message is processed | unit over `tests/events/standins.py` | `pytest tests/knowledge/sync/test_consumer_dlq.py -x` | no, Wave 0 (pattern: `tests/analytics/test_consumer_classification.py`) |
| FRESH-02 | A database outage is `TransientEventError`, not a dead letter; an unknown event type is ignored and committed | unit | same file | no, Wave 0 |
| FRESH-02 | Burst: N events for one provider, then one tick, yield one child run and `FakeEmbedder.calls` totalling one text; N events across M providers embed only changed providers | time-skipping Temporal with `FakeEmbedder` | `pytest tests/knowledge/sync/test_burst_coalescing.py -x` | no, Wave 0 |
| FRESH-02 | Debounce and max-wait: a row not yet due is not drained; a continuously re-marked row becomes due at max-wait; a marker written during a round survives the clear | integration plus time-skipping | `pytest tests/knowledge/sync/test_dirty_queue.py -x` | no, Wave 0 |
| FRESH-02 | A failed round (embedder 503, child fails) keeps the dirty rows | time-skipping | `pytest tests/knowledge/sync/test_sync_failure.py -x` | no, Wave 0 |
| Both | Retention rule (OD-7-1 B): after a catalog activation no retired catalog generation exists, documents still keep one | integration | `pytest tests/knowledge/store/test_generations.py -k retention -x` (extend existing `test_retention_keeps_active_and_latest_retired`) | partly (test exists, rule changes) |
| Both | Contract tests updated with the change (group, DLQ topic, create-topics, Prometheus job, budget comment, migration head) | static | `pytest tests/docs/test_phase3_docs.py tests/infra tests/libs/test_postgres_registry.py::test_compose_connection_budget tests/knowledge/test_migrations.py tests/knowledge/test_compose_knowledge.py -q` | yes, edit |
| FRESH-01, FRESH-02 | Live stack: admin edits a provider specialty through the gateway, waits for the scheduled sync, finds the new text through `/api/knowledge/search` as a public user; deactivates a clinic and it disappears; a directly produced `provider.schedule_changed` becomes searchable within the documented delay; a garbage message on a test topic lands in the DLQ topic | e2e (`SMARTHEALTH_E2E_REQUIRE_STACK=1`) | `pytest tests/e2e/test_knowledge_freshness.py -m e2e` | no, Wave 0. Use per-test topics and groups like the existing `p3test.<hex>` convention; assert on specific entity ids, never global counts (the dev databases churn) |

### Sampling Rate
- **Per task commit:** the quick run command above.
- **Per wave merge:** the full suite command above plus the Phase 5 ingestion tests (`tests/knowledge/ingest tests/knowledge/store`) because the retention rule and worker wiring change.
- **Phase gate:** full knowledge, infra and docs suites green; the live diagnostic (`docker compose exec -T knowledge python -m services.knowledge.evaluate --format json --live-diagnostic`) recorded before and after the retention change; the e2e above green on the live stack; Semgrep and the code-review gate (the Phase 6 security gate JSON predates its CR-01 fix, so re-run).

### Wave 0 Gaps
- [ ] `tests/knowledge/sync/` package with `conftest.py` (reuse `ingest_env`, `FakeEmbedder`, `FakeCatalog`; add a Kafka-free consumer fixture over `tests/events/standins.py`)
- [ ] ORM models for `dirty_sources` and `processed_events` in `repository/models.py` (schemas are built from metadata) and the `knowledge_0003` migration
- [ ] A committed measurement script for the retired-row experiment (the two SQL files used here are in the session scratchpad only; re-create them under `scripts/` so the before and after comparison in Phase 7 uses the same method)
- [ ] No new framework install

## Security Domain

`security_enforcement` is on (ASVS level 1, block on high).

### Applicable ASVS Categories

| ASVS Category | Applies | Standard Control |
|---------------|---------|-----------------|
| V2 Authentication | no new surface (consumer has no HTTP) | existing service-token mint for the catalog reads; the consumer needs no token |
| V3 Session Management | no | n/a |
| V4 Access Control | yes (indirect) | the sync only writes active-generation rows; search keeps SQL-level role and clinic scope; the consumer holds no client secret (least privilege) |
| V5 Input Validation | yes | validate `provider_id` as a UUID before any write; unknown or malformed to `NonRetryableEventError`; markers hold ids only |
| V6 Cryptography | no | n/a |
| V7 Logging | yes | ids, event types, counts and error types only; never payloads, names or text (existing structlog conventions) |

### Known Threat Patterns for this stack

| Pattern | STRIDE | Standard Mitigation |
|---------|--------|---------------------|
| Forged or replayed event on the topic (local Kafka has no authentication, a known v1.0 residual) | Spoofing, Tampering | Events carry ids only and content is re-read from the owner with a service token, so the worst case is a wasted round; PK-deduplicated markers; `claim_event` absorbs replays |
| Event flood causing embedder or Provider load | Denial of service | One row per provider, debounce, one round per tick, SKIP overlap, bounded embed batches |
| Unbounded `dirty_sources` growth from random ids | Denial of service | UUID validation, PK dedupe, clear after rounds; add a stale-row sweep (older than a day) and the backlog gauge |
| PHI in markers, DLQ, logs | Information disclosure | Events are PHI-free by construction (the Avro record is ids, a change type and timestamps); DLQ copies the original bytes only; the PHI canary from Phase 5 keeps guarding the store |
| Retired-row purge removes wrong data | Tampering | Scope the delete to `source_kind = 'catalog' AND status = 'retired'`, take a row-count and hash snapshot first, record the rollback (re-sync), run only with owner go |
| Child-workflow id takeover | Tampering | The id is a constant, started only by the worker, the CLI and the sync; Temporal access is internal-network only (existing posture) |

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A1 | Defaults: tick 30 s, debounce 20 s, max wait 120 s, full sync 900 s | Q3, Q5 | The documented delay changes; all are settings and are measured in Phase 8 |
| A2 | A child workflow start for an id that is already running raises `WorkflowAlreadyStartedError` or a `ChildWorkflowError` wrapping it | Pattern 3 | If it surfaces differently, "busy" would be treated as "failed"; pin with a time-skipping test |
| A3 | The `last_marked_at <= T0` clear rule loses no change (marker time precedes the exports read) | Pattern 2 | A lost update; the invariant needs a dedicated test and review |
| A4 | Repeated full rounds stay inside the worker's 384 MiB (only one run measured, peak 326.8 MiB) | Pitfall 6 | OOM kill loops; measure over several rounds |
| A5 | The retired-row effect on recall measured on temp copies transfers to the live index | Q4 | Smaller real gain; verify with the live diagnostic after OD-7-1 |
| A6 | Skipping the run-level audit entry for a no-change sync is acceptable (or keeping it is) | OD-7-8 | Either audit noise (about 96 entries per day) or a missing audit trail of automated runs |
| A7 | `knowledge-consumer` needs about 128 to 192 MiB | Compose | Wrong limit; measure with docker stats (Phase 4 D-08 rule) |
| A8 | Start position `latest` with pinned offsets is preferable to `earliest` | OD-7-6 | `latest` skips events produced before first start (the sync backstops them); `earliest` replays 333 retained events as markers, harmless and absorbed by one round |
| A9 | Group id `knowledge-index` | Q2 | Cosmetic; it matches `.planning/research/ARCHITECTURE.md` and the repo convention of role names |

## Open Questions (owner decisions flagged)

1. **OD-7-1 Retired-row policy (blocking for the retention part of the plan).** Options A to E in Q4. Recommendation: B then C, with a recorded before and after `--live-diagnostic`. Needs the owner's explicit go for the live purge and for amending D-25 for catalog sources.
2. **OD-7-2 Delta activation (Option D).** Recommend deferring; measured cost today is about 5 s per change-bearing provider round.
3. **OD-7-3 Debezium is down on the live stack.** (a) Prove FRESH-02 live by producing the Avro event directly to the provider topic and state that the Provider-to-Kafka leg is unverified on this stack [recommended]; or (b) first repair the connectors (recreate lost slots and connectors, a Phase 3 carry-over that also affects 54 e2e ids), which is separate scope and needs the owner's approval.
4. **OD-7-4 Template creation emits no event.** Document the gap (recommended) or add an event emission in Provider (new change type needs a CHECK constraint change and a migration in provider_db, touching a v1.0 service).
5. **OD-7-5 Interval numbers.** Confirm 15 min full sync, 30 s tick, 20 s debounce, 120 s max wait, and the wording of the promise ("2 minutes for schedule events, one sync interval otherwise").
6. **OD-7-6 Consumer start position.** `latest` with pinned offsets (v1.0 D-13) versus `earliest` (milestone research). Recommend `latest` in Compose and `earliest` as the code default, like analytics.
7. **OD-7-7 Moving FRESH-02 out of v2.0.** Not recommended: the design adds one small consumer and reuses the pipeline. The sync alone does catch schedule changes, only later.
8. **OD-7-8 Audit entry per no-change sync run.** Each round writes one Mongo audit entry. Choose: keep (automated action audit) or skip when nothing changed.
9. **Provider single-record routes.** Not needed for correctness; revisit only if Phase 8 measures the walk as too expensive.

## Sources

### Primary (HIGH confidence) - read this session
- `services/knowledge/workflows/ingest.py`, `workflows/contracts.py`, `activities/ingest.py`, `repository/generations.py`, `repository/models.py`, `migrations/versions/knowledge_0002_chunks.py`, `records/renderers.py`, `catalog_client.py`, `worker.py`, `config.py`, `ingest_cli.py`, `search/repository.py`
- `libs/events/consumer.py`, `catalog.py`, `idempotency.py`, `start_offsets.py`, `classify.py`, `register.py`, `schemas/ProviderScheduleChanged.avsc`, `libs/temporal.py`
- `services/analytics/consumer.py`, `services/visit/consumer.py`, `services/scheduling/schedules.py`, `services/provider/repository/provider_repo.py`, `services/provider/api/internal.py`, `services/provider/events.py`
- `infra/docker-compose.yml`, `infra/kafka/create-topics.sh`, `infra/prometheus.yml`; tests named in the tables (`tests/docs/test_phase3_docs.py`, `tests/infra/*`, `tests/knowledge/*`, `tests/events/standins.py`, `tests/temporal_fixtures.py`)
- `.planning/research/ARCHITECTURE.md` (Pattern 3, Decision 3), `.planning/phases/05-*/05-CONTEXT.md` (D-24, D-25, D-31), `05-08-SUMMARY.md`, `04-11-SUMMARY.md`, `docs/knowledge-retrieval-decisions.md`, `docs/nfr.md`
- Live stack probes this session (read-only): generation and chunk counts, `pg_stat_user_tables`, index sizes, Debezium connector status, replication slots, topic offsets, container memory
- Two temp-table experiments this session (nothing persisted): HNSW recall with and without retired rows; carry-over `UPDATE` cost

### Secondary (MEDIUM confidence)
- None. No external documentation was needed: the phase reuses in-repo patterns and pinned libraries, so no Context7 or web lookups were made.

### Tertiary (LOW confidence)
- None beyond the `[ASSUMED]` items in the Assumptions Log.

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH, all libraries and seams are already in the repo and were read.
- Architecture: HIGH for the pipeline reuse and consumer; MEDIUM for the single-writer child-id mechanism until A2 is tested.
- Retention findings: MEDIUM-HIGH, measured directly but on temp copies with 80 query-by-example vectors and one run.
- Delay numbers: MEDIUM, composed from older measurements; Phase 8 must measure.
- Pitfalls: HIGH, each traced to code.

**Research date:** 2026-12-13
**Valid until:** about 2026-12-27, or until the live store, the Compose file or the Phase 6 diagnostic changes
