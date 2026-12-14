---
phase: 09-part-b-documentation-and-decision-record
verified: 2026-12-14T15:34:56Z
status: passed
score: 5/5 must-haves resolved: 4 verified, 1 passed by owner override (ROADMAP criterion 2, rollback half, accepted as a documented deviation; not a verified capability)
covered_files:
  - .planning/phases/09-part-b-documentation-and-decision-record/09-01-PLAN.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-01-SUMMARY.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-02-PLAN.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-02-SUMMARY.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-03-PLAN.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-03-SUMMARY.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-04-PLAN.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-04-SUMMARY.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-05-PLAN.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-05-SUMMARY.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-06-PLAN.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-06-SUMMARY.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-07-PLAN.md
  - .planning/phases/09-part-b-documentation-and-decision-record/09-07-SUMMARY.md
  - README.md
  - docs/architecture-dashboard.html
  - docs/architecture.html
  - docs/architecture.md
  - docs/erd.html
  - docs/erd.md
  - docs/knowledge-nfr.md
  - docs/knowledge-retrieval-decisions.md
  - docs/knowledge-runbook.md
  - docs/part-b-prd.md
  - tests/docs/test_dashboard.py
  - tests/docs/test_knowledge_runbook.py
  - tests/docs/test_part_b_consistency.py
  - tests/docs/test_part_b_decision_record.py
  - tests/docs/test_part_b_docs.py
  - tests/docs/test_part_b_readme_erd.py
  - tests/docs/test_part_b_traceability.py
  - tests/knowledge/chunking/test_model_change_hash.py
covered_digest: "v2:sha256:c75eff2762fbd5f27e68def523f38f78544ee683183d3161eb690da4e67f77f9"
behavior_unverified: 0
overrides_applied: 1
overrides:
  - must_have: "Following the runbook re-embeds the corpus after a model change and rolls back to the previous generation"
    reason: "Owner decision OD-9-1 (2026-12-14): document what exists, build no rollback tool, run no live rehearsal. Rollback is met only as the automatic rollback of a failed or killed run (one-transaction activation leaves the previous generation visible; tests/knowledge/ingest/test_kill_recovery.py) and, after a successful activation, the documented revert of the four embedder build args and KNOWLEDGE_EMBEDDING_MODEL followed by a full re-ingest, which builds a new generation with the previous model's content (docs/knowledge-runbook.md, 'Known deviation from ROADMAP Phase 9 criterion 2'). No tool re-activates the retained retired document generation, catalog sources keep none, and the runbook was not rehearsed on the live stack."
    accepted_by: "owner"
    accepted_at: "2026-12-14T15:28:20Z"
owner_resolutions:
  - id: OP-1
    resolved_on: "2026-12-14"
    owner_answer: "Dashboard visual check (docs/architecture-dashboard.html) approved."
  - id: OP-2
    resolved_on: "2026-12-14"
    owner_answer: "Planner resolutions OD-9-2, OD-9-3, OD-9-5 and the guard design accepted, including the REQUIREMENTS.md and PROJECT.md wording edits and the KDOC ticks."
  - id: OP-3
    resolved_on: "2026-12-14"
    owner_answer: "Criterion 2 deviation (OD-9-1) accepted; recorded as the override above."
  - id: OP-4
    resolved_on: "2026-12-14"
    owner_answer: "D-15 full non-e2e and e2e regression not run in Phase 9 (OD-9-4) acknowledged and accepted as a known deviation; the owner runs it after the Week 5 work."
accepted_deviations_not_passes:
  - "ROADMAP Phase 9 criterion 2, rollback half: accepted deviation (OD-9-1). No re-activation tool exists and the runbook was never rehearsed live. The criterion text in ROADMAP.md is not edited."
  - "D-15 full regression: not run (OD-9-4). The wider repo regression stays unverified until the owner runs it."
  - "Live rehearsal of the runbook: not done."
re_verification:
  previous_status: passed
  previous_score: "5/5 (4 verified, 1 by owner override)"
  reason: "Report went stale again: commit d3fe993 (ROADMAP and STATE completion) edited one covered file, docs/part-b-prd.md, only the Phase 9 row of the Delivery milestones table (status 'Verified 2026-12-14 ... ROADMAP completion pending' and date '-' became 'Complete, with an accepted deviation ... ' and '2026-12-14'). Earlier staleness: owner-acceptance commits 7110e73 and 5f395f8 edited docs/knowledge-runbook.md, docs/knowledge-retrieval-decisions.md, docs/part-b-prd.md, docs/architecture-dashboard.html and three guard tests. No verdict changed in this pass."
  gaps_closed: []
  gaps_remaining: []
  regressions: []
---

# Phase 9: Part B Documentation and Decision Record Verification Report

**Phase Goal:** A mentor can understand and challenge the Week 4 design from the repository alone. The architecture docs, README and ERD describe the knowledge service as built. The decision record justifies each choice against the defined stack. The Architecture & Decision dashboard and a re-embed and rollback runbook are current. A Part B PRD maps every requirement to code and tests.
**Verified:** 2026-12-14T15:34:56Z
**Status:** passed (one criterion carried as an owner-accepted deviation, see Override applied)
**Re-verification:** Yes, after commit d3fe993, which changed one covered file (`docs/part-b-prd.md`, Phase 9 milestones row only; ROADMAP and STATE were also edited but are not covered files). The previous report was `passed` with no `gaps:`; there were no failed items to close. This pass re-read the d3fe993 diff, re-ran the fast checks, re-read ROADMAP, and confirmed the edit changes no verdict. The criterion 2 override and OP-1 to OP-4 are carried forward unchanged.

## Goal Achievement

The documents exist, are substantive, name only things that exist in the code, and state the unfavourable facts plainly (KNFR-02 and KNFR-04 not met, drills not run, D-15 not run, Debezium leg unverified). Three of the four ROADMAP criteria sentences are met in the repository. One is not met as literally worded: after a successful activation there is no way to "roll back to the previous generation". The runbook says so and records it as a known deviation (OD-9-1). The owner accepted that deviation on 2026-12-14, so it is carried as an applied override. The override accepts the shortfall; it does not make the capability exist.

### Observable Truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | SC1: `docs/architecture.md`, the README and the ERD describe the knowledge service, its data flow, event flow and RBAC as built; a decision record justifies each of the nine choices against the defined stack with assumptions and tradeoffs | VERIFIED | `docs/architecture.md` section 11 has 11.1 to 11.10 (services, component diagram, ingestion flow, search flow, event flow, RBAC, observability, stack, decisions, limitations). The 11.6 RBAC table was read against `ROLE_AUDIENCES` in `services/knowledge/scope.py` (patient public; provider and front_desk public+staff; admin all three) and the rule order against the `resolve_scope` docstring and code: identical, OD-2 exception stated. `docs/erd.md` section "knowledge_db (Part B, Phases 4 to 7)" covers all five model tables (`generations`, `documents`, `chunks`, `dirty_sources`, `processed_events`; checked against `__tablename__` in `services/knowledge/repository/models.py`); `docs/erd.html` names the same five; three migrations `knowledge_0001` to `0003` exist. README carries Part B overview, routes, settings, limits, and states KNFR-02 and KNFR-04 not met (lines 751, 755). `docs/knowledge-retrieval-decisions.md` has PB-1 to PB-9; parsed: each of the nine has Decision, Defined stack, Alternatives considered, Why this, Assumptions, Tradeoffs and costs, Evidence, Decided by, Open or unverified. PB-3 names LangGraph and the LLM provider as Week 5 and unbuilt. Entries without an owner answer say "pending owner acceptance". The 5f395f8 edits to this file only change acceptance status wording. |
| 2a | SC2 first sentence: the Architecture & Decision dashboard shows the Part B decisions | VERIFIED (owner visual check approved 2026-12-14, OP-1) | `docs/architecture-dashboard.html`: `v5 · Part B` marker (lines 385, 1977), a "Part B decisions (Week 4)" group (line 820), 37 PB- occurrences, KNFR-02 and KNFR-04 stated not met (lines 426, 918, 1489, 1602, 1893), Phase 7 shown as verification `human_needed`, which matches `07-VERIFICATION.md` (`status: human_needed`). Structure guarded by `tests/docs/test_dashboard.py` (passes). Rendered appearance was not checked by this verifier; the owner approved it (OP-1). The only change since the last report is one sentence in the Q&A (deviation now "accepted on 2026-12-14"). |
| 2b | SC2 second sentence, first half: following the runbook re-embeds the corpus after a model change | VERIFIED | `docs/knowledge-runbook.md` "Re-embed after a model change" lists what changes together (four embedder build args, `KNOWLEDGE_EMBEDDING_MODEL`, `SUPPORTED_MODELS`, relevance pins), prerequisites, steps, the mixed-vector window, and a derived 696 s estimate labelled not measured. Claim that the model is in every hash checked in code: `content_hash(text, CHUNKER_VERSION, ctx.model, ctx.audience, ctx.clinic_id, page)` in `services/knowledge/chunking/chunker.py`; `_document_hash` in `services/knowledge/activities/ingest.py` includes `model`. Schedule ids `knowledge-catalog-sync-drain` and `knowledge-catalog-sync-full` exist in `services/knowledge/schedules.py` and `worker.py`. `tests/knowledge/chunking/test_model_change_hash.py` passes. Not rehearsed on the live stack (stated in the runbook). |
| 2c | SC2 second sentence, second half: following the runbook "rolls back to the previous generation" | FAILED as literally worded; PASSED BY OWNER OVERRIDE (OD-9-1, accepted 2026-12-14T15:28:20Z). An accepted deviation, not a pass of the literal wording | Re-checked in code: `services/knowledge/repository/generations.py` has `activate_generation` (flips a fully embedded building generation to active, retires the old one), `retire_source`, `prune_retired`, and `RETIRED_KEEP = {"document": 1, "catalog": 0}`; `services/knowledge/maintenance.py` has purge, archive and `restore_purged_catalog` (pre-rollout archive). No function re-activates a retired generation. What the runbook offers: (a) a failed or killed run leaves the previous generation visible; (b) after activation, revert the build args and the setting and re-ingest, which builds a new generation and does not restore the old one. The runbook section "Known deviation from ROADMAP Phase 9 criterion 2" says exactly this and now records the owner acceptance. The documentation is honest; the capability the criterion wording implies does not exist. |
| 3 | SC3: the Part B PRD lists AI use cases, functional and non-functional requirements with the Phase 8 measured results, delivery milestones and a traceability table mapping each of the 26 requirements to code and tests; a test checks that every mapped path exists | VERIFIED | `docs/part-b-prd.md` has Summary, AI use cases, Functional requirements, Non-functional requirements (measured 2026-12-14), Delivery milestones, Part B decisions, Feature traceability, Limits. Independent parse this pass: 26 rows, 26 unique ids, the id set equals the 26 ids of the `## v2.0 Requirements` section of REQUIREMENTS.md (none missing, none extra; RET-09 and RET-10 are deferred and absent), 163 backticked code, test and doc paths checked, 0 missing, and every `::test_name` suffix occurs in its file. NFR verdicts match `08-NFR-MEASUREMENTS.json` (`KNFR-01 met, KNFR-02 not met, KNFR-03 met, KNFR-04 not met`) and the numbers (hit@3 0.6389, hit@5 0.6944, MRR 0.5542, 68 ok rounds) occur in `docs/knowledge-nfr.md`. `tests/docs/test_part_b_traceability.py` passes and says it checks existence, not that tests pass. The 5f395f8 edit updated the KDOC status cells and the milestones row; d3fe993 then changed the Phase 9 milestones row to "Complete, with an accepted deviation: criterion 2 rollback half (no re-activation tool, no live rehearsal); D-15 not run" with date 2026-12-14. That matches ROADMAP.md (checkbox `[x]`, Progress row `Complete | 2026-12-14`), still states the deviation and D-15 plainly, and touches no requirement id, path or NFR verdict, so the 26-row traceability result above is unchanged (guard tests pass). |
| 4 | Notes: the docs state only what the code does and what was measured, with unverified items next to the claims they qualify; no compliance claims; KNFR-02 and KNFR-04 stated as not met | VERIFIED | Grep across the PRD, runbook, architecture.md and .html, decision record, README, dashboard and ERD for compliant, certified, certification, "meets HIPAA/ISO", "controls in place": no assertion that Emumba or the system meets any standard (the only "in place" hits are ordinary prose such as "previous generation stays in place" and a sentence that says nothing here claims a control is in place). No sentence found that states KNFR-02 or KNFR-04 met; both are stated not met in README, architecture 11.5 and 11.10, the dashboard and the PRD. Runbook header has Purpose, Objectives and Scope with HR, Admin, Finance, and IT & Cyber Security, says it is a draft engineering runbook, not an approved SOP, claims no control, and leaves ISMS fit to the control owner. No PEM header, key-like string or password assignment in the PRD or runbook. |

**Score:** 5/5 truths resolved: 4 verified; truth 2c passed by owner override (accepted deviation, the literal capability does not exist). D-15 not run and the live rehearsal not done are accepted deviations, not passes.

### Override applied

The owner accepted the criterion 2 deviation in chat on 2026-12-14 (OP-3). The override is in this file's frontmatter (`overrides`, `accepted_by: owner`, `accepted_at: 2026-12-14T15:28:20Z`), carried forward verbatim from the report at commit 7110e73. The ROADMAP criterion text is not edited.

What the override accepts, stated plainly: after a successful activation there is no tool that rolls back to the previous generation. Rollback is met only as the automatic rollback of a failed or killed run and as the documented revert-and-re-ingest. The runbook was not rehearsed on the live stack. The override changes how the shortfall is classified, not what the code does.

Status note: strictly, truth 2c is FAILED as literally worded. Status is `passed` because the owner accepted the deviation, and for no other reason. A reader should not infer that a rollback tool exists.

### Deferred Items

None. No later phase of the milestone is scheduled to build a re-activation tool; the Phase 9 gap is an owner-accepted deviation, not a deferral.

### Advisory (New Scope, Unevidenced)

None. No new-scope finding was raised in this re-verification pass.

### Required Artifacts

| Artifact | Expected | Status | Details |
|----------|----------|--------|---------|
| `docs/part-b-prd.md` | KDOC-03 PRD | VERIFIED | All required sections; 26-row table independently parsed; paths and test names exist |
| `docs/architecture.md` section 11, `docs/architecture.html` | KDOC-01 | VERIFIED | 11.1 to 11.10; RBAC equal to code; HTML Part B view present |
| `docs/erd.md`, `docs/erd.html` | KDOC-01 | VERIFIED | `knowledge_db` section in both; all five model tables named |
| `README.md` | KDOC-01 | VERIFIED | Part B overview, routes, settings, ingest and test, limits; KNFR-02 and KNFR-04 not met |
| `docs/knowledge-retrieval-decisions.md` | KDOC-01 | VERIFIED | PB-1 to PB-9 with the nine labelled fields each; Phase 9 part P9.1 to P9.3 records the owner acceptances |
| `docs/knowledge-runbook.md` | KDOC-02 | VERIFIED as documentation; see truth 2c | Purpose, Objectives, Scope; commands, flags and Schedule ids guarded by a test and confirmed in code |
| `docs/architecture-dashboard.html` | KDOC-02 | VERIFIED structurally; owner visual check approved 2026-12-14 | v5 marker, Part B decisions group, KNFR-02 and KNFR-04 not met |
| `tests/docs/test_part_b_{traceability,docs,readme_erd,decision_record,consistency}.py`, `test_knowledge_runbook.py`, `test_dashboard.py`, `tests/knowledge/chunking/test_model_change_hash.py` | Drift and honesty guards | VERIFIED | Substantive; no skip, xfail or importorskip markers; all pass |

### Key Link Verification

| From | To | Via | Status | Details |
|------|----|-----|--------|---------|
| PRD trace table | code and test paths | backticked paths and `::` names | WIRED | 26 rows, 163 paths, 0 missing (independent parse) |
| PRD trace ids | `.planning/REQUIREMENTS.md` v2.0 section | id set equality | WIRED | 26 equals 26 |
| architecture 11.6 RBAC | `ROLE_AUDIENCES` | test imports the code mapping | WIRED | Table also compared by hand |
| runbook claims | `RETIRED_KEEP`, `ingest_cli`, Schedule ids, hash functions | ast reads in `test_knowledge_runbook.py` | WIRED | Names confirmed in code by me |
| README, architecture, PRD, dashboard | runbook, PRD, decision record | links and path mentions | WIRED | Cross-document guard passes |
| REQUIREMENTS.md KDOC-01..03 | this report | checkbox and traceability rows | WIRED | Lines 52 to 54 ticked `[x]`; traceability rows 110 to 112 read Complete; KDOC-02 carries the accepted-deviation note. Consistent with the findings above |

### Data-Flow Trace (Level 4)

| Artifact | Data Variable | Source | Produces Real Data | Status |
|----------|---------------|--------|--------------------|--------|
| PRD NFR table | KNFR verdicts and numbers | `docs/knowledge-nfr.md`, `08-NFR-MEASUREMENTS.json` | Yes; verdicts re-read from the JSON this pass | FLOWING |
| Dashboard cards and Q&A | numbers on PB cards | decision record and NFR page | Yes; a test requires each number to occur there | FLOWING |

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Phase 9 targeted tests (owner-directed fast check) | `.venv/bin/python -m pytest tests/docs tests/loadtest/test_knowledge_nfr_consistency.py tests/knowledge/chunking/test_model_change_hash.py -q` | 408 passed in 1.69 s (re-run after d3fe993; count unchanged) | PASS |
| PRD trace table independent parse | inline Python `-I`: rows, id set vs v2.0 section, paths, test names | 26 rows, 0 id differences, 163 paths, 0 missing | PASS |
| No tool re-activates a retired generation | read of `services/knowledge/repository/generations.py` and `maintenance.py` function lists | none found | PASS (confirms the deviation is real) |
| PB entries complete | inline Python over the PB section | 9 of 9 have the labelled fields incl. Assumptions and Tradeoffs and costs | PASS |

Skipped by owner directive: e2e, full suites, Docker Compose, browser, live rehearsal. Step 7c: no `probe-*.sh` declared by any Phase 9 plan; skipped.

### Requirements Coverage

| Requirement | Source Plan | Description | Status | Evidence |
|-------------|-------------|-------------|--------|----------|
| KDOC-01 | 09-02, 09-03, 09-04, 09-07 | Architecture docs, README and ERD describe the knowledge service; decision record justifies each stack choice with assumptions and tradeoffs | SATISFIED | Truth 1. Ticked in REQUIREMENTS.md (line 52). |
| KDOC-02 | 09-05, 09-06, 09-07 | Dashboard records the Part B decisions; a runbook explains how to re-embed on a model change and how to roll back | SATISFIED WITH ACCEPTED DEVIATION | Truths 2a and 2b verified; the runbook explains rollback in the forms that exist (truth 2c, owner override). Ticked in REQUIREMENTS.md (line 53) with the accepted-deviation note kept in its traceability row (line 111). |
| KDOC-03 | 09-01, 09-07 | Part B PRD with AI use cases, requirements, milestones, traceability | SATISFIED | Truth 3. Ticked in REQUIREMENTS.md (line 54). |

REQUIREMENTS.md maps only KDOC-01 to KDOC-03 to Phase 9 and all three are claimed by plans, so there are no orphaned requirements. No requirement fix was needed in this pass.

### Anti-Patterns Found

| File | Line | Pattern | Severity | Impact |
|------|------|---------|----------|--------|
| all Phase 9 docs and guard tests | - | TBD, FIXME, XXX scan | none found | - |
| `docs/part-b-prd.md`, `docs/knowledge-runbook.md` | - | email, password-like string, PEM header | none found | - |
| Phase 9 guard tests | - | skip, xfail, importorskip | none found | No disabled test on a KDOC requirement |
| `tests/knowledge/chunking/test_model_change_hash.py` | docstring of `test_the_hashes_differ_only_because_of_the_model` | overpromises slightly | Info | Recorded earlier by the code reviewer as low; not acted on |
| `docs/knowledge-retrieval-decisions.md` P7.4, `README.md` demo commands | - | pre-existing owner email and `admin@example.com` placeholder | Info | Not added by Phase 9; allowed by `test_the_record_adds_no_email_address` |
| `docs/knowledge-runbook.md` | step 2 of "What changes together" | Compose sets `KNOWLEDGE_EMBEDDING_MODEL` only on the worker, so the runbook tells the operator to add it to `knowledge` | Warning | A real operational trap the runbook discloses rather than hides; the procedure as a whole was never rehearsed, so it is unproven |
| `.planning/ROADMAP.md` | Phase 9 | marked `[x]` Complete, 2026-12-14 by d3fe993 (was "In Progress" in the previous report) | Info | Now consistent with the PRD milestones row; criterion 2 text in ROADMAP is unedited; not edited here |

### Human Verification Required

None outstanding. The four items raised by the first report (dashboard visual check, planner resolutions, criterion 2 deviation, D-15) were resolved by the owner on 2026-12-14 (below).

### Owner resolutions (all four resolved 2026-12-14, in chat)

1. **OP-1, dashboard visual check:** approved by the owner. The rendered appearance of `docs/architecture-dashboard.html` was checked by the owner, not by this verifier or any test.
2. **OP-2, planner resolutions:** OD-9-2, OD-9-3, OD-9-5 and the guard design accepted, including the REQUIREMENTS.md and PROJECT.md wording edits and the KDOC ticks.
3. **OP-3, criterion 2 deviation (OD-9-1):** accepted; recorded as the override in the frontmatter. This is an accepted deviation, not a pass of the literal wording.
4. **OP-4, D-15:** the owner accepted that the full non-e2e and e2e regression was not run in Phase 9 (OD-9-4) and will run it after the Week 5 work. This is an accepted deviation; wider-repo regression is still unverified.

Still not done and not claimed: the live rehearsal of the runbook, a rollback or re-activation tool, the D-15 regression, the embedder drills. OD-7-2 to OD-7-8 and the P8.6 items were not addressed by the owner and stay pending owner acceptance.

### Gaps Summary

No missing or stub artifacts, no unreferenced debt markers, no compliance claims, no regression against the previous report, and no mapped path that does not exist. The single shortfall is the rollback half of ROADMAP criterion 2, which the runbook, dashboard, PROJECT.md, the decision record and the PRD all disclose as a known deviation (OD-9-1); the owner accepted it on 2026-12-14. Carried-forward items that are not Phase 9 gaps: KNFR-02 and KNFR-04 not met, embedder drills not run, Phase 7 verification `human_needed`, Debezium leg unverified, D-15 regression not run, and what Emumba actually operates (log retention, who may run a re-embed, any ISMS mapping) is unverified and belongs to the control owner.

Timestamp note: the previous report was stamped 2026-12-14T16:00:00Z, which is later than the override's `accepted_at` of 15:28:20Z and later than this host's clock at verification time (15:32:41Z). This report uses the host clock.

---

_Verified: 2026-12-14T15:34:56Z_
_Verifier: Claude (gsd-verifier)_
