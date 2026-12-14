# SmartHealth — Architecture (Part A: Phases 1 to 3, platform and event backbone; Part B: Phases 4 to 9, knowledge retrieval)

Foundational healthcare-operations backend. Phase 1.1 re-delivered it as independently deployable
services (gateway, Identity, Organization, Provider, Patient, Scheduling skeleton), each owning
its own PostgreSQL database, with RS256 tokens verified locally, an append-only PHI-free audit
trail and connected tracing. **Phase 2** turns Scheduling into a real service and adds **Visit**
and **Billing**: on-demand slots, asynchronous booking as a **Temporal saga with compensation**,
cancel, reschedule, a waitlist that auto-books freed slots, the visit state machine with
non-blocking downstream work, and a simulated billing pre-check — executed by two dedicated
worker containers (`scheduling-worker`, `visit-worker`). **Phase 2.1** closes the Week 1-2 mentor
review without adding product scope: an appointment state machine with a check-in window (4d), provider
schedule-change propagation (4e), reconcilers for stuck states (4f), single-use refresh tokens, paginated
lists, self-service reads, and quantified NFRs with a runnable load test ([`nfr.md`](./nfr.md)).
**Phase 3** adds the event backbone and the work that runs off it ([section 10](#10-phase-3-event-backbone-notifications-analytics-and-observability)):
every service in the D-07 event set writes a transactional outbox row in the same transaction as its state
change, Debezium relays it to Kafka with Avro payloads, and three idempotent consumers drive notifications and
reminders (Celery on RabbitMQ, Temporal timers), the visit downstream work (the visit sweeper is retired) and
the analytics projections; every process exposes Prometheus metrics, Grafana dashboards are provisioned from
files, and one booking is one connected trace.

> **Scope note.** Temporal is live from Phase 2; Kafka, Schema Registry, Debezium, RabbitMQ/Celery and the
> analytics service are live from Phase 3. Sections 1 to 9 keep the Phase 1.1 to 2.1 descriptions; where Phase 3
> changed one, the text says so and points to section 10. The notification activities inside the Phase 2
> workflows are **intent records** that send nothing; delivery is event-driven. The dedicated Audit service is
> not built (audit stays a shared library writing to Mongo). This is a local/dev system with synthetic data
> only; nothing here is claimed as production-hardened (logout, PHI log-safety and database isolation are
> implemented but not fully hardened; Kafka and Connect have no authentication on the dev network); see
> [Known limitations](#7-known-limitations-and-unverified-items) and [10.9](#109-limitations-and-operations-notes).

---

## 1. System / Component Diagram

```mermaid
flowchart TB
    subgraph clients["Clients (role-scoped)"]
        C1["Patient"]
        C2["Front-desk"]
        C3["Provider"]
        C4["Admin"]
    end

    subgraph edge["Edge — wired"]
        GW["API Gateway :8000<br/>FastAPI + httpx proxy<br/>route table · /internal + unsafe paths 404<br/>per-IP limits (fail-open) · no JWT check"]
    end

    subgraph svc["Services — wired (each: FastAPI, gunicorn + uvicorn workers)"]
        direction LR
        ID["Identity<br/>users · RS256 signer · JWKS<br/>/internal/users"]
        ORG["Organization<br/>clinics · departments<br/>/internal/clinics · /departments"]
        PRV["Provider<br/>providers · specialties<br/>availability templates<br/>/internal/providers"]
        PAT["Patient<br/>patients (the only PHI)"]
        SCH["Scheduling<br/>slots · appointments · waitlist<br/>/api/slots · /api/appointments · /api/waitlist"]
        VIS["Visit<br/>visits · state history<br/>/api/visits"]
        BIL["Billing<br/>billing records · history<br/>/internal/billing · read-only /api/billing"]
    end

    subgraph wf["Workflows — wired (Phase 2)"]
        direction LR
        TMP["Temporal (auto-setup, + UI)<br/>scheduling-tq · visit-tq"]
        SW["scheduling-worker<br/>Booking · Cancel · Reschedule · WaitlistAdvance<br/>ScheduleChange · reaper · starter<br/>schedule-change poller · reconciler"]
        VW["visit-worker<br/>VisitCompleted · sweeper tombstone · reconciler"]
    end

    subgraph pg["PostgreSQL — one container, one database + role per service"]
        direction LR
        D1[("identity_db")]
        D2[("organization_db")]
        D3[("provider_db")]
        D4[("patient_db")]
        D5[("scheduling_db")]
        D6[("visit_db")]
        D7[("billing_db")]
        D8[("analytics_db")]
    end

    subgraph shared["Shared infrastructure (not service databases)"]
        direction LR
        MG[("MongoDB<br/>audit_log<br/>PHI-safe")]
        RD[("Redis<br/>jti denylist<br/>rate-limit counters")]
    end

    subgraph obs["Observability — wired"]
        direction LR
        JG["Jaeger<br/>OTLP :4317"]
        PR["Prometheus<br/>one job per service"]
        GF["Grafana"]
    end

    subgraph evt["Event backbone and background work — wired (Phase 3)"]
        direction LR
        DBZ["Connect (Debezium)<br/>one connector per outbox database"]
        KF["Kafka + Schema Registry<br/>topic per aggregate · Avro"]
        VC["visit-consumer<br/>group visit-downstream"]
        NCS["notification-consumer<br/>group notification-trigger"]
        AC["analytics-consumer<br/>group analytics-projection"]
        NTW["notification-temporal-worker<br/>reminders · follow-ups"]
        CEL["notification-celery<br/>RabbitMQ · fake provider"]
        AN["analytics<br/>read API /api/analytics"]
    end

    clients -->|HTTPS + Bearer JWT| GW
    GW --> ID & ORG & PRV & PAT & SCH & VIS & BIL
    ID --> D1
    ORG --> D2
    PRV --> D3
    PAT --> D4
    SCH --> D5
    VIS --> D6
    BIL --> D7
    SCH -->|start workflow| TMP
    VIS -->|start workflow| TMP
    SW -->|poll scheduling-tq| TMP
    VW -->|poll visit-tq| TMP
    SW -.->|service token| PAT & PRV & ORG & BIL
    SW --> D5
    VW -.->|service token| BIL
    VW --> D6
    VIS -.->|service token| SCH & PRV
    svc -->|audit every mutation| MG
    GW -->|rate-limit counters| RD
    svc -->|denylist check| RD
    ID -.->|JWKS, fetched + cached| svc
    PRV -.->|reference check| ORG
    PAT -.->|reference check| ORG
    ID -.->|reference check| ORG
    PRV -.->|reference check| ID
    PAT -.->|reference check| ID
    svc -.->|spans| JG
    PR -->|scrape| svc
    GF --> PR
    D3 & D4 & D5 & D6 -->|outbox rows via WAL| DBZ
    DBZ --> KF
    KF --> VC & NCS & AC
    VC -->|start visit-completed| TMP
    NCS -->|start reminder, follow-up| TMP
    NTW -->|poll notification-tq| TMP
    NCS -->|notifications.send| CEL
    AC --> D8
    AN --> D8
    GW --> AN

    classDef wired fill:#e6f4ea,stroke:#34a853,color:#0b3d1f;
    classDef pending fill:#fef7e0,stroke:#f9ab00,color:#5b4300,stroke-dasharray:5 4;
    class GW,ID,ORG,PRV,PAT,SCH,VIS,BIL,TMP,SW,VW,D1,D2,D3,D4,D5,D6,D7,D8,MG,RD,JG,PR,GF wired;
    class DBZ,KF,VC,NCS,AC,NTW,CEL,AN wired;
```

Dashed service-to-service arrows are synchronous `/internal` calls: Phase 1.1 reference checks
(section 4) and Phase 2's service-token calls from APIs and workers (section 5a). The solid arrows into
`Connect (Debezium)` are the Phase 3 outbox relay (section 10); the application services never call Kafka
themselves. RabbitMQ sits between `notification-consumer` and `notification-celery` (section 10.5), and
`notification-celery` writes its delivery log to MongoDB.

---

## 2. Service Breakdown

| Service | Owns | Database | Internal endpoints (not routed by the gateway) | Calls out to |
|---|---|---|---|---|
| **API Gateway** | Edge routing, per-IP rate limiting, path-safety checks | none | — | all five services' public routes (proxy); Redis (limits) |
| **Identity** | Accounts (`users`: credentials, role, `clinic_id`), register/login/refresh/logout, RS256 token issuance, JWKS, Redis denylist writes, 60 s service tokens | `identity_db` | `GET /internal/users/{id}` | Organization (validate `users.clinic_id`); Redis; MongoDB (audit) |
| **Organization** | Clinics, departments (soft-delete, clinic-scoped) | `organization_db` | `GET /internal/clinics/{id}`, `GET /internal/departments/{id}` | Identity JWKS (cached); Redis; MongoDB |
| **Provider** | Providers, specialties, provider↔specialty links, weekly availability templates, the `schedule_change_events` pull feed (4e) and the Phase 3 `outbox` | `provider_db` | `GET /internal/providers/{id}`, `GET /internal/providers/by-user/{id}`, `GET /internal/schedule-changes`, `POST /internal/schedule-changes/{id}/ack` (Scheduling only) | Organization (department), Identity (user); Identity JWKS; Redis; MongoDB |
| **Patient** | Patient profiles — the only service holding PHI; `GET /api/patients/me`; the Phase 3 `outbox` (`patient.registered`, `patient.deactivated`, ids and timestamps only) | `patient_db` | — | Organization (clinic), Identity (user); Identity JWKS; Redis; MongoDB |
| **Scheduling** | Slots (materialized on demand from Provider templates), appointments, idempotency keys, appointment history, waitlist, the `outbox` (Phase 3, six appointment events); booking / cancel / reschedule / waitlist-advance workflows and their activities | `scheduling_db` | `GET /internal/appointments/{id}?clinic_id=`, `POST /internal/appointments/{id}/check-in`, `POST /internal/appointments/{id}/complete` (Visit service token only) | Patient, Provider (including the schedule-change feed and a provider's own id for reads), Organization (validation), Billing (pre-check, transitions); Temporal |
| **Billing** | Billing records (`pending → verified/failed → …`), status history; deterministic simulated pre-check (`DENY-` prefix denies) | `billing_db` | `POST /internal/billing/prechecks`, `…/records/{appointment_id}/transitions`, `…/relink` (all need `Idempotency-Key`) | none (answers Scheduling and Visit only; no client secret) |
| **Visit** | Visits (`checked_in → in_progress → completed`), state history, downstream and settlement markers, the `outbox` (Phase 3); VisitCompleted and reconciler workflows (the sweeper is retired) | `visit_db` | — | Scheduling (internal check-in and complete), Provider (is this login the visit's provider?), Billing (finalize); Temporal |
| **scheduling-worker** | Executes Scheduling's workflows and activities on `scheduling-tq`; registers the hold-reaper, pending-starter, schedule-change-poller and reconciler Schedules | `scheduling_db` (same role as the API) | — | as Scheduling; never runs migrations |
| **visit-worker** | Executes `VisitCompletedWorkflow`, the retired sweeper tombstone and the reconciler on `visit-tq`; registers the `visit-reconciler` Schedule and deletes the retired `visit-downstream-sweeper` Schedule at start (Phase 3) | `visit_db` | — | Billing; never runs migrations |
| **visit-consumer** (Phase 3) | Kafka consumer, group `visit-downstream`: starts `visit-completed-<visit id>` for each `visit.completed` event and sets the marker | `visit_db` (own role) | — | Temporal; Kafka |
| **Analytics** (Phase 3) | Read-only metrics API (`/api/analytics/summary`, `/timeseries`) over the projections in its own database | `analytics_db` | — | none (answers the gateway and Grafana) |
| **analytics-consumer** (Phase 3) | Kafka consumer, group `analytics-projection`: maintains the three projection tables | `analytics_db` | — | Kafka |
| **notification-consumer, notification-celery, notification-temporal-worker** (Phase 3) | Group `notification-trigger`; the Celery delivery worker with the fake provider; the reminder and follow-up workflows on `notification-tq` | Mongo (delivery log); no Postgres | — | RabbitMQ, Temporal, Kafka |
| **connect** (Phase 3) | Debezium Kafka Connect: relays each outbox table (four connectors) | reads the four outbox tables through the `debezium` role | — | Postgres, Kafka |

Every service also verifies tokens locally from Identity's cached JWKS and checks the shared Redis
denylist. Shared code (`libs/`) is infrastructure only — token verification and JWKS client, audit
writer, observability setup, DB/session helpers — and never shares domain models. Each service
declares its own SQLAlchemy `DeclarativeBase` and its own Alembic migrations with a fresh baseline.

Isolation is asserted by tests: no service imports another, no foreign key crosses a service, PHI
columns exist only in Patient, the private key is loaded only by Identity, and each service's
database role is refused by every other service's database.

### Workflows, task queues and ids

| Workflow | Task queue | Workflow id | Started by |
|---|---|---|---|
| `BookingWorkflow` | `scheduling-tq` | `booking-<appointment id>` | `POST /api/appointments` after the accept commit; the pending-booking starter Schedule if that start was lost; the waitlist advance (child) |
| `CancelWorkflow` | `scheduling-tq` | `cancel-<appointment id>-<version>` | `POST /api/appointments/{id}/cancel` |
| `RescheduleWorkflow` | `scheduling-tq` | `reschedule-<appointment id>-<version>` | `POST /api/appointments/{id}/reschedule` |
| `WaitlistAdvanceWorkflow` | `scheduling-tq` | `waitlist-advance-<cancel/reschedule workflow id>` | Cancel / reschedule (abandoned child, after notify) |
| `HoldReaperWorkflow`, `PendingBookingStarterWorkflow` | `scheduling-tq` | Schedules `scheduling-hold-reaper`, `scheduling-pending-starter` | Temporal Schedules (60 s / 30 s) |
| `ScheduleChangePollerWorkflow` | `scheduling-tq` | Schedule `scheduling-schedule-change-poller` | Temporal Schedule (`SCHEDULING_SCHEDULE_CHANGE_POLL_SECONDS`, 15 s) |
| `ScheduleChangeWorkflow` | `scheduling-tq` | `schedule-change-<event id>` | The poller, once per Provider change event (Phase 2.1, 4e) |
| `ReconcilerWorkflow` | `scheduling-tq` | Schedule `scheduling-reconciler` | Temporal Schedule (`SCHEDULING_RECONCILER_INTERVAL_SECONDS`, 60 s; Phase 2.1, 4f) |
| `VisitCompletedWorkflow` | `visit-tq` | `visit-completed-<visit id>` | The `visit-downstream` consumer on `visit.completed` (Phase 3); before Phase 3 the API after its commit, with the sweeper as recovery |
| `VisitDownstreamSweeperWorkflow` | `visit-tq` | Schedule `visit-downstream-sweeper` (deleted) | **Retired in Phase 3**: the Schedule is deleted at every visit-worker start; the workflow and activity name stay registered as a no-op tombstone so recorded histories replay |
| `ReminderWorkflow` | `notification-tq` | `reminder-<appointment id>` | The notification consumer on `appointment.booked` (signals on cancel, reschedule; Phase 3) |
| `FollowUpReminderWorkflow` | `notification-tq` | `followup-<visit id>` | The notification consumer on `visit.completed` (Phase 3) |
| `VisitReconcilerWorkflow` | `visit-tq` | Schedule `visit-reconciler` | Temporal Schedule (`VISIT_RECONCILE_INTERVAL_SECONDS`, 60 s; also one pass at worker start; Phase 2.1, 4f) |

Workflow inputs and results are plain ids and status strings (`domain/contracts.py`, checked by a
test): no coverage reference, token, phone or address ever enters Temporal history.

---

## 3. Request Flow — through the gateway

```mermaid
sequenceDiagram
    autonumber
    participant U as Client
    participant GW as Gateway
    participant RD as Redis
    participant SVC as Owning service
    participant PG as Service database
    participant MG as MongoDB (audit)

    U->>GW: POST /api/providers (Bearer access token)
    GW->>GW: path safety check (no dot segments, encoded / \ NUL)
    GW->>GW: route table lookup (no /internal prefix exists)
    GW->>RD: INCR rate-limit counter (fixed 60 s window)
    alt Redis unreachable
        RD--xGW: error
        GW->>GW: fail OPEN (warning log + counter)
    else over budget
        GW-->>U: 429 + Retry-After
    end
    GW->>SVC: forward (hop-by-hop headers stripped, traceparent added)
    SVC->>SVC: verify RS256 locally · denylist · require_role · clinic scope
    SVC->>PG: read / write (one commit per request)
    SVC->>MG: append audit_log (field names only)
    SVC-->>GW: response
    GW-->>U: response (503 if upstream unreachable, 504 if it timed out)
```

The gateway does **not** verify JWTs: each service verifies for itself, so no service trusts the edge.
The gateway never retries (a retried POST could double-apply a write) and never aggregates
responses (reads return ids only; clients combine them).

---

## 4. Reference-check Flow — fail closed (D-05)

At write time the owning service is asked whether a referenced record exists. Example: creating a
provider under a department.

```mermaid
sequenceDiagram
    autonumber
    participant U as Client (admin)
    participant PRV as Provider
    participant ORG as Organization
    participant PG as provider_db

    U->>PRV: POST /api/providers { department_id, ... }
    PRV->>ORG: GET /internal/departments/{id} (caller's JWT forwarded)
    Note over PRV,ORG: up to 3 attempts, backoff, GET and transport errors only
    alt department active
        ORG-->>PRV: 200 { id, clinic_id, is_active: true }
        PRV->>PG: INSERT provider (department_id plain UUID, no FK)
        PRV-->>U: 201
    else missing or inactive
        ORG-->>PRV: 404 / inactive
        PRV-->>U: 422 (nothing written)
    else owner unreachable, or answers 401/403/5xx
        PRV-->>U: 503 (nothing written)
    end
```

| Reference | Owner called | Outcome when missing/inactive | Outcome when owner cannot answer |
|---|---|---|---|
| `users.clinic_id` | Organization | 422 | 503 |
| `patients.clinic_id` | Organization | 422 | 503 |
| `patients.user_id` | Identity | 422 | 503 |
| `providers.department_id`, `availability_templates.department_id` | Organization | 422 | 503 |
| `providers.user_id` | Identity | 422 | 503 |

A 401/403/5xx from the owner is deliberately a 503, never a 422, so an authentication
misconfiguration between services is not mistaken for a missing record. Deactivating a referenced
record **never cascades** (D-06): existing references keep their ids and only new writes pointing at
an inactive target are refused. There is no reverse call and no distributed transaction. Phase 3 built Kafka
and the outbox (section 10) but **not** the event-fed local copies that would remove this availability
coupling: the reference checks above are unchanged (D-08 remains open).

---

## 4a. Booking saga with compensation (Phase 2)

```mermaid
sequenceDiagram
    autonumber
    participant U as Client (front desk / patient)
    participant SCH as Scheduling API
    participant PG as scheduling_db
    participant T as Temporal
    participant W as scheduling-worker
    participant BIL as Billing

    U->>SCH: POST /api/appointments (Idempotency-Key)
    SCH->>PG: one tx: idempotency row + appointment pending (uq_appointments_active_slot arbitrates)
    alt slot already has an active appointment
        SCH-->>U: 409 slot not available
    end
    SCH->>T: start booking-<id> (USE_EXISTING / REJECT_DUPLICATE)
    SCH-->>U: 202 { appointment_id, status_url }
    T->>W: BookingWorkflow
    W->>W: validate (patient, provider, clinic active, via /internal + service token)
    W->>PG: reserve: slot available -> held (held_until = now + 10 min)
    W->>BIL: billing pre-check (pending -> verified | failed)
    W->>PG: confirm: slot held -> booked, appointment pending -> confirmed
    W->>W: schedule notification intent after confirm (best-effort stub, never fails the booking)
    alt any forward step fails (e.g. BillingRejected)
        W->>BIL: compensate 1: void billing (failed -> voided)
        W->>PG: compensate 2: release hold (held -> available)
        W->>PG: mark appointment failed (machine-readable reason)
        W->>T: top-level booking that held the slot (not a lost race): start waitlist advance for the freed slot
    end
    U->>SCH: GET /api/appointments/{id} (poll)
```

Since Phase 3 the confirm step also commits the `appointment.booked` outbox row in the same transaction (section
10.1); the 202 accept path is unchanged, and the notification step above is still an intent record, with the
real notice sent by the notification consumer from the event.

Compensation runs **in reverse order as forward state transitions** (nothing is deleted), and every
step writes one audit entry with `dedupe_key = <workflow id>:<step>`, so a retried activity never
double-audits. Order note: the implemented order is validate, hold, **billing pre-check,
confirm, then a best-effort notification intent** (plan 02.1-07, S7). SCHED-02 lists the
notification earlier and the implementation deliberately differs: the notification intent is
requested **after confirm** succeeds, so a booking that fails at confirm (`ConfirmLostHold`)
sends none, and a patient is never told about a booking that is then compensated. SCHED-02's
"prevent conflicts" is the reserve step's database constraints. The order change and the
failure-path waitlist re-offer are `workflow.patched` (`booking-notify-after-confirm-v1`,
`booking-failure-waitlist-v1`), so histories recorded earlier still replay.

Post-commit safety (S3): `void_billing` and `release_slot` read the appointment's status and do
nothing once it is `confirmed`, `checked_in`, `completed` or `no_show`; the audit write after a
committed confirm, cancel, swap, check-in or complete is best effort (a failure is logged as
`audit.write_failed`, the transition stays durable in `appointment_status_history`). Booking a
slot that already started is `422 slot has already started` at the API and `SlotInPast` in the
validate step (S6). The hold reaper offers each slot it frees to the waitlist, and a failed top-level
booking offers its slot under `waitlist-advance-booking-<appointment id>` (the same id the
reconciler uses in 4f, so the two paths cannot both start an advance) (S5).

Cancel and reschedule:

- **Cancel** (`CancelWorkflow`): cancel the appointment and release its slot → billing
  `refund_pending → refunded` when more than `SCHEDULING_CANCEL_CUTOFF_HOURS` (24 h) ahead, else
  `no_refund` (staff may waive) → notification intent → start the waitlist advance (child).
- **Reschedule** (`RescheduleWorkflow`): hold the new slot first → one Scheduling transaction
  releases the old slot, books the new one and repoints the appointment → re-link billing →
  notify → waitlist advance for the old slot. Never cancel-then-rebook.
- **Waitlist advance**: FIFO claim of the first matching `waiting` entry with
  `FOR UPDATE SKIP LOCKED` → a child `BookingWorkflow` for that patient → entry `booked`; a failed
  booking marks the entry `failed` and tries the next (cap 5); losing the slot race puts the
  entry back to `waiting`.

## 4b. Visit completion with non-blocking downstream work (Phase 2, trigger changed in Phase 3)

```mermaid
sequenceDiagram
    autonumber
    participant P as Provider
    participant VIS as Visit API
    participant PG as visit_db
    participant K as Kafka (smarthealth.visit.events)
    participant VC as visit-consumer
    participant T as Temporal
    participant VW as visit-worker
    participant BIL as Billing
    participant SCH as Scheduling

    P->>VIS: POST /api/visits/{id}/complete
    VIS->>PG: one tx: in_progress -> completed + history row + outbox row (visit.completed); downstream_started_at = NULL
    VIS-->>P: 200 completed (no Temporal call in the API)
    PG-->>K: Debezium (visit-outbox)
    K->>VC: visit.completed (group visit-downstream)
    VC->>T: start visit-completed-<id> (REJECT_DUPLICATE), then downstream_started_at = now
    T->>VW: VisitCompletedWorkflow
    par independent branches
        VW->>BIL: finalize billing (verified -> finalized), retried with no time limit
    and
        VW->>SCH: complete the appointment (checked_in -> completed)
    and
        VW->>VW: follow-up intent record
    and
        VW->>VW: analytics intent record
    end
    VW->>PG: settlement markers (billing and appointment outcome, set once)
    Note over T,VW: visit-reconciler (4f) settles started-but-unsettled visits; there is no sweeper any more
```

**Phase 3 changed the trigger, not the workflow.** In Phase 2 the API started `visit-completed-<id>` after its
commit and a `visit-downstream-sweeper` Schedule recovered lost starts. The sweeper is **retired** (plan 03-12):
the completion now commits a `visit.completed` outbox row with the status change, and the `visit-downstream`
consumer is the only trigger (section 10.4). The workflow, its activities and its recorded histories are
unchanged; the sweeper's Schedule is deleted at every visit-worker start and its workflow class stays registered
as a no-op tombstone, safe to remove once no run of it is left in any environment.

The appointment step is a fourth concurrent branch behind `workflow.patched`, so a retrying billing
branch never delays it and vice versa. Each step stamps a settlement marker on the visit
(`billing_settled_at/_outcome`, `appointment_settled_at/_outcome`, migration `visit_0002`) once it has
landed or reached a terminal business outcome (`not_finalizable`, `no_record`, `no_appointment`,
`not_checked_in`); the marker is what the reconciler reads. Billing finalize no longer gives up: its
retry has no schedule-to-close limit, so the workflow can stay open while Billing is down.


## 4c. Layered idempotency

1. **Database arbiters first**: the partial unique index `uq_appointments_active_slot`, the
   idempotency-key row `(caller_user_id, key)` with a request hash, conditional state updates
   (`UPDATE … WHERE status = <expected>`), `uq_visits_appointment`, history uniques
   (`uq_visit_history_visit_to`, `uq_billing_history_record_key`).
2. **Workflow id second**: deterministic ids with `USE_EXISTING` / `REJECT_DUPLICATE` make a
   second start a no-op; the namespace retains closed workflows for 24 h only, so the database
   rules above are what hold beyond that.
3. **Activities** are idempotent by construction (conditional updates, `Idempotency-Key` on every
   Billing call, audit `dedupe_key`), so Temporal retries are safe.
4. **Events** (Phase 3) add the consumer layer: a processed-event claim in the effect's transaction, a
   deterministic workflow id, or a dedupe key at the send, by effect type (section 10.2).

## 4d. Appointment state machine (Phase 2.1)

Mentor item **M1**. Before Phase 2.1 an appointment was only `pending`, `confirmed`, `cancelled` or
`failed`, so a patient who had checked in could still cancel and receive a refund. The vocabulary is
now seven states, defined once in `services/scheduling/domain/enums.py` (the model builds the CHECK
constraint and the index predicates from it, so model and migration cannot drift).

```mermaid
stateDiagram-v2
    [*] --> pending: POST /api/appointments (202)
    pending --> confirmed: booking saga confirm
    pending --> failed: saga rejected or compensated, hold reaper (hold_expired), reconciler (workflow_lost)
    confirmed --> confirmed: reschedule keeps the state and moves the slot
    confirmed --> checked_in: Visit check-in inside the window
    confirmed --> cancelled: cancel workflow
    confirmed --> no_show: reconciler sweep after slot end plus grace
    checked_in --> completed: Visit completion (workflow branch, or the visit reconciler)
    completed --> [*]
    cancelled --> [*]
    failed --> [*]
    no_show --> [*]
```

| Transition | Actor | Rule |
|---|---|---|
| `pending → confirmed` | `BookingWorkflow` confirm step | slot `held → booked` in the same transaction |
| `pending → failed` | booking saga compensation; hold reaper; Scheduling reconciler | machine-readable `failure_reason` (`BillingRejected`, `hold_expired`, `workflow_lost`, ...) |
| `confirmed → checked_in` | Visit, through `POST /internal/appointments/{id}/check-in` (Visit service token only) | inside the check-in window, judged by the **database clock** |
| `checked_in → completed` | `VisitCompletedWorkflow` appointment branch, `POST /internal/appointments/{id}/complete` | a repeat is a 200 no-op; an appointment that never checked in is `409 appointment not checked in` |
| `confirmed → no_show` | reconciler sweep (4f) | slot end plus `SCHEDULING_NO_SHOW_GRACE_MINUTES` (30) has passed; no manual staff action |
| `confirmed → cancelled` | `CancelWorkflow` | only from `confirmed`; refused with 409 for `checked_in`, `completed` and `no_show` |
| `confirmed → confirmed` | `RescheduleWorkflow` | reserve-then-swap; refused for the three new states |

**Check-in window.** It opens `SCHEDULING_CHECKIN_OPENS_BEFORE_MINUTES` (default 60) before `slot_start` and
closes `SCHEDULING_CHECKIN_CLOSES_AFTER_END_MINUTES` (default 0) after `slot_end`. The decision is made in
the same locking `SELECT` that reads the row, with `now()` of the database, never the application clock,
and the minutes are read from settings at request time.

**Database guarantees.** `scheduling_0004` widens `ck_appointments_status_valid`,
`uq_appointments_active_slot` and `ex_appointments_patient_no_overlap` to every slot-holding status
(`pending`, `confirmed`, `checked_in`, `completed`, `no_show`), so a checked-in, completed or no-show
appointment keeps its slot and keeps its patient busy at the storage layer, not just in application code.
Every transition is a conditional `UPDATE` after a row lock that returns an outcome (`checked_in`,
`already`, `too_early`, `too_late`, `not_confirmed`) and writes one `appointment_status_history` row, so
twenty concurrent check-ins make one transition.

```mermaid
sequenceDiagram
    autonumber
    participant FD as Front desk
    participant VIS as Visit API
    participant SCH as Scheduling (internal)
    participant PG as scheduling_db
    participant VPG as visit_db

    FD->>VIS: POST /api/visits { appointment_id }
    alt a visit already exists for the appointment
        VIS-->>FD: 200 existing visit (Scheduling is not called)
    end
    VIS->>SCH: POST /internal/appointments/{id}/check-in (Visit service token, clinic_id)
    SCH->>PG: lock row, window by now(), confirmed -> checked_in, history row
    alt outside the window or not confirmed
        SCH-->>VIS: 409 (check-in window not open, check-in window closed, appointment not confirmed)
        VIS-->>FD: the same three strings, anything else upstream is reported as not confirmed
    else
        SCH-->>VIS: 200 (also when it was already checked_in)
        VIS->>VPG: insert visit (uq_visits_appointment)
        VIS-->>FD: 201
    end
```

Scheduling's transition runs first and the visit insert second. The crash window between them (the
appointment is `checked_in`, no visit yet) converges on the next request: Scheduling answers 200
"already" and the visit is then created, with no compensating call and no extra state. An appointment
left `checked_in` with no visit if the patient never retries is not reconciled (an open risk, section 7).

## 4e. Provider schedule change (Phase 2.1)

Mentor item **M2**. Editing or deactivating an availability template, or deactivating a provider, used
to leave already-generated slots bookable. Provider cannot call Scheduling to fix that (no service
calls another's write path), and a push would be lost if Scheduling or Temporal were down at the moment
of the change, so the direction is a **pull from an outbox**:

```mermaid
sequenceDiagram
    autonumber
    participant A as Admin or provider
    participant PRV as Provider
    participant PPG as provider_db
    participant POL as Schedule scheduling-schedule-change-poller
    participant T as Temporal
    participant W as scheduling-worker
    participant SPG as scheduling_db

    A->>PRV: PATCH template, deactivate template, deactivate provider
    PRV->>PPG: one tx: the change plus a schedule_change_events row
    POL->>T: every 15 s start ScheduleChangePollerWorkflow
    T->>W: poll activity
    W->>PRV: GET /internal/schedule-changes (Scheduling token, aud provider)
    W->>T: start schedule-change-{event id} (start_once), then
    W->>PRV: POST /internal/schedule-changes/{id}/ack
    T->>W: ScheduleChangeWorkflow pass 1: apply
    W->>SPG: one tx: withdraw stale available slots, flag stale booked appointments, insert missing future slots
    Note over T,W: durable sleep, hold TTL plus one minute
    T->>W: pass 2: apply again
```

- **Outbox row.** `provider_db.schedule_change_events` (`provider_0002`): `id`, `provider_id`,
  `template_id` (null for a provider deactivation), `change_type` (`template_updated`,
  `template_deactivated`, `provider_deactivated`, `ck_schedule_change_events_type_valid`), `created_at`,
  `delivered_at`. It is written inside the repository function that already owns the commit, so the change
  and its event are atomic; a change that alters nothing writes no event. It carries ids only, no
  foreign key, and delivered rows are never purged. The partial index `ix_schedule_change_events_pending`
  serves the feed.
- **Feed.** `GET /internal/schedule-changes?limit=` returns undelivered events oldest first (no cursor:
  rows can commit out of order, so acknowledgement is a conditional update, not an offset);
  `POST .../{id}/ack` is idempotent. Both accept only Scheduling's `aud=provider` service token.
- **Poller.** The Schedule `scheduling-schedule-change-poller` runs `ScheduleChangePollerWorkflow` every
  `SCHEDULING_SCHEDULE_CHANGE_POLL_SECONDS`. For each of up to 100 events it starts one
  `ScheduleChangeWorkflow` under `schedule-change-<event id>` and only then acknowledges, so a crash
  re-delivers (at-least-once) and the repeat is a no-op.
- **Affected set by set difference.** The apply activity re-expands the provider's current templates (clinic
  timezone, DST-safe, from clinic-local yesterday to the provider's latest slot) with the same generator
  that creates slots, and treats every future slot whose exact `(start, end)` is not in that set as stale.
  An inactive or unknown provider is the empty set. No slot-to-template link is needed.
- **What the apply does.** Stale `available` slots are withdrawn (`cancelled`) by a conditional update.
  Stale `held` slots belong to an in-flight booking and are skipped in pass 1. A stale `booked` slot's
  `confirmed` or `checked_in` appointment is **flagged**, not cancelled: `schedule_change_flagged_at` and
  `schedule_change_reason` (`scheduling_0005`, partial index `ix_appointments_schedule_flagged`), a
  `schedule_changed:<reason>` history note, and one best-effort notification intent. For an active provider
  the missing future candidates are inserted (`ON CONFLICT DO NOTHING`), so an edit replaces slots.
- **Second pass.** After a durable timer of hold TTL plus one minute the workflow applies again, so a
  booking that confirmed just after pass 1 is flagged instead of missed.
- **Staff flow.** `GET /api/appointments?flagged=true&status=confirmed` is the worklist, and a patient sees
  the flag on their own appointment. Cancelling or rescheduling a flagged appointment **withdraws** its stale
  slot instead of freeing it (otherwise the provider would be bookable at a time they no longer work); a
  reschedule clears the flag. The flag stays on a cancelled appointment.
- **Ambiguity withdraws nothing.** An owner that cannot answer is a retryable error before any write; a
  missing department, clinic or timezone is a non-retryable error that fails the workflow visibly.

Phase 3 also publishes each of these changes to Kafka as `provider.schedule_changed` (through Provider's own
`outbox`, one event per feed row). **Scheduling does not consume it**: it keeps pulling the feed, and the
poller Schedule is kept paused on the live Temporal server by the user's decision (section 10.9). Since Phase 7
the knowledge service's `knowledge-index` consumer group reads it as a change signal for the search index.

## 4f. Reconcilers (Phase 2.1)

Mentor item **S4**. Each reconciler is a Temporal Schedule (overlap `SKIP`) running one idempotent workflow.
Every state change is a conditional update, every list is oldest first and capped, and one row's failure is
logged (ids and exception type only) and never blocks the rest. They re-derive what should have happened
from the database; they never invent an outcome.

**Scheduling reconciler** (`scheduling-reconciler`, `ReconcilerWorkflow`, every
`SCHEDULING_RECONCILER_INTERVAL_SECONDS`, 60 s). Three activities in a fixed order; one failing never blocks
the others:

1. *Stuck `pending` and the billing lookback.* A `pending` appointment older than
   `SCHEDULING_RECONCILE_PENDING_AFTER_MINUTES` (10) blocks its slot forever, because
   `uq_appointments_active_slot` covers `pending`. The step asks Temporal whether `booking-<id>` is still
   running; a running workflow is skipped, a missing or closed one is gone, and any other Temporal error skips
   the step (a booking is never failed because the control plane is down). For a gone workflow it re-reads the
   appointment, voids billing, then in one transaction releases the hold, marks the appointment `failed` with
   `workflow_lost` and writes a `billing_void_checked` note; if the void cannot be done the appointment stays
   `pending` and the next run retries. Afterwards it offers the freed slot to the waitlist. The lookback then
   voids billing for appointments failed with `hold_expired` or `workflow_lost` in the last
   `SCHEDULING_RECONCILE_BILLING_LOOKBACK_HOURS` (24) that have no `billing_void_checked` note.
2. *Stuck waitlist.* An entry `matched` for longer than `SCHEDULING_RECONCILE_MATCHED_AFTER_MINUTES` (15) is
   resolved from the outcome of its matched appointment: back to `waiting` for a lost race (`SlotUnavailable`,
   `ConfirmLostHold`, `hold_expired`, `workflow_lost`), `failed` with the reason for any other failure,
   `booked` for a committed or cancelled appointment, and left alone while the appointment is `pending`.
3. *No-show sweep.* A `confirmed` appointment whose slot ended more than
   `SCHEDULING_NO_SHOW_GRACE_MINUTES` ago gets Billing `no_refund` first and then `mark_no_show` (state and
   clock re-checked under the row lock). It re-reads the appointment as `confirmed` immediately before the
   Billing call, so a patient who checked in meanwhile never has billing moved. Either failure leaves the
   appointment `confirmed` and the next run repeats both.

The reconciler offers a freed slot under `waitlist-advance-booking-<appointment id>`, the id the booking
workflow's own failure re-offer uses, so the two paths are idempotent with each other. Rows it changes carry
the actor `system:reconciler` in `appointment_status_history`. At most `SCHEDULING_RECONCILE_BATCH_LIMIT` (50)
rows per list per run.

**Visit reconciler** (`visit-reconciler`, `VisitReconcilerWorkflow`, every `VISIT_RECONCILE_INTERVAL_SECONDS`,
60 s, plus one pass when the worker starts). A completed visit whose `billing_settled_at` or
`appointment_settled_at` marker is still empty after `VISIT_RECONCILE_GRACE_MINUTES` (10) is settled by the
same step bodies the workflow uses, under the workflow id `visit-completed-<visit id>`, so Billing's
`Idempotency-Key` and the audit dedupe key are identical whether the workflow or the reconciler runs a step.
It never updates a marker directly. Terminal business outcomes (`BillingNotFinalizable`,
`AppointmentNotCheckedIn`) are logged as refusals, not failures. The settle pass covers started workflows only.

The same reconciler also restarts **lost triggers** (plan 03-22, CR-01): a visit that is `completed`, whose
`downstream_started_at` marker is still NULL and whose completion is older than the same grace, had its
`visit.completed` event dead-lettered or consumed and dropped. `VisitActivities.reconcile` runs the settle pass
first and then this pass (`visit_repo.list_lost_triggers`, `downstream.restart_lost_triggers`), which calls
the consumer's own idempotent `ensure_downstream_started` (`start_once` on `visit-completed-<visit id>`, then
the conditional marker), once at worker start and on the 60 s Schedule. The sweeper that used to be the only
safety net stays retired (its Schedule is deleted); this is a pass of the existing reconciler, not a new Schedule
and not a new workflow, so no `workflow.patched` was needed.

**Replay discipline.** `ReconcilerWorkflow` and `VisitReconcilerWorkflow` are new workflow types and need no
patch marker; any later change to their command sequence needs `workflow.patched` and a newly recorded history
(`reconciler_p21.json` is never re-recorded). The booking, visit-completion and visit-billing changes are
behind patch ids with recorded histories that keep replaying. Temporal replay compares commands, not activity
options, so the open-ended billing retry (an options-only change) is not enforced by replay; its patch is a
convention that makes the version visible in a run's history, and a test pins that property.

## 4g. Mentor review remediation map (Phase 2.1)

Each review item maps to a mechanism above and to test files that fail if the behaviour or the file
disappears (`tests/docs/test_phase21_traceability.py` enforces the mapping and that every id is named here).

| Item | Review finding | Where it is built | Section |
|---|---|---|---|
| **M1** | Appointment state machine, check-in window, cancel/reschedule after check-in | `checked_in`, `completed`, `no_show`; `scheduling_0004`; internal check-in and complete; Visit check-in and completion integration | 4d, 4b |
| **M2** | Provider schedule change must reach slots and bookings | `schedule_change_events` outbox, poller Schedule, `ScheduleChangeWorkflow`, flagged appointments | 4e |
| **S3** | Failures after commit | Compensations guarded by state; audit after a committed step is best effort (moving it into the outbox is deferred, section 10.9) | 4a, 7 |
| **S4** | Stuck states | Scheduling and Visit reconcilers; open-ended visit billing retry | 4f, 4b |
| **S5** | Waitlist re-offer after a failed direct booking | Booking failure re-offer, reaper offer, reconciler offer | 4a, 4f |
| **S6** | Booking a slot in the past | `422 slot has already started`; `SlotInPast` in the saga | 4a |
| **S7** | Notification only after confirm | Order validate, hold, billing pre-check, confirm, notification intent, behind `workflow.patched` | 4a |
| **C1** | `/refresh` must check the denylist and rotate | Single-use rotation with an `rjti` claim | 5 |
| **C2** | bcrypt on the event loop | Bounded `bcrypt*` thread pool (`IDENTITY_BCRYPT_THREADS`) | 5 |
| **C3** | Case-insensitive email | Normalization, `lower(email)` lookups, `uq_users_email_lower` (`identity_0002`) | 5 |
| **C4** | Provider reads own appointments; patient reads own profile | `GET /api/appointments` for a provider; `GET /api/patients/me` | 2, 5 |
| **C5** | Paginated lists | `libs.pagination`, `limit`/`offset`, `X-Total-Count` on patients, providers, clinics | 5 |
| **D1** | Quantified NFRs | NFR-01..08 in the PRD and [`nfr.md`](./nfr.md), single-sourced in `loadtest/nfr.json` | 9 |
| **D2** | A load test | k6 profiles and a seed script in `loadtest/`, `scripts/loadtest_seed.py` (measured 2026-11-26: NFR-07 met, NFR-01 to NFR-05 not met on the local stack) | 7, 9 |

---

## 5. Token Verification Flow — RS256 + JWKS

```mermaid
sequenceDiagram
    autonumber
    participant U as Client
    participant ID as Identity
    participant SVC as Any service
    participant RD as Redis

    U->>ID: POST /api/auth/login (via gateway)
    ID->>ID: sign access + refresh JWT with the RSA private key (kid smarthealth-identity-1)
    ID-->>U: { access_token, refresh_token }

    U->>SVC: request + Bearer access token
    alt JWKS cache empty / older than 300 s / unknown kid (30 s backoff)
        SVC->>ID: GET /.well-known/jwks.json
        ID-->>SVC: public keys
    end
    SVC->>SVC: verify signature by kid, algorithm, claims (sub, role, clinic_id, jti, type)
    SVC->>RD: is jti denylisted?
    alt Redis unreachable
        SVC-->>U: 503 (fail closed)
    else denylisted
        SVC-->>U: 401
    end
    SVC-->>U: continue to RBAC and handler

    Note over U,ID: Logout → Identity adds the access jti (TTL = remaining token life) and the paired refresh jti (rjti claim) to the Redis denylist
```

Only Identity holds the private key: it is generated by `scripts/generate_jwt_keypair.py`, gitignored,
and delivered to the Identity container alone as a Compose secret; Identity refuses to start without
it. Key rotation is supported through `kid` but has not been exercised.

**Refresh rotation and identity carry-overs (Phase 2.1, C1-C3).**

```mermaid
sequenceDiagram
    autonumber
    participant U as Client
    participant ID as Identity
    participant RD as Redis

    U->>ID: POST /api/auth/refresh { refresh_token }
    ID->>ID: verify signature, type and expiry, load the current user row
    ID->>RD: SET revoked:{refresh jti} NX EX (atomic claim)
    alt first claim wins
        ID-->>U: 200 new access token (carries rjti) and a NEW refresh token
    else already claimed or denylisted
        ID-->>U: 401 refresh token already used or revoked
    else Redis unreachable
        ID-->>U: 503, the token is not consumed (retry after recovery)
    end
```

- **Single-use, rotated refresh tokens (C1).** The old refresh jti is claimed with one atomic `SET NX EX`
  *after* the token and user validated, so a bad token never burns anything and concurrent reuse yields
  exactly one winner. A client must store the rotated token from every response. A revoked token and a used
  one are deliberately indistinguishable. The access token carries an `rjti` claim naming its paired refresh
  token, so logout revokes both without client cooperation; access tokens issued before the change have no
  `rjti` and revoke only themselves. A Redis outage fails closed (503), as on the access path.
- **bcrypt off the event loop (C2).** Hashing and verification run on a bounded, named thread pool
  (`IDENTITY_BCRYPT_THREADS`, default 4; bcrypt releases the GIL) through `hash_password_async` and
  `verify_password_async`; login still verifies against a dummy hash for an unknown user. The prepared RSA
  signing key is built once per loaded key, because re-parsing the PEM per token stalled the loop as well.
- **Case-insensitive email (C3).** One normalizer (strip, lowercase) runs on register, staff create and login;
  lookups use `lower(email)`; migration `identity_0002` adds the unique expression index
  `uq_users_email_lower` after a count-only duplicate preflight (it refuses without printing an address).
  **No row is rewritten**: legacy mixed-case rows keep their casing, are matched through `lower(email)` and
  block other casings; the downgrade just drops the index.
- **Self-service reads (C4).** `GET /api/patients/me` returns the caller's own profile (identity comes only
  from the token; `404 patient profile not found` for every miss). A provider reads only their own
  appointments through the existing `GET /api/appointments` routes: Scheduling resolves the provider's id
  from Provider with a service token (`503` if Provider is down) and forces the filter; a foreign or missing
  appointment is the same 404. Booking, cancel and reschedule stay patient, front-desk and admin.
  `get_history` orders by creation time with notes after the transition they were written with.
- **Pagination convention (C5).** `libs.pagination`: patients, providers and clinics return a plain array,
  `limit` 1..200 (default 50), `offset` >= 0, a total order of `(created_at, id)` and the total in
  `X-Total-Count`; a value outside the bounds is `422`, never clamped; scope checks run before any query and
  the header is set only on a 200. The department list inside a clinic is unpaginated; Visit's list keeps its
  own inline `limit`/`offset`; the appointment list keeps `limit` (default 100, max 200) and has no total.

## 5a. Internal-auth contract for workers (Phase 2, D-06)

A workflow outlives the HTTP request, so the caller's JWT is never passed into Temporal. Instead:

- Each calling service has a **client secret file** (`scripts/generate_service_secrets.py`;
  Compose secret, never an env value or image content). Billing calls nobody and has none.
- It obtains a **service token** from Identity's `POST /internal/service-tokens` (HTTP Basic with
  the secret, one requested audience), short-lived (`SERVICE_TOKEN_EXPIRE_SECONDS`, default 60 s)
  and cached until shortly before `exp`.
- Identity mints only audiences listed for that client: Scheduling → patient, provider,
  organization, billing, scheduling; Visit → scheduling, provider, billing, visit.
- Every internal route declares its own `aud` and an explicit allowed-caller set (e.g. Billing's
  transitions accept Scheduling and Visit, and Visit may only target `finalized`).

---

## 6. Connected-trace Flow

```mermaid
sequenceDiagram
    autonumber
    participant GW as Gateway
    participant PRV as Provider
    participant ORG as Organization
    participant ID as Identity
    participant JG as Jaeger (OTLP)

    Note over GW: server span, W3C traceparent
    GW->>PRV: forward with traceparent (httpx client span)
    PRV->>ORG: reference check with traceparent (httpx client span)
    PRV->>ID: JWKS fetch on cache miss (httpx client span)
    GW-->>JG: spans (service smarthealth-gateway)
    PRV-->>JG: spans (smarthealth-provider)
    ORG-->>JG: spans (smarthealth-organization)
    ID-->>JG: spans (smarthealth-identity)
```

One request is one trace across services. A provider create was observed as a single trace spanning
the gateway, Provider, Organization and (JWKS fetch) Identity, confirmed through Jaeger's HTTP query
API; nobody has yet looked at it in the Jaeger UI. Every service has its own OpenTelemetry service
name and its own Prometheus scrape job; the gateway serves `/metrics` only on an internal listener
(:9100, not published). Logs are structlog JSON carrying `trace_id`/`span_id` and identifiers only.
Phase 3 extends the trace across Temporal, Kafka and Celery (a booking measured as one trace of 57 spans in 12
services) and scrapes the workers, consumers and Celery worker too; see section 10.7.

---

## 7. Known limitations and unverified items

Phase 2 — interim mechanisms and gaps:

- **What Phase 3 did to these Phase 2 interim mechanisms** (details in 10.8): the visit downstream sweeper
  is **retired** (the `visit.completed` outbox event is the only trigger); the pending-booking starter, hold
  reaper and both reconcilers **stay** as safety nets, because events do not subsume them; the notification,
  follow-up and analytics steps in the workflows are still **intent records** and the real notices and metrics
  come from the event consumers; client status is still polled. Temporal `auto-setup` is a dev convenience, not
  the production topology (`temporalio/server` + schema job).
- The workers and consumers are now scraped (section 10.7); in Phase 2 only the API services were.
- Waitlist: FIFO per provider, optional window, at most 5 entries tried per freed slot, no
  priority and no notification to the matched patient.
- Audit (Mongo) is written after the Postgres commit and is not atomic with it (WR-04).
- Not verified: a viewer inspecting workflow traces end-to-end in Jaeger.
- **Load: measured 2026-11-26, mostly not met on the local stack.** NFR-01..08 and a runnable k6 load test exist
  ([`nfr.md`](./nfr.md), `loadtest/README.md`). The full profiles ran once, on a laptop already at load
  average 22: `contention` passed (NFR-07 met), `sustained` (accept p95 10.8 s, 8.8 percent not accepted) and
  `burst` (69 percent not accepted) crossed every threshold, so NFR-01..05 are not met on this single-instance
  stack. The bottleneck was not isolated and NFR-06 and the NFR-08 RTO are not yet measured. The run also showed a
  gateway-to-Identity recovery gap after saturation and the Jaeger in-memory store running out of memory (see
  `nfr.md`).

Phase 2.1 — what is interim and what is open:

- **Audit after a committed step is best effort (S3).** A failed Mongo write after a committed confirm,
  cancel, swap, check-in, complete or schedule-change apply is logged as `audit.write_failed` and never
  changes the outcome. The transition is durable in `appointment_status_history`, but if Mongo is down at
  that moment the audit entry can be lost for good; nothing backfills it. The general fix is to carry the audit
  in the outbox; Phase 3 built the outbox but deferred that follow-up (section 10.9).
- **Polled, not event-driven.** Schedule changes (default 15 s) and reconciliation (60 s) are polled.
  Delivered `schedule_change_events` rows are never purged. Waiting waitlist entries of a deactivated
  provider are not cleaned up. Phase 3 also publishes them as `provider.schedule_changed`, which Scheduling does not consume (since Phase 7 the knowledge service's `knowledge-index` group does, as a change signal).
- **Held at pass 2.** A slot still `held` when the schedule-change second pass runs is skipped and gets no
  third pass; if the reaper frees it later, the stale slot stays bookable until the next change event or a
  re-run of the idempotent apply. A flagged appointment stays `confirmed` and keeps its slot until staff act.
- **Cancel and reschedule billing is still bounded.** Their billing steps that exhaust
  `FORWARD_ACTIVITY` are recorded as `*_incomplete:billing_pending` for an operator. Reconciled: a failed
  booking's billing (lookback void), the no-show refund state and visit billing, which alone retries without
  a time limit (its workflow can therefore stay open while Billing is down).
- **Reconciler fairness.** Lists are oldest first with a cap (50 in Scheduling, 100 in Visit) and no per-row
  backoff; more persistently failing rows than the cap would starve newer ones.
- **`no_show` is automated only**, and visits created before Phase 2.1 have no `checked_in` appointment:
  they settle their appointment as `not_checked_in`, and there is no backfill. An appointment left
  `checked_in` with no visit (the patient never retried after a mid-sequence failure) is not reconciled.
- **Refresh tokens are single-use** (clients must store the rotated token); access tokens issued before the
  change carry no `rjti`. Legacy mixed-case emails are matched, not rewritten.
- **Pagination and provider reads.** Appointment lists have no `X-Total-Count`; a provider read costs one
  service-token call to Provider and is `503` while it is down.
- **Tests and the live stack.** The e2e visit flow needs a slot inside the check-in window and skips
  within 40 minutes of clinic-local midnight. Integration tests share databases with the live
  reconcilers, and the schedule-change poller is kept paused while the feed tests run.

Carried from Phase 1.1 (`.planning/phases/01.1-microservice-re-architecture/deferred-items.md`):

- Gateway buffers whole request bodies with no size cap (the limiter bounds count, not size).
- One shared Redis holds the denylist and the rate-limit counters (outage: limiter fails open,
  verification fails closed with 503; a flush would drop revocations).
- Application containers run as root. (Service tokens gained `aud` in Phase 2.)
- Not verified: real-socket outage behaviour of the synchronous checks, a cold start from an empty
  volume, a person viewing the trace in the Jaeger UI, and the `scripts/bootstrap_admin.py`
  admin-creation branch (tests only cover the no-op path because the harness always has an admin).
- Assumptions awaiting mentor confirmation: the provider → department → clinic scope chain relies
  on write-time validation (ORG-03); overlapping availability templates remain allowed (PPL-03);
  clients combining services may briefly see stale cross-service state (PPL-04).

Pre-close review (2026-11-27, Part A v1.0):

- **Fixed.** CR-02: the shared engine hides bound parameters and Patient create and update return a generic
  500 for any database error (class name logged only); there is no per-service catch-all handler, so a driver
  message that embeds a value in another service's route is not covered. WR-05: specialty names are inserted in
  sorted order. WR-08: the 14 infrastructure ports bind to 127.0.0.1 (the gateway stays on all interfaces),
  effective at the next `docker compose up`. WR-14: the Redis client has 2 s connect and read timeouts from
  settings. A provider's specialties come back in name order from POST, GET and PATCH.
- **Paused on purpose.** The Schedule `scheduling-schedule-change-poller` is intentionally paused on the local
  Temporal (user decision 2026-11-27); its behaviour is verified by code and tests, but live propagation of
  Provider schedule changes into Scheduling is off until it is unpaused.
- **Not fixed.** WR-09 (the Compose `env_file` injects the whole `.env` into 13 containers); the gateway request-body
  size cap; WR-01 (the gateway drops the Host header, so a redirect leaks the internal hostname in `Location`);
  WR-06 (specialty names are not validated); no per-account login throttle; Redis runs the bookworm image
  variant, not trixie; the host-published infrastructure ports still use default credentials (now loopback only).

---

## 8. Technology Stack

| Concern | Technology | Role |
|---|---|---|
| API framework | FastAPI + Pydantic v2 (gunicorn / uvicorn workers) | Gateway and every service |
| System of record | PostgreSQL 15 · SQLAlchemy 2.0 async · asyncpg · Alembic | One database per service, migrations per service |
| Audit trail | MongoDB 8 (async PyMongo) | One shared, append-only, PHI-safe `audit_log` |
| Cache / revocation / limits | Redis 8 | jti denylist; gateway rate-limit counters |
| AuthN / AuthZ | python-jose (RS256 + JWKS) · bcrypt · custom RBAC | Access + refresh tokens, 4-role RBAC |
| Service-to-service | httpx · tenacity | Reference checks, bounded GET retries |
| Tracing | OpenTelemetry SDK → OTLP → Jaeger | Connected traces, `trace_id` in logs |
| Metrics | Prometheus + Grafana 13 (provisioned from files) | 20 scrape targets (APIs, workers, consumers, Celery, RabbitMQ); four dashboards: booking/NFR, events, notifications, operations |
| Workflows | Temporal (`temporalio` 1.34.0; `auto-setup` 1.29.7 server for local dev) | Booking/cancel/reschedule/waitlist/visit-completion sagas, schedule-change and reconciler workflows, retries, Schedules |
| Load test | k6 (`grafana/k6:1.8.2`, Docker image only) | `loadtest/`: smoke, sustained, burst and contention profiles; measured 2026-11-26 (NFR-07 met, NFR-01..05 not met on the local stack) |
| Event backbone (Phase 3) | Kafka `cp-kafka:7.6.13` (KRaft) + Schema Registry `cp-schema-registry:7.6.13`, Avro (`confluent-kafka` 2.15.0, `fastavro`); Debezium on `quay.io/debezium/connect:3.7.1.Final` | Transactional outbox relayed by CDC; one topic per aggregate; the Connect image deliberately differs from the Confluent line (10.8) |
| Background work (Phase 3) | Celery 5.6.3 + kombu 5.6.2 on RabbitMQ 4.3 (threads pool); Temporal timers for reminders | Notification delivery through a fake provider; reminders and follow-ups |
| Analytics (Phase 3) | Own `analytics_db` projections, five SQL views, read API behind the gateway | The five operational metrics, also read by Grafana as `grafana_ro` |

### Local ports (Docker Compose defaults; overridable in `infra/.env`)

| Service | Host port | Service | Host port |
|---|---|---|---|
| **API Gateway (the only application port)** | 8000 | Temporal | 7233 |
| PostgreSQL | 5433 → 5432 | Temporal UI | 8080 |
| MongoDB | 27017 | Jaeger UI | 16686 |
| Redis | 6379 | Prometheus | 9090 |
| RabbitMQ / mgmt | 5672 / 15672 | Grafana | 3000 |
| Kafka | 9092 | Schema Registry | 8081 |

Identity, Organization, Provider, Patient, Scheduling, Visit, Billing, Analytics, every worker and every
consumer publish no host port; they are reachable only on the Compose network, through the gateway.
Kafka Connect (its REST API) and every metrics port (9100, 9464) are internal to the Compose network too.

Infrastructure ports bind to 127.0.0.1; the gateway is the only port on all interfaces.

---

## 9. Key Design Decisions

| Decision | Choice | Why |
|---|---|---|
| Service cut | Six services, database each (D-01) | Mentor review asked for true microservices; clear bounded contexts; PHI confined to Patient. Costs: network hops, availability coupling, no distributed transactions |
| Token model | RS256 + JWKS; Redis jti-denylist | Only Identity can mint tokens; services verify without calling Identity; real logout |
| Gateway | Thin FastAPI proxy, per-IP Redis limits, fail-open, no JWT check at the edge | Most reviewable; defence in depth; availability over rate protection |
| Cross-service integrity | Synchronous owner check at write time (D-05), 422/503, no cascade (D-06) | Kept in Phase 3: the outbox and Kafka exist (section 10) but event-fed local copies were not built (D-08 stays open); simplest correct option |
| Reads | Ids only (D-07) | No enrichment calls; clients combine |
| Slot model | Weekly templates in Provider; empty `provider_slots` with live GiST exclusion constraint in Scheduling (D-03) | Phase 2 inherits a proven double-booking invariant without moving a table |
| Identity vs profile | Accounts in Identity; profiles in Patient/Provider linked by plain `user_id` (D-04) | Self-registration and staff-created no-login profiles; PHI out of Identity |
| Audit | Shared library writing one shared `audit_log` (D-02) | A dedicated Audit service was not built; the call signature is stable, and carrying audit in the outbox is deferred (10.9) |
| Deletion | Soft-delete, never hard delete | Healthcare records must remain auditable and retained |
| PHI safety | Field-name-only audit; structlog redaction; tests assert no PHI in logs | No PHI in logs or traces |
| Orchestration (Phase 2) | Temporal for multi-step sagas, not Celery | Durable execution and replay, built-in retries and compensation, Schedules instead of cron; Celery keeps single-step jobs in Phase 3 |
| Workflow placement (D-05) | Workflow lives with the aggregate owner; one task queue and one worker container per service | Activities touch only their own database; workers scale and fail independently of the APIs |
| Booking API (D-07/D-08) | Asynchronous 202 + `Idempotency-Key` stored in Postgres | A saga can take seconds; the key survives a Redis flush and replays the original answer |
| Double-booking (D-02) | Partial unique index on active appointments + slot hold | The database, not the workflow, is the final arbiter under concurrency |
| Compensation (D-09) | Reverse-order forward transitions, audit per step | Failed bookings are reconstructable; nothing is deleted |
| Billing (D-10) | Deterministic simulated pre-check behind a service boundary | Reproducible failure tests; a real gateway can replace the stub |
| Visit completion (D-16, changed by Phase 3 D-03) | Commit the transition and a `visit.completed` outbox row, then a consumer starts the downstream workflow; the sweeper is retired | The transition never waits on billing or analytics; the outbox replaces commit-then-start plus a recovery sweeper (10.8) |
| Audit after a committed step (Phase 2.1, S3) | Non-fatal: log `audit.write_failed`, keep the outcome; moving audit into the outbox is deferred | The transition is already durable in `appointment_status_history`; failing the request or the workflow after the commit would corrupt the caller's view. Cost: an audit entry can be lost if Mongo is down at that instant |
| Schedule-change delivery (Phase 2.1, M2) | Provider table pulled by a polling Schedule, not pushed | A push is lost if Scheduling or Temporal is down when the change happens; the pending-until-acknowledged table has no such window. Phase 3 also publishes the change as `provider.schedule_changed` (Scheduling does not consume it; since Phase 7 the knowledge service's `knowledge-index` group does). Cost: up to one poll interval of delay |
| Stale-slot detection (Phase 2.1, M2) | Set difference against the re-expanded current templates, not tracking which template made which slot | Idempotent, needs no slot-to-template link and reuses the tested generator, so the candidate set cannot drift from what generation produces |
| Stuck-state recovery (Phase 2.1, S4) | Temporal Schedule per service running one idempotent reconciler workflow (overlap SKIP, batch cap, conditional updates) | Same pattern as the hold reaper and the starter, observable in the Temporal UI; re-derives outcomes from the database instead of guessing. Cost: polling, and no fairness beyond oldest first |
| Check-in window (Phase 2.1, M1) | Opens 60 minutes before the slot, closes at slot end; no-show grace 30 minutes; all by the database clock and configurable | Judging with `now()` in the locking `SELECT` removes clock skew between services and makes the decision atomic with the transition |
| Refresh tokens (Phase 2.1, C1) | Single-use rotation with an atomic Redis claim and an `rjti` claim on the access token | One winner under concurrent reuse; logout revokes both tokens without client cooperation. Cost: clients must store the rotated token; a Redis outage blocks refresh (fail closed) |
| bcrypt placement (Phase 2.1, C2) | Bounded named thread pool via `run_in_executor` | bcrypt releases the GIL, so a small pool runs in parallel without stalling the event loop (proven by a loop-lag test) |
| Case-insensitive email (Phase 2.1, C3) | `lower(email)` unique expression index and a normalizer, without rewriting existing rows | Cheap and reversible: the migration refuses over duplicates (count only) and the downgrade just drops the index. Cost: legacy rows keep mixed casing |
| Pagination convention (Phase 2.1, C5) | Plain array body, `X-Total-Count`, `limit` 1..200 default 50, `offset` >= 0, order `(created_at, id)`, `422` outside bounds | Backward compatible with existing clients and Visit's list; the id tiebreak makes paging stable |
| Load test and NFRs (Phase 2.1, D1, D2) | k6 from a pinned Docker image; targets single-sourced in `loadtest/nfr.json`, checked against the PRD table and `nfr.md` by a test | No package added to the project; a changed number cannot drift between the documents and the thresholds. Cost: the targets stay unmeasured until `sustained`, `burst` and `contention` are run (deferred until after Phase 3) |

Phase 3 decisions (CDC outbox, Avro, projections on a Kafka consumer, Temporal reminders, Celery) are
recorded in [section 10.8](#108-phase-3-decisions).

---

## 10. Phase 3: event backbone, notifications, analytics and observability

Phase 3 makes every state change in the D-07 event set a durable, replayable Kafka event, runs
notifications, reminders, follow-ups and the analytics projections as background work that no
user-facing request waits for, and makes the system measurable. Services never talk to Kafka on the
request path: a service inserts one row into its own `outbox` table inside the transaction that changes
its state, and Debezium (change data capture on the Postgres write-ahead log) relays it. This section
describes what the code does; limitations are in [10.9](#109-limitations-and-operations-notes), and the
statement of what "every state change" covers is in [10.1](#101-event-backbone-and-the-booking-event-flow).

### 10.1 Event backbone and the booking event flow

```mermaid
sequenceDiagram
    autonumber
    participant U as Client
    participant SCH as Scheduling API
    participant T as Temporal
    participant W as scheduling-worker
    participant PG as scheduling_db
    participant DBZ as connect (Debezium, scheduling-outbox)
    participant K as Kafka (smarthealth.appointment.events)
    participant NC as notification-consumer (group notification-trigger)
    participant CEL as notification-celery
    participant AC as analytics-consumer (group analytics-projection)
    participant NT as notification-temporal-worker

    U->>SCH: POST /api/appointments (Idempotency-Key)
    SCH->>PG: one tx: idempotency row + appointment pending (no outbox row, nothing new on this path)
    SCH->>T: start booking-<id>
    SCH-->>U: 202 { appointment_id, status_url }
    T->>W: BookingWorkflow (validate, hold, billing pre-check)
    W->>PG: confirm: ONE tx = appointment confirmed + slot booked + history row + outbox row (appointment.booked)
    PG-->>DBZ: WAL, logical decoding, publication dbz_outbox
    DBZ->>K: key = appointment id, headers id / eventType / traceparent / schemaVersion, Avro value
    K->>NC: appointment.booked
    NC->>CEL: notifications.send on queue notifications.booking (dedupe key per type, appointment, event id)
    CEL->>CEL: fake provider records the send once per dedupe key
    NC->>T: start reminder-<appointment id> on notification-tq
    T->>NT: ReminderWorkflow (durable timers)
    K->>AC: appointment.booked
    AC->>AC: one tx in analytics_db: claim event id in processed_events + upsert the projection
```

What is synchronous: only the `outbox` insert inside the confirm step (`confirm_booking`, run by the
Temporal worker). The 202 accept path is unchanged: `accept_booking` writes no outbox row, so a booking that
is accepted and then fails before confirm emits no event. Everything to the right of the commit is
asynchronous and independent of the caller; the client still learns the outcome by polling the status URL.
The event is written with the state change or not at all, so there is no window in which the appointment is
confirmed but no event will ever exist, and no service holds a relay loop.

**Topics and who reads them.** One topic per aggregate, keyed by the aggregate id, so every event of one
appointment lands in one partition in order; the event type travels in the Avro record name and the
`eventType` header, never in the topic name. All topics have 3 partitions, replication factor 1 (single dev
broker) and `retention.ms=-1`, and are created by `kafka-init`, because auto-creation would give one
partition and default retention.

| Topic | Key | Written by (outbox, connector) | Read by (consumer group) |
|---|---|---|---|
| `smarthealth.appointment.events` | appointment id | Scheduling, `scheduling-outbox` | `notification-trigger`, `analytics-projection` |
| `smarthealth.visit.events` | visit id | Visit, `visit-outbox` | `visit-downstream`, `notification-trigger`, `analytics-projection` |
| `smarthealth.patient.events` | patient id | Patient, `patient-outbox` | `analytics-projection` |
| `smarthealth.provider.events` | provider id | Provider, `provider-outbox` | `knowledge-index` (Phase 7: a change signal for the knowledge search index; Scheduling still pulls the 2.1 feed, see 10.9) |
| `smarthealth.cdcprobe.events` | test aggregate | tests only | nobody (used to prove the CDC path without touching real topics) |
| `smarthealth.dlq.visit-downstream`, `smarthealth.dlq.notification-trigger`, `smarthealth.dlq.analytics-projection`, `smarthealth.dlq.knowledge-index` | original key | the consumer group of the same name, for poison messages | operators |

**Event set (D-07), ten types, one Schema Registry subject each** (the Avro record name,
`com.smarthealth.events.<PascalName>`, compatibility BACKWARD): `appointment.booked`,
`appointment.cancelled`, `appointment.rescheduled`, `appointment.checked_in`, `appointment.completed`,
`appointment.no_show` (Scheduling), `visit.completed` (Visit), `patient.registered`,
`patient.deactivated` (Patient) and `provider.schedule_changed` (Provider). Payloads carry ids and
timestamps only, never PHI: a test scans every `.avsc` for banned field names, and the producers' tests check
the payload bytes and the raw Kafka bytes for seeded PHI values.

**The statement "every state change" is scoped to that set.** Billing transitions, waitlist changes, a visit
moving to in-progress, and the reconciler and hold-reaper actions are not evented. An analytics number or a
notification therefore reflects only the ten event types above.

**The outbox.** Each producing service owns exactly one `outbox` table in its own database (no
cross-database write): `id` (uuid, primary key), `aggregatetype`, `aggregateid`, `type`, `payload` (`bytea`,
the Avro-serialized record), `traceparent`, `schema_version`, `occurred_at`. The row is inserted by
`enqueue_event` in the caller's own session and the caller commits, so rollback removes the row with the state
change. The event id is deterministic (a uuid5 of aggregate id, event type and a discriminator such as the
post-transition appointment version), and the insert is `ON CONFLICT (id) DO NOTHING`, so a retried step cannot
write a second row. The table is insert-only and keeps every row as the replay source.

**The relay.** One Debezium connector per outbox database (`scheduling-outbox`, `patient-outbox`,
`provider-outbox`, `visit-outbox`), each with its own replication slot (`dbz_scheduling`, `dbz_patient`,
`dbz_provider`, `dbz_visit`) on the publication `dbz_outbox`, which covers the `outbox` table only. The
connector logs in as the least-privilege role `debezium` (replication and `SELECT` on the outbox table, and
nothing on any business table). The Debezium outbox event router publishes `payload` unchanged
(`BinaryDataConverter`), the topic from `aggregatetype`, the key from `aggregateid` and the headers `id`,
`eventType`, `traceparent`, `schemaVersion`. Services serialize the Avro themselves with a strict serializer
(`auto.register.schemas=False`); only the one-shot `schema-init` job registers schemas, so a service can never
create a subject at runtime.

**What the pipeline guarantees, in one sentence.** No event is lost once its transaction commits;
delivery on the wire is at-least-once (Debezium can re-emit after a hard kill of Connect); and the effect of
each event is exactly-once because every consumer is idempotent (effect-level exactly-once). The measured
evidence and the limits of that claim are in [10.2](#102-delivery-semantics).

| Compose service | Phase 3 role |
|---|---|
| `kafka-init` | One-shot: creates the nine topics with explicit partitions and retention |
| `schema-init` | One-shot: registers the ten subjects and sets BACKWARD (`python -m libs.events.register`); the only registry writer |
| `connect` | Kafka Connect with Debezium (`quay.io/debezium/connect:3.7.1.Final`); no host port, REST API reachable only on the Compose network |
| `connect-init` | One-shot: registers the four connectors by name and polls connector **and task** state until RUNNING |
| `visit-consumer` | Kafka consumer, group `visit-downstream`: starts the downstream workflow for `visit.completed` |
| `analytics` | Read-only analytics API (`/api/analytics`) over `analytics_db` |
| `analytics-consumer` | Kafka consumer, group `analytics-projection`: maintains the projections |
| `knowledge-consumer` (Phase 7) | Kafka consumer, group `knowledge-index`: marks providers dirty for the knowledge index |
| `rabbitmq-init` | One-shot: provisions vhost `smarthealth` and the non-admin broker user `smarthealth_notification` |
| `notification-celery` | Celery worker (threads pool) that delivers notifications through the fake provider |
| `notification-consumer` | Kafka consumer, group `notification-trigger`: turns events into sends and reminder workflows |
| `notification-temporal-worker` | Temporal worker on `notification-tq` running the reminder and follow-up workflows |

`postgres` itself changed: it now starts with `wal_level=logical` and `max_slot_wal_keep_size=2GB`, and the
`db-init` job creates the `debezium` and `grafana_ro` roles and `analytics_db`. Moving an existing volume to
`wal_level=logical` needs one Postgres restart and loses no data; every service reconnects through its
pre-ping pool and restart policy.

### 10.2 Delivery semantics

Debezium is at-least-once on the wire: it commits its read position to Kafka periodically, so a hard kill of
Connect re-emits whatever it had sent since the last flush. "Never lost or duplicated" is therefore stated as
two claims and not as one:

1. **No loss.** An event exists exactly when its state change committed (same transaction), and the
   replication slot keeps WAL until Connect confirms it, so a Connect outage delays events and drops none.
2. **No duplicate effect.** Every consumer is idempotent, so a duplicate on the wire changes nothing
   (effect-level exactly-once). The topic itself can carry a duplicate; nothing in the repository claims
   otherwise.

**Measured evidence** (live Compose stack, plans 03-05, 03-11 and 03-17):

| What was forced | What was observed |
|---|---|
| `connect` SIGKILLed within seconds of delivering the first five events of an aggregate (03-05) | 11 messages for that aggregate with 6 distinct event ids: **5 duplicates**, nothing lost, the event committed while Connect was down arrived last |
| `connect` SIGKILLed the moment a real booking's `appointment.booked` reached Kafka (03-17) | the event appeared **2 times with 1 distinct event id**; the booking still had one delivery (attempts 1, one provider call), one reminder run, and `appointments_booked` rose by exactly one |
| consumer group offsets rewound for all three groups and the services restarted (03-17) | each group reprocessed its events (the run's own events: 1 for `visit-downstream`, 10 for `analytics-projection`, 7 for `notification-trigger`); the analytics summary, every delivery and provider call, and every Temporal execution count were equal before and after |
| `scheduling-worker` SIGKILLed right after a cancel committed (03-11) | `appointment.cancelled` arrived within the window with its deterministic id |
| `connect` stopped while a booking confirmed (03-11) | no event during the outage (10 s quiet read); the event arrived after Connect was healthy; a graceful stop commits offsets, so that run saw 1 copy |
| Visit API SIGKILLed after the completion 200, the visit consumer stopped, and `connect` stopped (03-11; the D-03 gate) | in every case, exactly one `visit-completed-<visit id>` execution and the marker set, started by the consumer (its own log line is the evidence), not by a sweeper |

**Three idempotency flavours.** D-08's "processed-event table in the same transaction as the effect" is exact
only for a database effect, so the consumers use the form that fits their effect:

| Effect | Idempotency mechanism | Where |
|---|---|---|
| A database write | `processed_events (event_id, consumer)` claimed with `INSERT ... ON CONFLICT DO NOTHING` in the **same transaction** as the upsert; a rolled-back effect rolls the claim back | `analytics-projection`, `knowledge-index` |
| A Temporal workflow start | Deterministic workflow id (`visit-completed-<visit id>`, `reminder-<appointment id>`, `followup-<visit id>`) with `REJECT_DUPLICATE` | `visit-downstream`, `notification-trigger` |
| A Celery send | Unique dedupe key at the delivery log and at the provider's idempotency store | `notification-trigger` |

**The consumer base** (`libs/events/consumer.py`, used by all three groups) decodes each message, runs the
handler in a span that is a child of the producer's span, and commits the offset only after the effect, after
an explicit ignore, or after a confirmed write to the group's DLQ. A message that can never succeed
(undecodable bytes, a malformed payload, an unknown id) is copied to the group's dead-letter topic with the
original key, value and headers plus `dlq.*` headers that carry the error **type** only, never the error text,
and the partition moves on. An ordinary handler error is retried up to three attempts and then dead-lettered.

**Infrastructure failures are retried, with a cap, and then dead-lettered as `TransientExhausted`.** One module
decides what is transient (`libs/events/classify.py`; all three consumers call it and a test scans the code for
private copies). A failure is transient when it is a PostgreSQL SQLSTATE of class 08, 53, 57 or 40 (for example
53300 too many connections, 57P03 cannot connect now, 40P01 deadlock; a unique violation 23505 or an undefined
table 42P01 is never transient), a SQLAlchemy connection error or pool timeout, a Schema Registry answer of 408,
429 or 5xx, a Temporal outage status (UNAVAILABLE, DEADLINE_EXCEEDED, RESOURCE_EXHAUSTED, ABORTED, CANCELLED,
UNKNOWN, INTERNAL) or the SDK's closed-client error, or a broker, MongoDB or network error. The consumer holds
the offset, seeks back and retries with capped backoff. When a message has failed transiently **at least 10
times over at least 15 minutes** (the defaults, `max_transient_attempts` and `max_transient_seconds`), it is
copied to the group's DLQ topic with the original key, value and headers and `dlq.error_type`
`TransientExhausted`, counted in `dlq_events_total{error_type="TransientExhausted"}`, and the partition moves on.
A failed offset commit is retried (three tries with backoff), counted in `event_commit_failures_total{group}`
and never stops the consumer unless the Kafka error is fatal.

This paragraph used to claim the opposite (that an infrastructure outage can never end in a dead letter). The
gap-closure verification found that false: before plan 03-21 an asyncpg resource or connection error such as
53300 was not classified as transient and a healthy `visit.completed` was dead-lettered after three quick
attempts and never recovered (CR-01); the analytics consumer had the same defect (WR-02).

**Head-of-line effect of the cap.** The cap is per message: each message gets its own 15 minute window. During a
long outage the first message of a partition fails for 15 minutes and is dead-lettered, then the next healthy
message starts its own 15 minutes, so a run of healthy events is dead-lettered one per 15 minutes per partition
for as long as the outage lasts. That is the price of never blocking a partition for ever; it makes
**replaying the DLQ a required operational step after any outage longer than 15 minutes**, not an optional one.

**Recovery of a `TransientExhausted` record, per group, with the tools that exist:**

| Group | Recovery |
|---|---|
| `visit-downstream` | Automatic: the visit reconciler's lost-trigger pass restarts the visit after `VISIT_RECONCILE_GRACE_MINUTES` and within `VISIT_LOST_TRIGGER_MAX_AGE_HOURS` (24 h), unless `VISIT_LOST_TRIGGER_RESTART_ENABLED` is false; older visits are counted in a warning and recovered with the backfill (4f, 10.4). By hand: `scripts/backfill_visit_completed_events.py --apply` (its `stale_queued` / `restarted` path) or `scripts/replay_dlq.py --group visit-downstream` |
| `analytics-projection` | `scripts/replay_dlq.py --group analytics-projection`, or `services.analytics.rebuild` (10.6) |
| `notification-trigger` | `scripts/replay_dlq.py --group notification-trigger` |
| `knowledge-index` | `scripts/replay_dlq.py --group knowledge-index`; the next full catalog sync also catches a lost marker, because Kafka is only a change signal here |

`scripts/replay_dlq.py` is a dry run by default (it reads and prints coordinates, the error type and the event id,
never a key or a payload). `--apply` re-produces each selected record's original key, value and original headers
(every `dlq.*` header removed) to its `dlq.original_topic`, only if that is a catalogue topic (or one named with
`--allow-topic`; anything else is counted `refused`). It filters by `--error-type`, `--key`, `--event-id` and `--limit` (default 100), and it never moves a consumer
group's offsets. `--apply` needs a selector (`--event-id`, `--key`, `--error-type`, or `--all` with an explicit
`--limit`); an unfiltered `--apply` exits 2 before any Kafka client is opened. Records whose `dlq.error_type` is
`NonRetryableEventError` or `DeserializationError` are skipped by default and counted per type on
`skipped_poison` lines; `--include-poison`, or an `--error-type` that names the type, selects them, so the
harness's `NonRetryableEventError` records at the head of the live `visit-downstream` DLQ no longer block a
replay. A replay reaches every group that reads that topic: a group that already recorded the event id absorbs
the duplicate through its own idempotency key (D-08), but a group that never handled it (it dead-lettered the
event, or the event predates its start offset) processes it as new. WR-06 of the first review is open:
notification-trigger's `visit.completed` handler has no staleness guard, so replaying an old visit can send a
follow-up for it; select narrowly, ideally by `--event-id`. A record that fails again is dead-lettered again.

**Ordering.** Kafka orders only within a partition, and the key is the aggregate id, so the events of one
appointment are ordered; events of different aggregates, and events on different topics, are not. The
analytics projections are written to tolerate any order (a cancel before its booking, a late reschedule): tests
apply a reversed and a seeded-shuffled sequence and get the same numbers.

### 10.3 Cancel and reschedule

```mermaid
sequenceDiagram
    autonumber
    participant W as scheduling-worker (CancelWorkflow)
    participant PG as scheduling_db
    participant K as smarthealth.appointment.events
    participant NC as notification-consumer
    participant NT as notification-temporal-worker
    participant CEL as notification-celery
    participant AC as analytics-consumer

    W->>PG: one tx: appointment cancelled + slot released + history row + outbox row (appointment.cancelled)
    PG-->>K: Debezium (scheduling-outbox), key = appointment id
    K->>NC: appointment.cancelled
    NC->>NC: record the appointment closed in notification_appointment_state
    NC->>NT: signal cancel to reminder-<appointment id> (the workflow ends cancelled)
    NC->>CEL: one cancellation notice (dedupe key per type, appointment, event id)
    K->>AC: appointment.cancelled sets cancelled_at on the projection row
```

Cancel commits `appointment.cancelled` in the same transaction as the status change, the slot release and the
history row. Reschedule's single swap transaction (release the old slot, book the new one, repoint the
appointment) commits `appointment.rescheduled` carrying the old and new slot ids and starts. A repeat of either
(a retried activity, an already-cancelled appointment) emits nothing, because the event is written only in the
branch that actually changed the row, and its id is derived from the post-transition `version`. A refused
cancel (check-in already happened, for example) emits nothing.

The notification consumer reacts per event: `appointment.cancelled` closes the appointment, signals the
reminder to stop and sends one cancellation notice; `appointment.rescheduled` sends one reschedule notice and
moves the reminder to the new slot with signal-with-start, so a reminder that had already finished starts a new
run for the new slot; `appointment.no_show` sends nothing and only stops the reminder; `appointment.checked_in`
stops the reminder and closes the appointment. The reminder's dedupe key includes the slot's epoch seconds, so
a rescheduled slot gets its own reminders and the old slot's keys are never reused. The analytics consumer
sets `cancelled_at` and, for a reschedule, increments `rescheduled_count` and replaces the slot start only when
the event is newer than the one it already holds.

### 10.4 Visit lifecycle

```mermaid
sequenceDiagram
    autonumber
    participant P as Provider
    participant VIS as Visit API
    participant PG as visit_db
    participant K as smarthealth.visit.events
    participant VC as visit-consumer (group visit-downstream)
    participant T as Temporal
    participant VW as visit-worker
    participant NC as notification-consumer
    participant AC as analytics-consumer

    P->>VIS: POST /api/visits/{id}/complete
    VIS->>PG: one tx: in_progress -> completed + history row + outbox row (visit.completed), downstream_started_at stays NULL
    VIS-->>P: 200 (the API makes no Temporal call)
    PG-->>K: Debezium (visit-outbox), key = visit id
    K->>VC: visit.completed
    VC->>T: start visit-completed-<visit id> (REJECT_DUPLICATE), then set the marker downstream_started_at
    T->>VW: VisitCompletedWorkflow (billing finalize, appointment completion, follow-up and analytics intent records)
    K->>NC: visit.completed starts followup-<visit id> (a timer)
    K->>AC: visit.completed writes the visits_completed row (check-in, start, completion times)
```

Check-in moves the appointment to `checked_in` first (Scheduling emits `appointment.checked_in` with the
check-in time and the slot start), then Visit inserts the visit. Completing the visit commits `visit.completed`
in the same transaction as the status change; the event carries the visit, appointment, clinic, patient and
provider ids and the check-in, start and completion timestamps. The visit-downstream consumer loads the visit
and starts the unchanged `VisitCompletedWorkflow` under the same deterministic id Phase 2 used; a
`visit.completed` for a visit that does not exist or is not completed is dead-lettered as non-retryable, and a
Temporal or database outage is retried. When the workflow's appointment branch completes the appointment,
Scheduling commits `appointment.completed` through the same outbox. The follow-up reminder fires
`NOTIFICATION_FOLLOWUP_DELAY_MINUTES` (default 4320, three days) after completion.

**A lost trigger is recovered, not just detected** (plan 03-22). A `visit.completed` that was dead-lettered
(a poison record, or `TransientExhausted`, 10.2) or consumed and dropped leaves its visit `completed` with
`downstream_started_at` NULL. The visit reconciler's lost-trigger pass (4f) restarts such a visit (`restart_lost_triggers`) after
`VISIT_RECONCILE_GRACE_MINUTES` through the consumer's own `ensure_downstream_started`, with no operator action. A
live test proves it (`test_lost_visit_trigger_is_recovered_by_the_reconciler`: the consumer is stopped, the
event's offset is moved past the visit, and the Schedule's own pass starts exactly one `visit-completed-<id>`
execution and sets the marker). The retired sweeper Schedule is not involved.

**The recovery pass is bounded** (gap review WR-01, WR-07). The lost-trigger pass runs first under a 20 s budget
and the settle pass second under 30 s, each isolated from the other, inside the activity's 60 s limit, so a slow
Billing cannot starve the restart and a failing restart cannot skip the settle pass. The worker's start-up pass
runs as a background task created after the heartbeat task: its failure is logged and never raised, and it is
cancelled at shutdown, so a slow or failing start-up pass cannot delay or stop the heartbeat. The heartbeat's
position is unchanged: it still starts after the pre-Worker steps (connection, audit indexes, Schedules), so a
hang in those steps still makes the container unhealthy. The restart has an age ceiling,
`VISIT_LOST_TRIGGER_MAX_AGE_HOURS` (default 24): an older lost trigger (a database restored from a snapshot, old
harness rows) is never restarted automatically, every pass line reports the count, and a warning fires when the
count changes; the operator recovers those visits with the backfill below. `VISIT_LOST_TRIGGER_RESTART_ENABLED=false`
turns the automatic restart off and leaves the settle pass running. A visit whose restart fails on every pass, a
Temporal RPC error included, is backed off in process (skipped for the next 1, 2, 4 ... up to 32 passes; ids only,
lost on a restart), so newer lost triggers still get restarted under the 100-per-pass cap. Three consecutive
Temporal RPC errors stop the pass (a systemic outage); only the visits it attempted are backed off, so after a
long Temporal outage those visits can wait up to 32 passes while every other lost trigger is restarted on the
first healthy pass.

Visits that were completed before Phase 3 and never had their downstream work started have no outbox row.
`scripts/backfill_visit_completed_events.py` writes the missing `visit.completed` rows with the same event id
the live code would have used: `.venv/bin/python scripts/backfill_visit_completed_events.py` is a dry run
that prints counts, and `--apply` writes (optional `--clinic-id`, `--limit` and `--stale-after-minutes`). A
candidate whose event already exists is `already_queued`; if its completion is older than
`--stale-after-minutes` (default 10) the event was probably dead-lettered, so it is counted `stale_queued` and
`--apply` restarts its downstream work through the same idempotent `ensure_downstream_started` (`restarted=N`;
this needs Temporal, from the host `TEMPORAL_ADDRESS=localhost:7233`). The counts line is
`mode=... candidates=... already_queued=... written=... skipped=... stale_queued=... restarted=...`. The dry run
against the live `visit_db` found 0 candidates before and after plan 03-22, so it was never applied there. Run
`--apply` only after a dry run shows candidates; each written or restarted visit starts one downstream workflow
and, through analytics, one projection update. WR-06 stays open: a backfill (or a replay) of an old visit can
still lead to a follow-up notification for it (a replay keeps the event id, which only a group that already handled it absorbs).

### 10.5 Notifications and reminders

**Delivery.** `notification-consumer` turns events into one Celery task, `notifications.send`, published to
RabbitMQ (queues `notifications.booking`, `notifications.reminder`, `notifications.followup` on the direct
exchange `notifications`); `notification-celery` runs it. Messages that cannot be delivered are routed through
the dead-letter exchange `smarthealth.dlx` to `notifications.dlq`. The Celery configuration is the one RabbitMQ
4.3 requires: Celery 5.6.3 refuses to start on 4.3 with its defaults (`transient_nonexcl_queues is
deprecated`), so remote control, task events, mingle, gossip and heartbeat are switched off. The worker uses
the threads pool (`-c 8`), `acks_late`, `reject_on_worker_lost`, prefetch 1, JSON serialization only, and
classic queues (quorum queues with a delivery limit are the production path, not used here). Task arguments
are ids, a type, a dedupe key and a timestamp; never a Pydantic object and never PHI.

**Retries and the dead-letter path.** A transient provider failure is retried with exponential backoff
(`NOTIFICATION_RETRY_BACKOFF_BASE_SECONDS`, default 2 s, doubling) up to `NOTIFICATION_MAX_RETRIES` (default
5); a permanent failure, a malformed message and an unexpected exception are rejected without requeue and land
in `notifications.dlq`, so nothing is silently acknowledged and lost. An unreachable delivery log is treated
as transient. The reject reason is the exception class name only: a validation error's text would echo the
offending value. The Kafka side has its own DLQ, `smarthealth.dlq.notification-trigger`, for poison events.

**Dedupe and guards.** One send per dedupe key, enforced at two layers: the delivery log
(`notification_deliveries`, unique on `dedupe_key`, status `sending` to `sent`, `failed`, `skipped_closed` or
`skipped_stale`) and the provider's own idempotency store (`notification_provider_calls`, unique on
`dedupe_key`, where the insert is the delivery). The key is `<type>:<appointment id>:<event id>` for event
sends, `appointment.reminder:<appointment id>:<slot epoch>:<lead>` for reminders and `visit.followup:<visit id>`
for follow-ups. Two guards keep late work from doing harm: a reminder for an appointment recorded as closed
(cancelled, no-show or checked in, in `notification_appointment_state`) is `skipped_closed`, which closes the
window in which a reminder fires before the cancel event has been consumed; and a booking, cancellation or
reschedule event older than `NOTIFICATION_MAX_EVENT_AGE_MINUTES` (default 1440) is recorded `skipped_stale`
instead of sent, so replaying history never sends day-old mail.

**The guarantee, stated honestly.** One send per dedupe key holds at the delivery log and at the fake
provider's idempotency store. It was proven with a real worker subprocess killed (`os._exit`) between the
provider call and `mark_sent`: the unacknowledged message was redelivered, the provider answered from its
store (`replayed=True`), the delivery ended `sent` on attempt 2, and the provider held one call record for the
key. **A real SMS or email provider must accept an idempotency key for the same guarantee.** Without one, each
crash between the provider call and `mark_sent` can cause one duplicate send. The fake provider demonstrates
the pattern; no real provider is integrated (out of scope).

**Reminders on Temporal (D-02).** `ReminderWorkflow` (id `reminder-<appointment id>`) and
`FollowUpReminderWorkflow` (id `followup-<visit id>`) run on the task queue `notification-tq` in
`notification-temporal-worker`. The reminder walks its leads (`NOTIFICATION_REMINDER_LEADS_MINUTES`, default
`1440,120`: 24 h and 2 h before the slot) largest first with a signal-interruptible durable timer, skips any
lead already in the past, and answers `cancel` and `reschedule` signals. When a timer fires, the
`notification.enqueue` activity publishes the same `notifications.send` task the consumer uses, so Temporal
owns *when* and Celery owns *delivery*. Cost: one idle workflow per active appointment, timer-driven, no
polling. Both workflows have recorded histories and replay tests; any later change to their command sequence
needs `workflow.patched` and a newly recorded history.

**The Phase 2 notification activities are intent records.** `schedule_notification`, the schedule-change
notification and the visit workflow's follow-up and analytics stubs still log a PHI-free line and write an audit
entry; they send nothing. Delivery is event-driven only, so no appointment is notified twice by two paths. The
activities and the workflow shapes were left unchanged on purpose: removing an activity name would break replay
of histories already recorded, and nothing needed a patch.

**Broker provisioning.** `rabbitmq-init` creates the vhost `smarthealth` and the user
`smarthealth_notification` (no management tags, permissions on that vhost only; the management API also grants
the administrator access to the new vhost, which is RabbitMQ's own behaviour). Only `rabbitmq-init` holds the
administrator credentials. The failure-injection switch `NOTIFICATION_FAKE_CRASH_ENABLED` is not set anywhere
in Compose, and a test asserts it. The broker password is a file (`NOTIFICATION_BROKER_PASSWORD_FILE`, a
Compose secret), never an environment value.

**Start policy (D-13).** `NOTIFICATION_CONSUMER_START` is `latest` in Compose, and the container pins the
go-live offsets: at its first start it commits the current high watermark for every partition the group has no
offset for, so events produced after the container started are consumed and the throw-away test events already
on the topics are not. A restarted container keeps its committed position. The code default is `earliest`, so
tests and a deliberate replay read history.

### 10.6 Analytics

```text
smarthealth.patient.events  ┐
smarthealth.appointment.events ├─> analytics-consumer (group analytics-projection) ──> analytics_db ──> analytics API (/api/analytics)
smarthealth.visit.events    ┘     claim event id + upsert in ONE transaction            5 views         Grafana (grafana_ro, SELECT only)
```

`analytics-consumer` maintains three order-tolerant projection tables (`patients`, `appointments`,
`visits_completed`) and the idempotency table `processed_events` in the service's own database `analytics_db`
(`ANALYTICS_DATABASE_URL`, Alembic revision `analytics_0001`), and nothing else. The service holds no other
database URL and imports no other service. Each upsert creates the row if it is absent, facts are first-write-wins,
and the one mutable value (`appointments.slot_start`) is versioned by `(occurred_at, slot_start)`, so arrival
order never matters. An event for an id the projection has never seen is absorbed (a row that no view includes),
never dead-lettered.

**Metric definitions** (the five metrics, computed by views whose `COMMENT ON VIEW` states the same thing):

| Metric | Definition |
|---|---|
| Total patients | Patients registered and not deactivated, per clinic, as a current count (not windowed). `patient.deactivated` lowers it |
| Appointments booked | Appointments with an `appointment.booked` event, per clinic, grouped by the UTC calendar day of `booked_at`; a later cancel does not remove a booking from its day |
| Completed visits | One per `visit.completed` event, per clinic, by the UTC day of `completed_at` |
| Cancellation rate | `sum(cancelled) / sum(booked)` over the window: of the appointments booked on those UTC days, how many were later cancelled. The denominator is appointments booked in the window, not cancellations in it |
| Average wait time | Visit start minus check-in, in seconds, over visits completed in the window (`avg(wait_seconds)`). Visits without a recorded start or with a negative difference are left out of the wait only. This replaces "appointment start minus check-in", which is zero or negative for an on-time arrival |

Days are UTC days. A rate or an average whose denominator is empty is reported as no data (JSON `null`), never 0.

**The read API.** `GET /api/analytics/summary?clinic_id=&from=&to=` returns `total_patients`,
`appointments_booked`, `completed_visits`, `cancellation_rate` and `average_wait_seconds`;
`GET /api/analytics/timeseries?metric=appointments_booked|completed_visits&...` returns a zero-filled value per
UTC day. Admin and front desk only (a provider or patient token is 403, no token is 401); an admin reads any
clinic or all clinics, a front-desk user only the clinic in the token (another `clinic_id` is 403, including a
clinic with no data, so the answer is not an existence oracle). The window is inclusive UTC days, defaulting to
the last `ANALYTICS_DEFAULT_WINDOW_DAYS` (30) ending today, at most 366 days (otherwise 422). Responses carry
aggregates and clinic ids only. Grafana reads the same views as the SELECT-only role `grafana_ro`, so the
dashboards and the API agree.

**Analytics start at cutover (D-13).** Events are emitted only for new activity, so the five metrics count
from Phase 3 go-live: `ANALYTICS_CONSUMER_START` is `latest` in Compose and the container pins the go-live
offsets exactly as in 10.5 (measured on first start: `start=latest, pinned_partitions=9` and all projection
tables empty). Patients, appointments and visits that predate go-live are not backfilled into the event stream,
so `total_patients` counts only patients registered after go-live. The only backfill is the completed-visit
downstream backfill in 10.4.

**Rebuild by replay.** The projections are derived data. To rebuild them, stop the consumer, dry-run, apply,
start the consumer (the tool refuses to run while the group has a live member):

```bash
docker compose -f infra/docker-compose.yml stop analytics-consumer
docker compose -f infra/docker-compose.yml run --rm --no-deps analytics python -m services.analytics.rebuild            # dry run
docker compose -f infra/docker-compose.yml run --rm --no-deps analytics python -m services.analytics.rebuild --apply
docker compose -f infra/docker-compose.yml start analytics-consumer
```

`--apply` truncates the three tables and this projection's claims in one transaction and then resets the group
to each partition's earliest retained offset. **A rebuild replays everything still retained, including the
throw-away test events that the live consumer skipped at go-live**, so the numbers after a rebuild can differ
from the live numbers by those events. Events removed by retention, or from before the cutover, cannot be
replayed this way (the topics keep everything, `retention.ms=-1`). `processed_events` has no retention: one row
per event per consumer, growing without bound.

**EVENT-04.** The projections run on a Kafka consumer, not on Celery: see 10.8.

### 10.7 Observability

**Metrics.** Every process is scraped: 20 Prometheus targets across 17 jobs (the eight HTTP APIs and
`analytics`; each Temporal worker on its application port 9100 and its Temporal SDK port 9464; the three Kafka
consumers; `notification-celery`; RabbitMQ). The consumers' and workers' metrics ports exist only inside the
Compose network; none is published to the host (a test asserts it), and no metric label carries an entity id.
The domain metrics are `booking_saga_seconds{outcome}` (saga time read from the database clock, observed in the
confirm and mark-failed activities), `outbox_insert_seconds{event_type}`, the consumer base's
`events_consumed_total`, `event_processing_seconds`, `event_end_to_end_lag_seconds`, `dlq_events_total` and
`kafka_consumer_lag`, and the notification counters and the delivery-time histogram. The per-handler HTTP
histogram has finer buckets than the library default (0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 0.8, 1, 2.5, 5 s),
set in one helper that every service calls, so every NFR latency threshold has a bucket edge. That makes a panel
reliable for "above or below the threshold line"; it does not make the plotted quantile exact to the third
digit (a quantile with few samples in a bucket reads near that bucket's upper edge).

**HTTP metrics are correct under gunicorn (CR-02, plans 03-24 and 03-25).** The nine APIs (gateway,
analytics, billing, identity, organization, patient, provider, scheduling, visit) each run two gunicorn workers,
and before the fix every scrape
reached one of the two workers at random, so the counters seemed to jump between two series (measured: 4711 to
1423 within a minute, 48 resets in 300 s on `scheduling`). The two workers are **kept** (D-14: one worker would
have halved API capacity and distorted the deferred NFR measurement) and the APIs now run in Prometheus
multiprocess mode: the image's default command exports `PROMETHEUS_MULTIPROC_DIR=/tmp/prometheus-multiproc`,
the gunicorn config `libs/observability/gunicorn_conf.py` empties that directory in the master at start
(`on_starting`) and `child_exit` calls `mark_process_dead` for a worker that exits, and `/metrics` is built
from a `CollectorRegistry` with a `MultiProcessCollector`, so a scrape is the sum over both workers (the
gateway's hand-written route renders through `render_latest()`). The variable is exported only by the API image
command, never by Compose, so the Temporal workers, consumers and the Celery worker built from the same images
stay single-process (a test checks pid 1's environment in 9 API and 7 other containers). A scrape of an API no
longer carries the default `process_*` and `python_*` collectors (nothing in the dashboards, tests or docs used
them). All nine APIs were rebuilt (`scheduling` and `gateway` in 03-24, the other seven in 03-25), so every API
now has the finer buckets above.

Evidence, measured on the live stack by `test_http_request_counters_have_no_resets_and_never_decrease`, which
drives 40 `/health` requests into each API and reads the range series from Prometheus: red before the change on
every API (resets 12 to 48 per 300 s, sums that fell), green after on all
nine (increase 45 = 40 driven plus the Compose health probes, **resets 0**, no decrease). The k6 smoke after the
rollout reported 0 resets for each of the nine jobs. What was **not** isolated: the per-request cost of the mmap
writes on the accept path. There was no A/B run, so a small cost cannot be excluded (see `docs/nfr.md`).

**Dashboards, as code.** Four dashboards are provisioned from `infra/grafana/dashboards` with
`allowUiUpdates: false`: `smarthealth-booking-nfr` (accept, read and saga latency with the NFR thresholds drawn
from `loadtest/nfr.json`, the gateway 5xx ratio, the outbox insert time), `smarthealth-events` (consumer lag,
events by outcome, processing and end-to-end lag, dead-lettered events, and a replication-slot table showing
retained WAL), `smarthealth-notifications` (sends, skips, retries, dead letters, provider replays, delivery
time, RabbitMQ depth, Temporal workflow and activity rates) and `smarthealth-operations` (the five operational
metrics per clinic, read from the analytics views). The datasources are Prometheus, `analytics-pg` (the
SELECT-only `grafana_ro` role, password from a Compose secret file) and Jaeger. A static test checks every
dashboard's uids, datasources and PromQL metric names against what the code emits. The panels were exercised
through Grafana's query API, and at the phase gate (11 November 2026) the user opened all four in a browser and
checked them; nobody had looked at them in a browser before that.

**One booking is one trace.** The W3C `traceparent` of the producing span is stored in the outbox row, carried
by Debezium into the Kafka header, extracted by the consumer base (about 30 lines of our own code; the
OpenTelemetry confluent-kafka instrumentation is deliberately not installed because it records a *link* to the
producer rather than a parent, which would make two traces) and passed to Celery's headers by the Celery
instrumentation. A booking sent with a known trace id produced one trace in Jaeger spanning gateway, Scheduling,
the Scheduling worker, Billing, the notification consumer, the Celery worker, the notification Temporal worker
and the analytics consumer: trace id `e839d1a9ec7d48e435d09abb68881b00`, 57 spans across 12 services, visible
in Jaeger within 7 s of the booking and read through Jaeger's HTTP API by an automated test. That trace id was
lost: Jaeger keeps traces in memory and its container was OOM-killed and restarted during the phase-gate
regression (10.9), so the id above no longer resolves. The evidence from the gate run is a fresh trace,
`8132991350448d3158960a29412aa965`, 61 spans across 12 services, printed by the end-to-end trace test and opened
in the Jaeger UI by the user on 11 November 2026. The consumer spans are `CHILD_OF` a span in the same trace,
not links.

**The reminder's trace is long-lived.** The notification consumer starts the reminder workflow inside the
booking's trace, so the Temporal worker already contributes a span to it. The timer then fires hours or days
later. The later reminder firing is expected to continue the same trace through Temporal's tracing interceptor,
but that was **not exercised** (it would take days); the trace can therefore have a wide gap in Jaeger, and
the claim of one connected trace covers the booking path up to the reminder start.

**Logs.** structlog JSON with `trace_id` and `span_id` for the booking, availability sync, billing, Celery send
and the consumers (`event.consumed` is written inside the processing span). Run live, the booking's trace id
was found as a JSON line in six containers (`scheduling`, `scheduling-worker`, `billing`, `notification-consumer`,
`notification-celery`, `analytics-consumer`), and none of six seeded PHI values appeared in any of them.

### 10.8 Phase 3 decisions

| Decision | Choice | Why, and the cost accepted |
|---|---|---|
| Outbox relay (D-01) | **CDC (Debezium on the Postgres WAL)**, not a polling publisher | No relay code in any service, ordering comes from the WAL, and there is no polling load on Postgres or relay loop to make highly available. Cost accepted: Kafka Connect and logical replication must be operated (`wal_level=logical`, a replication slot per database that retains WAL while Connect is down, connector *task* state to monitor, one Postgres restart), and delivery is at-least-once on the wire. Reversing it later means writing a relay and removing the connector configs |
| Connect image | `quay.io/debezium/connect:3.7.1.Final` for Kafka Connect only; broker and Schema Registry stay on `7.6.13` | The "same Confluent Platform line" rule in the stack notes is about broker versus Schema Registry; Connect is only a Kafka client. `cp-kafka-connect:7.6.13` runs Java 11 and cannot load Debezium 3.x (class-file version 61 needs Java 17; the plugin scan fails with `UnsupportedClassVersionError`), and Debezium 2.x on it is an end-of-life line. This **deliberately deviates** from the CP-line rule. The user's answer at plan 03-01: accepted ("Accept all six (Recommended)") |
| Event format (D-05) | Avro with Schema Registry, one subject per event type, BACKWARD, serialized by the **service** (strict `AvroSerializer`, `auto.register.schemas=False`) into a `bytea` payload; registration only by `schema-init` | Debezium cannot generate registered, evolvable Avro from a JSON payload, so it forwards bytes. Cost: Schema Registry is a (cached) dependency of the write path (10.9). One-way: subjects and consumers depend on the schemas |
| Topic layout | One topic per aggregate, key = aggregate id, event type in the record name | Per-event-type topics would lose per-aggregate ordering (booked before cancelled) |
| Idempotency | Three flavours by effect type (10.2) | The processed-event table is transactional only for database effects; Temporal and Celery effects use a deterministic workflow id and a dedupe key |
| Projections on a Kafka consumer (the **EVENT-04 deviation**) | Analytics projections run on the `analytics-projection` Kafka consumer, not as Celery tasks | The requirement EVENT-04 lists projections among background tasks on Celery and RabbitMQ. A stateful upsert needs the idempotency claim in the **same database transaction** as the effect, which a Kafka consumer with a processed-event table gives and a Celery task does not. Celery covers notifications and follow-up sends. The user accepted this deviation at plan 03-01 ("Accept all six (Recommended)"); the wording of EVENT-04 in `REQUIREMENTS.md` is the user's decision and was not edited |
| Reminders (D-02) | Temporal durable timers, delivery through Celery | A timer is a workflow: durable, replay-tested, cancellable and movable by signal, one deterministic id per appointment. A Celery ETA message lives in the broker (lost with it, hard to cancel or move without revoke bookkeeping) and a beat schedule is a cron, not a per-appointment timer. Cost: one idle workflow per active appointment |
| Celery configuration | Threads pool, `acks_late`, classic queues, RabbitMQ 4.3 feature flags off, dead-letter exchange | Required for Celery 5.6.3 on RabbitMQ 4.3 (10.5). Classic queues for a single-node dev stack; quorum queues with a delivery limit are the production path |
| Dedicated broker user | `smarthealth_notification`, no tags, one vhost, provisioned by `rabbitmq-init` | The application never holds the administrator account |
| Visit sweeper (D-03) | **Retired.** `visit.completed` is the only downstream trigger | The visit-worker deletes the `visit-downstream-sweeper` Schedule at every start (idempotent); the start-up sweep and the sweeper settings are gone; the workflow class and activity name stay registered as a no-op tombstone so histories already recorded still replay (safe to remove once `list_workflows("WorkflowType='VisitDownstreamSweeperWorkflow'")` is empty everywhere). Replacement proven by the kill-between-commit-and-publish tests (10.2) |
| Notification delivery | Event-driven only; the Phase 2 stub activities are intent records | Two paths would double-send (different dedupe keys) |
| Analytics start (D-13) | Count from go-live; no history backfill | Events exist only for new activity; a backfill can be added later without changing the contract |
| Average wait definition | Check-in to visit start | Appointment start minus check-in is zero or negative for on-time arrivals and measures early arrival, not waiting |

**Interim mechanisms after Phase 3.** The sweeper is the only one retired. The others stay as safety nets, and
each stays because events do not subsume it:

| Mechanism | Status | Why it stays |
|---|---|---|
| Visit downstream sweeper | **Retired** (Schedule deleted, tombstone workflow) | Replaced by the `visit.completed` outbox event and the `visit-downstream` consumer |
| Hold reaper (`scheduling-hold-reaper`) | Stays | An expired hold is the absence of an event: the booking workflow that held the slot may be gone, and nothing is emitted for a hold that simply times out |
| Pending-booking starter (`scheduling-pending-starter`) | Stays | It recovers a workflow start lost *after the accept commit*. The accept path writes no outbox row (the NFR-03 accept path must not gain work), so no event exists for a pending appointment |
| Scheduling reconciler (`scheduling-reconciler`) | Stays | It resolves stuck `pending` bookings whose workflow is gone, stuck waitlist entries and the time-driven no-show sweep; none is triggered by an event (the sweep itself *emits* `appointment.no_show`) |
| Visit reconciler (`visit-reconciler`) | Stays, and gained the lost-trigger pass (4f) | It settles visits whose workflow *started* but whose billing or appointment marker never landed (the trigger event cannot fix an already-started run), and since plan 03-22 it restarts a completed visit whose `visit.completed` was dead-lettered or dropped, which is the recovery route the retired sweeper used to provide |
| Schedule-change poller (`scheduling-schedule-change-poller`) | Stays **paused** on the live Temporal server (user decision) | `provider.schedule_changed` is not consumed by Scheduling (10.9; the `knowledge-index` group reads it since Phase 7); the pull feed and its workflows still exist |
| Notification stub activities | Stay, as intent records | See 10.5 |
| Temporal `auto-setup` | Stays, **non-production** | A local-dev convenience; production uses `temporalio/server` with a schema job |

### 10.9 Limitations and operations notes

- **At-least-once on the wire.** Duplicates on a topic are possible after a hard kill of Connect (measured:
  5 duplicates of 11 messages in plan 03-05; 2 copies of one event id in plan 03-17). Every consumer absorbs
  them; the effect is exactly one (10.2). Consumers that are not idempotent must not be added to these topics.
- **Real-provider idempotency key.** The one-send-per-dedupe-key guarantee needs an idempotency key at the
  provider (10.5); without one, each crash between the provider call and `mark_sent` can cause one duplicate.
- **Schema Registry is a cached write-path dependency.** The first serialization of each event type does a
  synchronous registry lookup, so every producer warms its serializers at start-up (in a thread, retried) and a
  Scheduling worker that cannot warm exits and restarts. Steady-state encoding is CPU only, so a registry outage
  after warm-up does not affect writes; a cold start during an outage cannot become ready. The outbox insert
  itself measured p95 about 1 ms and p99 about 3 ms for `appointment.booked` in Prometheus after the smoke run.
- **Replication slots retain WAL while Connect is down.** An inactive slot stops Postgres from recycling WAL;
  `max_slot_wal_keep_size=2GB` caps it, and a slot that exceeds the cap is invalidated by Postgres (a fresh
  connector snapshot would then be needed; that path was not exercised). Deleting a connector does **not**
  drop its slot; after the connector is gone, drop it by hand, for example
  `SELECT pg_drop_replication_slot('dbz_scheduling');`. A quiet database must still confirm WAL: with only
  `heartbeat.interval.ms` the `dbz_provider` slot's confirmed position stayed frozen (it retained 83 to 87 MB
  when measured in plan 03-17, 517 MB earlier). Each connector now also runs a heartbeat action query,
  `SELECT pg_logical_emit_message(true, 'smarthealth-heartbeat', clock_timestamp()::text)`, every 10 s, which
  writes a tiny WAL message into the monitored database (no table, no migration, no event: the prefix is on
  `message.prefix.exclude.list`). Retained WAL for `dbz_provider` went from 83 MB (frozen) to 2.4 to 5 MB
  (moving) three minutes after the change and 1.4 MB when idle; the other three slots read 5 to 15 MB after
  three minutes and 1.4 MB when idle. The events dashboard's slot table shows the current value.
- **The outbox is insert-only.** Rows are never pruned (an accepted decision: they are the replay source), so the
  table grows without bound. An operator who must reclaim space can delete old rows, for example
  `DELETE FROM outbox WHERE occurred_at < now() - interval '90 days';`, only after every connector shows RUNNING
  and its slot confirmed past those rows. That statement is documented, not exercised here: try it on a copy first.
- **No retention anywhere else either.** Kafka topics keep everything (`retention.ms=-1`), `processed_events`,
  `notification_deliveries` and `notification_appointment_state` grow without bound, and the live DLQ topics also
  hold records from test runs (filter by key or event id, do not count the topic).
- **No authentication on the dev event network.** Kafka (plaintext listeners), Schema Registry and the Connect
  REST API accept unauthenticated calls from inside the Compose network; Kafka (9092) and Schema Registry (8081)
  are also published on host ports in the dev Compose file, and the Connect REST API is not.
  Production would need SASL and TLS on Kafka, ACLs per consumer group, Schema Registry authentication and
  authenticated Connect REST access.
- **`temporalio/auto-setup` is non-production** (see 10.8).
- **Containers run as root.** The notification and Celery containers included (Celery warns about it). The
  Semgrep `missing-user` Dockerfile findings are accepted for now by the user; production hardening is deferred.
  That is ten Dockerfiles: the eight accepted at the Phase 2 closeout and the two added in Phase 3
  (`services/analytics` and `services/notification`), which the user accepted for now at the phase gate.
- **Connection budget and test-environment capacity (plan 03-23).** The dev Postgres runs with
  `max_connections=300` (297 usable). At the first Phase 3 gate the full non-e2e suite against the live stack
  reached 304 and some tests failed with `TooManyConnectionsError`. The engine registry
  (`libs/db/postgres.py`) keyed engines by event loop and orphaned the engine of every closed loop (WR-05; it
  now retires a closed loop's engine at every lookup and closes its idle connections). Pool sizes are now settings (`DB_POOL_SIZE`, `DB_MAX_OVERFLOW`; code
  defaults 5 and 10; Compose sets 5 and 5 for the APIs and Temporal workers and 2 and 2 for the visit and
  analytics consumers). The Compose worst case is derived by `test_compose_connection_budget` from Compose, the
  Dockerfiles, the connector files and the Grafana provisioning: 8 database-backed APIs x 2 gunicorn workers x
  pool 10 = 160, two Temporal workers 20, two consumers 8, Debezium 8, Temporal 40, Grafana 5 = **241 of 297**.
  Two terms are not derived from the repository: Debezium's 2 connections per connector is an assumption and
  Temporal's 40 is an **observed constant** (its config template caps 20 plus 10 per pool and Compose sets
  neither, so the true bound is not established). Measured: the full non-e2e suite that peaked at **304** at the first gate peaked at **105**
  in the final gap-closure gate (plan 03-26: the whole non-e2e suite, then the whole e2e suite, sampled every 15 s,
  192 samples over 49 minutes, one sampler bound to the run); the `tests/visit` plus `tests/workflows` subset
  peaked at 108 in plan 03-23, and the k6 smoke on the nine-API stack at 91.
  What is **not** done: raising the dev `max_connections` (less urgent now) and capping Jaeger memory. The Docker VM
  (7.65 GiB) has OOM-killed containers twice: Jaeger during the first full regression (Jaeger keeps traces in
  memory, so they were lost on restart) and **Kafka while seven images were rebuilt at once** (plan 03-25; exit
  137, replication slots inactive until it was started again). Kafka has no memory limit in Compose; rebuild
  fewer images at a time on a host of this size. Subprocess tests that fork from the threaded pytest process on
  macOS can crash with SIGTRAP (exit -5, a fork-in-a-multithreaded-process crash on the child side); they pass
  when rerun alone.
- **`scripts/compose_healthcheck.sh` does not notice a stopped container.** It checks the services that are
  running. After Kafka was OOM-killed it still printed OK while the replication slots were inactive. Before a
  verification run, also read `docker compose -f infra/docker-compose.yml ps -a` for an exited long-running
  container. Making the script flag a stopped required container is an open follow-up (the script was not
  changed).
- **S3 audit-via-outbox is deferred.** Post-commit audit writes to Mongo remain best effort and can be lost if
  Mongo is down at that instant; moving them into the outbox is the natural fix and was deferred (accepted),
  because it must not widen the booking accept path.
- **`provider.schedule_changed` is not consumed by Scheduling.** Since Phase 7 the knowledge service's
  `knowledge-index` group consumes it as a change signal only. Scheduling does not consume it, and the
  schedule-change poller Schedule stays paused on the live Temporal server (user decision); the pull feed in
  4e is unchanged.
- **Scope of "every state change".** Only the ten D-07 event types are evented. Billing transitions, waitlist
  changes, a visit moving to in-progress, and the reconciler and hold-reaper actions are not.
- **Analytics start at cutover.** Metrics count from go-live and `total_patients` counts only patients
  registered after it (10.6); a rebuild replays everything still retained, including throw-away test events.
- **Event-fed local copies were not built.** Phase 2.1 expected Phase 3 might replace the synchronous
  reference checks (section 4) with event-fed copies. It did not: the checks are unchanged and still make a
  write depend on the owning service being up.
- **The gateway rate budgets are a test-time setting.** The live gateway ran for the tests and the load runs
  with the budgets raised (1000 per minute for the auth routes, 100000 for the rest); the Compose defaults are
  20 and 300, and the gateway was put back on them as the last step of plan 03-26. Raise them per run on a local
  stack only.
- **Load.** The k6 `smoke` profile passed every threshold in four runs on the Phase 3 stack and its
  predecessor. Accept (`POST /api/appointments`) p95 / p99: 21.8 / 78.9 ms before Phase 3 (10 November), 29.3 /
  170.0 ms after the producers, 49.1 / 200.8 ms on the finished stack and **41.85 / 245.49 ms after the
  multiprocess rollout** (12 November); the saga stayed at about 0.5 s (0.53 s from k6, about 0.45 s from
  Prometheus). The host was not equally busy in the four runs and no A/B run isolates the mmap cost of
  multiprocess metrics, so the honest reading is "no p95 change visible, p99 within the noise of one outlier";
  accept latency is the number to watch (`docs/nfr.md`). the full
  profiles were run later, on 2026-11-26 (`nfr.md`): NFR-07 met, NFR-01..05 not met on this stack.
- **Proof level of the dead-letter fix (CR-01).** The classification is proven at the real `_handle_message`
  path at unit level, with real asyncpg exception classes (`TooManyConnectionsError`, `CannotConnectNowError`,
  `DeadlockDetectedError`, raw and wrapped like the dialect wraps them) and a recording stand-in for the Kafka
  consumer, plus the **live** lost-trigger test (10.4) that proves the recovery. **No 53300 was injected into the
  running stack**: saturating the shared dev Postgres would disturb every service and the unrelated containers
  on this host. The cap itself was also run against a live broker (a unique topic, DLQ record with the original
  key and `dlq.error_type`, committed offset moved on); a failed offset commit is proven with a stand-in only.
- **Not verified:** the reminder's later firing inside the same trace (10.7); the Schema Registry 408 / 429 / 5xx
  path of the consumer base is unit-tested (including the decode path) but was never exercised against a live
  registry outage; the path after a message exceeds its retry cap (`TransientExhausted` and the recovery routes) is
  covered by unit and live dead-letter tests but not by a live long outage; a Kafka broker outage on its own; and the
  connector after the slot cap is exceeded.
- **Gap-closure review follow-ups** (`03-REVIEW-GAP.md`, numbered separately from the first review). WR-01, WR-02
  and WR-07 are closed by quick 261112-8r6 (the WR-02 remainder stays open: no dedupe of repeated DLQ copies within
  a run and no replayed marker). Still open: WR-03 (the transient retry sleeps on the single poll thread and stalls
  the other partitions); WR-04 (blanket exception families are classified transient); WR-05 (pool settings are
  unbounded, the 5+5 API pool is untested against a burst, 30 s pool_timeout); WR-06 (the 241 of 297 connection
  budget is not a bound); IN-01 to IN-06.
- **Open follow-ups (out of scope for the gap closure, D-14).** WR-01: a reminder `reschedule` signal that
  arrives while the last lead's enqueue activity runs can be dropped (the fix needs `workflow.patched` and a
  replay test). WR-04: the `debezium` role's privileges, the unauthenticated Connect REST API and an
  unrestricted FileConfigProvider (PHI-relevant; local-dev scope). WR-06: a backfill or replay can send
  follow-ups for old visits. IN-02 to IN-06 of the Phase 3 review (notification duplicate code, consumer metric
  cardinality, Compose and RabbitMQ hygiene, metrics servers that record "started" when the bind failed, slot
  invalidation and Grafana scoping). Also open: the ten root-user Dockerfiles, the healthcheck gap and the Kafka
  memory limit above, the Temporal connection constant, the k6 `sustained`, `burst` and `contention` runs after
  Phase 3, and the wording of EVENT-04 in `REQUIREMENTS.md` (a user decision; the file is not edited here).

See [`architecture-dashboard.html`](./architecture-dashboard.html) for the interactive decision record
(alternatives and tradeoffs per decision), [`architecture.html`](./architecture.html) for a standalone
diagram view, and [`erd.md`](./erd.md) for the per-service schemas.

---

## 11. Part B: knowledge service (Phases 4 to 9)

Part B adds a knowledge service to the Part A platform: scoped semantic search over a small synthetic corpus
(clinic policy PDFs) and over records rendered from the Organization and Provider catalogs (clinics,
departments, providers and availability templates). It is a retrieval foundation. The assistant that would
answer patient questions from it (Week 5: LangGraph and an LLM provider) is not built, and nothing in Part B
calls a language model. All data is synthetic and the system is local/dev only. This section describes the
service as built; the measured numbers and every verdict are in [`knowledge-nfr.md`](./knowledge-nfr.md), the
decisions with their alternatives are in [`knowledge-retrieval-decisions.md`](./knowledge-retrieval-decisions.md),
the product requirements and the requirement-to-code table are in `docs/part-b-prd.md`, and the operator steps
are in `docs/knowledge-runbook.md`. Where something is unverified, the limit sits next to the claim it
qualifies, and 11.10 lists them together.

### 11.1 Services

Four Compose services make up Part B. Three of them run the same `knowledge` image with different commands
(API, Temporal worker, Kafka consumer); the embedder is a separate image. None publishes a host port; the
gateway reaches the API at the prefix `/api/knowledge`.

| Part B service | Process | Owns | Talks to |
|---|---|---|---|
| `knowledge` | FastAPI under gunicorn with uvicorn workers, behind the gateway prefix `/api/knowledge`; memory limit 384m; runs the Alembic migrations at start | `knowledge_db` (tables `generations`, `documents`, `chunks`, `dirty_sources`, `processed_events`), the search and status routes | the `embedder` for query vectors, `knowledge_db`; token verification uses Identity's JWKS like every Part A service |
| `knowledge-worker` | Temporal worker (`python -m services.knowledge.worker`) polling the task queue `knowledge-tq`; memory limit 384m; heartbeat-file healthcheck; never runs migrations | the ingestion workflows (corpus, document, catalog), the catalog sync workflow and the two Schedules that start it | Temporal, the `embedder`, the Organization and Provider internal catalog export routes (service tokens), `knowledge_db` |
| `knowledge-consumer` | Kafka consumer (`python -m services.knowledge.consumer`) in group `knowledge-index`; memory limit 192m; metrics on 9100 | the `processed_events` claim and the `dirty_sources` markers for `provider.schedule_changed` | Kafka topic `smarthealth.provider.events`, dead-letter topic `smarthealth.dlq.knowledge-index`, `knowledge_db` |
| `embedder` | uvicorn, one worker; memory limit 768m; `EMBEDDER_THREADS` and `EMBEDDER_BATCH_SIZE` set in Compose (2 and 8); the model is baked into the image at build time and `HF_HUB_OFFLINE` is 1, so it downloads nothing at runtime | the embedding model and `POST /embed` | nothing outbound; called by `knowledge` and `knowledge-worker` |

The API process never imports the LangChain retriever, and no Part B service has a client for the Patient
service: the catalog is read only through guarded `/internal/catalog` export routes (11.3).

### 11.2 Component diagram

```mermaid
flowchart LR
    client["Client (role-scoped token)"] --> gateway["API Gateway"]
    gateway -->|"/api/knowledge"| api["knowledge (API)"]
    api -->|"embed the query"| emb["embedder"]
    api -->|"one scoped SQL statement"| db[("knowledge_db: generations, documents, chunks (pgvector)")]
    worker["knowledge-worker"] -->|"poll task queue knowledge-tq"| temporal["Temporal"]
    worker -->|"embed chunks in batches"| emb
    worker -->|"GET /internal/catalog/*"| org["Organization export routes"]
    worker -->|"GET /internal/catalog/*"| prov["Provider export routes"]
    worker -->|"write a generation, then activate it"| db
    outbox["Provider outbox"] -->|"Debezium (leg unverified)"| topic["smarthealth.provider.events"]
    topic --> consumer["knowledge-consumer (group knowledge-index)"]
    consumer -->|"processed_events claim, then mark"| dirty["dirty_sources (in knowledge_db)"]
    worker -->|"drain: due markers"| dirty
    api -.->|"scraped"| prom["Prometheus"]
    worker -.->|"scraped"| prom
    consumer -.->|"scraped"| prom
    emb -.->|"scraped"| prom
```

The API never talks to Kafka, Temporal or the catalog services. Only the worker reads the catalog, only the
consumer reads the topic, and both write to the same `knowledge_db`. The dashed edges are the four Prometheus
jobs of 11.7.

### 11.3 Ingestion data flow

Ingestion runs as Temporal workflows on `knowledge-tq`, started by the admin CLI
(`python -m services.knowledge.ingest_cli`) and by the sync Schedules of 11.5. The CLI and every scheduled round
share the workflow id `ingest-corpus`, so they never write at the same time.

1. **Corpus.** `data/corpus/manifest.json` lists the synthetic PDFs (generated by a seeded script, never real
   patient material). Each PDF is parsed with page furniture stripped; a page with no text layer fails loudly
   instead of being indexed empty.
2. **Chunking.** Chunks are cut by document type (catalogue, policy, FAQ, bios) within a token budget
   (`BUDGET_CEILING`, 200 tokens) and keep their provenance: document id, ordinal, page and section.
3. **Catalog records.** Clinics, departments, providers and availability templates are read through the guarded
   export routes `/internal/catalog/clinics`, `/internal/catalog/departments`, `/internal/catalog/providers`
   and `/internal/catalog/availability-templates` (Organization and Provider, service tokens) and rendered to
   one text record per entity. No appointment, slot or patient-linked field is embedded (PB-6), and the
   knowledge service has no client for the Patient service.
4. **PHI guard.** Every chunk's text passes the patient-shaped-string detector (`services/knowledge/phi_guard.py`)
   before it is stored; a match refuses the chunk and reports only the kind of pattern, never the value. A bare
   personal name with no digits cannot be caught by a pattern, which is why the renderers also use an allow-list
   of fields. This is a synthetic-data safeguard, not an assessment against a privacy standard.
5. **Embedding.** Chunks go to the `embedder` in batches (`KNOWLEDGE_EMBED_BATCH_SIZE`, at most 32 per call).
   A reply whose model differs from the configured one is rejected.
6. **Generations.** A run writes a new generation in `building` status and activates it in one transaction, so a
   failed or killed run leaves the previous generation visible. Search reads only chunks of an active generation
   (`ACTIVE_JOIN` in 11.6).
7. **Content hash.** A chunk's hash covers its text, `CHUNKER_VERSION`, the embedding model, its audience, its
   clinic and its page, so an unchanged chunk is not embedded again and a model change re-embeds everything.
8. **Retention.** `RETIRED_KEEP` is document 1 and catalog 0: after an activation a document source keeps its most
   recent retired generation and a catalog source keeps none. It is a code rule, not a setting.

### 11.4 Search flow

1. **Request.** `POST /api/knowledge/search` reaches the `knowledge` service through the gateway prefix. The
   gateway does not check the token at the edge; the API verifies the RS256 JWT locally against Identity's JWKS
   like every Part A service. All four roles may call it: role and clinic scope the result set (11.6), they do
   not gate the route.
2. **Bounds.** The query is limited to 500 characters (`KNOWLEDGE_SEARCH_QUERY_MAX_CHARS`), `k` defaults to 5
   (`KNOWLEDGE_SEARCH_K_DEFAULT`) with a maximum of 20 (`KNOWLEDGE_SEARCH_K_MAX`) and the body to 8 KiB
   (`KNOWLEDGE_SEARCH_MAX_BODY_BYTES`). A query longer than the embedding model window answers 422
   (`query_too_long`).
3. **Scope before embedding.** The scope is resolved from the verified token first, so a denied request answers
   403 without an embedder call.
4. **Embedding.** The query is embedded by the `embedder` with one attempt and a short timeout
   (`KNOWLEDGE_SEARCH_EMBED_TIMEOUT_SECONDS`, 2 s). If the embedder or the database cannot answer, the API
   answers 503 (`search unavailable`, `Retry-After`).
5. **One scoped statement.** The audience, clinic and active-generation predicates and the vector ordering run in
   a single SQL statement (11.6). With `KNOWLEDGE_SEARCH_MODE` set to `ann` (the default) the statement uses the
   HNSW index with iterative scans (`hnsw.iterative_scan` and `hnsw.ef_search`, the latter from
   `KNOWLEDGE_HNSW_EF_SEARCH`), both set per transaction and never per session; an ANN answer shorter than `k`
   re-runs as an exact scan in the same transaction. With `exact` the statement runs as an exact scan.
6. **Answer.** The response holds cited text, a score (1 minus the cosine distance), the ordinal and a citation
   (document id, title, page, section), plus an `abstain` flag that is true when nothing was found or the top
   score is below `KNOWLEDGE_ABSTAIN_THRESHOLD`. The flag is advisory. Vectors are never returned.
7. **What is not recorded.** The query text is neither logged nor traced. Logs carry outcome states and counts;
   spans carry `search.k`, `search.role`, `search.result_count`, `search.mode`, `search.fallback` and
   `search.outcome` only.
8. **Status.** `GET /api/knowledge/status` (any authenticated user) reports the database, the `vector`
   extension version and an embedder probe.
9. **LangChain adapter.** `services/knowledge/retriever.py` wraps the same search service as a LangChain
   `BaseRetriever` for the Week 5 assistant (PB-3). It is async only, takes a `Principal` (never a raw token or a
   free-form role), refuses to run when a LangSmith or LangChain tracing variable is set, and `langchain-core`
   is installed only through the `retriever` extra, never in a service image. The API process never imports it.

### 11.5 Event flow and freshness

The index follows the catalog by two paths that end in the same sync workflow: a scheduled backstop and an
event-driven fast path.

- **Schedules.** The worker registers two Temporal Schedules at start (idempotently; an existing Schedule is left
  as it is): `knowledge-catalog-sync-drain` every `KNOWLEDGE_SYNC_DRAIN_INTERVAL_SECONDS` (30 s) and
  `knowledge-catalog-sync-full` every `KNOWLEDGE_SYNC_FULL_INTERVAL_SECONDS` (900 s). Both start
  `CatalogSyncWorkflow` with the overlap policy `SKIP`. The full round re-walks every catalog export and
  backstops events that were lost, produced before the consumer first started, or never emitted.
- **Event path.** The Provider writes a `provider.schedule_changed` outbox row for a template update, a template
  deactivation or a provider deactivation. The row reaches `smarthealth.provider.events` through Debezium. The
  `knowledge-consumer` (group `knowledge-index`) claims the event id in `processed_events` and marks the
  provider in `dirty_sources` in the same transaction; the event carries ids only. After the debounce
  (`KNOWLEDGE_SYNC_DEBOUNCE_SECONDS`, 20 s) or the maximum wait (`KNOWLEDGE_SYNC_MAX_WAIT_SECONDS`, 120 s) the
  next drain round re-reads the catalog through the export routes and clears the markers it handled.
- **Failure handling.** An event the consumer cannot process after its retries goes to the dead-letter topic
  `smarthealth.dlq.knowledge-index`, and `scripts/replay_dlq.py` replays it. Delivery is at-least-once delivery
  with an idempotent effect: a duplicate finds its claim already present and changes nothing.
- **Who consumes what.** `provider.schedule_changed` is consumed by the `knowledge-index` group and not by
  Scheduling; the schedule-change poller of 4e stays paused on the live Temporal server (a user decision).
- **A gap by design.** Template creation emits no event (OD-7-4), so a new template reaches the index only
  through the full Schedule. Effective-date changes are also caught only by the full round.
- **Promises.** The event path promises a searchable change within `EVENT_DELAY_PROMISE_SECONDS` (120 s) of the
  event; the derived worst case is 115 s. A catalog edit no event announces is promised within 960 s (one full
  interval plus one round allowance). Measured on 2026-12-14: the event path took 43.8 s and the overlap case
  13.8 s, both single samples inside 120 s. KNFR-04 is not met on its fixed cadence rule (68 ok full rounds in
  24 h against the required 90 of 96, because the full Schedule had run for about 14 h), and the 960 s path is
  derived, not observed end to end.
- **Unverified leg.** The Debezium leg (Provider outbox to Kafka) is unverified (OD-7-3): FRESH-02 was proven by
  producing the Avro event directly while Debezium was down on the live stack. Phase 7 verification status is
  human_needed.

### 11.6 RBAC and clinic scope

Role and clinic come from the **verified token** (the role claim and the clinic claim), never from the request
body. The only thing a request may add is a requested clinic. The scope is resolved in
`services/knowledge/scope.py` and enforced in the same SQL statement that orders by vector distance: the
audience predicate (`SCOPE_PREDICATE`), the clinic predicate and the active-generation join (`ACTIVE_JOIN`) sit
in the one `SELECT` that carries `ORDER BY embedding <=> query LIMIT k`. A filter applied after the `LIMIT`
would shrink or empty the result, and HNSW also indexes building and retired rows, so the join is not optional.
The table below is held equal to `ROLE_AUDIENCES` in `services/knowledge/scope.py` by a test.

| Role | Audiences visible | Clinic scope |
|---|---|---|
| `patient` | `public` | the token clinic plus network-wide rows; with no clinic claim, public rows of every clinic (OD-2 exception below) |
| `provider` | `public`, `staff` | the token clinic plus network-wide rows; with no clinic claim, network-wide rows only |
| `front_desk` | `public`, `staff` | the token clinic plus network-wide rows; with no clinic claim, network-wide rows only |
| `admin` | `public`, `staff`, `admin` | every clinic when no clinic is requested; a requested clinic gives that clinic plus network-wide rows |

The rules the code applies, in order: a role outside the four is denied; an admin is unrestricted by default; a
non-admin whose clinic claim is present but malformed is denied (a broken claim is never read as "no clinic");
a non-admin with a clinic sees that clinic and network-wide rows, and **a request for another clinic answers
403** (`clinic not in scope`, before any embedding); a non-admin with no claim that requests a clinic is denied.

**OD-2 is an explicit exception** to the requirement wording "none from another clinic": a clinic-unbound
patient sees the public-audience rows of every clinic, because the reviewed golden queries ask as a patient with
no clinic and expect clinic-specific public documents. Staff and admin audience rows never cross clinics for any
non-admin. The decision is recorded in `docs/knowledge-retrieval-decisions.md` (section 6), where the
fail-closed rule for a malformed claim is an owner amendment of 2026-12-12. This is an access-control design of
a synthetic-data system; it has not been assessed against any healthcare privacy or security standard.

### 11.7 Observability

Prometheus scrapes four Part B jobs (`infra/prometheus.yml`): `smarthealth-knowledge` (the API),
`smarthealth-embedder`, `smarthealth-knowledge-worker` (application and Temporal SDK metrics) and
`smarthealth-knowledge-consumer`. The metric names below are exactly as the code defines them.

| Area | Metrics |
|---|---|
| Search | `knowledge_search_stage_seconds` (stages embed, db, total, by outcome), `knowledge_search_requests_total` (by outcome and caller role), `knowledge_search_top_score`, `knowledge_search_empty_total`, `knowledge_search_fallback_total` |
| Ingestion | `knowledge_ingest_stage_seconds`, `knowledge_ingest_documents_total`, `knowledge_ingest_chunks_embedded_total`, `knowledge_ingest_records_failed_total` |
| Sync and freshness | `knowledge_sync_rounds_total`, `knowledge_sync_round_seconds`, `knowledge_sync_dirty_backlog`, `knowledge_sync_dirty_oldest_seconds`, `knowledge_sync_last_success_timestamp_seconds`, `knowledge_sync_cleared_total` |
| Embedder | `embedder_requests_total`, `embedder_embed_seconds`, `embedder_texts_total`, `embedder_truncated_total` |

Metric labels come from fixed sets only (stages, outcomes and the four roles); a label value never comes from a
request. The Grafana dashboard `smarthealth-knowledge-retrieval` ("SmartHealth · Knowledge retrieval") is
provisioned from a file like the Part A dashboards. The owner's check of the rendered dashboard on 2026-12-14
("visible and showing data") is recorded in `08-VERIFICATION.md`.

Traces go to Jaeger over OTLP. One search is the span `knowledge.search` with the child spans
`knowledge.search.embed` and `knowledge.search.db`; the span attributes hold counts, the role and the outcome and
no query text, vector or identifier. The embedder-outage and slow-stage drills (`scripts/knowledge_drill.py`
exists and is unit-tested) were not run against the live stack, so "an operator can diagnose either failure from
the dashboard and traces" is not shown.

### 11.8 Stack additions

Part B adds no new service type to the mandated stack. What it adds, as read from Compose, `pyproject.toml` and
the Dockerfiles:

- **Vector store.** The one Postgres runs `pgvector/pgvector:0.8.7-pg15-trixie` (still major version 15) so
  `knowledge_db` can hold `vector` columns; the extension is created at bootstrap.
- **Python packages.** `pgvector==0.5.1` with `pdfplumber==0.11.11`, `semchunk==4.1.1` and `tokenizers==0.23.3`
  in the `knowledge` extra; `fastembed==0.9.1` in the `embedder` extra; `reportlab==5.1.3` in the `corpus` extra
  (host tooling for the corpus generator, installed by no service image); `langchain-core==1.9.4` only in the
  `retriever` extra, installed by no service image. Each was approved by the owner at a package legitimacy gate.
- **Embedding model.** An ONNX build of `sentence-transformers/all-MiniLM-L6-v2` (384 dimensions), baked into the
  `embedder` image at build time through the Compose build args `MODEL_NAME`, `MODEL_REPO`, `MODEL_REVISION` and
  `MODEL_FILES`. The Dockerfile `ARG` defaults and the `EMBEDDER_MODEL_NAME` default in
  `services/embedder/config.py` are still `BAAI/bge-small-en-v1.5`, the value before plan 04-11, so a reader of
  the code defaults alone would name the wrong model; the shipped model is the one in Compose.
  `KNOWLEDGE_EMBEDDING_MODEL` is set on `knowledge-worker` in Compose, and the API and the consumer use the code
  default, which is the same model.
- **Schema.** The `chunks.embedding` column is `Vector(384)` with an HNSW index and a check constraint on the
  dimension, so a model with another dimension needs a migration and an index rebuild (11.10).

### 11.9 Part B decisions

The nine Part B decisions below are justified with their alternatives, assumptions and tradeoffs in
`docs/knowledge-retrieval-decisions.md`. Some later items in that record (OD-7-2 to OD-7-8 and the Phase 8
list) are pending owner acceptance and are not turned into accepted decisions here.

- **PB-1 pgvector as the vector store.** Vectors live in the existing Postgres in their own database, so there
  is no extra service to run, back up or secure. Tradeoff: HNSW recall under a filter needed tuning, and live
  recall is an open item (11.10).
- **PB-2 Local embedding model.** A small open model is baked into the embedder image, so no text leaves the
  machine and no hosted API is called. Tradeoff: a fixed 384-dimension schema.
- **PB-3 Own retrieval code with a LangChain adapter.** Retrieval is our own SQL and pgvector code, so scope sits
  in the statement; a thin `langchain-core` retriever adapter sits over it for Week 5, which adds LangGraph and
  the LLM provider.
- **PB-4 Temporal over Celery for ingestion and sync.** Ingestion and sync are long, multi-step and must be
  resumable, so they run as Temporal workflows; Celery stays with notifications.
- **PB-5 Separate memory-capped embedder.** The model runs in its own container with a memory limit and thread
  caps so it cannot starve the other services. Tradeoff: one more network hop and a 503 when it is down.
- **PB-6 De-identification and the appointment interpretation.** Appointments are treated as policy and
  vocabulary only; no appointment, slot or patient-linked field is embedded.
- **PB-7 Availability as templates.** Provider availability is embedded as template text, not as slot rows, so
  live availability stays an API call at answer time. Tradeoff: template creation emits no event (OD-7-4).
- **PB-8 SQL-level authorization.** Role visibility and clinic scope are applied in the same SQL statement as the
  vector search, so a result outside the caller's scope is never read.
- **PB-9 Sync-plus-event freshness.** A scheduled catalog sync is the backstop and a `provider.schedule_changed`
  consumer is the fast path; events carry ids and content is re-read from the export routes.

### 11.10 Limitations and unverified items

Each item is also stated beside the claim it qualifies above. None is closed by this document.

- **KNFR-02 is not met on the live index.** hit@3 is 0.6389 against the 0.85 floor, hit@5 0.6944 against 0.9
  and MRR 0.5542 against 0.75, and 17 of the 36 in-scope golden queries abstained (`docs/knowledge-nfr.md`). The
  Phase 6 clean-store scores (0.889, 0.972 and 0.800) are context only and were not re-run. The leading suspect,
  a live ANN overlap of about 0.614, is not proven, so live HNSW recall stays open; exact mode or a REINDEX is an
  owner decision.
- **KNFR-04 is not met** on its fixed cadence rule (68 ok full rounds in 24 h against 90 of 96). The event path
  and the overlap case are single samples inside 120 s, and the 960 s path is derived, not observed. KNFR-01 and
  KNFR-03 were measured as met on one dev laptop with the load generator on the same host.
- **The embedder-outage and slow-stage drills were not run.** The owner answered no-go in plan 08-08.
- **The Debezium leg is unverified** (OD-7-3): the Provider outbox to Kafka was not shown working end to end.
- **Phase 7 verification status is human_needed.** Its UAT items are not all answered, and one search test
  (a deactivated clinic leaving search) is a flaky test carried forward by owner decision.
- **RET-08 passed on one live run.** Its staff assertion depends on live ANN recall, so one pass does not show
  stability. KNW-05 was accepted as no worse than baseline, not as a green suite (the v1.0 end-to-end suite stays
  red at 54 ids because Phase 3 Debezium slots are lost).
- **Rollback and re-embed.** No tool re-activates a retired generation. A failed run rolls back by itself; after
  an activation the way back is a re-ingest (see `docs/knowledge-runbook.md`). A model change re-embeds every
  chunk, search does not filter by model, so during that run some sources hold new vectors and others old ones,
  and the 384-dimension schema would need a migration for another model. No full model-change re-embed has been
  run on the live stack.
- **The full regression (D-15) was not run** in Phase 8 or Phase 9 (OD-9-4, owner direction to skip end-to-end and
  long-running steps). Phase 9 ran only targeted documentation tests, and the traceability table in
  `docs/part-b-prd.md` proves that mapped files exist, not that their tests pass.
- **Synthetic data only.** The corpus and every catalog record are synthetic, the PHI guard is a pattern
  detector with stated limits, and there is no compliance assessment of any kind. Whether a privacy or security
  standard applies to a real deployment is for the control owner to decide.

