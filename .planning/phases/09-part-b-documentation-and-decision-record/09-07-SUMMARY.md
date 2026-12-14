---
phase: 09-part-b-documentation-and-decision-record
plan: 07
subsystem: docs
tags: [documentation, consistency-guard, traceability, semgrep, code-review, gate-record]
status: complete

requires:
  - phase: 09-part-b-documentation-and-decision-record
    provides: plans 09-01 to 09-06 (PRD, architecture section 11, README and ERD, decision record, runbook, dashboard)
provides:
  - tests/docs/test_part_b_consistency.py, a cross-document guard (PB ids and titles, cross-links, KNFR verdicts, KDOC rows, hygiene)
  - KDOC-01 to KDOC-03 rows in docs/part-b-prd.md naming every Phase 9 doc and guard
  - stale KOBS-02 dashboard-check statements corrected in REQUIREMENTS.md and PROJECT.md, PRD linked
  - Phase 9 Key Decisions (OD-9-1 to OD-9-5, guard design) in PROJECT.md
  - 09-SECURITY-GATE.json (targeted tests, Semgrep, code review, known deviations, owner_pending)
affects: [verifier for Phase 9, owner review]

requirements-completed: []
requirements-deferred-to-verifier: [KDOC-01, KDOC-02, KDOC-03]

actuals:
  tokens: 28000
  tasks: 3
  commits: 3
plan_head_before: b45fe1e101a53aa3f3bd3e9dc1d429600d347c10
plan_head_after: f0f01398d2c9f4c33e6ccc9076b65cbe1cc88ba7

tech-stack:
  added: []
  patterns:
    - "Verdict-claim reader: documents are split into clauses and each KNFR id takes the verdict word nearest to its right, compared with the NFR page table"
    - "Gate record derived from raw tool output under /tmp/phase9-final-gate/ with sha256 values, not typed"

key-files:
  created:
    - tests/docs/test_part_b_consistency.py
    - .planning/phases/09-part-b-documentation-and-decision-record/09-SECURITY-GATE.json
  modified:
    - docs/part-b-prd.md
    - docs/knowledge-retrieval-decisions.md
    - .planning/REQUIREMENTS.md
    - .planning/PROJECT.md

key-decisions:
  - "KDOC row status reads 'Phase 9: documentation and guards in place; not yet verified; verification pending' (the plan's wording plus the phrase test_part_b_traceability already requires); never Complete"
  - "A clause that defines when a verdict would hold ('met only if its rule holds') is not read as a verdict claim"

duration: about 50 min
completed: 2026-12-14
---

# Phase 9 Plan 07: Consistency guard, KDOC trace rows, decisions and gate record Summary

A cross-document guard proves the Part B docs agree on decision ids, links and KNFR verdicts, the KDOC rows name every Phase 9 artifact, and the gates (targeted tests, Semgrep, independent CLI code review) are on file with the D-15 and criterion 2 deviations and the owner items left pending.

## What was done

**Task 1 (299f2a5).** `tests/docs/test_part_b_consistency.py` (25 tests) checks: each PB-1 to PB-9 id and canonical title occurs in the PRD, the decision record, architecture.md section 11 and the dashboard text (tags stripped, entities unescaped) and no tenth PB id appears; every `docs/` path named in the PRD, runbook, section 11 and README exists, section 11 and README name the PRD and runbook, the dashboard hrefs resolve and link the PRD, runbook and decision record; every KNFR verdict stated anywhere agrees with the `docs/knowledge-nfr.md` table row (KNFR-02 and KNFR-04 not met); the KDOC rows name the listed paths and are never a plain Complete; no PEM header, password-like assignment or email address in the PRD, runbook, section 11 or dashboard. The KDOC-01, KDOC-02 and KDOC-03 rows of `docs/part-b-prd.md` now name `test_part_b_docs.py`, `test_part_b_readme_erd.py`, `test_part_b_decision_record.py`, `test_part_b_consistency.py`, `docs/knowledge-runbook.md`, `test_knowledge_runbook.py`, `test_model_change_hash.py` and `test_dashboard.py` as the plan lists. The whole docs suite passes with the traceability gate at 26 rows.

**Task 2 (f1f5ce6).** `.planning/REQUIREMENTS.md`: the KOBS-02 traceability status and gap (2) of the Phase 8 close-out note now say the owner checked the rendered Grafana dashboard, recorded in `08-VERIFICATION.md` (2026-12-14); gap (1) (drills not shown) is unchanged, and "Two gaps are open" became "One gap is open"; one line after the Coverage block points to `docs/part-b-prd.md`. No checkbox ticked, no KDOC status changed, the v2.0 and Future headings are byte-identical, 26 ids still parse. `.planning/PROJECT.md`: OD-9-1 and OD-9-4 recorded as owner decisions (2026-12-14), OD-9-2, OD-9-3, OD-9-5 and the guard design as "Pending owner acceptance".

**Task 3 (f0f0139).** Gates run and recorded in `09-SECURITY-GATE.json` (see below).

## Gate results (09-SECURITY-GATE.json)

- **Targeted tests, run once:** `tests/docs`, `tests/loadtest/test_knowledge_nfr_consistency.py`, `tests/knowledge/chunking/test_model_change_hash.py`: 405 passed. Adjacent non-live guards (`test_bar_pins.py`, `test_grafana_provisioning.py`, `test_prometheus_config.py`, `test_compose_knowledge.py`, `test_service_isolation.py`, `-m "not e2e"`): 113 passed. 0 failed, 0 errors, 0 skipped. Both ran offline; the Compose stack was not needed or started.
- **Semgrep 1.178.0, p/python:** PHASE9_BASE `827f280de3a4e1b7ce7a3ff845198256805996a2` (parent of `b9b1205`, the first 09-0N-scoped commit). Target list from `git diff --name-only --diff-filter=ACMR PHASE9_BASE -- '*.py'` unioned with `git ls-files --others --exclude-standard -- '*.py'` (W-b): exactly the eight planned files, no untracked `.py` and no extra file. Raw JSON `paths.scanned` equals that list; 0 findings, 0 errors, so no dispositions were needed. The registry config fetched fine. One early invocation failed only because the zsh variable was not word-split into separate paths ("Invalid scanning root"); it was re-run with an array and the failed output was overwritten.
- **Code review (atlas-code-reviewer-agent):** verdict APPROVED, via the read-only claude CLI with stdout redirected straight to `/tmp/phase9-final-gate/code-review.txt` (`review_independence: cli-stdout-redirect`, exit code 0). W-c evidence: `git status --porcelain` sha256 before and after the run are equal (`e74f272d...5655a`), so the reviewer changed nothing. No required fixes; hipaa_status PASS and hitrust_status PASS are the reviewer's words about design intent on synthetic data, not a claim about Emumba. Three low, non-blocking follow-ups (a pre-existing owner email at P7.4, a pre-existing `admin@example.com` in README demo commands, a slightly over-promising docstring in `test_model_change_hash.py`) were not acted on here.
- **Failed first attempt:** the first CLI run exited 1 with an 81-byte `API Error: Can't reach the API server (ENOTFOUND)` in the output file. It was kept as `/tmp/phase9-final-gate/code-review.attempt1-failed.txt`, never used as a review, and the identical command was re-run once with fresh status hashes; that run succeeded. The Agent-tool fallback was therefore not used and OP-5 does not apply.
- **Not run (OD-9-4 and the owner's directive):** the full non-e2e and e2e suites, any e2e test, Docker Compose, load tests, the real-model relevance gate, live rehearsals.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Verdict reader flagged a definitional sentence**
- **Found during:** Task 1 (first run of the new guard)
- **Issue:** the decision record says "Each NFR is met only if its rule holds (for example KNFR-04: ...)". The reader took that as KNFR-04 stated met. The doc is correct; the reader was imprecise.
- **Fix:** clauses that define when a verdict would hold (`met only if` or `met when`) are skipped, with a test that pins this and the mixed-clause reading. No doc was weakened and no assertion loosened for a real claim.
- **Commit:** 299f2a5

**2. [Rule 1 - Bug] Plan KDOC status wording would fail an existing guard**
- **Found during:** Task 1
- **Issue:** the plan's status "documentation and guards in place; verification pending" lacks "not yet verified", which `test_part_b_traceability.py` (CAVEATS) requires.
- **Fix:** status reads "Phase 9: documentation and guards in place; not yet verified; verification pending".
- **Commit:** 299f2a5

**3. [Rule 1 - stale statement] Decision record P9.2 and PROJECT.md row**
- **Found during:** Task 1 and Task 2 (plan-checker addendum)
- **Issue:** P9.2 still listed the dashboard "Phase 3 active" block as uncorrected (09-06 corrected it) and listed the PROJECT.md Phase 8 row, which also said "the human dashboard check is pending".
- **Fix:** P9.2 now records the dashboard block as corrected by 09-06 and the REQUIREMENTS.md and PROJECT.md wording as corrected by 09-07 (owner may keep or revert, OP-2). The PROJECT.md Phase 8 row was corrected the same way as the REQUIREMENTS.md statements; this is the one edit beyond the plan's listed Task 2 changes, in a file the plan lists.
- **Commits:** 299f2a5 (P9.2), f1f5ce6 (PROJECT.md row)

No other Phase 9 doc was edited (architecture.md, README.md, the runbook and the dashboard needed no fix; every consistency check passed on them). `docs/knowledge-runbook.md` exists, is linked from the PRD, section 11, README and the dashboard, and is guarded by the new test.

### Known deviations recorded (not plan deviations; details in 09-SECURITY-GATE.json known_deviations)

1. **D-15 (OD-9-4, owner, 2026-12-14):** the full non-e2e and e2e regression was not run in Phase 9; the owner runs it after the Week 5 work. A known deviation, not a gap.
2. **ROADMAP Phase 9 criterion 2, second sentence (OD-9-1, owner, 2026-12-14):** "rolls back to the previous generation" is met only as the documented revert-and-re-ingest plus the automatic rollback of a failed or killed run; no tool re-activates a retired generation and the runbook was not rehearsed on the live stack. Status: pending owner acceptance. `.planning/ROADMAP.md` criterion text was not edited.

## Suggested verifier override (NOT applied)

Applied by no file in this plan. Only the verifier applies it, and only after the owner accepts (OP-3). It is not written into any VERIFICATION file.

```yaml
overrides:
  - must_have: "Following the runbook re-embeds the corpus after a model change and rolls back to the previous generation"
    reason: "Owner decision OD-9-1 (2026-12-14): document what exists, build no rollback tool, run no live rehearsal. Rollback is met only as the automatic rollback of a failed or killed run (one-transaction activation leaves the previous generation visible; tests/knowledge/ingest/test_kill_recovery.py) and, after a successful activation, the documented revert of the four embedder build args and KNOWLEDGE_EMBEDDING_MODEL followed by a full re-ingest, which builds a new generation with the previous model's content (docs/knowledge-runbook.md, 'Known deviation from ROADMAP Phase 9 criterion 2'). No tool re-activates the retained retired document generation, catalog sources keep none, and the runbook was not rehearsed on the live stack."
    accepted_by: "{owner}"
    accepted_at: "{ISO timestamp}"
```

## Owner decisions pending

All four are open, status "pending". None was answered, skipped or marked done by the executor. They are also in `09-SECURITY-GATE.json` owner_pending.

- **OP-1** (source: 09-06 Task 3): visual check of `docs/architecture-dashboard.html` in a browser; reply "approved" or say what looks wrong. No browser was opened by any Phase 9 plan.
- **OP-2** (source: 09-07 Task 2 item 1): accept or change the planner resolutions OD-9-2, OD-9-3 (also: will the runbook be filed as an Emumba SOP), OD-9-5 and the guard design, including the REQUIREMENTS.md and PROJECT.md wording edit of the KOBS-02 dashboard-check statements, which may be kept or reverted as one commit.
- **OP-3** (source: 09-07 Task 2 item 2): accept or reject the known deviation from ROADMAP Phase 9 criterion 2 (OD-9-1). Reply "accept deviation" so the verifier can apply the override above, or "reject" (criterion 2 then stays open; a re-activation tool would be new scope). The criterion 2 override must NOT be applied and criterion 2 must NOT be marked passed until the owner accepts.
- **OP-4** (source: 09-07 Task 2 item 3): acknowledge that D-15, the full regression, was not run in Phase 9 (OD-9-4).

OP-5 (Agent-tool review fallback) does not apply: the review ran through the CLI.

## Requirements

KDOC-01, KDOC-02 and KDOC-03 are not ticked and `requirements mark-complete` was not run (OD-9-5; the verifier does that). The PRD rows read "not yet verified; verification pending".

## Known Stubs

None.

## Threat Flags

None. Documentation, tests and planning records only; no endpoint, auth path or trust boundary was added. T-09-17 to T-09-20 are held by the gate record assertions (full_suites_run false with OD-9-4, known_deviations with the override, evidence classification marking Emumba's practice unverified, raw-output sha256 values, owner_pending OP-1 to OP-4) and by the unticked KDOC checkboxes.

## Evidence classification

(a) What ISO/IEC 27001:2022 or HIPAA require: not assessed here. (b) General practice present: no secrets or PHI in the new docs (guarded), names tied to code, honest status. (c) What Emumba actually operates: unverified; it belongs to the control owner. These documents are a draft pending verification with the owner.

## Self-Check: PASSED

- FOUND: tests/docs/test_part_b_consistency.py, 09-SECURITY-GATE.json, docs/knowledge-runbook.md
- FOUND commits: 299f2a5, f1f5ce6, f0f0139 (3, measured from the ledger base b45fe1e)
- Acceptance criteria re-run: traceability gate 26 rows; no checkbox change in REQUIREMENTS.md; ROADMAP.md not edited by this plan (no diff since the plan base); plan verify commands for Tasks 1 to 3 pass; override YAML verbatim and the OP-3 statement present
