---
phase: 02-scheduling-service-workflow
verified: 2026-11-27T10:15:00Z
status: passed
score: 6/6 roadmap success criteria verified; 15/15 requirements satisfied (0 orphaned)
covered_files:
  - ".planning/phases/02-scheduling-service-workflow/02-01-PLAN.md"
  - ".planning/phases/02-scheduling-service-workflow/02-01-SUMMARY.md"
  - ".planning/phases/02-scheduling-service-workflow/02-02-PLAN.md"
  - ".planning/phases/02-scheduling-service-workflow/02-02-SUMMARY.md"
  - ".planning/phases/02-scheduling-service-workflow/02-03-PLAN.md"
  - ".planning/phases/02-scheduling-service-workflow/02-03-SUMMARY.md"
  - ".planning/phases/02-scheduling-service-workflow/02-04-PLAN.md"
  - ".planning/phases/02-scheduling-service-workflow/02-04-SUMMARY.md"
  - ".planning/phases/02-scheduling-service-workflow/02-05-PLAN.md"
  - ".planning/phases/02-scheduling-service-workflow/02-05-SUMMARY.md"
  - ".planning/phases/02-scheduling-service-workflow/02-06-PLAN.md"
  - ".planning/phases/02-scheduling-service-workflow/02-06-SUMMARY.md"
  - ".planning/phases/02-scheduling-service-workflow/02-07-PLAN.md"
  - ".planning/phases/02-scheduling-service-workflow/02-07-SUMMARY.md"
  - ".planning/phases/02-scheduling-service-workflow/02-08-PLAN.md"
  - ".planning/phases/02-scheduling-service-workflow/02-08-SUMMARY.md"
  - ".planning/phases/02-scheduling-service-workflow/02-09-PLAN.md"
  - ".planning/phases/02-scheduling-service-workflow/02-09-SUMMARY.md"
  - ".planning/phases/02-scheduling-service-workflow/02-10-PLAN.md"
  - ".planning/phases/02-scheduling-service-workflow/02-10-SUMMARY.md"
  - ".planning/phases/02-scheduling-service-workflow/02-11-PLAN.md"
  - ".planning/phases/02-scheduling-service-workflow/02-11-SUMMARY.md"
  - ".planning/phases/02-scheduling-service-workflow/02-12-PLAN.md"
  - ".planning/phases/02-scheduling-service-workflow/02-12-SUMMARY.md"
  - "services/billing/domain/rules.py"
  - "services/billing/domain/states.py"
  - "services/scheduling/activities/booking.py"
  - "services/scheduling/api/appointments.py"
  - "services/scheduling/repository/appointment_repo.py"
  - "services/scheduling/repository/models.py"
  - "services/scheduling/workflows/booking.py"
  - "services/scheduling/workflows/cancel.py"
  - "services/scheduling/workflows/reschedule.py"
  - "services/scheduling/workflows/waitlist_advance.py"
  - "services/visit/api/visits.py"
  - "services/visit/workflows/visit_completed.py"
covered_digest: "v2:sha256:9df083c8b9dd3231ccbdd8092ca70b57189dd57cacf003358d41d12c9035a199"
behavior_unverified: 0
overrides_applied: 0
re_verification: false
---

# Phase 2: Scheduling + Service Workflow Verification Report

**Phase Goal:** Booking, rescheduling, cancelling, and completing a visit are reliable and consistent under concurrent load. Every multi-step transition is Temporal-orchestrated, double-booking is impossible at the data layer, retries never duplicate effects, partial failures compensate cleanly with no corrupted state, and the dashboard is extended with workflow/state diagrams and the "why Temporal" rationale.
**Verified:** 2026-11-27 (against the code at HEAD `b6023f6`; no service, library or test code has changed since 2026-11-12 except two load-test doc/test files)
**Status:** passed (with non-blocking warnings, see below)
**Re-verification:** No. This is the first verification report for Phase 2 (the phase was executed 2026-10-13, closed out 2026-11-10 without a verifier pass).

## How the code differs from what Phase 2 originally shipped (supersessions)

The Phase 2 text is verified against the CURRENT code. Where later work changed Phase 2 behaviour on purpose, the later phase is cited and the truth is judged against the new behaviour:

| Phase 2 behaviour | Now | Superseded by |
|---|---|---|
| Saga order validate, reserve, notify, billing, confirm (SC1 / SCHED-02 wording) | validate, reserve, billing, **confirm, then** best-effort notification intent. The pre-change order replays behind `workflow.patched(NOTIFY_AFTER_CONFIRM_PATCH_ID)` | Phase 2.1, plan 02.1-07 (S7); `services/scheduling/workflows/booking.py:6-24` |
| Appointment states: pending / confirmed / cancelled / failed | adds `checked_in`, `completed`, `no_show`; the active-slot unique index and patient-overlap EXCLUDE were widened to cover them | Phase 2.1, plan 02.1-01 (M1); `services/scheduling/domain/enums.py`, migration `scheduling_0004` |
| Check-in of any confirmed appointment | Visit asks Scheduling first; Scheduling enforces a check-in window on the DB clock and arbitrates the cancel race | Phase 2.1, plan 02.1-06; `appointment_repo.check_in_appointment` |
| Visit completion started `VisitCompletedWorkflow` from the API (commit then start) plus a sweeper Schedule | the transition commits a `visit.completed` outbox row; the Kafka visit-downstream consumer starts the workflow; the sweeper Schedule is deleted at worker start and the sweeper workflow is a no-op tombstone | Phase 3, plans 03-09 and 03-12; `services/visit/workflows/sweeper.py`, `services/visit/schedules.py:93-107` |
| Completion fan-out: billing, follow-up, analytics | adds a fourth branch completing the appointment in Scheduling, and open-ended billing retry, both behind `workflow.patched` | Phase 2.1, plans 02.1-09 and 02.1-10; `services/visit/workflows/visit_completed.py` |
| Notification, follow-up and analytics activities | still intent stubs (log + audit); real delivery is event-driven (Kafka consumers, Celery) | Phase 3; stated in `docs/architecture-dashboard.html` "Interim mechanisms after Phase 3" |
| Appointment state changes | now also emit transactional-outbox events (`appointment.booked`, `.cancelled`, `.rescheduled`, `.checked_in`, ...) in the same transaction | Phase 3, plan 03-07; `appointment_repo.emit_appointment_event` |

None of these weakens a Phase 2 success criterion; each is a documented, replay-tested change.

## Goal Achievement

### Roadmap Success Criteria

| # | Success criterion | Status | Evidence |
|---|---|---|---|
| 1 | A patient/front-desk user can book against an available slot; the appointment is `confirmed` only after the full Temporal saga completes | VERIFIED (order changed by 2.1 S7) | `POST /api/appointments` (`services/scheduling/api/appointments.py:246`) accepts `pending` in one local transaction (`appointment_repo.accept_booking`) and returns 202; `BookingWorkflow` (`workflows/booking.py:119-139`) runs validate, reserve_slot, billing_precheck, then `confirm`, then notify. The only writer of `status='confirmed'` from `pending` is `appointment_repo.confirm_booking` (`appointment_repo.py:183-257`, called only from the `confirm` activity), so there is no path to `confirmed` that skips the saga. Roles: `BOOKING_ROLES` (patient self only, front-desk, admin). Tests: `tests/scheduling/test_booking_api.py::test_tracer_front_desk_booking_is_confirmed_by_the_saga`, `::test_patient_books_for_themselves`; `tests/workflows/test_booking_workflow.py::test_happy_path_runs_d09_order_and_confirms`; e2e `test_phase2_flows.py::test_booking_confirmed_via_gateway`. "Prevent conflicts" is the reserve step's DB guards (conditional hold, `uq_appointments_active_slot`, `ex_appointments_patient_no_overlap`). |
| 2 | Under concurrent load, parallel attempts at one slot never yield more than one confirmed appointment, enforced by a Postgres constraint | VERIFIED | `uq_appointments_active_slot`: partial UNIQUE (slot_id) over `AppointmentStatus.ACTIVE` (`repository/models.py:60-66,180-186`, migration `scheduling_0004`), plus `ex_provider_slots_no_overlap` GiST EXCLUDE on `provider_slots` (migration `scheduling_0001:69-74`). Tests: `tests/scheduling/test_concurrent_booking.py::test_fifty_parallel_accepts_produce_exactly_one_active_appointment` (50 real parallel commits, plus a raw-INSERT variant that bypasses application code), the HTTP tier (20 parallel via gateway with the saga running), `tests/scheduling/test_appointment_constraints.py`, `tests/scheduling/test_idempotency.py::test_forty_parallel_duplicates_create_one_appointment`. Load evidence: `docs/nfr.md` row NFR-07, measured 2026-11-26: 200 concurrent requests for one slot gave exactly one active appointment, 199 x 409, retry returned the same appointment. |
| 3 | Duplicate booking requests (same idempotency key) never create a second appointment; visit transitions are safely repeatable | VERIFIED | Layered idempotency: `Idempotency-Key` header required (400 otherwise), `idempotency_keys` PK `(caller, key)` with SHA-256 body hash (same key + different body is 422), replay returns the original appointment (`appointments.py:285-300,360-367`); workflow id `booking-{appointment_id}` with reject-duplicate. Visit: `transition_visit` is a conditional UPDATE plus history row with `uq_visit_history_visit_to`; current or passed target is a 200 no-op with no history or audit (`services/visit/repository/visit_repo.py:119`, `api/visits.py:_transition`). Tests: `test_booking_api.py::test_same_key_same_body_replays_the_same_appointment`, `::test_same_key_with_a_different_body_is_422`; `tests/visit/test_transitions.py::test_repeats_and_passed_targets_are_noops`, `::test_concurrent_starts_change_state_once`, `::test_concurrent_completes_change_state_once`, `::test_skipping_in_progress_is_409`; `tests/visit/test_check_in.py::test_repeat_check_in_returns_the_existing_visit`, `::test_concurrent_check_ins_create_one_visit`. |
| 4 | Reschedule (old slot released, new reserved atomically) and cancel (slot released, billing/refund updated); a freed slot advances the waitlist | VERIFIED | Reschedule: hold new slot, then `swap_slot` is ONE transaction (new slot booked, appointment repointed, old slot available, `rescheduled` history row, outbox event) (`appointment_repo.py:501-622`), never cancel-then-rebook. Cancel: `confirmed` to `cancelled` and slot `booked` to `available` in one transaction (`appointment_repo.py:425-498`), then billing `refund_pending`/`refunded` or `no_refund` by the cutoff decided in the API (`appointments.py:590-650`), then `WaitlistAdvanceWorkflow` child (`workflows/cancel.py`, `workflows/reschedule.py`). Waitlist claim is `FOR UPDATE SKIP LOCKED` FIFO (`waitlist_repo.py:127`), books through the normal `BookingWorkflow` as a child. `pending` is refused 409 "booking in progress"; after check-in, cancel and reschedule are 409 (`_refuse_unchangeable`, `appointments.py:566-574`, the 2.1 M1 change). Tests: `tests/scheduling/test_cancel.py`, `test_reschedule.py`, `tests/workflows/test_change_workflows.py::test_cancel_runs_cancel_then_billing_then_notify`, `::test_swap_rejected_releases_the_new_hold_and_records`, `tests/workflows/test_waitlist_workflow.py`, `tests/scheduling/test_waitlist.py`, `test_waitlist_concurrency.py`, `tests/billing/test_transitions.py::test_cancel_before_cutoff_goes_refund_pending_then_refunded`, `::test_cancel_inside_cutoff_is_no_refund`; e2e `test_cancel_frees_slot_and_waitlist_advances`, `test_reschedule_moves_the_booking_and_keeps_billing_verified`. |
| 5 | A deliberately failed booking leaves no corrupted state; compensation runs as forward transactions with full audit history, never a hard delete or silent rollback | VERIFIED | Saga registers each compensation BEFORE its forward step and runs them in reverse (`void_billing`, `release_slot`), then `mark_failed` records a machine-readable reason (`workflows/booking.py:121-178`). Forward transitions only: grep of `services/scheduling`, `services/visit`, `services/billing` finds no `DELETE FROM` on appointments, slots, billing or visits (the only `.delete()` is the retired Temporal Schedule in `visit/schedules.py:100`). Compensations skip committed appointments (`AppointmentStatus.COMMITTED`) so they can never undo a real booking; post-commit audit failure cannot flip the outcome (`_audit_best_effort`). Billing failure is deterministic via the coverage-reference prefix rule (`billing/domain/rules.py`). Tests: `tests/workflows/test_booking_compensation.py::test_deliberately_rejected_booking_compensates_to_a_clean_audited_state`, `::test_compensated_slot_is_re_offered_and_books`, `::test_compensations_rerun_after_the_saga_change_nothing`, `::test_unreachable_billing_exhausts_bounded_retries_then_compensates`; `tests/workflows/test_booking_workflow.py::test_billing_rejection_compensates_in_reverse_order`, `::test_lost_hold_at_confirm_voids_then_releases`, `::test_a_failing_compensation_is_logged_and_the_rest_still_run`; `tests/workflows/test_post_commit_safety.py`; e2e `test_forced_billing_failure_compensates`, `test_worker_crash.py::test_worker_killed_mid_activity_does_not_lose_the_booking`. Replay safety: `tests/workflows/test_replay.py`, `test_replay_booking_patches.py` (recorded histories under `tests/workflows/histories/`). |
| 6 | Front-desk can check in a confirmed appointment and advance it through visit states, queryable by ops staff; completing a visit triggers downstream billing/follow-up/analytics without blocking; dashboard shows workflow diagrams and Temporal rationale | VERIFIED (visual rendering rests on a recorded human check) | Check-in: `POST /api/visits` (`visit/api/visits.py:194`) calls Scheduling's internal check-in first, then inserts the visit with `ON CONFLICT (appointment_id) DO NOTHING`. Advance: `/start` and `/complete` with provider-ownership scoping (identical 404 for another provider's visit). Ops query: `GET /api/visits` clinic-scoped, status/provider/date filters, newest first (`visits.py:253`); polling, as specified. Non-blocking completion: the `complete` transition commits with a `visit.completed` outbox row and returns 200 with no Temporal call; `VisitCompletedWorkflow` runs billing finalize, follow-up intent, analytics intent and complete-appointment as independent `asyncio.gather` branches, each catching its own `ActivityError` (`workflows/visit_completed.py`). Tests: `tests/visit/*`, `tests/workflows/test_visit_completed.py`, `tests/workflows/test_visit_billing_retry.py`, `tests/visit/test_visit_consumer.py`, `tests/visit/test_outbox.py`; e2e `test_visit_lifecycle_finalizes_billing`. Dashboard: `docs/architecture-dashboard.html` contains the booking saga flow (line 840), appointment and visit state-machine SVGs (lines 940, 977) and the "Why Temporal, not Celery, for the saga" decision card (line 542); `tests/docs/test_dashboard.py` and `tests/docs/test_requirement_traceability.py` pass (60 passed). The 02-12 human visual check was recorded as done by the user on 2026-11-10 (`02-CLOSEOUT-RUN.md`, "Human checks"). The page has since been re-versioned (v4) by Phase 3 and I could not re-view it visually; see Warnings. |

**Score:** 6/6 truths verified. No truth is behavior-dependent without a behavioral test: the cancellation/ordering/compensation invariants are covered by workflow tests, replay tests and a live worker-crash e2e.

### Required Artifacts (spot-verified at all levels)

| Artifact | Provides | Status |
|---|---|---|
| `services/scheduling/workflows/{booking,cancel,reschedule,waitlist_advance}.py` | Saga, cancel, reschedule, waitlist workflows | VERIFIED: substantive, registered in `worker.py`, patched changes replay-tested |
| `services/scheduling/activities/booking.py` | Eight idempotent saga activities incl. compensations | VERIFIED: wired by `SchedulingActivities.all()`, real DB and Billing calls (Level 4: data flows, `internal_request` to Billing, SQL on `appointments`/`provider_slots`) |
| `services/scheduling/repository/{models,appointment_repo,slot_repo,waitlist_repo,idempotency_repo}.py` | Constraints and conditional transitions | VERIFIED |
| `services/scheduling/migrations/versions/scheduling_000{1..4}` | GiST slot exclusion, partial unique index, patient-overlap EXCLUDE, waitlist | VERIFIED |
| `services/billing/{domain,api,repository}` | Deterministic pre-check, state machine, internal routes | VERIFIED: wired through gateway `/api/billing` and internal routes |
| `services/visit/{api,repository,workflows,activities}` | Check-in, transitions, list, completion workflow | VERIFIED |
| `docs/architecture-dashboard.html` | Workflow diagrams, state machines, why-Temporal | VERIFIED (static checks) |

### Key Link Verification

| From | To | Via | Status |
|---|---|---|---|
| Booking API | `BookingWorkflow` | `start_once(BOOKING_WORKFLOW, id=booking-{id})`; start failure defers to the pending-starter Schedule | WIRED (`appointments.py:218-243`; `test_temporal_unreachable_still_accepts_and_defers_the_start`) |
| `billing_precheck` activity | Billing `/internal/billing/prechecks` | `internal_request` with `Idempotency-Key = {workflow_id}:billing_precheck` | WIRED |
| Cancel / reschedule API | Cancel / Reschedule workflows | `_start_change`, id `cancel-{id}-{version}` | WIRED; 503 when Temporal is unreachable |
| Cancel / reschedule workflows | `WaitlistAdvanceWorkflow` | ABANDON child behind `WAITLIST_PATCH_ID` | WIRED, replay-proven |
| Visit check-in | Scheduling internal check-in | `check_in_appointment` over an aud=scheduling service token | WIRED (`tests/visit/test_check_in_scheduling_state.py`) |
| Visit complete | Downstream workflow | outbox `visit.completed`, Kafka consumer, `visit-completed-{id}` | WIRED (Phase 3; supersedes API-side start) |
| Gateway | scheduling / billing / visit | `services/gateway/routing.py:36-40` | WIRED |
| Hold reaper / pending starter / reconcilers | Temporal Schedules | `services/scheduling/schedules.py`, `services/visit/schedules.py` | WIRED; all four Schedules unpaused on the live server |

### Data-Flow Trace (Level 4)

Every rendered or returned value in the scoped APIs comes from a SQL read on the owning service's database (appointments, history, slots, visits, billing records); none is a static literal or hollow prop. No stub or HOLLOW finding.

### Behavioral Spot-Checks and Test Runs

| Check | Command | Result | Status |
|---|---|---|---|
| Scoped suite | `.venv/bin/python -m pytest tests/scheduling tests/visit tests/billing tests/workflows -q -m "not e2e"` | 721 collected; **704 passed, 11 skipped, 6 failed** (18 min). See triage. | PASS after triage |
| Re-run of the 6 failures | `pytest tests/scheduling/test_schedule_change.py tests/visit/test_backfill.py -q -m "not e2e"` (twice) and `tests/visit/test_backfill.py` alone | first combined re-run (concurrent foreign pytest still active): 3 schedule-change tests failed again; after that process ended, the combined re-run passed every schedule-change test (30 passed, 1 backfill test failed with the SIGTRAP flake); `test_backfill.py` alone: 10 passed | PASS (flaky, see below) |
| Docs gates | `pytest tests/docs/test_requirement_traceability.py tests/docs/test_dashboard.py -q` | 60 passed | PASS |
| Phase 2 e2e on the live stack | Not re-run by me (would mutate the shared live stack). Recorded evidence: `closeout-logs/03-e2e.log` 2026-11-10 (9 passed); Phase 3 post-change run `.planning/phases/03-event-driven-system-observability/closeout-logs/gap-e2e.txt` 2026-11-12: 97 passed incl. all five `test_phase2_flows.py` tests; full non-e2e after Phase 3 `gap-non-e2e.txt`: 2049 passed, 0 failed | Service code is unchanged since 2026-11-12 | PASS (recorded) |

**Triage of the 6 failures in my run (none reproduces deterministically; none is a Phase 2 defect):**
- 4 x `tests/scheduling/test_schedule_change.py` (`test_tracer_template_deactivation_withdraws_slots`, `test_a_lost_acknowledgement_is_recovered_on_the_next_poll_after_the_workflow_closed`, `test_a_lost_acknowledgement_attaches_to_the_still_running_workflow`, `test_one_event_whose_start_fails_does_not_stop_the_others_and_stays_pending`). These tests poll Provider's GLOBAL schedule-change feed on the shared live stack. While I ran them other pytest processes were running against the same stack (I observed `pytest tests/scheduling/test_schedule_change.py` PID 35259 and a `tests/workflows ... tests/docs` run PID 37993 that I did not start), and failures were "processed 1 vs 0" / "withdrawn 0 vs 6" / "pending list empty", i.e. another poller consumed or acked the events. After that process ended every test in that file passed; a single failing test passed alone in 4 s. This is a test-isolation weakness (shared global feed), not a code defect. Phase 2.1 scope (M2), not a Phase 2 requirement.
- 2 x `tests/visit/test_backfill.py` (Phase 3 backfill script, plan 03-22): the test's subprocess exited with return code -5 (SIGTRAP) on macOS; passed 10/10 on isolated re-run. Phase 3 scope.

I did not obtain a single uninterrupted 721/721 run because the live stack was shared with concurrent test runs. The failing tests are outside the Phase 2 requirement set, passed when isolated, and the Phase 3 post-change full non-e2e run was 2049 passed / 0 failed.

### Probe Execution

No `probe-*.sh` scripts are declared by the Phase 2 plans. SKIPPED.

### Requirements Coverage

| Req | Description | Status | Evidence |
|---|---|---|---|
| SCHED-01 | Book against an available slot | SATISFIED | Slots API (`services/scheduling/api/slots.py`, DST-safe 28-day on-demand generation, `tests/scheduling/test_slot_generation.py`, `test_slots_api.py`), booking API, e2e booking test. |
| SCHED-02 | Durable Temporal booking workflow; confirmed only after processing | SATISFIED (order of notification changed, 2.1 S7) | `BookingWorkflow`; `confirm_booking` is the only pending-to-confirmed writer; `test_booking_workflow.py`, `test_trace.py`. |
| SCHED-03 | No double-booking, enforced in the data layer | SATISFIED | `uq_appointments_active_slot`, `ex_appointments_patient_no_overlap`, `ex_provider_slots_no_overlap`; 50-way and 20-way tests; NFR-07 200-way measured 2026-11-26. |
| SCHED-04 | Idempotent booking | SATISFIED | `idempotency_keys` PK + body hash; deterministic workflow ids; `test_idempotency.py`, `test_booking_api.py`. |
| SCHED-05 | Reschedule, old slot released and new reserved atomically | SATISFIED | `swap_slot` single transaction; 2.1 adds refusal after check-in; `test_reschedule.py`, `test_change_workflows.py`, e2e. |
| SCHED-06 | Cancel releases slot and updates billing/refund | SATISFIED | `cancel_appointment` + `billing_cancel` (refund_pending/refunded or no_refund by cutoff, staff waiver); `test_cancel.py`, `tests/billing/test_transitions.py`. |
| SCHED-07 | Waitlist advances on a freed slot | SATISFIED | `WaitlistAdvanceWorkflow`, SKIP LOCKED claim, child booking saga, bounded attempts (max 5), put-back on lost race; also re-offers a slot freed by a failed booking (2.1 S5). Limit documented: no priority, only cancel/reschedule/failed-booking free a slot into an advance. |
| SCHED-08 | Partial failure leaves no corrupted state | SATISFIED | Reverse-order forward compensation; hold reaper and pending-starter Schedules (still active, `paused=False` on the live server); reconciler; worker-crash e2e. |
| VISIT-01 | Front-desk records check-in for a confirmed appointment | SATISFIED (window added by 2.1) | `POST /api/visits`; `tests/visit/test_check_in.py`, `test_check_in_scheduling_state.py`. |
| VISIT-02 | Advance visit checked_in, in_progress, completed | SATISFIED | `/start`, `/complete`; strict forward order, skip is 409; provider ownership; `tests/visit/test_transitions.py`. |
| VISIT-03 | Idempotent, duplicate-safe transitions | SATISFIED | Conditional UPDATE + `uq_visit_history_visit_to`; concurrent start/complete/check-in tests. |
| VISIT-04 | Completion triggers billing, follow-up, analytics without blocking | SATISFIED (trigger replaced by Phase 3 outbox) | Outbox row committed with the transition; consumer starts `VisitCompletedWorkflow`; independent branches; `test_visit_completed.py`, `test_visit_consumer.py`. |
| VISIT-05 | Visit status queryable in real time for ops staff | SATISFIED (poll-based) | `GET /api/visits` and `/{id}` are live DB reads, clinic-scoped; `test_visit_list.py`. No push/stream was specified or built. |
| BILL-01 | Booking runs a modeled pre-check (pending to verified/failed) | SATISFIED | `evaluate_precheck` (deterministic, no gateway); pending and outcome written in one transaction; reference never logged; `tests/billing/test_precheck.py`. |
| BILL-02 | Cancel/reschedule updates billing/refund state | SATISFIED | Cancel: refund_pending to refunded / no_refund; reschedule: re-link history row; visit completion: `finalized`; `test_transitions.py` incl. `test_relink_appends_history_without_changing_state`. |

**Orphaned requirements:** none. REQUIREMENTS.md maps exactly SCHED-01..08, VISIT-01..05, BILL-01..02 to Phase 2 and the plans claim all 15 (`tests/docs/test_requirement_traceability.py` passes).

### Test Quality Audit

Disabled tests: the only `skipif` markers in scope are opt-in history *recorders* (`SMARTHEALTH_RECORD_HISTORIES=1`), not assertions; no requirement is proven only by a skipped test. Circular patterns: the history recorders write fixtures from the system under test, but the replay tests assert that the committed histories replay and carry the patch markers, which is a consistency proof of determinism, not a claim of correctness; correctness assertions are independent (DB state, constraint violations). Assertion strength on the key requirements is value/behavioral (row counts after 50-way races, exact status and history sequences).

### Anti-Patterns Found

No `TBD`, `FIXME` or `XXX` in `services/scheduling`, `services/visit`, `services/billing` or their tests. No `TODO`/`HACK`/"not yet implemented" in those services. The notification, follow-up and analytics activities are deliberate intent records and are labelled as such in code, docs and the dashboard; they do not affect any Phase 2 truth.

### Decision Coverage

Not run via tooling (CONTEXT decisions D-01..D-19 are cited throughout the code docstrings and replay tests); no vanished decisions were observed in spot checks (D-02 constraint, D-08 idempotency, D-09 compensation, D-12 bounded waitlist, D-13/D-14 cancel and reschedule policy, D-16 downstream workflow, D-19 patch discipline).

### Human Verification Required

None new. The one human item in the plan (02-12 Task 5, dashboard visual check) is recorded as done by the user on 2026-11-10 in `02-CLOSEOUT-RUN.md`. Note it predates the Phase 3 re-versioning of the dashboard.

## Warnings (non-blocking)

1. **Stale planning metadata.** `.planning/ROADMAP.md:137` still says "Execution status (2026-10-13) ... Phase NOT yet complete: phase verification ... pending", `.planning/STATE.md` still says "phase verification pending", and `02-VALIDATION.md` frontmatter is `status: draft`, `nyquist_compliant: false` with every task row unticked. These contradict the checked boxes and `completed 2026-11-10`. Documentation hygiene only; update them with this verification.
2. **Semgrep.** `02-CLOSEOUT-RUN.md` records 8 `dockerfile.security.missing-user` findings (all service images run as root) as accepted and deferred by the user; the production fix is a non-root `USER`. Not a Phase 2 truth, but a known production-readiness gap.
3. **NFR-01..05 are measured and not met** on the 2026-11-26 full-profile run (accept p95 10.8 s, 8.8 percent of bookings not accepted under `sustained`; `burst` 69 percent not accepted) on a saturated laptop (load average 22). Phase 2's correctness-under-load criterion (SC2/NFR-07) is met; throughput and latency targets are a Phase 2.1/3 item whose bottleneck analysis is open (`docs/nfr.md`). Do not read SC2 as "meets latency targets under load".
4. **Test isolation.** The schedule-change tests share a global live feed and fail when another process runs against the same stack (see triage); the visit backfill test has a flaky subprocess crash on macOS. Neither is Phase 2, but both make a single clean full-suite number harder to obtain.
5. **Closeout regression was never cleanly re-run at the time** (7 trace-propagation failures caused by `OTEL_SDK_DISABLED=true` in the script, triaged and fixed, 1349 others passed). It is superseded by the Phase 3 full runs (2049 passed, 0 failed on 2026-11-12) and by this verification's targeted run.
6. **Poller paused.** `scheduling-schedule-change-poller` is paused on the live Temporal server by user decision (`note: validation-ui walkthrough: keep paused for integration tests`), so provider schedule changes are not consumed live. This is Phase 2.1 (M2) behaviour, outside the Phase 2 requirement set; the other four Schedules run unpaused.

## Gaps Summary

No gaps against the Phase 2 goal, success criteria or requirement IDs. Every success criterion holds in the current code, with later-phase supersessions (notification ordering, widened state machine and check-in window, outbox-triggered visit downstream, retired visit sweeper) documented, replay-proven, and judged as intentional. The warnings above are documentation and environment issues, not behavioural gaps.

---

_Verified: 2026-11-27T10:15:00Z_
_Verifier: Claude (gsd-verifier)_
