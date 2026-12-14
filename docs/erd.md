# SmartHealth — Entity-Relationship Diagrams (one schema per service, Phase 3)

Since Phase 1.1 there is no single system-of-record schema. Each service owns one PostgreSQL database
and one SQLAlchemy `DeclarativeBase`, and each has its own Alembic baseline. Phase 2 extends
`scheduling_db` (appointments, idempotency keys, history, waitlist) and adds `visit_db` and `billing_db`.
Phase 2.1 adds five migrations (the appointment state machine, schedule-change flags and feed, visit
settlement markers and the case-insensitive email index). Phase 3 adds an `outbox` table (and the publication
`dbz_outbox`) to the four producing services, a new `analytics_db` with its own single baseline, and three
MongoDB collections for the notification delivery log:

| Service | Database | Models | Baseline migration |
|---|---|---|---|
| Identity | `identity_db` | `services/identity/repository/models.py` | `identity_0001_accounts` → `identity_0002_email_lower_unique` (Phase 2.1) |
| Organization | `organization_db` | `services/organization/repository/models.py` | `organization_0001_org_hierarchy` |
| Provider | `provider_db` | `services/provider/repository/models.py` | `provider_0001_providers` → `provider_0002_schedule_change_events` (Phase 2.1) → `provider_0003_outbox` (Phase 3) |
| Patient | `patient_db` | `services/patient/repository/models.py` | `patient_0001_patients` → `patient_0002_outbox` (Phase 3) |
| Scheduling | `scheduling_db` | `services/scheduling/repository/models.py` | `scheduling_0001_provider_slots` → `scheduling_0002_appointments` → `scheduling_0003_waitlist` (Phase 2) → `scheduling_0004_appointment_states` → `scheduling_0005_schedule_change_flags` (Phase 2.1) → `scheduling_0006_outbox` (Phase 3) |
| Visit (Phase 2) | `visit_db` | `services/visit/repository/models.py` | `visit_0001_visits` → `visit_0002_settlement_markers` (Phase 2.1) → `visit_0003_outbox` (Phase 3) |
| Billing (Phase 2) | `billing_db` | `services/billing/repository/models.py` | `billing_0001_billing_records` |
| Analytics (Phase 3) | `analytics_db` | `services/analytics/repository/models.py` | `analytics_0001_projections` (one baseline: `processed_events`, three projection tables, five views) |
| Notification (Phase 3) | none (shared MongoDB) | `services/notification/deliveries.py` | collections `notification_deliveries`, `notification_provider_calls`, `notification_appointment_state` with unique indexes created at start |

**Legend:** `PK` primary key · `FK` foreign key (always *within* one service) · `UK` unique · 🔒 PHI-bearing
(never logged, audited or sent to another service) · soft-deletable tables carry `is_active` + `deactivated_at`.
`UK` on two columns of one table = one composite unique constraint (the comment names it) · `UK` with "partial" = unique only
for the active rows the comment names. A dashed line *inside* one schema is a plain id in the same database with no FK.
**No foreign key crosses a service.** A column that points at another service's row is a plain UUID, drawn as a
**dashed id-only link** in the last diagram and validated at write time through the owner's API (D-05), never at
read time and never with a cascade (D-06). This is asserted by `tests/libs/test_service_isolation.py`.

---

## identity_db

```mermaid
erDiagram
    USERS {
        uuid id PK "gen_random_uuid()"
        varchar(320) email UK "unique on lower(email): uq_users_email_lower (identity_0002)"
        varchar(255) hashed_password
        varchar(32) role "CHECK: patient|provider|front_desk|admin"
        uuid clinic_id "nullable, plain UUID (Organization), no FK; indexed: ix_users_clinic_id"
        timestamptz created_at
    }
```

Accounts only: credentials, role and clinic scope. No patient or provider profile data lives here.
Email identity is case-insensitive: the unique index is on `lower(email)` (`uq_users_email_lower`, Phase 2.1),
so `Alice@x` and `alice@x` are one account. The migration refuses over case-insensitive duplicates (it reports a
group count, never an address) and rewrites no row; legacy mixed-case rows keep their casing.

## organization_db

```mermaid
erDiagram
    CLINICS ||--o{ DEPARTMENTS : "has (FK, same database)"

    CLINICS {
        uuid id PK
        varchar(255) name
        varchar(64) timezone "IANA tz — resolves naive TIME ambiguity"
        timestamptz created_at
        boolean is_active
        timestamptz deactivated_at "nullable"
    }
    DEPARTMENTS {
        uuid id PK
        uuid clinic_id FK
        varchar(255) name
        timestamptz created_at
        boolean is_active
        timestamptz deactivated_at "nullable"
    }
```

## provider_db

```mermaid
erDiagram
    PROVIDERS ||--o{ AVAILABILITY_TEMPLATES : "defines"
    PROVIDERS ||--o{ PROVIDER_SPECIALTIES : ""
    SPECIALTIES ||--o{ PROVIDER_SPECIALTIES : ""
    PROVIDERS |o..o{ SCHEDULE_CHANGE_EVENTS : "provider_id (same db, no FK)"
    AVAILABILITY_TEMPLATES |o..o{ SCHEDULE_CHANGE_EVENTS : "template_id (same db, no FK)"
    SCHEDULE_CHANGE_EVENTS ||..o| OUTBOX : "change_event_id in the payload (one event per feed row)"

    PROVIDERS {
        uuid id PK
        uuid user_id UK "nullable, plain UUID (Identity), no FK"
        uuid department_id "plain UUID (Organization), no FK"
        varchar(255) full_name
        timestamptz created_at
        boolean is_active
        timestamptz deactivated_at "nullable"
    }
    SPECIALTIES {
        uuid id PK
        varchar(255) name UK
    }
    PROVIDER_SPECIALTIES {
        uuid provider_id PK "FK"
        uuid specialty_id PK "FK"
    }
    AVAILABILITY_TEMPLATES {
        uuid id PK
        uuid provider_id FK
        uuid department_id "plain UUID (Organization), no FK"
        smallint day_of_week "CHECK: 0..6 (Mon..Sun)"
        time start_time "clinic-tz naive"
        time end_time
        int slot_duration_minutes "default 30"
        date effective_from
        date effective_to "nullable"
        timestamptz created_at
        boolean is_active
        timestamptz deactivated_at "nullable"
    }
    SCHEDULE_CHANGE_EVENTS {
        uuid id PK
        uuid provider_id "plain id, no FK, not even to providers"
        varchar(32) change_type "CHECK: template_updated|template_deactivated|provider_deactivated"
        uuid template_id "nullable (null for provider_deactivated), plain id, no FK"
        timestamptz created_at
        timestamptz delivered_at "NULL = pending; set by the consumer's acknowledgement"
    }
    OUTBOX {
        uuid id PK "deterministic uuid5 event id; ON CONFLICT (id) DO NOTHING"
        text aggregatetype "routes the topic: appointment|visit|patient|provider"
        text aggregateid "message key (the aggregate id)"
        text type "event type, for example appointment.booked"
        bytea payload "Avro bytes, ids and timestamps only, never PHI"
        text traceparent "nullable; W3C trace context of the producing span"
        int schema_version "default 1"
        timestamptz occurred_at "default now(); the transition's own time"
    }
```

Provider holds no clinic data; the clinic (and its timezone) is reachable through the department's
Organization reference.

`schedule_change_events` (Phase 2.1, `provider_0002`) is Provider's **outbox** for changes that can make
already-generated slots wrong. A row is written in the same transaction as the template edit, template
deactivation or provider deactivation (a change that alters nothing writes none), carries ids and a change
type only, and has no foreign key so it outlives any later cleanup of its subject. Event flow: Provider
outbox row → Scheduling's poller Schedule reads the pending rows over `GET /internal/schedule-changes` →
starts one `ScheduleChangeWorkflow` per event → acknowledges (`delivered_at`) → the workflow withdraws slots
and flags appointments in `scheduling_db`. Partial index `ix_schedule_change_events_pending (created_at, id)
WHERE delivered_at IS NULL` serves the feed; delivered rows are never purged. Phase 3 also publishes each of
these changes as a `provider.schedule_changed` event through the `outbox` below (`provider_0003`), one event per
feed row, with the feed row's id as `change_event_id`; Scheduling does not consume the event and the pull feed is unchanged; the knowledge service's `knowledge-index` group consumes it as a change signal for the search index (ids only; content is re-read from the export routes).

`outbox` (`provider_0003`, Phase 3) is the same table in each producing service's own database: the row is
inserted by the service in the transaction that changes its state and is never updated or deleted, the primary
key is the deterministic event id, `payload` is the Avro record as `bytea`, and the publication `dbz_outbox`
covers this table only, so the `debezium` role (replication plus `SELECT` on `outbox`, nothing else) reads
nothing else. Provider writes `provider.schedule_changed` here.

## patient_db

```mermaid
erDiagram
    PATIENTS {
        uuid id PK
        uuid user_id UK "nullable, plain UUID (Identity), no FK — no login required (PPL-01)"
        uuid clinic_id "plain UUID (Organization), no FK"
        varchar(255) full_name "PHI"
        date date_of_birth "PHI"
        varchar(32) phone "PHI, nullable"
        text address "PHI, nullable"
        timestamptz created_at
        boolean is_active
        timestamptz deactivated_at "nullable"
    }
    OUTBOX {
        uuid id PK "deterministic uuid5 event id; ON CONFLICT (id) DO NOTHING"
        text aggregatetype "routes the topic: appointment|visit|patient|provider"
        text aggregateid "message key (the aggregate id)"
        text type "event type, for example appointment.booked"
        bytea payload "Avro bytes, ids and timestamps only, never PHI"
        text traceparent "nullable; W3C trace context of the producing span"
        int schema_version "default 1"
        timestamptz occurred_at "default now(); the transition's own time"
    }
```

`outbox` (`patient_0002`, Phase 3) holds `patient.registered` and `patient.deactivated`; the payload carries the
patient id, the clinic id and timestamps, never a name, date of birth, phone or address.

🔒 `full_name`, `date_of_birth`, `phone` and `address` are the only PHI-bearing columns in the platform. They live
in this database only and are never written to logs, traces, internal-call URLs, headers or bodies, another
service's database, or the Mongo audit trail (field names only).

## scheduling_db

```mermaid
erDiagram
    PROVIDER_SLOTS ||--o{ APPOINTMENTS : "slot_id (FK, same db)"
    APPOINTMENTS ||--o{ APPOINTMENT_STATUS_HISTORY : "appointment_id (FK)"
    APPOINTMENTS ||..o{ IDEMPOTENCY_KEYS : "appointment_id (same db, no FK)"
    APPOINTMENTS |o..o| PROVIDER_SLOTS : "held_by_appointment_id (same db, no FK)"
    APPOINTMENTS |o..o{ WAITLIST_ENTRIES : "matched_/booked_appointment_id (same db, no FK)"
    APPOINTMENTS ||..o{ OUTBOX : "aggregateid = appointment id (same db, no FK)"
    PROVIDER_SLOTS {
        uuid id PK
        uuid provider_id UK "plain UUID (Provider), no FK; UK with start_time"
        uuid clinic_id "plain UUID (Organization) - Phase 2"
        uuid department_id "plain UUID (Organization) - Phase 2"
        timestamptz start_time UK "with provider_id (uq_provider_slots_provider_start)"
        timestamptz end_time "CHECK end_time > start_time"
        varchar(16) status "CHECK: available|held|booked|cancelled"
        timestamptz held_until "Phase 2: hold expiry (reaper)"
        uuid held_by_appointment_id "Phase 2; appointments.id, same db, no FK"
    }
    APPOINTMENTS {
        uuid id PK
        uuid clinic_id "plain UUID"
        uuid patient_id "plain UUID (Patient)"
        uuid provider_id "plain UUID (Provider)"
        uuid slot_id FK, UK "partial: uq_appointments_active_slot (pending|confirmed|checked_in|completed|no_show)"
        timestamptz slot_start "copied from slot"
        timestamptz slot_end "copied from slot"
        varchar(16) status "CHECK: pending|confirmed|checked_in|completed|no_show|cancelled|failed"
        varchar(64) failure_reason "machine-readable (BillingRejected, hold_expired, workflow_lost, ...)"
        varchar(64) coverage_ref "opaque; never logged or in workflow I/O"
        int version "bumped by cancel/reschedule attempts"
        timestamptz workflow_started_at "NULL = start lost (starter Schedule)"
        timestamptz schedule_change_flagged_at "nullable; set once when a provider schedule change affected this booking (scheduling_0005)"
        varchar(32) schedule_change_reason "nullable; template_updated|template_deactivated|provider_deactivated"
        uuid created_by "plain UUID (Identity user)"
    }
    IDEMPOTENCY_KEYS {
        uuid caller_user_id PK "plain UUID (Identity user)"
        varchar(255) key PK
        char(64) request_hash "SHA-256 of the canonical body"
        uuid appointment_id "appointments.id, same db, no FK"
        timestamptz expires_at "lazy expiry, overwritten not deleted"
    }
    APPOINTMENT_STATUS_HISTORY {
        uuid id PK
        uuid appointment_id FK
        varchar(16) from_status
        varchar(16) to_status "equal to from_status for a note (schedule_changed:..., billing_void_checked)"
        varchar(64) reason
        varchar(64) actor "user id, workflow:<id> or system:reconciler"
    }
    WAITLIST_ENTRIES {
        uuid id PK
        uuid clinic_id "plain UUID (Organization)"
        uuid provider_id UK "plain UUID (Provider); partial UK with patient_id (waiting|matched)"
        uuid patient_id UK "plain UUID (Patient); partial UK with provider_id"
        timestamptz window_start "optional"
        timestamptz window_end "optional, CHECK after start"
        varchar(64) coverage_ref "never returned"
        varchar(16) status "CHECK: waiting|matched|booked|failed|cancelled"
        varchar(64) failure_reason
        uuid matched_appointment_id "appointments.id, same db, no FK"
        uuid booked_appointment_id "appointments.id, same db, no FK"
        int attempts
        uuid created_by "plain UUID (Identity user)"
        timestamptz created_at
        timestamptz updated_at
    }
    OUTBOX {
        uuid id PK "deterministic uuid5 event id; ON CONFLICT (id) DO NOTHING"
        text aggregatetype "routes the topic: appointment|visit|patient|provider"
        text aggregateid "message key (the aggregate id)"
        text type "event type, for example appointment.booked"
        bytea payload "Avro bytes, ids and timestamps only, never PHI"
        text traceparent "nullable; W3C trace context of the producing span"
        int schema_version "default 1"
        timestamptz occurred_at "default now(); the transition's own time"
    }
```

`ex_provider_slots_no_overlap` (GiST, `btree_gist`) still stops overlapping slots for one provider.
Phase 2 adds the appointment-level arbiters: `uq_appointments_active_slot` (partial unique index on
`slot_id`) and `ex_appointments_patient_no_overlap` (one patient cannot hold two overlapping active
appointments). Since Phase 2.1 (`scheduling_0004`) "active" means every slot-holding status: `pending`,
`confirmed`, `checked_in`, `completed` and `no_show`, so a patient who checked in, or whose visit is done,
still holds the slot and cannot be double-booked at the storage layer. The status CHECK lists the same five
plus `cancelled` and `failed`; the model builds both from one vocabulary
(`services/scheduling/domain/enums.py`). `scheduling_0005` adds the two nullable flag columns and the partial
index `ix_appointments_schedule_flagged (clinic_id, slot_start) WHERE schedule_change_flagged_at IS NOT NULL`
(the staff worklist). `scheduling_0006` adds the `outbox` (publication `dbz_outbox`): one row per applied appointment
transition (`appointment.booked`, `.cancelled`, `.rescheduled`, `.checked_in`, `.completed`, `.no_show`), written in
the same transaction as the status change and its `appointment_status_history` row; the event id is a uuid5 of the
appointment id, the event type and the post-transition `version`, and an early-return branch (a repeat, a refusal, a
lost hold) writes nothing. Partial indexes `ix_provider_slots_held_until` (reaper),
`ix_appointments_pending_unstarted` (starter) and `ix_waitlist_fifo` (FIFO claim) serve the background
workflows.

## visit_db (Phase 2)

```mermaid
erDiagram
    VISITS ||--o{ VISIT_STATE_HISTORY : "visit_id (FK)"
    VISITS ||..o{ OUTBOX : "aggregateid = visit id (same db, no FK)"
    VISITS {
        uuid id PK
        uuid appointment_id UK "uq_visits_appointment; plain UUID (Scheduling)"
        uuid clinic_id "plain UUID (Organization)"
        uuid patient_id "plain UUID (Patient)"
        uuid provider_id "plain UUID (Provider)"
        varchar(16) status "CHECK: checked_in|in_progress|completed"
        timestamptz checked_in_at
        timestamptz started_at
        timestamptz completed_at
        timestamptz downstream_started_at "NULL after completion until the visit-downstream consumer starts the workflow (the sweeper is retired)"
        timestamptz billing_settled_at "nullable; set once when billing finalize landed or reached a terminal outcome (visit_0002)"
        varchar(32) billing_outcome "nullable; finalized|no_record|not_finalizable|..."
        timestamptz appointment_settled_at "nullable; set once when the appointment completion landed or reached a terminal outcome"
        varchar(32) appointment_outcome "nullable; completed|no_appointment|not_checked_in"
        uuid created_by "plain UUID (Identity user)"
    }
    VISIT_STATE_HISTORY {
        uuid id PK
        uuid visit_id FK, UK "UK with to_status"
        varchar(16) from_status
        varchar(16) to_status UK "with visit_id (uq_visit_history_visit_to)"
        varchar(64) actor
    }
    OUTBOX {
        uuid id PK "deterministic uuid5 event id; ON CONFLICT (id) DO NOTHING"
        text aggregatetype "routes the topic: appointment|visit|patient|provider"
        text aggregateid "message key (the aggregate id)"
        text type "event type, for example appointment.booked"
        bytea payload "Avro bytes, ids and timestamps only, never PHI"
        text traceparent "nullable; W3C trace context of the producing span"
        int schema_version "default 1"
        timestamptz occurred_at "default now(); the transition's own time"
    }
```

`outbox` (`visit_0003`, Phase 3) holds `visit.completed`, committed with the completion (the id is a uuid5 of the
visit id and the event type). The payload carries the visit, appointment, clinic, patient and provider ids and the
check-in, start and completion timestamps. The `downstream_started_at` marker is set by the visit-downstream
consumer once it has started `visit-completed-<visit id>`, and the partial index `ix_visits_downstream_pending`
(completed visits whose marker is NULL) now serves only the backfill script
(`scripts/backfill_visit_completed_events.py`), not a sweeper.

The settlement markers (`visit_0002`) record which downstream steps of a completed visit have landed. NULL
means "not settled yet" and is what the visit reconciler reads, through the partial index `ix_visits_unsettled
(completed_at) WHERE status = 'completed' AND (billing_settled_at IS NULL OR appointment_settled_at IS NULL)`.
Visits completed before Phase 2.1 have both markers NULL and are not backfilled; their appointment settles as
`not_checked_in`.

## billing_db (Phase 2)

```mermaid
erDiagram
    BILLING_RECORDS ||--o{ BILLING_STATUS_HISTORY : "record_id (FK)"
    BILLING_RECORDS {
        uuid id PK
        uuid appointment_id UK "uq_billing_records_appointment_id; plain UUID (Scheduling)"
        uuid clinic_id "plain UUID (Organization)"
        varchar(16) status "CHECK: pending|verified|failed|voided|refund_pending|refunded|no_refund|finalized"
        varchar(16) coverage_kind "coarse kind only, never the reference"
        varchar(64) reason_code
    }
    BILLING_STATUS_HISTORY {
        uuid id PK
        uuid record_id FK, UK "UK with idempotency_key"
        varchar(16) from_status
        varchar(16) to_status
        varchar(64) reason_code
        varchar(200) idempotency_key UK "with record_id; rows with a NULL key are not constrained"
        varchar(64) actor
    }
```

Billing never stores the coverage reference itself, only the outcome and a coarse `coverage_kind`.

---

## analytics_db (Phase 3)

```mermaid
erDiagram
    PROCESSED_EVENTS {
        uuid event_id PK "with consumer"
        text consumer PK "analytics-projection"
        timestamptz processed_at "default now()"
    }
    PATIENTS {
        uuid patient_id PK
        uuid clinic_id "plain id, indexed: ix_patients_clinic"
        timestamptz registered_at "nullable; patient.registered"
        timestamptz deactivated_at "nullable; patient.deactivated"
    }
    APPOINTMENTS {
        uuid appointment_id PK
        uuid clinic_id "plain id, indexed: ix_appointments_clinic and (clinic_id, booked_at) and (clinic_id, completed_at)"
        uuid patient_id "nullable"
        timestamptz booked_at "nullable; appointment.booked"
        timestamptz slot_start "nullable; versioned by (occurred_at, slot_start)"
        timestamptz cancelled_at "nullable"
        timestamptz checked_in_at "nullable"
        timestamptz completed_at "nullable"
        timestamptz no_show_at "nullable"
        int rescheduled_count "default 0"
        timestamptz last_event_at "latest occurred_at of any appointment event"
    }
    VISITS_COMPLETED {
        uuid visit_id PK
        uuid appointment_id "nullable"
        uuid clinic_id "plain id, indexed: ix_visits_completed_clinic and (clinic_id, completed_at)"
        timestamptz checked_in_at "nullable"
        timestamptz started_at "nullable"
        timestamptz completed_at "NOT NULL; visit.completed"
    }
```

Everything here is **derived** from Kafka events by the `analytics-projection` consumer and can be rebuilt by
replay (`python -m services.analytics.rebuild`). The tables hold ids and timestamps only (no free text, no PHI)
and no foreign keys; the analytics service holds one database URL and imports no other service. The consumer
claims `(event_id, consumer)` in `processed_events` and applies the upsert in the **same transaction**, so a
redelivered event changes nothing and a rolled-back effect rolls its claim back; `processed_events` has no
retention. Upserts create the row if it is absent (an event for an id the projection has never seen is
absorbed), facts are first-write-wins, and arrival order does not matter. Counts start at the Phase 3 cutover
(D-13): earlier patients, appointments and visits are not in these tables.

| View | Definition (also its `COMMENT ON VIEW`) |
|---|---|
| `v_active_patients` | Per clinic, patients registered and not deactivated; the total-patients metric |
| `v_appointments_booked_daily` | Per clinic and UTC day of `booked_at`, appointments booked |
| `v_completed_visits_daily` | Per clinic and UTC day of `completed_at`, completed visits |
| `v_cancellation` | Per clinic and UTC day of `booked_at`, `booked` and `cancelled` counts; the rate is `sum(cancelled) / sum(booked)` over a window, and an empty denominator is no data |
| `v_visit_wait` | One row per completed visit with both timestamps and a non-negative difference: `wait_seconds` = start minus check-in |

`grafana_ro` (SELECT only, default privileges from `db-init`) reads these views for the operations dashboard.

## MongoDB notification collections (Phase 3)

The notification pipeline keeps its delivery log in the shared MongoDB database (`notification_*`, next to the
audit log), not in Postgres. Documents carry ids, types, statuses and timestamps only; the recipient is a
patient id.

| Collection | Key / unique index | Fields | Purpose |
|---|---|---|---|
| `notification_deliveries` | unique `dedupe_key` (`ux_delivery_dedupe_key`) | `notification_type`, `patient_id`, `appointment_id`, `visit_id`, `event_id`, `status` (`sending`, `sent`, `failed`, `skipped_closed`, `skipped_stale`), `attempts`, `message_id`, `provider_replayed`, `last_error_type`, timestamps | One document per dedupe key; the status machine that stops a second send |
| `notification_provider_calls` | unique `dedupe_key` (`ux_provider_call_dedupe_key`) | `message_id`, `notification_type`, `patient_id`, `attempt`, `delivered_at` | The fake provider's idempotency store: the insert **is** the delivery, so a replay after a crash finds the stored result instead of sending again |
| `notification_appointment_state` | unique `appointment_id` (`ux_appointment_state_appointment_id`) | `closed_reason` (`cancelled`, `no_show`, `checked_in`), `closed_at` | Appointments recorded as closed; a reminder for one is skipped at send time |

None of the three has a retention policy.

## knowledge_db (Part B, Phases 4 to 7)

The knowledge service (Part B) owns one more Postgres database, `knowledge_db`, with role `knowledge_svc`, its own
`DeclarativeBase` and three migrations: `knowledge_0001_baseline` (creates no table; checks that the `vector`
extension is present), `knowledge_0002_chunks` (`generations`, `documents`, `chunks`) and `knowledge_0003_freshness`
(`processed_events`, `dirty_sources`, lower autovacuum scale factors on `chunks`). Models:
`services/knowledge/repository/models.py`.

```mermaid
erDiagram
    GENERATIONS ||--o{ CHUNKS : "chunks.generation_id, FK, ON DELETE CASCADE"
    GENERATIONS {
        uuid id PK "default gen_random_uuid()"
        text source_kind "document or catalog; ck_generations_source_kind"
        text source_id "the corpus document or the catalog entity type"
        text status "building, active or retired; ck_generations_status"
        timestamptz created_at "default now()"
        timestamptz activated_at "nullable"
        jsonb candidate_keys "default empty list; the full key set of the run that staged it"
    }
    DOCUMENTS {
        uuid id PK "default gen_random_uuid()"
        text source_kind "ck_documents_source_kind"
        text source_id "uq_documents_source with source_kind"
        text title
        text audience "public, staff or admin; ck_documents_audience"
        uuid clinic_id "nullable; plain id, no foreign key"
        char64 content_hash "nullable"
        text last_status "nullable; ck_documents_last_status"
    }
    CHUNKS {
        uuid id PK "default gen_random_uuid()"
        uuid generation_id FK "ix_chunks_generation_id"
        text document_id "text key of the source document, not a foreign key"
        text ordinal "uq_chunks_generation_key with generation_id and document_id"
        int page "nullable; ck_chunks_page_a19"
        text section "nullable"
        uuid clinic_id "nullable; plain id, no foreign key"
        text audience "public, staff or admin; ck_chunks_audience"
        text model "embedding model that produced the vector"
        smallint dimension "ck_chunks_dimension: dimension = 384"
        text chunker_version
        char64 content_hash "includes the model"
        text text
        int token_count
        vector384 embedding "vector(384), nullable only while a building generation is staged; ix_chunks_embedding_hnsw"
    }
    DIRTY_SOURCES {
        text source_type PK "provider_availability only; ck_dirty_sources_source_type"
        uuid source_id PK "with source_type; pk_dirty_sources"
        timestamptz first_marked_at "default now()"
        timestamptz last_marked_at "default now(); ck_dirty_sources_order"
        int event_count "default 1; ck_dirty_sources_event_count"
    }
    PROCESSED_EVENTS {
        uuid event_id PK "with consumer; processed_events_pkey"
        text consumer PK "knowledge-index"
        timestamptz processed_at "default now()"
    }
```

| Table | Role |
|---|---|
| `generations` | One versioned snapshot of one source. At most one `active` and at most one `building` generation per source, enforced by the partial unique indexes `uq_generations_one_active` and `uq_generations_one_building`; `ix_generations_source_status` serves the lookups |
| `documents` | One row per corpus document and per catalog entity type: title, audience, optional clinic, content hash, last ingest status. `uq_documents_source` is `(source_kind, source_id)` |
| `chunks` | One retrievable unit with its provenance columns and its vector. `uq_chunks_generation_key` is `(generation_id, document_id, ordinal)`; the stage step upserts on it as a retry safety net |
| `dirty_sources` | One marker per provider that a change signal touched; a burst of events is one row with a rising `event_count`, so the drain re-embeds once. Holds a source type and an id only |
| `processed_events` | Same-transaction idempotency claims of the `knowledge-index` consumer, the shape `libs.events.idempotency` defines for every consumer; a redelivered event is a no-op |

**Notes and constraints**

- **Vector index.** `chunks.embedding` is `vector(384)` and has the HNSW index `ix_chunks_embedding_hnsw`:
  `USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)`, created by
  `knowledge_0002_chunks`. The dimension is a one-way door: `ck_chunks_dimension` pins `dimension = 384`, so a model
  with another dimension needs a migration and an index rebuild (no tooling or test covers that; not rehearsed).
  HNSW also indexes `building` and `retired` rows, so a retrieval query must join `generations.status = 'active'`
  in the same statement; the search statement does.
- **Check constraints.** `ck_generations_source_kind`, `ck_generations_status`, `ck_documents_source_kind`,
  `ck_documents_audience`, `ck_documents_last_status`, `ck_chunks_audience`, `ck_chunks_dimension`,
  `ck_chunks_page_a19` (a document chunk carries a page of 1 or more; a catalog-record chunk stores NULL),
  `ck_dirty_sources_source_type`, `ck_dirty_sources_event_count` and `ck_dirty_sources_order`.
- **Extension.** The `vector` extension is created at bootstrap by `infra/postgres-init/create-service-databases.sh`
  (superuser) and only verified, never created, by `knowledge_0001_baseline`. PUBLIC connect on `knowledge_db` is revoked, so only the
  `knowledge_svc` role (and the bootstrap superuser) can connect.
- **Generations.** A source activates in one transaction: the building generation becomes `active` and the
  previous one `retired`. `RETIRED_KEEP` keeps one retired document generation and zero catalog generations.
  Nothing in the code re-activates a retired generation.
- **References.** `clinic_id` on `documents` and `chunks`, and a catalog source's ids, are references to
  Organization and Provider rows received through the `/internal/catalog` export routes. They are plain ids with
  no foreign key across databases; the only foreign key is `chunks.generation_id`, inside `knowledge_db`.
- **No patient data.** No appointment, slot or patient-linked field is stored in `knowledge_db`; the knowledge
  service imports no patient client. Corpus and catalog content is synthetic.

---

## Cross-service references (id-only, no foreign keys)

Dashed lines are plain UUID columns, **validated via owner API (D-05)** at write time. Only the referencing
column is shown for each table.

```mermaid
erDiagram
    ORG_CLINICS ||..o{ ID_USERS : "users.clinic_id — validated via owner API (D-05)"
    ORG_CLINICS ||..o{ PAT_PATIENTS : "patients.clinic_id — validated via owner API (D-05)"
    ID_USERS ||..o| PAT_PATIENTS : "patients.user_id — validated via owner API (D-05)"
    ID_USERS ||..o| PRV_PROVIDERS : "providers.user_id — validated via owner API (D-05)"
    ORG_DEPARTMENTS ||..o{ PRV_PROVIDERS : "providers.department_id — validated via owner API (D-05)"
    ORG_DEPARTMENTS ||..o{ PRV_AVAILABILITY_TEMPLATES : "availability_templates.department_id — validated via owner API (D-05)"
    PRV_PROVIDERS ||..o{ SCH_PROVIDER_SLOTS : "provider_slots.provider_id — validated via owner API (D-05)"
    PAT_PATIENTS ||..o{ SCH_APPOINTMENTS : "appointments.patient_id — validated by the booking saga"
    SCH_APPOINTMENTS ||..o| VIS_VISITS : "visits.appointment_id — checked confirmed via Scheduling /internal"
    SCH_APPOINTMENTS ||..o| BIL_BILLING_RECORDS : "billing_records.appointment_id — created by the pre-check"

    ORG_CLINICS {
        uuid id "organization_db.clinics"
    }
    ORG_DEPARTMENTS {
        uuid id "organization_db.departments"
    }
    ID_USERS {
        uuid clinic_id "identity_db.users"
    }
    PAT_PATIENTS {
        uuid clinic_id "patient_db.patients (PHI)"
    }
    PRV_PROVIDERS {
        uuid department_id "provider_db.providers"
    }
    PRV_AVAILABILITY_TEMPLATES {
        uuid department_id "provider_db.availability_templates"
    }
    SCH_PROVIDER_SLOTS {
        uuid provider_id "scheduling_db.provider_slots"
    }
    SCH_APPOINTMENTS {
        uuid patient_id "scheduling_db.appointments"
    }
    VIS_VISITS {
        uuid appointment_id "visit_db.visits"
    }
    BIL_BILLING_RECORDS {
        uuid appointment_id "billing_db.billing_records"
    }
```

| Reference | Owner called | Checked when | If missing or inactive | If owner cannot answer |
|---|---|---|---|---|
| `users.clinic_id` | Organization | account create | 422 | 503 |
| `patients.clinic_id` | Organization | profile create | 422 | 503 |
| `patients.user_id` | Identity | profile create | 422 | 503 |
| `providers.user_id` | Identity | provider create | 422 | 503 |
| `providers.department_id` | Organization | provider create | 422 | 503 |
| `availability_templates.department_id` | Organization | template create only | 422 | 503 |
| `provider_slots.provider_id`, `clinic_id`, `department_id` | Provider, Organization | slot generation | 422 | 503 |
| `appointments.patient_id`, `provider_id`, clinic scope | Patient, Provider, Organization | booking saga `validate` step (and the API for patient self-booking) | appointment `failed` (`ReferenceInvalid`) | activity retried, then `failed` |
| `visits.appointment_id` | Scheduling (internal check-in, which also moves the appointment to `checked_in`) | check-in | 409 `appointment not confirmed`, `check-in window not open` or `check-in window closed` / 404 | 503 |
| `billing_records.appointment_id` | — (Billing trusts its callers, which are aud-scoped service tokens) | pre-check | — | — |
| `knowledge_db.documents.clinic_id`, `knowledge_db.chunks.clinic_id`, catalog source ids | Organization and Provider, through the `/internal/catalog` export routes | each catalog sync round; no foreign key, no write-time check | not applicable: the export decides what is indexed | the round fails and the previous active generation stays in place |

All Phase 2 references are ids only; reads never enrich across services.

The `knowledge_db` references (last row above) are id-only as well: `knowledge_db` holds copies of catalog text rendered from the export, and no foreign key points into or out of it.

## Constraints that carry weight

| Table | Constraint | What it guarantees |
|---|---|---|
| `scheduling_db.provider_slots` | `EXCLUDE USING gist (provider_id WITH =, tstzrange(start_time,end_time) WITH &&) WHERE status <> 'cancelled'` (`ex_provider_slots_no_overlap`) | A provider's slots never overlap (requires `btree_gist`). |
| `scheduling_db.appointments` | `uq_appointments_active_slot`: `UNIQUE (slot_id) WHERE status IN ('pending','confirmed','checked_in','completed','no_show')` (widened in `scheduling_0004`) | **Double-booking is impossible at the storage layer**: of N concurrent bookings for one slot exactly one row commits; the rest get 409 (proven by the concurrency suite and the live demo). |
| `scheduling_db.appointments` | `ex_appointments_patient_no_overlap`: GiST exclusion on `(patient_id, tstzrange(slot_start, slot_end))` for the same five active statuses (widened in `scheduling_0004`) | One patient cannot be in two places at once, including after check-in or completion. |
| `scheduling_db.appointments` | `ck_appointments_status_valid` (`pending`, `confirmed`, `checked_in`, `completed`, `no_show`, `cancelled`, `failed`) | The seven-state vocabulary is enforced in the database. |
| `scheduling_db.provider_slots` | `ck_provider_slots_end_after_start`; `uq_provider_slots_provider_start` | No empty/negative slots; regeneration is idempotent (`ON CONFLICT DO NOTHING`). |
| `scheduling_db.idempotency_keys` | `PRIMARY KEY (caller_user_id, key)` + `request_hash` | A retried booking returns the original appointment; the same key with a different body is 422. |
| `scheduling_db.waitlist_entries` | `uq_waitlist_active_patient_provider`: `UNIQUE (patient_id, provider_id) WHERE status IN ('waiting','matched')` | A patient waits at most once per provider. |
| `visit_db.visits` | `uq_visits_appointment` | One visit per appointment; a repeated check-in returns the existing visit. |
| `visit_db.visits` | partial index `ix_visits_unsettled` | The reconciler finds completed visits with an empty settlement marker without scanning the table. |
| `provider_db.schedule_change_events` | `ck_schedule_change_events_type_valid`; partial index `ix_schedule_change_events_pending` (`WHERE delivered_at IS NULL`) | Only the three known change types are stored; draining the feed stays cheap however many delivered rows exist. |
| `scheduling_db.outbox`, `visit_db.outbox`, `patient_db.outbox`, `provider_db.outbox` | `PRIMARY KEY (id)` (the deterministic event id), `INSERT ... ON CONFLICT (id) DO NOTHING`; publication `dbz_outbox` on this table only | A retried step cannot write a second event, and the CDC relay can read only the outbox. Insert-only; never pruned |
| `analytics_db.processed_events` | `PRIMARY KEY (event_id, consumer)` | An event is applied once per consumer, in the effect's own transaction |
| `notification_deliveries`, `notification_provider_calls` (Mongo) | unique `dedupe_key` | One send per dedupe key at the delivery log and at the provider's idempotency store |
| `visit_db.visit_state_history` | `uq_visit_history_visit_to` (`visit_id`, `to_status`) | Each visit state is recorded once, however often a transition is retried. |
| `billing_db.billing_records` | `uq_billing_records_appointment_id` | One billing record per appointment. |
| `billing_db.billing_status_history` | `uq_billing_history_record_key` (`record_id`, `idempotency_key`) | A retried billing call is a no-op instead of a second transition. `idempotency_key` is nullable and NULLs never collide, so rows written without a key are not covered. |
| `identity_db.users` | `CHECK role IN ('patient','provider','front_desk','admin')`; `uq_users_email_lower`: `UNIQUE (lower(email))` (`identity_0002`); `ix_users_clinic_id` | The 4-role RBAC vocabulary is enforced in the DB; no duplicate accounts, whatever the casing (legacy mixed-case rows are matched, not rewritten). |
| `provider_db.availability_templates` | `CHECK day_of_week BETWEEN 0 AND 6` | Weekly-template day is always a valid weekday. |
| `patient_db.patients.user_id`, `provider_db.providers.user_id` | `UNIQUE`, `NULLABLE` | A profile may exist with no login (PPL-01), but an account maps to at most one profile (a second link is a 409). |
| `provider_db.specialties.name` | `UNIQUE` | No duplicate specialties; concurrent creations of the same new specialty share one row. |
| `organization_db.departments.clinic_id` | `FOREIGN KEY` to `clinics.id` | The only hierarchy FK that survives, because both tables are in the same database. |

## Design notes

- **Accounts ⟂ profiles (D-04)** — `users` (Identity) and `patients`/`providers` (their own services) are linked
  only by a nullable plain `user_id`, so a front-desk-created patient needs no login (PPL-01) while
  self-registration still works (IAM-01). Creating a profile never creates the account.
- **PHI containment** — PHI columns exist only in `patient_db`; an invariant test fails if one appears elsewhere.
- **Scope chain** — `provider → department → clinic` is no longer a structural FK chain. It holds through
  write-time validation and stays sound only because a department's `clinic_id` cannot change (flagged
  assumption ORG-03, awaiting mentor confirmation).
- **Status, not deletion (Phase 2)** — appointments, visits, billing records and waitlist entries never
  leave their tables: failed bookings, cancellations and compensations are forward status transitions with an
  append-only history row, so every outcome is reconstructable. Phase 2.1 adds `checked_in`, `completed` and
  `no_show` to that history; `no_show` is set only by the reconciler sweep, and a flagged appointment (a provider
  schedule change) stays `confirmed` with its two flag columns set.
- **Outbox, pulled (Phase 2.1)** — `provider_db.schedule_change_events` is written atomically with the change it
  describes and read by Scheduling's poller; the event ids are plain ids with no foreign key, and a delivered
  row is never deleted (a retention job is not part of Phase 2.1).
- **Outbox, relayed (Phase 3)** — the `outbox` tables are the second, push-shaped outbox: written atomically with
  the state change, read by Debezium from the WAL, never updated or deleted by the service (no pruning job exists;
  they are the replay source). Events cross services as ids and timestamps only, so no foreign key and no PHI
  follows them.
- **Soft-delete** — every operational table except `provider_slots` (which uses `status`) and the reference
  tables `users`, `specialties`, `provider_specialties` carries `is_active` + `deactivated_at`; deletion is a
  status flip, never a row removal, and it never cascades across services (D-06).
- **Availability vs slots** — `availability_templates` (Provider) are recurring weekly *rules*; `provider_slots`
  (Scheduling) are concrete bookable rows generated in Phase 2. Template times are clinic-timezone-naive and are
  resolved against a calendar/DST at slot-generation time. Overlapping templates for one provider are still
  allowed (PPL-03 flagged assumption); Phase 2 slot generation must handle them.
- **Part B knowledge store** — `knowledge_db` is a derived index of corpus documents and catalog records (clinics,
  departments, providers, availability templates), not a system of record: it can be rebuilt by re-ingesting. A
  source is replaced by activating a new generation in one transaction, never by editing chunks in place, and the
  embedding model is part of every content hash, so a model change re-embeds every chunk. No patient, appointment
  or slot data is stored (design intent, synthetic data only).
- **Legacy database** — the Phase 1 single `smarthealth` database is untouched and not migrated; no service uses it.

See [`erd.html`](./erd.html) for a standalone visual, and [`architecture.md`](./architecture.md) for the
service breakdown and flow diagrams.
