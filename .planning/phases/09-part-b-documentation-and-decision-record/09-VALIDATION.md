---
phase: "9"
slug: "part-b-documentation-and-decision-record"
# status lifecycle: draft (seeded by plan-phase) → validated (set by validate-phase §6)
# audit-milestone §5.5 distinguishes NOT-VALIDATED (draft) from PARTIAL (validated + nyquist_compliant: false) (#2117)
status: draft
# execution approval is recorded separately so the lifecycle field above stays draft until validate-phase sets validated
# pending: left empty until the plan checker passes; the orchestrator sets it after that, never the planner
execution_approval: ""
nyquist_compliant: false
wave_0_complete: false
created: "2026-12-14"
updated: "2026-12-14"
---

# Phase 9 — Validation Strategy

> Per-phase validation contract for feedback sampling during execution. Derived from the "Validation Architecture" section of 09-RESEARCH.md and the `<automated>` commands (each with its `<fails_when>`) in plans 09-01 to 09-07, revision 2 (2026-12-14): 16 tasks and 17 automated commands (09-01: 2, 09-02: 2, 09-03: 2, 09-04: 2, 09-05: 2, 09-06: 3, 09-07: 4, of which Task 1 has 1, Task 2 has 2 and Task 3 has 1); the map below has one row per command, so 17 rows. Every new test module is created red-first by the task that needs it, so there is no separate Wave 0 plan. No full regression runs in this phase (OD-9-4, owner decision).

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | pytest with pytest-asyncio (`asyncio_mode = "auto"`), markers `integration` and `e2e`, always run as `.venv/bin/python -m pytest` (Python 3.12 venv; the system `python3` is 3.14 and has no pytest) |
| **Config file** | `pyproject.toml` `[tool.pytest.ini_options]`, `testpaths = ["tests"]` |
| **Quick run command** | `.venv/bin/python -m pytest tests/docs tests/loadtest/test_knowledge_nfr_consistency.py -q -p no:cacheprovider` |
| **Full suite command** | Phase-wide targeted command (09-07 Task 1): `.venv/bin/python -m pytest tests/docs tests/loadtest/test_knowledge_nfr_consistency.py tests/knowledge/chunking/test_model_change_hash.py -q`, plus the adjacent non-live guards in Sampling Rate. The D-15 full non-e2e and e2e regression is NOT run in Phase 9 (OD-9-4, owner, 2026-12-14) and is recorded as a known deviation in 09-SECURITY-GATE.json |
| **Estimated runtime** | quick about 2 seconds (189 tests passed in 1.20 s at research time, before the new doc modules); adjacent guards about 3 seconds with the Compose stack up |

---

## Sampling Rate

- **After every task commit:** Run the task's own `<automated>` command from the map below (each is a scoped pytest or `python -c` invocation; its `<fails_when>` in the plan states the failure signal)
- **After every plan wave:** Run the quick run command, then the adjacent non-live guards `.venv/bin/python -m pytest tests/knowledge/relevance/test_bar_pins.py tests/infra/test_grafana_provisioning.py tests/infra/test_prometheus_config.py tests/knowledge/test_compose_knowledge.py tests/libs/test_service_isolation.py -q -p no:cacheprovider -m "not e2e"` (some need Postgres; if the stack is down, record that plainly instead of calling it a pass)
- **Before `/gsd-verify-work`:** the 09-07 gate is green: phase-wide targeted command and adjacent guards passed once; Semgrep run over the git-derived Phase 9 .py list as explicit targets, with paths.scanned equal to that list; the atlas-code-reviewer-agent reply written by the read-only claude CLI's stdout redirect (review_independence "cli-stdout-redirect"; an Agent-tool fallback is recorded as "agent-tool, transcribed by executor" and raised to the owner as OP-5, not claimed independent); both raw files saved under /tmp/phase9-final-gate/ with their sha256 in 09-SECURITY-GATE.json; verdict APPROVED; the two known deviations (D-15 per OD-9-4; criterion 2 rollback per OD-9-1) recorded; owner_pending OP-1 to OP-4 recorded as pending. The full regression is not part of this gate (OD-9-4)
- **Max feedback latency:** 10 seconds per task command

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Threat Ref | Secure Behavior | Test Type | Automated Command | File Exists | Status |
|---------|------|------|-------------|------------|-----------------|-----------|-------------------|-------------|--------|
| 9-01-01 | 01 | 1 | KDOC-03 | T-09-02 | Gate cannot pass vacuously: 26-row assertion, id set equal to the v2.0 section, self-check rejects missing, parent-relative and annotated paths | unit (doc parse) | `.venv/bin/python -m pytest tests/docs/test_part_b_traceability.py -q` | ❌ W0 (created red-first by this task) | ⬜ pending |
| 9-01-02 | 01 | 1 | KDOC-03 | T-09-01, T-09-03 | Existence-not-pass and D-15 sentences asserted; KNFR verdicts equal docs/knowledge-nfr.md; no email, PEM header or placeholder password | unit (doc parse) | `.venv/bin/python -m pytest tests/docs/test_part_b_traceability.py tests/loadtest/test_knowledge_nfr_consistency.py -q` | ✅ after 9-01-01 | ⬜ pending |
| 9-02-01 | 02 | 1 | KDOC-01 | T-09-05 | RBAC table equal to `ROLE_AUDIENCES` by import; service table equal to Compose; section 10 heading unchanged | unit (doc parse) | `.venv/bin/python -m pytest tests/docs/test_part_b_docs.py tests/docs/test_phase3_docs.py -q` | ❌ W0 (created red-first by this task) | ⬜ pending |
| 9-02-02 | 02 | 1 | KDOC-01 | T-09-04, T-09-06 | Every route, setting, Schedule id, job, uid and metric named exists; md and html name the same services and tables; no compliance claim | unit (doc parse) | `.venv/bin/python -m pytest tests/docs/test_part_b_docs.py tests/docs/test_phase3_docs.py -q` | ✅ after 9-02-01 | ⬜ pending |
| 9-03-01 | 03 | 1 | KDOC-01 | — | N/A (data-model accuracy: ERD names, dimension and migrations tied to models and migration files) | unit (doc parse) | `.venv/bin/python -m pytest tests/docs/test_part_b_readme_erd.py tests/docs/test_phase3_docs.py -q` | ❌ W0 (created red-first by this task) | ⬜ pending |
| 9-03-02 | 03 | 1 | KDOC-01 | T-09-07, T-09-08 | README settings are names and code defaults only, no real password, token or key; stale counts removed or derived | unit (doc parse) | `.venv/bin/python -m pytest tests/docs/test_part_b_readme_erd.py tests/docs/test_phase3_docs.py -q` | ✅ after 9-03-01 | ⬜ pending |
| 9-04-01 | 04 | 1 | KDOC-01 | — | N/A (decision record structure: nine PB entries with all nine fields, evidence paths exist) | unit (text) | `.venv/bin/python -m pytest tests/docs/test_part_b_decision_record.py -q` | ❌ W0 (created red-first by this task) | ⬜ pending |
| 9-04-02 | 04 | 1 | KDOC-01 | T-09-09, T-09-10, T-09-11 | Pending-owner items not rewritten as accepted; no compliance claim; email count not above the pre-edit value measured with git show at PRE_EDIT_SHA | unit (text) | `.venv/bin/python -m pytest tests/docs/test_part_b_decision_record.py tests/loadtest/test_knowledge_nfr_consistency.py -q` | ✅ after 9-04-01 | ⬜ pending |
| 9-05-01 | 05 | 1 | KDOC-02 | T-09-13 | Model change changes every content and document hash (pure test); runbook names only commands, flags, settings and build args that exist | unit (pure + doc parse) | `.venv/bin/python -m pytest tests/knowledge/chunking/test_model_change_hash.py tests/docs/test_knowledge_runbook.py -q` | ❌ W0 (both created red-first by this task) | ⬜ pending |
| 9-05-02 | 05 | 1 | KDOC-02 | T-09-12, T-09-13, T-09-14 | Every "down -v" line says never; every --apply line carries a dry run, archive or filter; "not rehearsed", no-re-activation, criterion 2 known-deviation section asserted; no secrets | unit (doc parse) | `.venv/bin/python -m pytest tests/knowledge/chunking/test_model_change_hash.py tests/docs/test_knowledge_runbook.py -q` | ✅ after 9-05-01 | ⬜ pending |
| 9-06-01 | 06 | 2 | KDOC-02 | T-09-16 | Roadmap shows exactly one active phase (9); Phase 7 never "complete"; Phase 8 states not met | unit (HTML parse) | `.venv/bin/python -m pytest tests/docs/test_dashboard.py tests/docs/test_phase3_docs.py -q` | ✅ edit (stale tests rewritten first) | ⬜ pending |
| 9-06-02 | 06 | 2 | KDOC-02 | T-09-16 | No KNFR-02 or KNFR-04 met claim; honesty needles present; cards add no claim the record lacks | unit (HTML parse) | `.venv/bin/python -m pytest tests/docs/test_dashboard.py tests/docs/test_phase3_docs.py -q` | ✅ edit | ⬜ pending |
| 9-06-03 | 06 | 2 | KDOC-02 | T-09-15 | Page stays self-contained (no external script, stylesheet, font, @import or remote url); figures accessible | unit (HTML parse) + manual visual check | `.venv/bin/python -m pytest tests/docs/test_dashboard.py tests/docs/test_phase3_docs.py -q` | ✅ edit | ⬜ pending |
| 9-07-01 | 07 | 3 | KDOC-01, KDOC-02, KDOC-03 | T-09-03, T-09-16 | KNFR verdicts agree across all Part B docs; no PEM header, placeholder password or email in the Part B docs; KDOC rows never plain Complete | unit (cross-doc) | `.venv/bin/python -m pytest tests/docs tests/loadtest/test_knowledge_nfr_consistency.py tests/knowledge/chunking/test_model_change_hash.py -q` | ❌ W0 (test_part_b_consistency.py created red-first by this task) | ⬜ pending |
| 9-07-02 | 07 | 3 | KDOC-01, KDOC-02, KDOC-03 | T-09-19 | KDOC checkboxes stay unticked; v2.0 section still parses to 26 ids; criterion 2 deviation recorded in PROJECT.md | static record | command 1 of 2: the `python -c` REQUIREMENTS.md and PROJECT.md check in 09-07-PLAN.md Task 2 (the first `<automated>` of that task, inlined there to keep this table readable) | ✅ (files exist) | ⬜ pending |
| 9-07-02 | 07 | 3 | KDOC-01, KDOC-02, KDOC-03 | T-09-19 | The REQUIREMENTS.md edit did not change what the gate parses: the v2.0 id set still equals the 26 ids of the PRD table | unit (doc parse) | command 2 of 2: `.venv/bin/python -m pytest tests/docs/test_part_b_traceability.py -q` | ✅ after 9-01-01 | ⬜ pending |
| 9-07-03 | 07 | 3 | KDOC-01, KDOC-02, KDOC-03 | T-09-17, T-09-18, T-09-20 | Semgrep count, findings and review verdict taken from raw files under /tmp/phase9-final-gate/ with matching sha256; recorded phase9_base and target_files recomputed from git and equal to the raw paths.scanned, containing the eight planned files; review_independence "cli-stdout-redirect" or, on the Agent-tool fallback, "agent-tool, transcribed by executor" with OP-5; owner_pending OP-1 to OP-4 pending with the OP-3 statement; known deviations (OD-9-4, OD-9-1 criterion 2) and suggested override recorded; Emumba practice marked unverified | static record (gate JSON over raw tool output and git) | the `python -c` gate-record check in 09-07-PLAN.md Task 3 (inlined there; it contains a regex alternation that cannot sit in this table) | ❌ (gate record and raw files created by this task) | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

No separate Wave 0 plan. Each new test module is created red-first (`tdd="true"`) by the task that runs it, so no task's command depends on a file a later task creates:

- [ ] `tests/docs/test_part_b_traceability.py` (09-01 Task 1): KDOC-03 gate, including the v2.0 id reader with the `.planning/milestones/v2.0-REQUIREMENTS.md` archive fallback
- [ ] `tests/docs/test_part_b_docs.py` (09-02 Task 1): KDOC-01 architecture guards
- [ ] `tests/docs/test_part_b_readme_erd.py` (09-03 Task 1): KDOC-01 README and ERD guards
- [ ] `tests/docs/test_part_b_decision_record.py` (09-04 Task 1): KDOC-01 decision record guards
- [ ] `tests/docs/test_knowledge_runbook.py` and `tests/knowledge/chunking/test_model_change_hash.py` (09-05 Task 1): KDOC-02 runbook guards and the model-change hash claim
- [ ] `tests/docs/test_part_b_consistency.py` (09-07 Task 1): cross-document consistency
- [x] Framework install: none needed (pytest, pytest-asyncio and PyYAML already in the venv; no package is added by this phase)

---

## Manual-Only Verifications

| Behavior | Requirement | Why Manual | Test Instructions |
|----------|-------------|------------|-------------------|
| The dashboard renders correctly: "v5 · Part B" in header and footer, honest roadmap with only Phase 9 active, nine readable Part B cards, three legible flow figures, Part B Q&A expands | KDOC-02 | Visual quality has never been testable in any dashboard phase; the tests check structure only | 09-06 Task 3 `<human-check>`: open `docs/architecture-dashboard.html` from disk in a browser and reply "approved" or describe what looks wrong. Tracked as owner_pending OP-1 (pending) in 09-SECURITY-GATE.json and the 09-07 SUMMARY |
| Owner acceptance of the planner resolutions OD-9-2, OD-9-3 and OD-9-5, of the known deviation from ROADMAP Phase 9 criterion 2 (OD-9-1: rollback met only as revert-and-re-ingest plus automatic rollback of a failed run; no re-activate tool, no rehearsal) and of D-15 not run (OD-9-4) | KDOC-01, KDOC-02, KDOC-03 | Only the owner can accept a decision or a deviation from a roadmap criterion; the verifier applies the suggested override only after that | 09-07 Task 2 `<human-check>`: reply with decisions, "accept deviation" or "reject", or "accept all". Tracked as owner_pending OP-2, OP-3 and OP-4 (pending); the criterion 2 override must NOT be applied and criterion 2 must NOT be marked passed until the owner accepts |

---

## Validation Sign-Off

- [x] All tasks have `<automated>` verify or Wave 0 dependencies (16 tasks, 17 commands: 2+2+2+2+2+3+4 across 09-01 to 09-07, each with a `<fails_when>`, one map row per command)
- [x] Sampling continuity: no 3 consecutive tasks without automated verify
- [x] Wave 0 covers all MISSING references (no MISSING sentinel; every new module is created by the task that first runs it)
- [x] No watch-mode flags
- [ ] Feedback latency < 10s (to be measured at execution; research baseline 1.20 s for the quick run)
- [ ] `nyquist_compliant: true` set in frontmatter (left false until `/gsd-validate-phase 9`)

**Approval:** pending. Execution approval is not granted by this file or by the planner: the `execution_approval` frontmatter field stays empty until the plan checker passes on these plans, and the orchestrator sets it after that. Per the template lifecycle (draft, then validated, set only by validate-phase §6), `status` stays `draft` and `nyquist_compliant` stays `false` until `/gsd-validate-phase 9` reconciles this file.
