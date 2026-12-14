# SmartHealth — Intelligent Healthcare Operations Platform (Part A)

## Current Milestone: v2.0 Part B GenAI Layer

**Goal:** Searchable healthcare embeddings and a working semantic retrieval pipeline over SmartHealth's operational data and clinic documents (Week 4: Data Preparation + Retrieval). Week 5 (patient AI assistant, streaming, AI monitoring) follows in a later pass.

**Target features:**
- PDF parsing of synthetic clinic documents (service catalogue, policies, provider bios, FAQs)
- Chunking of operational data (clinics, providers, availability, appointments) and documents
- Embedding generation with a local open model
- Vector storage and search in pgvector (Postgres)
- Semantic retrieval pipeline with a way to check relevance

**Decisions made at milestone start (2026-12-06):** local open embedding model (no data leaves the machine), pgvector in the existing Postgres, synthetic PDFs so the demo is repeatable and contains no real PHI.

## What This Is

SmartHealth is MediNova's foundational healthcare-operations backend — a production-grade, distributed platform for patient/provider management, appointment scheduling, visit workflows, billing pre-checks, notifications, and operational analytics. This milestone builds **Part A (the core platform)**: scalable, consistent, reliable backend services for hospitals, clinics, diagnostic centers, and telemedicine providers. It is delivered as a mentor-reviewed engineering assignment, so **defensible architecture reasoning is a graded deliverable alongside working code**.

## Core Value

Booking, updating, and completing an appointment must be **reliable and consistent under load** — partial failures never corrupt scheduling state, and every operational data model stays accurate, durable, and queryable.

## Requirements

### Validated

- ✓ Patient, provider, clinic and department management with RBAC and audit trail, behind a gateway, one database per service — v1.0
- ✓ Temporal-orchestrated booking, cancel, reschedule, visit and waitlist workflows with database-enforced conflict prevention, idempotency and reconcilers — v1.0
- ✓ Kafka + Schema Registry event backbone via transactional outbox (Debezium), Celery + RabbitMQ background work, event-derived analytics — v1.0
- ✓ Observability: Prometheus, Grafana, Jaeger/OpenTelemetry, structured logs — v1.0
- ✓ Architecture & Decision dashboard (self-contained HTML) — v1.0
- ✓ NFR-07 correctness under contention (200 requests, one winner) — v1.0

### Active

- [ ] Meet or honestly re-justify NFR-01..NFR-05 (isolate the booking-path/saga bottleneck; Phase 3.1, carried forward from v1.0)
- [ ] Measure NFR-06 availability drills and the NFR-08 RTO
- [ ] Close the open v1.0 review findings (Phase 3.2, carried forward): WR-01, WR-04, WR-06, WR-08 residual, WR-09, WR-10, WR-11, CR-02 residual, pool bounds
- [ ] Part B (GenAI layer): data preparation and retrieval first (Week 4), then assistant and streaming (Week 5)

### Out of Scope

- **Part B Week 5 (AI assistant, streaming responses, AI monitoring)** — follows the Week 4 ingestion and retrieval pass; not in this milestone scope yet.
- **Production PHI/HIPAA hardening beyond assignment scope** — this is a learning build; security fundamentals (AuthN/AuthZ, audit trail) are in scope, full compliance certification is not.
- **Real payment-processor integration** — billing pre-check and status workflows are modeled; live payment gateways are out of scope for Part A.

## Context

- **Nature:** Structured learning assignment executed with Claude; mentor reviews focus on system thinking, design clarity, tool understanding, and implementation quality.
- **Execution cadence:** Part A is a 3-week plan — Week 1 Foundation + Core Services, Week 2 Scheduling + Service Workflow, Week 3 Event-Driven System + Observability.
- **Evaluation criteria:** architecture clarity, code quality/maintainability, correct use of the mandated tech stack, reliability & failure handling, observability maturity, depth of engineering understanding.
- **Source docs:** `Smart Health Requirements.md` (functional/non-functional + stack), `SmartHealth — Execution Guidelines.md` (weekly plan + evaluation approach).

## Constraints

- **Tech stack (mandated):** Python, FastAPI, PostgreSQL, a NoSQL DB, Redis, Celery + RabbitMQ, Kafka + Schema Registry, Temporal — Docker + Docker Compose for local orchestration. Observability: Prometheus + Grafana, Jaeger, OpenTelemetry. Deviations must be justified.
- **Reliability:** partial failures must not corrupt scheduling state; workflows must be idempotent, recoverable, and prevent double-processing.
- **Scalability:** must handle tens of thousands of appointment requests, concurrent provider schedule updates, peak booking windows, and multi-clinic operations.
- **Deliverable:** clean repo structure, meaningful commits, README (overview, architecture diagram, setup, API overview, stack), and technical docs (service breakdown, data/event flows, key design decisions, assumptions/tradeoffs).

## Key Decisions

| Decision | Rationale | Outcome |
|----------|-----------|---------|
| NoSQL store → MongoDB | Document model fits audit trails, visit/service records, notification logs; flexible schema for evolving operational data | — Pending (confirm in Phase 1) |
| Temporal for scheduling orchestration | Durable, resumable multi-step workflows with retries/compensation; prevents corrupt scheduling state on partial failure | — Pending |
| Kafka (events) + RabbitMQ/Celery (tasks) | Kafka = durable, replayable cross-service event log; RabbitMQ/Celery = discrete background job execution — different jobs, both needed | — Pending |
| PostgreSQL as system of record | Strong consistency for transactional entities (patients, providers, appointments, billing) | — Pending |
| Redis for hot reads + coordination | Cache provider availability; locks/rate control during peak booking windows | — Pending |
| Eval-helper UI = self-contained HTML dashboard | Opens anywhere during reviews, no server; living record of decisions grows per phase | — Pending |
| Six-service microservice cut, database per service (Phase 1.1) | Week-1 mentor review asked for true microservices; clear bounded contexts, PHI confined to Patient, independent deploy/scale. Costs: network hops, availability coupling, no distributed transactions | Implemented (Phase 1.1) |
| RS256 + JWKS, local verification in every service (Phase 1.1) | Only Identity holds the signing key; services verify from a cached JWKS without calling Identity, so a compromised service cannot mint tokens | Implemented (Phase 1.1) |
| Synchronous reference checks now, event-fed copies in Phase 3 (Phase 1.1) | No Kafka/outbox until Phase 3; fail closed (422 missing/inactive, 503 owner down), no cascade; event-fed copies later remove the availability coupling at the price of eventual consistency. Phase 3 did not build the event-fed copies: the checks are unchanged | Implemented (Phase 1.1) |
| Thin FastAPI gateway with Redis rate limiting (Phase 1.1) | Most reviewable edge; per-IP limits deliberately fail open; no JWT check or aggregation at the edge (every service verifies for itself) | Implemented (Phase 1.1) |
| Audit after a committed step (Phase 2.1, S3) | Non-fatal: log `audit.write_failed`, keep the outcome; transactional outbox in Phase 3 (moving audit into it was deferred in Phase 3 and accepted). The transition is already durable in `appointment_status_history`; failing the request or the workflow after the commit would corrupt the caller's view. Cost: an audit entry can be lost if Mongo is down at that instant | Implemented (Phase 2.1) |
| Schedule-change delivery (Phase 2.1, M2) | Provider outbox table pulled by a polling Schedule, not pushed. A push is lost if Scheduling or Temporal is down when the change happens; the pending-until-acknowledged table has no such window and Phase 3 can publish the same rows to Kafka. Cost: up to one poll interval of delay | Implemented (Phase 2.1) |
| Stale-slot detection (Phase 2.1, M2) | Set difference against the re-expanded current templates, not tracking which template made which slot. Idempotent, needs no slot-to-template link and reuses the tested generator, so the candidate set cannot drift from what generation produces | Implemented (Phase 2.1) |
| Stuck-state recovery (Phase 2.1, S4) | Temporal Schedule per service running one idempotent reconciler workflow (overlap SKIP, batch cap, conditional updates). Same pattern as the hold reaper and the starter, observable in the Temporal UI; re-derives outcomes from the database instead of guessing. Cost: polling, and no fairness beyond oldest first | Implemented (Phase 2.1) |
| Check-in window (Phase 2.1, M1) | Opens 60 minutes before the slot, closes at slot end; no-show grace 30 minutes; all by the database clock and configurable. Judging with `now()` in the locking `SELECT` removes clock skew between services and makes the decision atomic with the transition | Implemented (Phase 2.1) |
| Refresh tokens (Phase 2.1, C1) | Single-use rotation with an atomic Redis claim and an `rjti` claim on the access token. One winner under concurrent reuse; logout revokes both tokens without client cooperation. Cost: clients must store the rotated token; a Redis outage blocks refresh (fail closed) | Implemented (Phase 2.1) |
| bcrypt placement (Phase 2.1, C2) | Bounded named thread pool via `run_in_executor`. bcrypt releases the GIL, so a small pool runs in parallel without stalling the event loop (proven by a loop-lag test) | Implemented (Phase 2.1) |
| Case-insensitive email (Phase 2.1, C3) | `lower(email)` unique expression index and a normalizer, without rewriting existing rows. Cheap and reversible: the migration refuses over duplicates (count only) and the downgrade just drops the index. Cost: legacy rows keep mixed casing | Implemented (Phase 2.1) |
| Pagination convention (Phase 2.1, C5) | Plain array body, `X-Total-Count`, `limit` 1..200 default 50, `offset` >= 0, order `(created_at, id)`, `422` outside bounds. Backward compatible with existing clients and Visit's list; the id tiebreak makes paging stable | Implemented (Phase 2.1) |
| Load test and NFRs (Phase 2.1, D1, D2) | k6 from a pinned Docker image; targets single-sourced in `loadtest/nfr.json`, checked against the PRD table and `docs/nfr.md` by a test. No package added to the project; a changed number cannot drift between the documents and the thresholds. Cost: the targets are not yet measured (Phase 3) | Implemented (Phase 2.1) |
| Outbox relay by CDC (Phase 3, D-01) | Debezium reads the Postgres WAL and relays each service's `outbox` row to Kafka; services only insert the row in the same transaction as the state change, so no service holds a relay loop and there is no dual-write gap. Ordering comes from the log and there is no polling load on Postgres. Cost accepted: Kafka Connect and logical replication must be operated (`wal_level=logical`, a replication slot per database that retains WAL while Connect is down, connector task state to watch, one Postgres restart), and delivery is at-least-once on the wire. Costly to reverse | Implemented (Phase 3) |
| Kafka Connect image (Phase 3, deviation) | `quay.io/debezium/connect:3.7.1.Final` for Connect only; broker and Schema Registry stay on the same Confluent Platform line (7.6.13). `cp-kafka-connect:7.6.13` runs Java 11 and cannot load Debezium 3.x. A deliberate deviation from the same-CP-line rule, accepted by the user at plan 03-01 ("Accept all six (Recommended)") | Implemented (Phase 3) |
| Projections on a Kafka consumer, not Celery (Phase 3, EVENT-04 deviation) | A stateful upsert needs its idempotency claim in the same database transaction as the effect, which a Kafka consumer with a processed-event table gives and a Celery task does not. Celery covers notifications and follow-up sends. Accepted by the user at plan 03-01; the EVENT-04 wording in REQUIREMENTS.md was not edited | Implemented (Phase 3) |
| Event format and contracts (Phase 3, D-05) | Avro with Schema Registry, one subject per event type, BACKWARD; each service serializes with a strict serializer (`auto.register.schemas=False`) into a `bytea` outbox column and Debezium forwards the bytes; only the `schema-init` job registers. Payloads carry ids and timestamps only (PHI-free). Cost: Schema Registry is a cached write-path dependency (a cold start during an outage cannot become ready). One-way | Implemented (Phase 3) |
| Topic per aggregate (Phase 3, D-06) | `smarthealth.{appointment,visit,patient,provider}.events`, key = aggregate id, event type in the Avro record name: per-aggregate order is kept (booked before cancelled), which per-event-type topics would lose. Three partitions, `retention.ms=-1`. The claim "every state change" is scoped to the ten D-07 event types | Implemented (Phase 3) |
| Idempotency by effect type (Phase 3, D-08) | No loss, at-least-once on the wire, effect-level exactly-once: a processed-event claim in the same transaction as a database effect (analytics), deterministic workflow ids with reject-duplicate for Temporal starts, a unique dedupe key at the delivery log and the provider's idempotency store for sends. Caveat: a real SMS or email provider must accept an idempotency key for the same guarantee | Implemented (Phase 3) |
| Reminders on Temporal timers (Phase 3, D-02) | One `ReminderWorkflow` per appointment on `notification-tq`: durable, replay-tested, cancellable and movable by signal; the timer enqueues the same Celery send task. A Celery ETA message lives in the broker and a beat schedule is a cron, not a per-appointment timer. Cost: one idle workflow per active appointment; the later firing inside the same trace was not exercised | Implemented (Phase 3) |
| Celery on RabbitMQ 4.3 (Phase 3) | Threads pool, `acks_late`, classic queues, remote control, events, mingle, gossip and heartbeat off (Celery 5.6.3 will not start on 4.3 otherwise), a dead-letter exchange to `notifications.dlq`, and a non-admin broker user on its own vhost. Quorum queues are the production path | Implemented (Phase 3) |
| Visit sweeper retired (Phase 3, D-03) | `visit.completed` is committed with the transition and is the only downstream trigger; the Schedule is deleted and the workflow stays as a no-op tombstone so recorded histories replay. Proven by kill-between-commit-and-publish tests. The hold reaper, pending-booking starter and both reconcilers stay: events do not subsume them | Implemented (Phase 3) |
| Analytics start at cutover and wait definition (Phase 3, D-13, D-10) | Events exist only for new activity, so the five metrics count from go-live with no history backfill (a rebuild replays everything still retained, including throw-away test events). Average wait is check-in to visit start, not appointment start minus check-in (zero or negative for an on-time arrival) | Implemented (Phase 3) |
| NFR measurement after Phase 3 (D-04) | Only the k6 `smoke` profile ran during Phase 3 (three runs, every threshold passed, accept latency crept up); `sustained`, `burst` and `contention` were deferred by the user until after Phase 3, so NFR-01..08 stay unmeasured targets | — Pending (measurement after Phase 3) |
| Postgres image for pgvector (Phase 4, D-03) | Only the `postgres` service moved to `pgvector/pgvector:0.8.7-pg15-trixie` on the existing volume (same major and Debian base, so no collation or libc change), after a full logical backup of every database plus a cold volume tarball outside the repository (`/Users/emumba/smarthealth-backups/20261207T174015Z`, see 04-02-SUMMARY) and a before/after data-intact diff. `knowledge_db` and `CREATE EXTENSION vector` are created at bootstrap as the superuser. Rollback is two-step: previous tag then dump restore. Costly to reverse | Implemented (Phase 4) |
| Embedder model: all-MiniLM-L6-v2 (Phase 4, D-07 as amended by owner decision 3, 2026-12-07) | Measured on this machine at the container's limits (768m, 2 CPUs, `--network none`, three runs, medians, 04-EMBEDDER-BENCH.json): bge-small 14.80 chunks/s (misses the 15 threshold by 1.3 percent), p95 12.49 ms, peak RSS 298.6 MiB; MiniLM 25.54 chunks/s, p95 3.78 ms, peak RSS 346.5 MiB, passes every threshold and hit@1 18 vs 17. Owner accepted the computed outcome (switch-minilm). Cost: 256-token window, so Phase 5 caps chunks near 200 tokens. Reversible until Phase 5 stores vectors (both are 384-dim); revert by removing the four build args on the embedder service | Phase 4 (measured) |
| Embedder topology: separate container (Phase 4, D-08 as amended by owner decision 3) | Decided before the embedder was deployed from the pre-embedder projection (idle 58.2 percent, projected 72.9 percent, at or under the 83 percent band) and confirmed by the owner at 04-09 (04-TOPOLOGY.json). Realized after deployment: 61.16 percent of the 8,217,665,536-byte VM with 30 containers idle (11.74 points under the projection; informational, not re-decided). The in-process fallback (04-10) was not built; no D-13 deviation arises, the embedder has its own Prometheus job | Phase 4 (measured) |
| Catalog export contract (Phase 4, owner decision 2) | Organization and Provider expose internal routes `/internal/catalog/...` that only the knowledge service token may call, as keyset pages `{items, next_after}` over existing columns only, with `is_active` kept, `description` and `type` omitted, inactive rows included; the gateway does not route them (404). Knowledge reads catalog data through these routes only and has no client for the Patient service (enforced by a test). Cost: knowledge is eventually consistent with the catalog until the next export walk | Implemented (Phase 4) |
| Wrong-audience service token stays 401 (Phase 4, owner decision 1, amends D-16) | The shared internal guard in `libs/auth/internal.py` is unchanged: a token minted for another audience is rejected as an invalid token (401), not 403. 403 remains for any other service and for any user token on a knowledge-only route. Avoids changing a guard every service shares | Implemented (Phase 4) |
| Knowledge connection pools (Phase 4) | Knowledge uses pool 3 + 2 overflow per worker (two gunicorn workers), mem_limit 384m with idle use 204.8 MiB (53 percent). The Compose worst-case connection budget is 251 of 297 Postgres connections (derived by `test_compose_connection_budget`; the embedder holds no database, so the separate-container topology needs no more) | Implemented (Phase 4) |
| Regression gate for Phase 4 (owner decision 4, KNW-05) | Not "the whole suite passes" but "no new failure in either section (non-e2e, e2e) against the 04-TEST-BASELINE failure list", compared by test id with `scripts/compare_test_outcomes.py`; the baseline already carries pre-existing failures. Measured at the close of Phase 4 with every Phase 4 container running (embedder on MiniLM): non-e2e 16 listed baseline failures, 15 failed now; e2e 58 listed baseline failures and errors, 54 now (34 failed, 20 errors); `compare_test_outcomes.py` reports no new failures in either section (04-TEST-FINAL.txt). Any new id is re-run twice before it may be called a flake | Phase 4 (measured) |
| Index freshness architecture (Phase 7) | The `knowledge-index` consumer only claims an event and marks one `dirty_sources` row per provider; a drain Schedule (30 s) and a full Schedule (900 s) run `CatalogSyncWorkflow`, and every round is an `ingest-corpus` child, so there is one catalog writer. Index text comes from the owners' exports, never from an event. Costs: every round re-walks all exports; the drain Schedule starts about 2,880 idle executions a day | Implemented (Phase 7); live e2e 10 passed in the plan 07-09 wave gate. Provider-outbox-to-Kafka leg unverified (see OD-7-3) |
| Documented freshness delays (Phase 7, OD-7-5) | Event path 120 s (derived bound 115 s); scheduled path one full interval plus one round (960 s by default). Measured: event path 59 s (07-07 tracer), 54.4 s and 51.7 s (07-09 e2e); one round after a Schedule trigger 22.0 to 79.4 s; the 900 s wait itself was not measured. Phase 8 (RET-06) measures them as NFRs, including search latency during a sync round | Pending owner acceptance (planner resolution of the numbers and wording) |
| Catalog retention: zero retired generations (Phase 7, OD-7-1, owner answer b-and-c, 2026-12-13) | Removes duplicate vectors from the HNSW index (research Q4). Recovery: re-sync restores active catalog content; the 07-07 pre-roll archive restores pre-rollout retired rows; generations superseded after the rollout are not recoverable; reversal is a code change | Implemented (Phase 7); owner accepted the recovery limits |
| Skip the one-time purge (Phase 7, 07-08, owner, 2026-12-13) | The keep-0 rule already pruned all 31,822 retired catalog chunks at the 07-07 rollout, so the purge found nothing. AFTER recall at 10 over all rows 0.6312 (BEFORE 0.4987); active-only 0.7075 (BEFORE 0.7275, not improved); live overlap 0.614 (BEFORE 0.4512). No VACUUM or REINDEX | Implemented (Phase 7); whether to REINDEX is an open owner decision |
| OD-7-3: Debezium down, event produced directly (Phase 7) | FRESH-02 proven from the Kafka topic onward by producing the Avro event in the test; the Provider-outbox-to-Kafka leg is unverified while Debezium is down (Phase 3 carry-over) | Pending owner acceptance |
| OD-7-4: template creation emits no event (Phase 7) | A new template reaches the index through the full Schedule only; Provider is not changed in this phase | Pending owner acceptance |
| OD-7-2: delta activation deferred (Phase 7) | Measured carry-over cost about 5 s per change-bearing provider round (research); autovacuum tuned on `chunks` instead | Pending owner acceptance |
| OD-7-5: interval numbers and promise wording (Phase 7) | Full 900 s, drain 30 s, debounce 20 s, max wait 120 s; promise wording as in the decision record | Pending owner acceptance |
| OD-7-6: consumer start position (Phase 7) | Code default `earliest`, Compose `latest` with pinned offsets; events produced before the first start are skipped and the full Schedule backstops them | Pending owner acceptance |
| OD-7-7: FRESH-02 stays in v2.0 (Phase 7) | The design adds one small consumer and reuses the ingest pipeline; the sync alone would catch schedule changes, later | Pending owner acceptance |
| OD-7-8: audit entry per round (Phase 7) | Each round that starts a child keeps the Phase 5 run audit entry (about 96 a day from the full Schedule); idle drain ticks write none | Pending owner acceptance |
| Retrieval NFR registry with referenced numbers (Phase 8) | `loadtest/knowledge_nfr.json` holds the new retrieval numbers; the golden floors, the 120 s event promise, the 60 s round allowance and the 960 s scheduled bound stay owned by `relevance_bar.json` and `schedules.py` and are resolved by a drift test, so a copy cannot drift | Pending owner acceptance |
| Demand model and 4 requests per second search load (Phase 8) | About 4.2 searches per second at peak from the Part A model; 4 requests per second is the most one client can send through the gateway budget without a 429. An estimate, not observed traffic | Pending owner acceptance |
| Measured retrieval NFRs, recorded as measured (Phase 8, RET-06) | 2026-12-14 on one dev host: KNFR-01 met (p95 51.0 to 67.8 ms, p99 152.5 to 284.5 ms, 3 runs of 480 requests), KNFR-03 met (55.1 chunks per embed-second, 0.98529 of full rounds within 60 s), KNFR-02 not met on the live index (hit@3 0.6389, hit@5 0.6944, MRR 0.5542 against 0.85, 0.9, 0.75), KNFR-04 not met on the 24 h cadence rule (68 ok full rounds against 90; event path 43.8 s and overlap 13.8 s are within 120 s). No target or floor was lowered | Implemented (Phase 8); verdict rules pending owner acceptance |
| Live ANN recall limit stays an owner decision (Phase 8, D-16) | The live KNFR-02 miss is consistent with the open ANN overlap of about 0.614, which is unproven as the cause; exact mode, REINDEX or a live-recall gate was not chosen here | Pending owner decision |
| Retrieval dashboard on existing metrics, Jaeger left running (Phase 8, KOBS-01, KOBS-02) | `smarthealth-knowledge-retrieval` has 19 panels, all with data; one search is one 21-span trace across gateway, knowledge and embedder; four knowledge jobs up after a SIGHUP reload. Owner approved starting Jaeger and leaving it running (08-05). The embedder outage and slow-stage drills were not run (owner no-go, 08-08), so diagnosis of a failure is not shown; the owner checked the rendered dashboard (recorded in 08-VERIFICATION.md, 2026-12-14) | Implemented (Phase 8); diagnosability by drill not shown |
| RET-08 end-to-end scoped answers through the gateway (Phase 8, owner go-create, 08-06) | A front_desk (clinic-b) user got cited answers including both expected staff documents; a patient user was cited no restricted document and received no restricted chunk; the test-created accounts were deleted. One run | Implemented (Phase 8) |
| Full test suites not run in Phase 8 (D-15, owner instruction 2026-12-14) | Only targeted tests ran in each plan; the owner runs one full non-e2e and e2e regression after all remaining work. A known deviation, not a gap | Known deviation; regression pending the owner |
| OD-9-1: runbook documents what exists; no rollback tool, no live rehearsal (Phase 9) | The runbook documents the re-embed after a model change, the revert-and-re-ingest and `RETIRED_KEEP`, and says plainly that no tool re-activates a retired generation (catalog sources keep none). No rollback tool was built and the runbook was not rehearsed on the live stack. This is a known deviation from ROADMAP Phase 9 criterion 2 ("rolls back to the previous generation"): met only as the documented revert-and-re-ingest plus the automatic rollback of a failed or killed run. The owner accepted the criterion 2 deviation on 2026-12-14 (override in 09-VERIFICATION.md); no re-activation tool exists and there was no live rehearsal; the ROADMAP text is not edited | Owner decision 2026-12-14; deviation accepted 2026-12-14 |
| OD-9-4: full regression not run in Phase 9 (D-15) | The D-15 full non-e2e and e2e regression is not run in Phase 9; the owner runs it after the Week 5 work. Only the targeted docs tests, Semgrep and the code-review gate ran (09-SECURITY-GATE.json). A known deviation, not a gap | Owner decision 2026-12-14 |
| OD-9-2: the Part B PRD lives at docs/part-b-prd.md (Phase 9) | One PRD with a traceability table that `tests/docs/test_part_b_traceability.py` parses, so the map cannot drift from the 26 v2.0 requirement ids | Accepted by the owner 2026-12-14 |
| OD-9-3: runbook header (Phase 9) | `docs/knowledge-runbook.md` opens with Purpose, Objectives and Scope, and Scope lists HR, Admin, Finance and IT & Cyber Security. Whether the runbook is filed as an Emumba SOP is the owner's call; it claims no control in place | Accepted by the owner 2026-12-14 |
| OD-9-5: plans never tick KDOC checkboxes (Phase 9) | The plans correct the stale statements the research named (the KOBS-02 status and gap (2) of the Phase 8 close-out note in REQUIREMENTS.md, the dashboard roadmap block) but leave KDOC-01 to KDOC-03 unticked; the verifier ticks them | Accepted by the owner 2026-12-14 |
| Guard design for Part B documents (Phase 9) | The Part B test modules import the Phase 3 helpers rather than copying them; `tests/docs/test_phase3_docs.py` is not edited. The guards prove that text and code agree, not that any mapped test passes | Accepted by the owner 2026-12-14 |

## Evolution

This document evolves at phase transitions and milestone boundaries.

**After each phase transition** (via `/gsd-transition`):
1. Requirements invalidated? → Move to Out of Scope with reason
2. Requirements validated? → Move to Validated with phase reference
3. New requirements emerged? → Add to Active
4. Decisions to log? → Add to Key Decisions
5. "What This Is" still accurate? → Update if drifted

**After each milestone** (via `/gsd-complete-milestone`):
1. Full review of all sections
2. Core Value check — still the right priority?
3. Audit Out of Scope — reasons still valid (esp. Part B promotion)?
4. Update Context with current state

## Current State

v1.0 (Part A core platform) shipped 2026-12-06 as an override closeout: all functional requirements are satisfied, NFR-07 is met, NFR-01..05 were measured and not met on the local stack, NFR-06 and the NFR-08 RTO are unmeasured. See `.planning/MILESTONES.md` (Known Gaps) and `.planning/milestones/v1.0-MILESTONE-AUDIT.md`.

---
*Last updated: 2026-12-06 after starting milestone v2.0*
