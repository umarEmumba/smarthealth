# Requirements: SmartHealth (Part A)

**Defined:** 2026-09-09
**Core Value:** Booking, updating, and completing an appointment is reliable and consistent under load — partial failures never corrupt scheduling state, and every operational data model stays accurate, durable, and queryable.

## v1 Requirements

Requirements for the Part A milestone (core operational platform). Each maps to a roadmap phase.

### Identity & Access (IAM)

- [x] **IAM-01**: User can register and authenticate with a role of patient, provider, front-desk staff, or admin
- [x] **IAM-02**: System enforces role-based access control so each role can only perform its permitted actions (e.g., front-desk manages appointments but cannot access admin-only operations)
- [x] **IAM-03**: User sessions/tokens are issued on login and validated on every protected request
- [x] **IAM-04**: Every mutating profile and operational action is recorded in an audit trail (who, what, when) with no PHI in logs

### Patient & Provider Management (PPL)

- [x] **PPL-01**: Front-desk/admin can register a patient and manage their profile
- [x] **PPL-02**: Admin can register a provider with one or more specialties
- [x] **PPL-03**: Provider (or admin) can configure provider availability windows and working hours
- [x] **PPL-04**: Users can retrieve patient and provider records with consistent, up-to-date state

### Clinic & Department Management (ORG)

- [x] **ORG-01**: Admin can create and manage clinics
- [x] **ORG-02**: Admin can create and manage departments within a clinic
- [x] **ORG-03**: Providers and their schedulable slots are scoped to a clinic/department

### Appointment Scheduling (SCHED)

- [x] **SCHED-01**: Patient/front-desk can book an appointment against an available provider slot
- [x] **SCHED-02**: Booking runs as a durable Temporal workflow (validate eligibility → reserve slot → prevent conflicts → schedule notifications → billing pre-check → confirm); appointment is marked confirmed only after successful processing
- [x] **SCHED-03**: Concurrent booking attempts for the same slot cannot double-book (enforced at the data layer, not only in application code)
- [x] **SCHED-04**: Booking is idempotent — a retried/duplicate booking request does not create a second appointment
- [x] **SCHED-05**: Patient/front-desk can reschedule an appointment, releasing the old slot and reserving the new one atomically
- [x] **SCHED-06**: Patient/front-desk can cancel an appointment, which releases the slot and triggers billing/refund updates
- [x] **SCHED-07**: On a freed slot, the waitlist advances and matches the next appropriate patient
- [x] **SCHED-08**: A partial failure mid-booking leaves no corrupted state (compensation/rollback of forward steps)

### Visit & Service Lifecycle (VISIT)

- [x] **VISIT-01**: Front-desk can record patient check-in for a confirmed appointment
- [x] **VISIT-02**: Provider/front-desk can advance a visit through states (checked-in → in-progress → complete)
- [x] **VISIT-03**: Visit state transitions are idempotent and duplicate-safe
- [x] **VISIT-04**: Completing a visit triggers downstream workflows (billing, follow-up scheduling, analytics) without blocking the transition
- [x] **VISIT-05**: Current visit status is queryable in real time for ops staff

### Billing Pre-Check (BILL)

- [x] **BILL-01**: Booking initiates a billing pre-check that records an eligibility/status result (pending → verified/failed) — modeled internally, no live payment gateway
- [x] **BILL-02**: Cancellation/reschedule updates the associated billing/refund state

### Notifications (NOTIF)

- [x] **NOTIF-01**: Booking, cancellation, and reschedule each trigger a patient notification, delivered asynchronously (never blocking the booking transaction)
- [x] **NOTIF-02**: Appointment reminders are scheduled and delivered ahead of the appointment
- [x] **NOTIF-03**: Visit completion can schedule a follow-up reminder
- [x] **NOTIF-04**: Notification delivery is retried on failure and does not double-send on retry

### Event-Driven Backbone & Background Processing (EVENT)

- [x] **EVENT-01**: Domain events (appointment booked/cancelled/rescheduled, provider schedule change, visit completed, analytics) are published to Kafka with a registered schema
- [x] **EVENT-02**: Events reach Kafka via a transactional outbox so a database commit and its event are never out of sync (no dual-write)
- [x] **EVENT-03**: Event consumers are idempotent and safe against duplicate/at-least-once delivery
- [x] **EVENT-04**: Background tasks (notifications, follow-ups, projections) run on Celery + RabbitMQ, independently from user-facing request flows *(Phase 3 note, user-accepted 2026-11-10: notifications and follow-ups run on Celery + RabbitMQ; analytics projections run on an idempotent Kafka consumer that claims each event in the same transaction as its upsert, because a Celery task cannot share that transaction.)*
- [x] **EVENT-05**: Failed background tasks are retried with a dead-letter path for poison messages

### Analytics (ANLY)

- [x] **ANLY-01**: System reports total patients
- [x] **ANLY-02**: System reports appointments booked over time
- [x] **ANLY-03**: System reports completed visits
- [x] **ANLY-04**: System reports cancellation rate
- [x] **ANLY-05**: System reports average wait time
- [x] **ANLY-06**: Analytics are derived from the event stream (not by polling the transactional database on the hot path)

### Observability & Reliability (OBS)

- [x] **OBS-01**: All services expose Prometheus metrics surfaced in Grafana dashboards for critical flows
- [x] **OBS-02**: Requests and workflows are traced end-to-end with OpenTelemetry, viewable in Jaeger, including trace-context propagation across async boundaries (Kafka, Celery, Temporal)
- [x] **OBS-03**: Structured logs exist for booking, availability sync, billing, notifications, and background workers, enabling failure diagnosis
- [x] **OBS-04**: The full stack runs locally via Docker Compose with health checks

### Architecture & Decision Dashboard (DASH)

- [x] **DASH-01**: A self-contained HTML dashboard presents the system architecture diagram
- [x] **DASH-02**: The dashboard documents each major technology/design decision with alternatives considered and the reasoning for the choice
- [x] **DASH-03**: The dashboard shows the key data and event flows (booking, cancel/reschedule, visit lifecycle, notifications, analytics)
- [x] **DASH-04**: The dashboard includes an anticipated evaluation Q&A section with prepared answers, and is updated at each phase boundary

### Non-Functional Requirements (NFR)

Quantified targets added in Phase 2.1 (mentor review D1) so "reliable and consistent under load" has numbers. They are **targets, not measurements**: the numbers are justified from the demand model below, a runnable k6 test applies them (`loadtest/`, D2), and Phase 3 observability is where they are measured against dashboards and the stack is sized. Single numeric source: `loadtest/nfr.json` (the table below and the k6 thresholds are checked against it by `tests/loadtest/test_nfr_consistency.py`).

- [ ] **NFR-01**: Sustained booking intake: 25 booking requests per second for 600 s (15,000 requests) at the gateway, at least 99 percent answered 202. Justification: about 6x the 4.2 requests per second average of the peak window in the demand model, and 15,000 requests is one third of a 50,000-request day inside ten minutes
- [ ] **NFR-02**: Peak-window burst: 100 booking requests per second for 60 s (6,000 requests), 5xx rate below 1 percent. Justification: an opening-time spike of 24x the peak average; the booking path must shed or queue, never corrupt state
- [ ] **NFR-03**: Booking accept latency under NFR-01 load: `POST /api/appointments` p95 <= 300 ms and p99 <= 800 ms. Justification: the 202 only covers validation plus one database commit; the saga runs after it, so the caller-visible path stays short
- [ ] **NFR-04**: Read latency under NFR-01 load: `GET /api/appointments/{id}` and `GET /api/slots` p95 <= 200 ms and p99 <= 500 ms. Justification: single-row and indexed-range reads; clients poll the first one while a booking confirms
- [ ] **NFR-05**: Saga completion under NFR-01 load: 202 to a terminal status p95 <= 5 s and p99 <= 15 s; every accepted booking is terminal within 15 minutes even across a worker restart. Justification: the saga is five short activities (the worst case is bounded by their timeouts) and workflows are durable, so a restart delays but does not lose a booking
- [ ] **NFR-06**: Availability: booking API 99.9 percent per month (at most 43.8 minutes of downtime); a Temporal outage still accepts bookings and recovers them within 5 minutes of recovery; a Billing outage compensates cleanly with no stuck state. Justification: acceptance depends only on the gateway, Scheduling and Postgres, and the pending-booking starter (a Temporal Schedule) recovers accepted work after an outage
- [x] **NFR-07**: Correctness under contention: 200 concurrent requests for one slot produce exactly one active appointment, and no duplicate side effect under retry. Justification: arbitrated in PostgreSQL (partial unique index plus exclusion constraints) and by `Idempotency-Key`, so it holds at any request rate
- [ ] **NFR-08**: Durability: RPO 0 for an accepted appointment (committed to PostgreSQL before the 202 is sent), RTO at most 15 minutes. Justification: a 202 is only returned after the commit; 15 minutes bounds the saga, reaper and starter windows

**Known gaps carried forward from v1.0.** Only NFR-07 is met. NFR-01..NFR-06 and NFR-08 are carried forward as known gaps of v1.0: NFR-01..NFR-05 were measured with k6 on 2026-11-26 (NFR-01, NFR-03, NFR-04 and NFR-05 re-measured on 2026-12-02) and are not met, NFR-06 and the RTO half of NFR-08 are not measured, and the stack was not sized. Phase 3.1 was inserted into the roadmap to close them but was not executed. Per-NFR status: the traceability table below and `docs/nfr.md`.

**Demand model.** The project constraint is "tens of thousands of appointment requests, concurrent provider schedule updates, peak booking windows, and multi-clinic operations". Taking 50,000 booking requests per day with 60 percent of them inside a 2-hour peak gives 30,000 / 7,200 s, about 4.2 requests per second. A 5x peak minute is about 21 per second, rounded up to 25 for margin (NFR-01). An opening-time spike of 100 requests per second for one minute (NFR-02) covers a clinic network releasing a day's slots at once. Reads are bounded the same way because every booking is followed by status polls.

Machine-readable targets (must equal `loadtest/nfr.json`; keep in sync, a test fails otherwise):

| key | value | unit |
|-----|-------|------|
| sustained_rps | 25 | requests per second |
| sustained_seconds | 600 | seconds |
| burst_rps | 100 | requests per second |
| burst_seconds | 60 | seconds |
| contention_requests | 200 | concurrent requests |
| book_p95_ms | 300 | milliseconds |
| book_p99_ms | 800 | milliseconds |
| read_p95_ms | 200 | milliseconds |
| read_p99_ms | 500 | milliseconds |
| confirm_p95_s | 5 | seconds |
| confirm_p99_s | 15 | seconds |
| error_rate_max | 0.01 | ratio |
| availability_pct | 99.9 | percent per month |

## v2 Requirements

Deferred within Part A — add once the P1 flows are solid.

### Scheduling Enhancements

- **SCHEDX-01**: Capacity-aware scheduling — reserved urgent/same-day slot blocks on provider schedules
- **SCHEDX-02**: Intelligent overbooking driven by a simple statistical no-show heuristic (no ML/LLM), using historical analytics data

## Out of Scope

Explicitly excluded to prevent scope creep.

| Feature | Reason |
|---------|--------|
| GenAI assistant, RAG, embeddings/vector search, AI evals (Part B) | Deferred to the next milestone; Part A must be solid first. Design data/event model so Part B can layer on later. |
| Live payment gateway (Stripe/etc.) integration | Adds PCI scope + vendor dependency irrelevant to Part A's reliability/architecture goals; billing is modeled as internal state only. |
| Full HIPAA compliance certification | Learning build — security fundamentals (AuthN/AuthZ, audit trail, no PHI in logs) are in scope; formal certification is not. |
| Clinical documentation / e-prescribing / lab orders | This is an operations platform, not an EHR clinical module. |
| Telemedicine video/streaming infrastructure | No requirement for live video; telemedicine is modeled only as a visit type. |
| External calendar federation (Google/Outlook OAuth sync) | "Calendar synchronization" means internal provider-availability sync, not third-party integration. |
| Patient-facing mobile/native app UI | Part A is graded on backend architecture; clean APIs + the eval dashboard suffice. |

## Traceability

| Requirement | Phase | Status |
|-------------|-------|--------|
| IAM-01 | Phase 1 | Complete |
| IAM-02 | Phase 1 | Complete |
| IAM-03 | Phase 1 | Complete |
| IAM-04 | Phase 1 | Complete |
| PPL-01 | Phase 1 | Complete |
| PPL-02 | Phase 1 | Complete |
| PPL-03 | Phase 1 | Complete |
| PPL-04 | Phase 1 | Complete |
| ORG-01 | Phase 1 | Complete |
| ORG-02 | Phase 1 | Complete |
| ORG-03 | Phase 1 | Complete |
| OBS-04 | Phase 1 | Complete |
| DASH-01 | Phase 1 | Complete |
| DASH-02 | Phase 1 | Complete |
| SCHED-01 | Phase 2 | Complete |
| SCHED-02 | Phase 2 | Complete |
| SCHED-03 | Phase 2 | Complete |
| SCHED-04 | Phase 2 | Complete |
| SCHED-05 | Phase 2 | Complete |
| SCHED-06 | Phase 2 | Complete |
| SCHED-07 | Phase 2 | Complete |
| SCHED-08 | Phase 2 | Complete |
| VISIT-01 | Phase 2 | Complete |
| VISIT-02 | Phase 2 | Complete |
| VISIT-03 | Phase 2 | Complete |
| VISIT-04 | Phase 2 | Complete |
| VISIT-05 | Phase 2 | Complete |
| BILL-01 | Phase 2 | Complete |
| BILL-02 | Phase 2 | Complete |
| EVENT-01 | Phase 3 | Complete |
| EVENT-02 | Phase 3 | Complete |
| EVENT-03 | Phase 3 | Complete |
| EVENT-04 | Phase 3 | Complete |
| EVENT-05 | Phase 3 | Complete |
| NOTIF-01 | Phase 3 | Complete |
| NOTIF-02 | Phase 3 | Complete |
| NOTIF-03 | Phase 3 | Complete |
| NOTIF-04 | Phase 3 | Complete |
| ANLY-01 | Phase 3 | Complete |
| ANLY-02 | Phase 3 | Complete |
| ANLY-03 | Phase 3 | Complete |
| ANLY-04 | Phase 3 | Complete |
| ANLY-05 | Phase 3 | Complete |
| ANLY-06 | Phase 3 | Complete |
| OBS-01 | Phase 3 | Complete |
| OBS-02 | Phase 3 | Complete |
| OBS-03 | Phase 3 | Complete |
| DASH-03 | Phase 3 | Complete |
| DASH-04 | Phase 3 | Complete |
| NFR-01 | Phase 2.1 | Re-measured 2026-12-02 on a quiet host: still not met; at 25 req/s x 600 s, 99.98 percent of bookings answered 202, but 203 iterations were dropped, so the full rate was not applied (measured 2026-11-26: not met, 91.2 percent accepted, 1,444 dropped) |
| NFR-02 | Phase 2.1 | Measured 2026-11-26: not met (69.3 percent not accepted); not re-run on 2026-12-02 (it would fail on saga throughput and the backlog would confound it) |
| NFR-03 | Phase 2.1 | Re-measured 2026-12-02: not met; accept p95 810 ms / p99 1.63 s vs 300 / 800 ms (measured 2026-11-26: not met, p95 10.79 s) |
| NFR-04 | Phase 2.1 | Re-measured 2026-12-02: not met; appointment read p95 449 ms / p99 735 ms, slot list p95 345 ms / p99 642 ms vs 200 / 500 ms (measured 2026-11-26: not met, appointment read p95 4.97 s, slot list p95 6.06 s) |
| NFR-05 | Phase 2.1 | Re-measured 2026-12-02: not met; `booking_confirm_seconds` p95 capped at 30 s (the poll limit) vs 5 s, with 1,444 confirm timeouts; saga completion is the bottleneck (about 6,400 appointments still pending after the run, older leftovers included, draining about 10/s against 25/s arrival); the single-worker explanation is a hypothesis, not proven (measured 2026-11-26: not met, 1,201 confirm timeouts) |
| NFR-06 | Phase 2.1 | Targets defined; availability not measured |
| NFR-07 | Phase 2.1 | Complete (measured 2026-11-26, met; not re-run on 2026-12-02) |
| NFR-08 | Phase 2.1 | Targets defined; RPO 0 by design; RTO not measured |

**Coverage:**

- v1 requirements: 49 total
- Mapped to phases: 49/49
- Unmapped: 0
- NFR-01..NFR-08 (8 non-functional requirements) are counted separately from the 49 functional v1 requirements; they are targets delivered in Phase 2.1, measured with k6 on 2026-11-26 and partly re-measured (the sustained profile only) on 2026-12-02; only NFR-07 is met, and NFR-06 and the RTO half of NFR-08 are not measured

**v2 (deferred, not mapped to Part A phases):** SCHEDX-01, SCHEDX-02

---
*Requirements defined: 2026-09-09*
*Last updated: 2026-09-09 after roadmap creation — 49/49 v1 requirements mapped across Phase 1 (14), Phase 2 (15), Phase 3 (20); corrected v1 total from stale count of 45 to actual 49 (v2 items SCHEDX-01/02 counted separately, not in v1 total)*
