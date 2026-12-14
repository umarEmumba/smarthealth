---
phase: 09-part-b-documentation-and-decision-record
verified: 2026-12-14T16:00:00Z
status: human_needed
score: 4/5 must-haves verified (1 awaiting owner acceptance: ROADMAP criterion 2, rollback half)
covered_files:
  - .planning/phases/09-part-b-documentation-and-decision-record/09-01-PLAN.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-02-PLAN.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-03-PLAN.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-04-PLAN.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-05-PLAN.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-06-PLAN.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-07-PLAN.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-01-SUMMARY.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-02-SUMMARY.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-03-SUMMARY.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-04-SUMMARY.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-05-SUMMARY.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-06-SUMMARY.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-07-SUMMARY.md
  - docs/part-b-prd.md
  - docs/knowledge-runbook.md
  - docs/architecture.md
  - docs/architecture.html
  - docs/architecture-dashboard.html
  - docs/erd.md
  - docs/erd.html
  - docs/knowledge-retrieval-decisions.md
  - docs/knowledge-nfr.md
  - README.md
  - tests/docs/test_part_b_traceability.py
  - tests/docs/test_part_b_docs.py
  - tests/docs/test_part_b_readme_erd.py
  - tests/docs/test_part_b_decision_record.py
  - tests/docs/test_knowledge_runbook.py
  - tests/docs/test_dashboard.py
  - tests/docs/test_part_b_consistency.py
  - tests/knowledge/chunking/test_model_change_hash.py
covered_digest: "v2:sha256:aaf401dbf5ea9a64eb763db9967e80a08812b8abb19ceec2a5c7162de53fca52"
behavior_unverified: 0
overrides_applied: 0
deviations_awaiting_owner:
  - must_have: "Following the runbook re-embeds the corpus after a model change and rolls back to the previous generation"
    decision: "OD-9-1 (owner, 2026-12-14): document what exists, build no rollback tool, run no rehearsal"
    status: "known deviation from ROADMAP Phase 9 criterion 2; owner acceptance NOT yet given; override NOT applied"
human_verification:
  - test: "Owner accepts or rejects the known deviation from ROADMAP Phase 9 criterion 2 (OP-3). Accept by adding the suggested override below (with accepted_by and accepted_at) and re-running verification. Reject by asking for a re-activate tool and a live rehearsal."
    expected: "Either an owner-signed override in this file's frontmatter, or a gap-closure plan for a generation re-activation tool and a rehearsal"
    why_human: "Only the owner can accept a deviation from a roadmap criterion. The ROADMAP wording says 'rolls back to the previous generation'; the code has no tool that re-activates a retired generation, so the literal wording is not met."
  - test: "Open docs/architecture-dashboard.html from disk in a browser (OP-1)"
    expected: "'v5 · Part B' in header and footer; roadmap with Phase 9 as the only active block; nine readable PB cards; three legible flow figures; Part B Q&A expands"
    why_human: "Rendered appearance cannot be checked programmatically; tests check structure only. This verifier ran no browser (owner directive)."
  - test: "Accept or change the planner resolutions OD-9-2, OD-9-3, OD-9-5 and the guard design, including the REQUIREMENTS.md and PROJECT.md wording edits (OP-2)"
    expected: "Owner reply accepting or amending each"
    why_human: "Planner resolutions are not owner decisions until the owner says so. OD-9-5 (the verifier ticks KDOC) is applied by this verification as described under Requirements Coverage; the owner can reverse it."
  - test: "Acknowledge that the D-15 full non-e2e and e2e regression was not run in Phase 9 (OP-4)"
    expected: "Owner acknowledgement; owner runs the regression after the Week 5 work"
    why_human: "OD-9-4 is an owner instruction, recorded as a known deviation, not a gap. Regression across the wider repo remains unverified."
---

# Phase 9: Part B Documentation and Decision Record Verification Report

**Phase Goal:** A mentor can understand and challenge the Week 4 design from the repository alone. The architecture docs, README and ERD describe the knowledge service as built. The decision record justifies each choice against the defined stack. The Architecture & Decision dashboard and a re-embed and rollback runbook are current. A Part B PRD maps every requirement to code and tests.
**Verified:** 2026-12-14T16:00:00Z
**Status:** human_needed
**Re-verification:** No, initial verification

## Goal Achievement

The documents exist, are substantive, name only things that exist in the code, and state the unfavourable facts plainly (KNFR-02 and KNFR-04 not met, drills not run, D-15 not run, Debezium leg unverified). Three of the four ROADMAP criteria sentences are met in the repository. One is not met as literally worded: after a successful activation there is no way to "roll back to the previous generation"; the runbook says so and records it as a known deviation. That is an owner decision (OD-9-1) whose acceptance is still pending, so it is reported here as a deviation awaiting the owner and not as an applied override.

### Observable Truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | SC1: `docs/architecture.md`, the README and the ERD describe the knowledge service, its data flow, event flow and RBAC as built; a decision record justifies each of the nine choices against the defined stack with assumptions and tradeoffs | VERIFIED | `docs/architecture.md` section 11 "Part B: knowledge service" has 11.1 to 11.10 (services, component diagram, ingestion flow, search flow, event flow, RBAC, observability, stack, decisions, limitations). 11.6 RBAC table read against `ROLE_AUDIENCES` in `services/knowledge/scope.py` (patient public; provider and front_desk public+staff; admin all three): identical, and the OD-2 exception is stated. `docs/erd.md` line 446 and `docs/erd.html` line 512 carry a `knowledge_db` section (role `knowledge_svc`, migrations `knowledge_0001` to `0003`). README has the Part B overview, service map, routes, ingest commands and limits. `docs/knowledge-retrieval-decisions.md` has PB-1 to PB-9; I parsed it: each of the nine has the same nine labelled fields including Assumptions, Tradeoffs and costs, Evidence, Decided by and Open or unverified. PB-3 names LangGraph and the LLM provider as Week 5 and unbuilt. Entries without an owner answer say "planner, pending owner acceptance". |
| 2a | SC2 first sentence: the Architecture & Decision dashboard shows the Part B decisions | VERIFIED (visual check pending, human item 2) | `docs/architecture-dashboard.html`: `v5 · Part B` marker, 37 PB-n occurrences, a "Part B decisions (Week 4)" group with nine cards, three Part B flow figures, six Part B Q&A answers, Phase 4 to 9 roadmap with Phase 9 the only active block and Phase 7 shown as `executed · verification human_needed`. Cards carry tradeoff and open-item rows. Structure guarded by `tests/docs/test_dashboard.py` (passes). Nobody has looked at the rendered page. |
| 2b | SC2 second sentence, first half: following the runbook re-embeds the corpus after a model change | VERIFIED | `docs/knowledge-runbook.md` "Re-embed after a model change" lists what changes together, backup and never-`down -v` prerequisites, steps with the `ingest_cli` command, the mixed-vector window, a derived 696 s estimate labelled not measured, and the dimension as a one-way door. Claim that the model is in every hash checked in code: `content_hash` in `services/knowledge/chunking/chunker.py` takes `ctx.model`; `_document_hash` in `services/knowledge/activities/ingest.py` includes `model`. `tests/knowledge/chunking/test_model_change_hash.py` passes. Not rehearsed on the live stack (stated in the runbook). |
| 2c | SC2 second sentence, second half: following the runbook "rolls back to the previous generation" | FAILED as literally worded; deviation awaiting owner acceptance (routed to human, NOT overridden) | Checked in code: `services/knowledge/repository/generations.py` has `activate_generation`, `retire_source`, `prune_retired` and `RETIRED_KEEP = {"document": 1, "catalog": 0}`; `services/knowledge/maintenance.py` has only purge, archive and `restore_purged_catalog` (pre-rollout archive, never applied). No function re-activates a retired generation. What the runbook offers: (a) a failed or killed run leaves the previous generation visible, backed by `tests/knowledge/ingest/test_kill_recovery.py`; (b) after activation, revert the four build args and `KNOWLEDGE_EMBEDDING_MODEL` and re-ingest, which builds a new generation and does not restore the old one. The runbook's "Known deviation from ROADMAP Phase 9 criterion 2" section says exactly this, and the dashboard Q&A and PROJECT.md OD-9-1 agree. The documentation is honest; the capability the criterion words imply does not exist. |
| 3 | SC3: the Part B PRD lists AI use cases, functional and non-functional requirements with the Phase 8 measured results, delivery milestones and a traceability table mapping each of the 26 requirements to code and tests; a test checks that every mapped path exists | VERIFIED | `docs/part-b-prd.md`: AI use cases table (five), functional requirements by group, NFR table (KNFR-01 met, KNFR-02 not met, KNFR-03 met, KNFR-04 not met, numbers match `docs/knowledge-nfr.md`), milestones table Phase 4 to 9, PB-1 to PB-9, limits. I independently parsed the table: 26 rows, the id set equals the 26 ids of the v2.0 section (RET-09 and RET-10 are deferred and correctly absent), and every backticked code and test path exists on disk (0 missing). `tests/docs/test_part_b_traceability.py` passes and states that it checks existence, not that tests pass. |
| 4 | Notes: the docs state only what the code does and what was measured, with unverified items next to the claims they qualify; no compliance claims; KNFR-02 and KNFR-04 stated as not met | VERIFIED | `grep` for compliant, certified, "in place" and "meets" claims in the PRD, runbook, architecture, decision record and README found no assertion that Emumba or the system meets HIPAA or ISO/IEC 27001:2022. The PRD, runbook and 11.6 each say the content is design intent on synthetic data and not assessed against any standard. No KNFR-02 or KNFR-04 "met" sentence found in architecture.md, README, the dashboard or the decision record (grep). The runbook header has Purpose, Objectives, Scope with HR, Admin, Finance, and IT & Cyber Security, and says it is a draft engineering runbook, not an approved SOP. No email, password-like string or PEM header in the PRD or runbook. |

**Score:** 4/5 truths verified; truth 2c awaiting owner acceptance of a recorded deviation.

### Suggested override (NOT applied)

The deviation is intentional and recorded, but the owner has not accepted it, so no override is applied and criterion 2 is not marked passed. If the owner accepts it, add this to this file's frontmatter and re-run verification:

```yaml
overrides:
  - must_have: "Following the runbook re-embeds the corpus after a model change and rolls back to the previous generation"
    reason: "Owner decision OD-9-1 (2026-12-14): document what exists, build no rollback tool, run no live rehearsal. Rollback is met only as the automatic rollback of a failed or killed run (one-transaction activation leaves the previous generation visible; tests/knowledge/ingest/test_kill_recovery.py) and, after a successful activation, the documented revert of the four embedder build args and KNOWLEDGE_EMBEDDING_MODEL followed by a full re-ingest, which builds a new generation with the previous model's content (docs/knowledge-runbook.md, 'Known deviation from ROADMAP Phase 9 criterion 2'). No tool re-activates the retained retired document generation, catalog sources keep none, and the runbook was not rehearsed on the live stack."
    accepted_by: "{owner}"
    accepted_at: "{ISO timestamp}"
```

If the owner rejects it, this becomes `gaps_found` with one gap: a re-activation path for the retained retired document generation (and a catalog answer, since catalog keeps none) plus a live rehearsal.

Status note: strictly, truth 2c is FAILED, which under the decision tree gives `gaps_found`. The status is `human_needed` because the orchestrator and owner directed that this item be treated as a deviation awaiting acceptance (Phase 8 precedent), the shortfall is an owner decision already made (OD-9-1), and only acceptance is outstanding. A rejection flips the status.

### Required Artifacts

| Artifact | Expected | Status | Details |
|----------|----------|--------|---------|
| `docs/part-b-prd.md` | KDOC-03 PRD | VERIFIED | 160 lines; all required sections; 26-row table parsed by a gate |
| `docs/architecture.md` section 11, `docs/architecture.html` | KDOC-01 | VERIFIED | 11.1 to 11.10; RBAC equal to code; HTML Part B view present |
| `docs/erd.md`, `docs/erd.html` | KDOC-01 | VERIFIED | `knowledge_db` section in both, kept equal by tests |
| `README.md` | KDOC-01 | VERIFIED | Part B overview, routes, settings, ingest and test, limits |
| `docs/knowledge-retrieval-decisions.md` | KDOC-01 | VERIFIED | PB-1 to PB-9 with nine fields each; Phase 9 part P9.1 to P9.3 |
| `docs/knowledge-runbook.md` | KDOC-02 | VERIFIED as documentation; see truth 2c | 172 lines; Purpose, Objectives, Scope; every command, flag and Schedule id guarded by a test |
| `docs/architecture-dashboard.html` | KDOC-02 | VERIFIED structurally; visual check pending | v5 marker, nine cards, three flows, six Part B answers |
| `tests/docs/test_part_b_{traceability,docs,readme_erd,decision_record,consistency}.py`, `test_knowledge_runbook.py`, `test_dashboard.py`, `tests/knowledge/chunking/test_model_change_hash.py` | Drift and honesty guards | VERIFIED | Substantive; all pass |

### Key Link Verification

| From | To | Via | Status | Details |
|------|----|-----|--------|---------|
| PRD trace table | code and test paths | backticked paths | WIRED | 26 rows, 0 missing paths (independent parse) |
| PRD trace ids | `.planning/REQUIREMENTS.md` v2.0 section | id set equality | WIRED | Gate passes; still passes after the KDOC edits below |
| architecture 11.6 RBAC | `ROLE_AUDIENCES` | test imports the code mapping | WIRED | Table read and compared by hand as well |
| runbook claims | `RETIRED_KEEP`, `ingest_cli`, Schedule ids, hash functions | ast reads in `test_knowledge_runbook.py` | WIRED | Names confirmed in code by me |
| README, architecture, PRD, dashboard | runbook, PRD, decision record | links and path mentions | WIRED | Cross-document guard passes |

### Data-Flow Trace (Level 4)

| Artifact | Data Variable | Source | Produces Real Data | Status |
|----------|---------------|--------|--------------------|--------|
| PRD NFR table | KNFR numbers | `docs/knowledge-nfr.md` rows | Yes, compared by `test_part_b_consistency.py` and the NFR consistency test | FLOWING |
| Dashboard cards and Q&A | numbers on PB cards | decision record and NFR page | Yes, a test requires each number to occur there | FLOWING |

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Phase 9 targeted tests (owner-directed fast check; run twice, before and after the REQUIREMENTS.md edit) | `.venv/bin/python -m pytest tests/docs tests/loadtest/test_knowledge_nfr_consistency.py tests/knowledge/chunking/test_model_change_hash.py -q` | 405 passed in 1.7 s both times | PASS |
| PRD trace table independent parse | inline Python: 26 rows, id set vs v2.0 section, every path exists | 26 rows, only RET-09 and RET-10 (deferred) differ, 0 missing paths | PASS |
| No tool re-activates a retired generation | grep of `services/knowledge/**` function names | none found | PASS (confirms deviation is real) |
| PB entries complete | inline Python over the PB section | 9 of 9 have nine labels incl. Assumptions and Tradeoffs and costs | PASS |

Skipped by owner directive: e2e, full suites, Docker Compose, browser, live rehearsal. Step 7c: no `probe-*.sh` declared by any Phase 9 plan; skipped.

### Requirements Coverage

| Requirement | Source Plan | Description | Status | Evidence |
|-------------|-------------|-------------|--------|----------|
| KDOC-01 | 09-02, 09-03, 09-04, 09-07 | Architecture docs, README and ERD describe the knowledge service; decision record justifies each stack choice with assumptions and tradeoffs | SATISFIED | Truth 1. Ticked in REQUIREMENTS.md by this verification. |
| KDOC-02 | 09-05, 09-06, 09-07 | Dashboard records the Part B decisions; a runbook explains how to re-embed on a model change and how to roll back | NOT TICKED (held for owner) | Dashboard decisions and re-embed are met (truths 2a, 2b). The runbook does explain rollback in the forms that exist, which reads close to the requirement wording, but the ROADMAP criterion 2 wording is stricter and its deviation (truth 2c) is awaiting the owner; the dashboard visual check (OP-1) is also open. Left unticked, row set to Pending with the reason. Tick it once the owner accepts the deviation and checks the page. |
| KDOC-03 | 09-01, 09-07 | Part B PRD with AI use cases, requirements, milestones, traceability | SATISFIED | Truth 3. Ticked in REQUIREMENTS.md by this verification. |

How the KDOC treatment was decided: OD-9-5 (plans never tick KDOC; the verifier does) is itself a planner resolution pending owner acceptance, so the ticks for KDOC-01 and KDOC-03 are reversible and recorded in the traceability rows with that caveat. KDOC-02 is not ticked because it is the one requirement whose roadmap criterion has an unaccepted deviation. No orphaned requirements: REQUIREMENTS.md maps only KDOC-01 to KDOC-03 to Phase 9 and all three are claimed by plans.

Residual wording to know about: `docs/part-b-prd.md` KDOC rows still read "documentation and guards in place; not yet verified; verification pending", and the Phase 9 row of the milestones table says "In progress". Tests pin that wording (`test_part_b_traceability.py` requires the phrase), so it was not edited here; update the wording and the test together when the owner closes OP-1 to OP-4.

### Anti-Patterns Found

| File | Line | Pattern | Severity | Impact |
|------|------|---------|----------|--------|
| all Phase 9 docs and tests | - | TBD, FIXME, XXX scan | none found | - |
| `docs/part-b-prd.md`, `docs/knowledge-runbook.md` | - | email, password-like string, PEM header | none found | - |
| `tests/knowledge/chunking/test_model_change_hash.py` | docstring of `test_the_hashes_differ_only_because_of_the_model` | overpromises slightly | Info | Recorded by the code reviewer as low; not acted on |
| `docs/knowledge-retrieval-decisions.md` P7.4, `README.md` demo commands | - | pre-existing owner email and `admin@example.com` placeholder | Info | Not added by Phase 9; allowed by `test_the_record_adds_no_email_address` |
| `docs/knowledge-runbook.md` | step 2 of "What changes together" | Compose sets `KNOWLEDGE_EMBEDDING_MODEL` only on the worker, so the runbook tells the operator to add it to `knowledge` | Warning | A real operational trap the runbook discloses rather than hides; the runbook was never rehearsed, so the procedure as a whole is unproven |
| `.planning/ROADMAP.md` | Phase 9 | still `[ ]` and "In Progress" | Info | Correct until the owner items close |

### Human Verification Required

1. **Criterion 2 deviation (OP-3).** Owner accepts or rejects the known deviation from "rolls back to the previous generation". Accept: add the suggested override above with name and date, re-run verification. Reject: request a re-activation path and a live rehearsal. Why human: acceptance of a roadmap deviation is the owner's call, and the override must not be applied until then.
2. **Dashboard visual check (OP-1).** Open `docs/architecture-dashboard.html` from disk. Expected: `v5 · Part B` in header and footer, one active roadmap block (Phase 9), nine readable PB cards, three legible flow figures, Part B Q&A expands. Why human: appearance.
3. **Planner resolutions (OP-2).** Accept or change OD-9-2, OD-9-3, OD-9-5 and the guard design, including the REQUIREMENTS.md and PROJECT.md wording edits and the KDOC ticks made here.
4. **D-15 acknowledgement (OP-4).** Acknowledge the full regression was not run in Phase 9 (OD-9-4). The owner runs it after Week 5. Wider-repo regression is unverified.

### Gaps Summary

No missing or stub artifacts, no unreferenced debt markers, no compliance claims, and no mapped path that does not exist. The single shortfall is the rollback half of ROADMAP criterion 2, which the runbook, dashboard, PROJECT.md and the gate record all disclose as a known deviation per owner decision OD-9-1; it is waiting on the owner's acceptance. Carried-forward items that are not Phase 9 gaps: KNFR-02 and KNFR-04 not met, embedder drills not run, Phase 7 verification human_needed, Debezium leg unverified, D-15 regression not run, and what Emumba actually operates (log retention, who may run a re-embed, any ISMS mapping) is unverified and belongs to the control owner.

---

_Verified: 2026-12-14T16:00:00Z_
_Verifier: Claude (gsd-verifier)_
