---
phase: "11"
slug: "booking-guidance-and-communication-generation"
# status lifecycle: draft (seeded by plan-phase) → validated (set by validate-phase §6)
# audit-milestone §5.5 distinguishes NOT-VALIDATED (draft) from PARTIAL (validated + nyquist_compliant: false) (#2117)
status: draft
nyquist_compliant: true
wave_0_complete: false
created: "2026-12-15"
---

# Phase 11 — Validation Strategy

> Per-phase validation contract for feedback sampling during execution. Derived from the "Validation Architecture" section of 11-RESEARCH.md and the automated commands in plans 11-01 to 11-06. Owner decisions of 2026-12-15 applied: BOOK-01 means live slot availability read with the caller's own token plus provider and catalog records retrieved through the caller-scoped index, with no admin-only or service-token catalog route called (OD-11-2); "staff" is defined per feature: drafts serve provider, front_desk and admin, reports serve front_desk and admin (OD-11-4); BOOK-02 means no non-GET call and no booking, hold or appointment state, with Part A's on-demand slot generation behind `GET /api/slots` accepted (OD-11-3); COMM-03 is a clinic-level utilisation report that states the department breakdown is unavailable (OD-11-6).

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | pytest 9.1.1 with pytest-asyncio 1.4.0 (`asyncio_mode = "auto"`); markers `integration` (live Postgres) and `e2e` (full stack, not used in this phase) |
| **Config file** | `pyproject.toml` `[tool.pytest.ini_options]` |
| **Quick run command** | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/assistant tests/knowledge/test_no_patient_client.py tests/gateway -q -m "not integration"` |
| **Full suite command** | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/ -m "not e2e and not integration" -q -rfE -p no:cacheprovider --deselect tests/provider/test_provider_tracer.py::test_admin_registers_provider_through_gateway` (output written to `11-TEST-FINAL.txt`, compared with `11-TEST-BASELINE.txt`) |
| **Integration command** | `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/knowledge/assistant/test_canary_scope.py tests/knowledge/assistant/test_booking_scope.py tests/knowledge/assistant/test_comm_canary_scope.py -q -m integration` (precondition: dev Postgres on port 5433 is up) |
| **Estimated runtime** | quick about 60 seconds; full about 40 minutes (07-TEST-FINAL.txt took 39 minutes); integration under 2 minutes |

---

## Sampling Rate

- **After every task commit:** run the task's own `<automated>` command (scoped pytest, seconds).
- **After every plan wave:** run the quick run command plus `tests/knowledge/search/test_retriever_adapter.py tests/knowledge/test_metric_labels.py tests/libs/test_dependency_extras.py tests/knowledge/assistant/test_compose_assistant.py`.
- **Before `/gsd-verify-work`:** full suite compared with the baseline (no new failure), integration command green or recorded as unverified with the reason, Semgrep status and code-review disposition recorded in 11-06-SUMMARY.md.
- **Max feedback latency:** 120 seconds for per-task commands. The full suite is a phase gate only (11-06 Task 1).

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Threat Ref | Secure Behavior | Test Type | Automated Command | File Exists | Status |
|---------|------|------|-------------|------------|-----------------|-----------|-------------------|-------------|--------|
| 11-01-01 | 01 | 1 | BOOK-02 | T-11-01, T-11-02 | Chat route gives the graph a reader bound to the caller's token; one GET /api/slots to the scheduling base; off-list path refused before I/O | integration (ASGI, MockTransport) | `pytest tests/knowledge/assistant/test_live_reads.py tests/knowledge/assistant/test_chat_api.py tests/knowledge/assistant/test_tracer.py tests/knowledge/assistant/test_hygiene.py tests/knowledge/assistant/test_through_gateway.py -q` | ❌ W0 | ⬜ pending |
| 11-01-02 | 01 | 1 | BOOK-02 | T-11-02..T-11-05 | Fixed failure codes, no retry, no redirect, size cap, token and body never in repr, exceptions or logs; settings bounds validated | unit | `pytest tests/knowledge/assistant/test_live_reads.py tests/knowledge/assistant/test_hygiene.py -q` | ❌ W0 | ⬜ pending |
| 11-01-03 | 01 | 1 | BOOK-02 | T-11-01, T-11-03, T-11-04 | Static import, verb, path-token and URL scans with positive controls; ALLOWED_PATHS pinned; live-read bounds under the gateway bounds | static + unit | `pytest tests/knowledge/assistant/test_readonly_guard.py tests/gateway/test_streaming.py tests/knowledge/assistant/test_graph_flows.py tests/knowledge/assistant/test_tracer.py -q` | ❌ W0 | ⬜ pending |
| 11-02-01 | 02 | 2 | BOOK-01 | T-11-06, T-11-08 | Availability answer from live slots with the caller's token, no model call, fixed steps naming POST /api/appointments; each provider option attributed to its returned catalog chunk in `final.citations`, no marker in rendered lines | integration (ASGI, MockTransport) | `pytest tests/knowledge/assistant/test_booking_flows.py tests/knowledge/assistant/test_readonly_guard.py tests/knowledge/assistant/test_graph_flows.py tests/knowledge/assistant/test_chat_api.py -q` | ❌ W0 | ⬜ pending |
| 11-02-02 | 02 | 2 | BOOK-01 | T-11-07 | Intent, provider-directed query, windows, candidates, slot parsing, rendering; ReDoS bound | unit | `pytest tests/knowledge/assistant/test_booking.py tests/knowledge/assistant/test_readonly_guard.py -q` | ❌ W0 | ⬜ pending |
| 11-02-03 | 02 | 2 | BOOK-01, BOOK-02 | T-11-06, T-11-09, T-11-10, T-11-11 | Guidance, degraded, scope and safety-precedence flows; provider discovery through the real scoped store (integration) | integration | `pytest tests/knowledge/assistant/test_booking_flows.py tests/knowledge/assistant/test_booking.py tests/knowledge/assistant/test_graph_flows.py tests/knowledge/assistant/test_chat_api.py tests/knowledge/assistant/test_hygiene.py tests/knowledge/assistant/test_readonly_guard.py -q -m "not integration"` then `pytest tests/knowledge/assistant/test_booking_scope.py -q -m integration` (Postgres) | ❌ W0 | ⬜ pending |
| 11-03-01 | 03 | 2 | COMM-01 | T-11-12, T-11-16 | Reminder draft end to end, patient-shaped retrieval principal, sent false, zero Part A requests | integration (ASGI) | `pytest tests/knowledge/assistant/test_drafts_api.py tests/knowledge/search/test_retriever_adapter.py tests/knowledge/assistant/test_readonly_guard.py tests/knowledge/assistant/test_hygiene.py tests/knowledge/assistant/test_chat_api.py -q -m "not integration"` | ❌ W0 | ⬜ pending |
| 11-03-02 | 03 | 2 | COMM-01, COMM-02 | T-11-13, T-11-14 | Five templates, closed placeholders, PHI, link, dose and diagnosis filters, reference never in the prompt | unit | `pytest tests/knowledge/assistant/test_comms.py tests/knowledge/assistant/test_readonly_guard.py tests/knowledge/test_no_patient_client.py -q` | ❌ W0 | ⬜ pending |
| 11-03-03 | 03 | 2 | COMM-01, COMM-02 | T-11-13, T-11-15, T-11-17, T-11-18 | Role gate, closed schema without echo, scope, safety, no_facts, output PHI canary with positive control | integration | `pytest tests/knowledge/assistant/test_drafts_api.py tests/knowledge/assistant/test_comms.py tests/knowledge/assistant/test_hygiene.py tests/knowledge/assistant/test_readonly_guard.py tests/knowledge/search/test_retriever_adapter.py tests/knowledge/test_metric_labels.py -q -m "not integration"` | ❌ W0 | ⬜ pending |
| 11-04-01 | 04 | 3 | COMM-03 | T-11-21, T-11-22 | Daily summary from one analytics GET with the caller's token; code-rendered figures; prompt holds no ids | integration (ASGI, MockTransport) | `pytest tests/knowledge/assistant/test_reports_api.py tests/knowledge/assistant/test_drafts_api.py tests/knowledge/assistant/test_readonly_guard.py tests/knowledge/assistant/test_hygiene.py tests/knowledge/search/test_retriever_adapter.py -q -m "not integration"` | ❌ W0 | ⬜ pending |
| 11-04-02 | 04 | 3 | COMM-03 | T-11-21, T-11-25 | Parsing, windows, clinic utilisation with the department limitation line, numeric grounding gate | unit | `pytest tests/knowledge/assistant/test_reports.py tests/knowledge/assistant/test_readonly_guard.py -q` | ❌ W0 | ⬜ pending |
| 11-04-03 | 04 | 3 | COMM-03 | T-11-20, T-11-23, T-11-24 | Utilisation flow, role and clinic gates before any call, fixed failure codes, narrative fallback, prompt contract | integration | `pytest tests/knowledge/assistant/test_reports_api.py tests/knowledge/assistant/test_reports.py tests/knowledge/assistant/test_drafts_api.py tests/knowledge/assistant/test_hygiene.py tests/knowledge/assistant/test_readonly_guard.py tests/knowledge/test_metric_labels.py -q -m "not integration"` | ❌ W0 | ⬜ pending |
| 11-05-01 | 05 | 4 | COMM-01, COMM-03 | T-11-26 | Drafts and reports are gateway streaming routes; through-gateway stream equals direct, one terminal event | integration (gateway over ASGI) | `pytest tests/gateway/test_routing.py tests/gateway/test_streaming.py tests/knowledge/assistant/test_through_gateway.py -q` | ✅ edit | ⬜ pending |
| 11-05-02 | 05 | 4 | BOOK-01, BOOK-02, COMM-02 | T-11-27, T-11-28 | Every role and route sends only allow-listed GETs; multi-sink and token canary clean with positive controls | integration | `pytest tests/knowledge/assistant/test_readonly_guard.py tests/knowledge/assistant/test_comm_hygiene.py tests/knowledge/assistant/test_hygiene.py -q -m "not integration"` | ❌ W0 | ⬜ pending |
| 11-05-03 | 05 | 4 | COMM-02 | T-11-29 | Seeded draft audience canary with the chat positive control (bounded: one test module, no production change) | integration | `pytest tests/knowledge/assistant/test_comm_canary_scope.py --collect-only -q` then `pytest tests/knowledge/assistant/test_comm_canary_scope.py tests/knowledge/assistant/test_canary_scope.py -q -m integration` (Postgres; ⏸ if down) | ❌ W0 | ⬜ pending |
| 11-06-01 | 06 | 5 | BOOK-01, BOOK-02, COMM-01, COMM-02, COMM-03 | T-11-30 | Integration canaries rerun; full suite to `11-TEST-FINAL.txt`; baseline comparison; new failures proven at the phase-start commit or classified as regressions | integration + regression | integration command, full suite command, then `python scripts/compare_test_outcomes.py .planning/phases/11-booking-guidance-and-communication-generation/11-TEST-BASELINE.txt .planning/phases/11-booking-guidance-and-communication-generation/11-TEST-FINAL.txt` (exit 2 fails the task) | ❌ W0 | ⬜ pending |
| 11-06-02 | 06 | 5 | all | T-11-30, T-11-31 | Semgrep status, static guards, gsd-code-review, one disposition per finding, fix set capped at 5 owning-module files | gate | `semgrep --config p/python --metrics=off services/knowledge/assistant services/gateway/routing.py tests/knowledge/assistant`; static guard pytest list; `test -s 11-REVIEW.md && test -s 11-REVIEW-DISPOSITION.md` | ❌ W0 | ⬜ pending |
| 11-06-03 | 06 | 5 | all | T-11-31, T-11-32 | One bounded fix round in owning modules only, one re-check, hand-off | regression | quick run command plus `python scripts/compare_test_outcomes.py ...11-TEST-BASELINE.txt ...11-TEST-FINAL.txt` (exit 0, or remaining rows escalated) | ✅ | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky · ⏸ unverified (precondition not met)*

---

## Requirement to Check Map

| Requirement (wording of REQUIREMENTS.md, 2026-12-15) | Automated proof | Plans |
|-------------|-----------------|-------|
| BOOK-01 availability and preparation answers from live read-only availability (slot calls with the caller's own token at answer time) plus provider and catalog records retrieved through the caller-scoped index, with corpus citations; no admin-only or service-token catalog route called; names the booking endpoint and steps | test_booking_flows.py (availability, guidance, combined, degraded, scope, and the option-attribution tests: each listed option's `citation` resolves to a `final.citations` entry for its provider chunk, numbered after the preparation markers, with no marker in rendered lines), test_booking.py (rules), test_booking_scope.py (provider discovery and attribution through the real scoped store; integration), cross-route recording in test_readonly_guard.py; rerun together in the 11-06 gate | 11-02, 11-05, 11-06 |
| BOOK-02 no non-GET call and no booking, hold or appointment state; Part A's on-demand slot generation behind GET /api/slots accepted | test_readonly_guard.py static scans with positive controls (11-01), runtime path refusal in test_live_reads.py (11-01), every-role recording transport across all routes (11-05); rerun in the 11-06 gate | 11-01, 11-05, 11-06 |
| COMM-01 staff (provider, front_desk, admin; OD-11-4) drafts from templates plus retrieved facts, returned for review, never sent | test_drafts_api.py (all kinds, sent false, zero Part A requests), test_comms.py, static send-path imports in test_readonly_guard.py, gateway streaming in test_through_gateway.py; rerun in the 11-06 gate | 11-03, 11-05, 11-06 |
| COMM-02 PHI-minimised, role-gated to provider, front_desk and admin (patients refused; OD-11-4), PHI canary on the output | test_drafts_api.py (closed schema, role gate, output PHI canary with positive control), test_comm_hygiene.py (all sinks), test_comm_canary_scope.py (audience canary on the seeded store); rerun in the 11-06 gate | 11-03, 11-05, 11-06 |
| COMM-03 front desk or admin (the roles the analytics service serves; providers and patients refused) generate a daily summary and a clinic-level utilisation report stating the department limitation, from analytics aggregates, streamed, no row-level data in the prompt | test_reports_api.py (both kinds, limitation in text and final.report, prompt contract, gates, failure codes), test_reports.py (numeric gate, limitation line), test_through_gateway.py (streamed through the gateway, provider refused); rerun in the 11-06 gate | 11-04, 11-05, 11-06 |

---

**Integration-only proofs:** a requirement clause whose only proof is an integration module (test_booking_scope.py for BOOK-01 provider discovery through the real store; test_comm_canary_scope.py for the COMM-02 audience rule on the real store; test_canary_scope.py for the Phase 10 scope rule) is reported as UNVERIFIED, never as proven, in every requirement-to-test table (11-02, 11-05 and 11-06 SUMMARYs) when that module did not run, for example because the dev Postgres was down.

---

## Regression Baseline (C-4)

- **Stored baseline:** `11-TEST-BASELINE.txt` in this directory, written at planning time before any Phase 11 code. It lists 18 known non-e2e failures by test id: the 15 trace-context tests of `.planning/phases/07-index-freshness/07-TEST-FINAL.txt` (they fail because `OTEL_SDK_DISABLED=true` removes the active span) and the 3 `tests/docs/test_part_b_traceability.py` tests re-run on 2026-12-15 (`test_the_v2_id_parser_returns_26_ids_and_excludes_the_future_ones`, `test_the_prd_table_has_the_exact_header_and_exactly_the_v2_ids`, `test_every_part_b_phase_is_in_the_milestones_table_with_the_roadmap_date`).
- **Final run:** 11-06 Task 1 runs the full suite command and writes `11-TEST-FINAL.txt` in the same format (`# section non-e2e: <command>`, the `FAILED` and `ERROR` lines of `-rfE`, `SUMMARY non-e2e: <pytest summary line>`), then runs `scripts/compare_test_outcomes.py` (exit 0 = no new failure, 1 = new failures, 2 = incomplete run).
- **An id outside the baseline** is a regression unless it also fails at the phase-start commit (the commit before 11-01's first task commit, recorded in 11-01-SUMMARY.md as `plan_head_before`). To prove that: `git worktree add <scratchpad>/phase11-start <commit>`, then from that directory run `PYTHONPATH=<worktree> OTEL_SDK_DISABLED=true <repo>/.venv/bin/python -m pytest <test id> -q -p no:cacheprovider`, after first confirming with `PYTHONPATH=<worktree> <repo>/.venv/bin/python -c "import services; print(services.__file__)"` that `services` resolves inside the worktree (the project is installed editable, so without `PYTHONPATH` it would import the main tree). A proven id is appended to `11-TEST-BASELINE.txt` under `# confirmed pre-existing at <commit>` and listed in the SUMMARY; then remove the worktree.
- The macOS fork SIGTRAP class (subprocess tests) is handled the same way: it is pre-existing only when the same id is proven at the start commit.

---

## Wave 0 Requirements

- [ ] `tests/knowledge/assistant/conftest.py` gains `RecordingTransport`, `make_slot`, `make_provider_hit`, `CANNED_SUMMARY`, `build_test_app(http_client=...)`, `make_user(raw_token=...)` (11-01 Task 1)
- [ ] New test modules: `test_live_reads.py`, `test_readonly_guard.py` (11-01); `test_booking.py`, `test_booking_flows.py`, `test_booking_scope.py` (11-02); `test_comms.py`, `test_drafts_api.py` (11-03); `test_reports.py`, `test_reports_api.py` (11-04); `test_comm_hygiene.py`, `test_comm_canary_scope.py` (11-05)
- [ ] Amended pins: `tests/gateway/test_streaming.py` (new bounds test, 11-01), `tests/knowledge/search/test_retriever_adapter.py` (`comm_graph.py` allowlist, 11-03), `tests/gateway/test_routing.py` (three streaming routes, 11-05), `tests/knowledge/assistant/test_through_gateway.py` (path and body parameters, 11-05)
- [ ] No framework install and no new dependency (`tests/libs/test_dependency_extras.py` unchanged)

---

## Manual-Only Verifications

| Behavior | Requirement | Why Manual | Test Instructions |
|----------|-------------|------------|-------------------|
| Proposed defaults OD-11-5, OD-11-7, OD-11-8, OD-11-9, OD-11-10, OD-11-11, OD-11-12, OD-11-13, OD-11-14 (owner-decided: OD-11-1 deferred; OD-11-2, OD-11-3, OD-11-4, OD-11-6 resolved) | all | Adopted for planning, not accepted by the owner | Owner reviews the consolidated list in 11-06-SUMMARY.md |
| Integration canaries when the dev Postgres is down | BOOK-01, COMM-02 | Need a live database | Recorded as ⏸ unverified with the reason in the 11-02, 11-05 or 11-06 SUMMARY, never as passed; rerun with the integration command once Postgres is up |
| Real Anthropic call, container build, memory, live gateway e2e of a booking answer, a draft and a report; live provider discovery (A-11-9) | BOOK-01, COMM-01, COMM-03 | Need the live stack and a key (LD-4) | Deferred to Phase 12 (AIE2E-01) |

---

## Validation Sign-Off

- [x] All tasks have `<automated>` verify or Wave 0 dependencies
- [x] Sampling continuity: no 3 consecutive tasks without automated verify
- [x] Wave 0 covers all MISSING references
- [x] No watch-mode flags
- [x] Feedback latency < 120s per task (the full suite is a phase gate)
- [x] `nyquist_compliant: true` set in frontmatter

**Approval:** pending
