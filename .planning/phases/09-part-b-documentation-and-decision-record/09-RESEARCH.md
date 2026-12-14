# Phase 9: Part B Documentation and Decision Record - Research

**Researched:** 2026-12-14
**Domain:** Repository documentation, decision record, static HTML dashboard, operator runbook and a requirement-to-code-and-test traceability gate for the Part B knowledge service (a documentation and test phase, no product code)
**Confidence:** HIGH for what exists and what the guards enforce (every claim below was read in this session); MEDIUM for the plan decomposition (a recommendation); the runbook's rollback semantics were LOW until the owner answered OD-9-1 (answered 2026-12-14: Option A; see Open Questions (RESOLVED)).

Provenance tags: `[VERIFIED: path:lines]` means I opened the file this session and quote the value verbatim; `[CITED: path]` means read in this session but a prose or aggregate claim, not a single discrete value; `[ASSUMED]` means not verified (collected in the Assumptions Log). No external web source was needed: every finding is repo-internal, so no Context7 or web lookup was made and no package is recommended.

<user_constraints>
## User Constraints

No `09-CONTEXT.md` exists. The owner chose to plan this phase without a discuss step. The constraints below come from the orchestrator's spawn message and from the project files, and the planner must treat them as locked.

### Locked (orchestrator-supplied)
- Requirements this phase MUST address: KDOC-01, KDOC-02, KDOC-03.
- Docs may only state what the code does and what was measured. Items that were not verified are listed next to the claim they qualify (v1.0 practice, ROADMAP Phase 9 note).
- Phase 8 results must be represented plainly: KNFR-02 and KNFR-04 are NOT MET, the embedder outage and slow-stage drills were NOT RUN, and the D-15 full regression was NOT RUN. Phase 7 is still `human_needed`.
- Org rule: do not claim a control is "in place" or "implemented" for Emumba. ISO 27001 / HIPAA mapping, if any is written, is a draft pending verification with the control owner and names the clause or control ID to be checked against the official text.

### Claude's Discretion
Everything else (file layout, wave split, test design). Recommendations are in the sections below, with owner decisions OD-9-1 to OD-9-5 flagged in Open Questions.

### Deferred / Out of Scope
- Week 5 assistant, streaming, AI monitoring, LLM provider calls, LangGraph agents (REQUIREMENTS.md "Out of Scope" and AST-01..).
- RET-09 hybrid search and RET-10 explain mode (Future Requirements).
- Closing the v1.0 gaps (Phases 3.1 and 3.2) and fixing any Phase 6 to Phase 8 defect. This phase documents defects; it does not fix them (D-16 of Phase 8 applies by analogy: list, do not fix).
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description (REQUIREMENTS.md:52-54) | Research Support |
|----|-------------|------------------|
| KDOC-01 | `docs/architecture.md`, the README and the ERD describe the knowledge service, its data flow, event flow and RBAC model, with a decision record that justifies each stack choice (pgvector, local embedding model, own retrieval code plus LangChain adapter now and LangGraph plus LLM provider in Week 5, Temporal over Celery, separate embedder, de-identification and the appointment interpretation, availability as templates, SQL-level authorization, sync-plus-event freshness), with assumptions and tradeoffs | "What already exists" and "What is missing" tables; the nine-decision source map; the drift-guard design in Architecture Patterns |
| KDOC-02 | The Architecture & Decision dashboard records the Part B decisions, and a runbook explains how to re-embed on a model change and how to roll back | Dashboard anatomy and the test edits it forces; the runbook fact base and the OD-9-1 finding (there is no re-activation tool) |
| KDOC-03 | A Part B PRD section lists the AI use cases, functional and non-functional requirements, delivery milestones and feature traceability (each requirement mapped to code and tests) | The verified candidate trace map (23 of 26 rows), the gate design, the honest-status rules |
</phase_requirements>

## Project Constraints (from CLAUDE.md)

Extracted from `./.claude/CLAUDE.md` (project) and `~/.claude/CLAUDE.md` (global Atlas rules):

- GSD workflow: file edits happen through a GSD command (`/gsd-execute-phase` for planned work). Research writes only the RESEARCH.md.
- Mandated stack stays (Python, FastAPI, PostgreSQL, a NoSQL DB, Redis, Celery + RabbitMQ, Kafka + Schema Registry, Temporal, Compose, Prometheus + Grafana, Jaeger, OTel). Deviations must be justified. For this phase that is exactly the decision record's job: justify pgvector, a local embedder, own retrieval code, etc. against the defined stack.
- "Defensible architecture reasoning is a graded deliverable alongside working code"; the deliverable list names README (overview, architecture diagram, setup, API overview, stack) and technical docs (service breakdown, data and event flows, key design decisions, assumptions and tradeoffs).
- Atlas global rules: never log PHI, never expose secrets, never modify production config without approval, always document Semgrep status for FE and BE changes, never skip the code-review gate (`atlas-code-reviewer-agent`). The new test modules are Python, so the Semgrep and review gate (as in 06-10, 07-10, 08-09) applies to them.
- Organization instructions: no Zoho recommendations (none apply); ISO 27001 / SOC 2 content must separate (a) what the standard requires, (b) general best practice, (c) what Emumba actually does, with (c) flagged unverified; do not claim a control is implemented on Emumba's behalf; name clause or control IDs and recommend verification against the official text; SOP-shaped documents use Purpose, Objectives, Scope at the top with Scope listing HR, Admin, Finance, IT and Cyber Security (see OD-9-3 for whether the runbook counts); data handling: do not echo secrets or internal hostnames (see Security Domain).

## Summary

Phase 9 writes no product code. It produces five artifacts and the tests that keep them honest: (1) Part B sections in `docs/architecture.md`, `docs/architecture.html`, `docs/erd.md`, `docs/erd.html` and `README.md`; (2) one consolidated decision record covering the nine named choices; (3) an updated Architecture & Decision dashboard (`docs/architecture-dashboard.html`, hand-edited HTML, no generator exists); (4) a re-embed and rollback runbook; (5) a Part B PRD with a requirement-to-code-and-tests table and a gate test. The existing documents say almost nothing about the knowledge service today: `docs/architecture.md`, the README and the ERD mention it only through the Phase 7 consumer edits, and none of them draws the `knowledge`, `knowledge-worker`, `knowledge-consumer` or `embedder` services or `knowledge_db`. The decision record and NFR page already exist for Phases 6 to 8 (`docs/knowledge-retrieval-decisions.md`, 475 lines; `docs/knowledge-nfr.md`, 100 lines) but the Phase 4 and 5 decisions live only in `.planning/PROJECT.md`, `04-CONTEXT.md` and `05-CONTEXT.md`.

The dominant planning risk is not writing volume, it is the guard tests already in the repo. `tests/docs/test_phase3_docs.py` treats everything from the `## 10. Phase 3: event backbone` heading to the end of `architecture.md` as "Phase 3 markdown" and checks every backticked event type, ALL_CAPS setting, metric name, topic and script in it against the code; `tests/docs/test_dashboard.py` hard-codes the `v4 · Phase 3` marker and "exactly one active roadmap phase"; the README settings table is parsed between two literal markers. New Part B text appended to those files falls under those checks automatically. That is useful (free drift detection) and dangerous (a wrong insertion point breaks an unrelated test). The plan must edit the two test files deliberately, in one plan each, as plan 03-19 did.

The second risk is honesty. The traceability gate proves a path exists and a test function is defined; it does not prove the test passes, and Phase 8 ran only targeted tests (D-15). The PRD must say so, must carry KNFR-02 and KNFR-04 as not met and the drills as not run, and must not turn the owner's accepted overrides into "met". The third finding changes the shape of KDOC-02: **there is no code that re-activates a retired generation** (grep of `services/knowledge`, `services/embedder`, `libs`, `scripts`: no rollback or reactivate verb), catalog sources keep zero retired generations, and search does not filter by `chunks.model`. A runbook can honestly document re-embed after a model change and the automatic rollback of a failed run; "roll back to the previous generation" after activation is only possible by re-ingesting with the old model, or by an untested manual step, unless the owner wants a small tool built (OD-9-1).

**Primary recommendation:** Write the PRD and its gate first (it is the spine and the cheapest to verify), put all Part B architecture text in a new `## 11.` section placed after section 10 with every name guarded by a new `tests/docs/test_part_b_docs.py`, extend `docs/knowledge-retrieval-decisions.md` with a front section for the nine stack decisions rather than creating a second record, write the runbook against only commands that exist, and update the dashboard last together with a deliberate rewrite of the four brittle `test_dashboard.py` assertions.

## Architectural Responsibility Map

Tiers here are repository artifacts, not runtime tiers (this phase has no runtime capability).

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| Describe the knowledge service as built (architecture, data flow, event flow, RBAC) | `docs/architecture.md` (source), `docs/architecture.html` (mirror) | README overview | The two files are hand-written mirrors; there is no generator and no sync test, so the plan must update both and add one cross-check |
| Describe `knowledge_db` | `docs/erd.md` (Mermaid), `docs/erd.html` (hand HTML) | none | Existing ERD tests already check migration revision, index and table names against code |
| Justify each stack choice with assumptions and tradeoffs | `docs/knowledge-retrieval-decisions.md` | dashboard decision cards | One record, the dashboard cards summarise it and link to it |
| Show Part B decisions to a mentor | `docs/architecture-dashboard.html` | none | Self-contained static HTML, guarded by `tests/docs/test_dashboard.py` |
| Operate re-embed and rollback | `docs/knowledge-runbook.md` (new) | existing CLIs `ingest_cli`, `maintenance`, `scripts/pg_backup.sh` | The runbook may only name commands that exist; a test proves they do |
| Map requirements to code and tests | PRD file (`docs/part-b-prd.md`, new) | `.planning/REQUIREMENTS.md` (status ticks belong to the verifier) | The gate parses the PRD table, so the table is the single source |
| Detect drift between prose and code | `tests/docs/` (new modules) | `tests/loadtest/test_knowledge_nfr_consistency.py` (existing) | Same pattern as plans 03-18, 03-20 and 08-01 |

## What Already Exists (read this session)

| Artifact | State | Evidence |
|----------|-------|----------|
| `docs/knowledge-retrieval-decisions.md` | Phases 6, 7 and 8 decisions, numbers and open items, with per-decision "Decided by" and "pending owner acceptance" lists (P7.4, P8.6). Titled "Phase 6 to Phase 8". Phases 4 and 5 are absent. No test references the file | [CITED: docs/knowledge-retrieval-decisions.md, 475 lines; `grep -rn knowledge-retrieval-decisions tests` returned nothing] |
| `docs/knowledge-nfr.md` | KNFR-01..04 definitions, machine-readable `key | value | unit` table, measured verdicts, host state, single samples, honesty rule. Guarded by `tests/loadtest/test_knowledge_nfr_consistency.py` against `loadtest/knowledge_nfr.json` | [CITED: docs/knowledge-nfr.md:22-27 status column] |
| `docs/architecture.md` (1632 lines) | Title says "Part A / Phase 3". Knowledge appears only at the `knowledge-index` consumer, the provider topic row, the DLQ row and the Phase 7 limitation bullets (lines 568, 816, 1004, 1006, 1052, 1134, 1579). No diagram, service-table row, data flow, RBAC section or stack row for Part B | [VERIFIED: grep of `knowledge|pgvector|embedd` over architecture.md, README.md, erd.md] |
| `docs/architecture.html` (452 lines), `docs/erd.html` (575 lines), `docs/erd.md` (570 lines) | Phase 3 era. ERD has no `knowledge_db` section | [CITED: headings listed by grep] |
| `README.md` (671 lines) | Title "(Part A)"; "What exists today" table, service map, API overview and settings tables have no knowledge row; `Prometheus scrapes 20 targets` and `four Grafana dashboards` are now stale (five dashboards, more jobs) | [CITED: README.md:1, 44; `ls infra/grafana/dashboards` shows five files] |
| `docs/architecture-dashboard.html` (1605 lines) | Seven sections (`overview`, `architecture`, `decisions`, `patterns`, `flows`, `qa`, `roadmap`), 30 `details.qa` blocks, no `<table>`, cards use `kv` rows. Header says Part A, marker `v4 · Phase 3`, roadmap block says Phase 3 is "active ... phase gate pending" although v1.0 shipped 2026-12-06. No Part B content | [VERIFIED: docs/architecture-dashboard.html:385 and 1599 `v4 · Phase 3`; 1586-1591 Phase 3 block] |
| Dashboard generator | **None.** The footer reads "Source of truth: docs/architecture-dashboard.html · updated per phase"; the only guard is `tests/docs/test_dashboard.py` (419 lines) | [VERIFIED: docs/architecture-dashboard.html:1600; `ls scripts tools` shows no generator] |
| v1.0 traceability gate | `tests/docs/test_requirement_traceability.py` holds `PHASE2_TRACE` and `PHASE3_TRACE` dicts of requirement id to **test files only** and asserts existence plus a `def test_` regex; it reads `.planning/milestones/v1.0-REQUIREMENTS.md` | [VERIFIED: tests/docs/test_requirement_traceability.py:112-114] `assert path.is_file(), f"{requirement}: {relative} does not exist"` / `assert re.search(r"^\s*(async\s+)?def test_", path.read_text(), re.MULTILINE)` |
| v1.0 "PRD" | The PRD is `.planning/REQUIREMENTS.md` (later archived to `.planning/milestones/v1.0-REQUIREMENTS.md`); `docs/nfr.md` calls it "the PRD (`.planning/REQUIREMENTS.md`)". Part B has no PRD file with AI use cases or milestones; REQUIREMENTS.md's traceability table maps requirement to phase and status only, not to code and tests | [CITED: docs/nfr.md:3; REQUIREMENTS.md:85-112] |
| Re-embed or rollback tooling | `services/knowledge/maintenance.py` has `purge-retired-catalog`, `archive-retired-catalog`, `restore-purged-catalog` (archive-first, dry run by default). `ingest_cli` has `--document`, `--catalog`, `--catalog-only`, `--include-image-only`. `scripts/pg_backup.sh` and `scripts/pg_restore_volume.sh` exist. **No re-activation, rollback or re-embed verb exists** | [VERIFIED: `grep -rniE "rollback|reactivate|re-embed" services/knowledge services/embedder libs scripts` matched only docstrings, `maintenance.py:29`, `generations.py:392` and `pg_restore_volume.sh`] |
| Reference ERD/architecture guards | See Pitfalls 1 to 6 below | [VERIFIED: tests/docs/test_phase3_docs.py, read in full] |
| Baseline | `tests/docs` plus `test_knowledge_nfr_consistency.py`: 189 passed in 1.20 s. `test_bar_pins`, `test_grafana_provisioning`, `test_prometheus_config`, `test_compose_knowledge`, `test_service_isolation`: 113 passed in 3.14 s (stack up) | [VERIFIED: pytest run this session] |

## What Is Missing (the gap list the plans must close)

1. Part B in `architecture.md`/`.html`: component diagram, service-table rows for `knowledge`, `knowledge-worker`, `knowledge-consumer`, `embedder`, ingestion flow, search flow, freshness flow (sync plus event), RBAC table, observability, limitations, a stack row for pgvector and the embedder.
2. `knowledge_db` in `erd.md`/`erd.html`: `generations`, `documents`, `chunks`, `dirty_sources`, `processed_events`; migrations `knowledge_0001_baseline`, `knowledge_0002_chunks`, `knowledge_0003_freshness`.
3. README: title and intro, "What exists today" rows, service-map lines, API rows (`/api/knowledge/search`, `/api/knowledge/status`), settings table for the knowledge variables, how to ingest, the real-model gate, the Part B test commands, stack and known limitations. Also the two stale counts above.
4. Decision record for Phases 4 and 5 (pgvector, embedder model and topology, de-identification and appointment interpretation, availability as templates, Temporal over Celery) and a front summary tying all nine named choices to the mandated stack with assumptions and tradeoffs.
5. Dashboard: Part B marker, header, overview, architecture section note, nine decision cards, search, ingestion and freshness flow figures, Q&A entries, roadmap blocks for Phases 4 to 9, and removal of the "Phase 3 active" block.
6. Runbook (new file) and its guard.
7. PRD file and the Part B traceability gate.
8. Stale wording fixes the evidence now contradicts (see "Honest representation").

## Honest Representation (what the docs must say, with sources)

| Fact | Required wording | Source |
|------|------------------|--------|
| KNFR-01 | met: p95 67.8, 53.2, 51.0 ms against 200; p99 245.2, 284.5, 152.5 ms against 500; 3 runs of 480 requests; 4 req/s from one client on a dev laptop with the load generator on the same host | [VERIFIED: docs/knowledge-nfr.md:24] |
| KNFR-02 | **not met** on the live index: hit@3 0.6389 against 0.85, hit@5 0.6944 against 0.9, MRR 0.5542 against 0.75; 17 of 36 in-scope queries abstained; the Phase 6 clean-store scores (0.889, 0.972, 0.800) are context only and were not re-run; the leading suspect (live ANN overlap about 0.614) is unproven | [VERIFIED: docs/knowledge-nfr.md:25] |
| KNFR-03 | met: 55.131 chunks per embed-second against 10; 0.98529 of full rounds within 60 s against 0.95; one round exceeded the allowance, cause not examined | [VERIFIED: docs/knowledge-nfr.md:26] |
| KNFR-04 | **not met** on the fixed cadence rule (68 ok full rounds in 24 h against 90 of 96, because the Schedule had run about 14.2 h); event path 43.8 s and overlap case 13.8 s are single samples inside 120 s; the 900 s scheduled wait was never observed end to end | [VERIFIED: docs/knowledge-nfr.md:27] |
| Drills | Not run. Owner answered no-go in plan 08-08; Phase 8 verification applied an owner override for criterion 2's second sentence. Say "not shown", never "diagnosable" | [VERIFIED: 08-VERIFICATION.md:43-46 and docs/knowledge-retrieval-decisions.md P8.3] |
| Dashboard human check | **The existing docs are stale here.** P8.3 and P8.5 item 6 and the REQUIREMENTS.md Phase 8 note say the human check is "pending"; 08-VERIFICATION records `"Dashboard: owner checked Grafana 'SmartHealth · Knowledge retrieval'; visible and showing data (2026-12-14)"`. Fix the wording and cite the verification file | [VERIFIED: .planning/phases/08-retrieval-observability-and-measured-nfrs/08-VERIFICATION.md:44] |
| D-15 full regression | Not run in Phase 8. STATE.md says the owner runs one full regression "after all remaining work"; 08-VERIFICATION says "deferred by owner until after the week 5 work; still unverified". These two statements differ (OD-9-4). The PRD must say the trace gate proves existence only | [VERIFIED: 08-VERIFICATION.md:46; STATE.md Decisions 08-09] |
| Phase 7 | Verification status `human_needed`; UAT items 2 to 6 not all answered: Debezium leg unverified (OD-7-3), overlap case (measured later in Phase 8 as 13.8 s, UAT file not updated), live HNSW recall decision, OD-7-2..OD-7-8 pending owner acceptance, leftover test artefacts. The flaky `test_deactivated_clinic_leaves_search` was carried forward by owner decision | [VERIFIED: 07-VERIFICATION.md frontmatter; 07-UAT.md] |
| KNW-05 | Accepted as "no worse than baseline", not "suite green": the v1.0 e2e suite stays red at 54 ids because Phase 3 Debezium slots are lost | [VERIFIED: REQUIREMENTS.md:18] |
| RET-08 | Passed on one live run; the staff assertion depends on live ANN recall, so one pass does not show stability (08-VERIFICATION `coincidental_reliance_items`) | [VERIFIED: 08-VERIFICATION.md coincidental_reliance_items] |
| Pending owner acceptance | OD-7-2..OD-7-8 and the P8.6 list stay "pending owner acceptance". Phase 9 must not turn any of them into "accepted" | [VERIFIED: docs/knowledge-retrieval-decisions.md P7.4 and P8.6] |
| Compliance | The existing docs make no HIPAA, ISO or SOC 2 claim; PROJECT.md says full compliance certification is out of scope. Do not add a compliance mapping (not required by KDOC-01..03). If a sentence on PHI needs one, say "design intent, synthetic data only, not assessed against HIPAA or ISO/IEC 27001:2022 Annex A; verify against the official text with the control owner" | [CITED: .planning/PROJECT.md:45; grep of docs, README, PROJECT, REQUIREMENTS] |

## Standard Stack

No package is added. Phase 9 uses what the repo already has.

| Tool | Version / state | Purpose | Why |
|------|-----------------|---------|-----|
| pytest + pytest-asyncio | repo pins, `asyncio_mode = "auto"` | New docs tests | `[VERIFIED: pyproject.toml:84-90]` markers `integration` and `e2e` exist |
| PyYAML | already imported by `tests/docs/test_phase3_docs.py` | Parse `infra/docker-compose.yml` services | existing pattern |
| stdlib `re`, `json`, `pathlib` | n/a | Parse the PRD table, check paths | the v1.0 gates use only these |
| Mermaid fenced blocks | already used in `architecture.md` and `erd.md` | Diagrams in markdown | no renderer is run by any test |
| Hand-written inline SVG with `role="img"`, `<title>`, `<desc>` | existing dashboard convention | Dashboard flow figures | `test_inline_svg_state_diagrams_are_accessible` requires it |
| `.venv/bin/python -m pytest` | Python 3.12 venv present; system `python3` is 3.14 with no pytest | Run tests | use the venv |

### Alternatives Considered
| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| New `docs/part-b-prd.md` | A section in `.planning/REQUIREMENTS.md` | REQUIREMENTS.md is a GSD working file that is archived at milestone close (v1.0's test had to be repointed to `.planning/milestones/`); a mentor "from the repository alone" should find it under `docs/`. Recommended: `docs/`, linked from README and REQUIREMENTS.md |
| Extend `knowledge-retrieval-decisions.md` | A new `docs/part-b-decisions.md` | Two decision files split the record the mentor must read. Recommended: one file, with a new front section "Part B stack decisions (Phase 4 to 9)" and the title widened from "Phase 6 to Phase 8" |
| A mermaid CLI check | none | Not installed (`command -v mmdc` returned nothing; node 20 exists). Do not add a dependency; keep diagrams simple and review them by eye |

**Installation:** none.

## Package Legitimacy Audit

No external package is installed or recommended by this phase, so the legitimacy gate is not applicable and `gsd-tools query package-legitimacy check` was not run. If the planner adds any dependency (for example an HTML linter), it must go through the gate and a `checkpoint:human-verify`.

| Package | Registry | Age | Downloads | Source Repo | Verdict | Disposition |
|---------|----------|-----|-----------|-------------|---------|-------------|
| none | n/a | n/a | n/a | n/a | n/a | n/a |

**Packages removed due to SLOP verdict:** none. **Packages flagged SUS:** none.

## Architecture Patterns

### Documentation system diagram

```
 code, configs, measured JSON (sources of truth)
   services/knowledge/**  libs/embedding.py  infra/docker-compose.yml  infra/prometheus.yml
   loadtest/knowledge_nfr.json  data/golden/relevance_bar.json  scripts/*  migrations
        |                                   |                               |
        | names, values                      | numbers                       | verdicts
        v                                   v                               v
 docs/architecture.md/.html   docs/erd.md/.html   docs/knowledge-nfr.md   docs/knowledge-retrieval-decisions.md
 README.md  docs/knowledge-runbook.md (new)  docs/part-b-prd.md (new)  docs/architecture-dashboard.html
        |                                   |                               |
        +-----------------+-----------------+-------------------------------+
                          v
        tests/docs/test_part_b_docs.py (new)     tests/docs/test_part_b_traceability.py (new)
        tests/docs/test_phase3_docs.py (extended documents())   tests/docs/test_dashboard.py (rewritten markers)
        tests/loadtest/test_knowledge_nfr_consistency.py (existing, unchanged)
                          |
                          v
        FAIL when a named topic, setting, metric, script, table, path, role table or verdict no longer matches the code
```

### Recommended file layout
```
docs/
  architecture.md          # + "## 11. Part B: knowledge service" appended AFTER section 10 (see Pitfall 1)
  architecture.html        # + Part B view
  erd.md / erd.html        # + knowledge_db section
  knowledge-retrieval-decisions.md   # + front section, title widened
  knowledge-nfr.md         # fix the stale "human check pending" wording only
  knowledge-runbook.md     # NEW
  part-b-prd.md            # NEW
  architecture-dashboard.html        # Part B decisions, flows, Q&A, roadmap
tests/docs/
  test_part_b_traceability.py        # NEW (PRD gate)
  test_part_b_docs.py                # NEW (drift guards for the Part B text and runbook)
  test_phase3_docs.py                # edit documents() only, by exactly one plan
  test_dashboard.py                  # deliberate rewrite of the marker, roadmap and Part B needles
```

### Pattern 1: Traceability gate that parses the PRD itself
**What:** The PRD carries one markdown table (`| ID | Status | Code | Tests (offline) | Tests (live stack) |`). The test parses it, so the doc cannot drift from the gate (the v1.0 gate kept a second dict in the test; a parsed table removes the second copy).
**When:** KDOC-03.
**Must assert:** (1) the id set equals the v2.0 id set exactly, which is 26: take it from the "## v2.0 Requirements" section of REQUIREMENTS.md only, because `**RET-09**` and `**RET-10**` also appear as bold ids under "Future Requirements"; (2) every cell is a repo-relative path with no `..`, no absolute path, no annotation text (the Phase summaries contain entries such as `data/corpus/ (13 PDFs, manifest.json)` that would fail), and the file exists; (3) every "Tests" path defines `def test_` (reuse the v1.0 regex); (4) a "Code" path is not under `tests/`; (5) every row has at least one code path and one test path; (6) a live-stack test path is under `tests/e2e/` or is `tests/knowledge/relevance/test_real_model_bar.py` (it has no marker and fails without the stack by design, decisions P10 [CITED: docs/knowledge-retrieval-decisions.md section 10]); (7) honesty rules below.
**Reading the id list at archive time:** read REQUIREMENTS.md if present and otherwise `.planning/milestones/v2.0-REQUIREMENTS.md`, so `/gsd-complete-milestone` does not break the gate (v1.0's test had to be repointed after archiving [VERIFIED: tests/docs/test_requirement_traceability.py:118 reads `.planning/milestones/v1.0-REQUIREMENTS.md`]).
**`.planning/` evidence paths:** do not gate them hard. Phase directories are archived by `/gsd-cleanup` (v1.0 has `.planning/milestones/v1.0-phases`). If the PRD cites `08-NFR-MEASUREMENTS.json`, accept either `.planning/phases/<dir>/<file>` or `.planning/milestones/v2.0-phases/<dir>/<file>`.

**Honesty assertions (mirror `test_phase3_honesty_items_present`):** the PRD text contains "not met" within the KNFR-02 and KNFR-04 rows, contains "not run" or "not shown" for the drills, "unverified" for the Debezium leg, and no sentence matches `KNFR-0[24][^.]{0,40}\bmet\b` without "not". Also assert the PRD states that the gate checks existence and not pass/fail, and that the full suites were not run (D-15), because the gate cannot know.

### Pattern 2: Part B text appended after section 10 and guarded
`phase3_markdown()` returns `text[text.index(PHASE3_HEADING) :]`, i.e. section 10 to end of file [VERIFIED: tests/docs/test_phase3_docs.py:49 `PHASE3_HEADING = "## 10. Phase 3: event backbone"` and :87 `return text[text.index(PHASE3_HEADING) :]`]. A new `## 11.` therefore inherits these checks with no test edit: every backticked `appointment|visit|provider|patient.xxx` must be a catalog event or reminder type (:234); every backticked `ALL_CAPS_WITH_UNDERSCORE` token must occur in the code corpus (:246-252); every backticked name ending `_seconds`, `_total` or `_lag` must exist in code or dashboard JSON (:402-414); every `smarthealth.*` topic must be real; no sentence may say exactly-once without "effect" or a negation (:264-276); none of the `STALE_CLAIMS` regexes may match (:350-378). Part B text must avoid backticking pgvector SQL setting names written in lower case with dots only if they fail those regexes, and must write "effect-level" whenever it mentions exactly-once at all (simplest: do not use the phrase).
New Part B-specific guards go in a new `tests/docs/test_part_b_docs.py`, not in the Phase 3 module, except the one-line `documents()` extension (adding the runbook and PRD to the tuple at :127 puts them under the topic, group, exactly-once and stale-claim checks). Exactly one plan edits `test_phase3_docs.py`.

### Pattern 3: Guards for the new prose (what `test_part_b_docs.py` should assert)
- Compose services named in the Part B table (`knowledge`, `knowledge-worker`, `knowledge-consumer`, `embedder`) exist in `infra/docker-compose.yml`. Use a different table header than `Compose service` so the Phase 3 table check (`_compose_table_rows` finds the first table with that header, :199-211) is not disturbed.
- The RBAC table in the docs equals `services.knowledge.scope.ROLE_AUDIENCES` (import it, parse the docs table, compare as sets). [VERIFIED: services/knowledge/scope.py:33-38] `ROLE_AUDIENCES: Mapping[str, frozenset[str]] = {"patient": frozenset({"public"}), "provider": frozenset({"public", "staff"}), "front_desk": frozenset({"public", "staff"}), "admin": frozenset({"public", "staff", "admin"}),}`
- Routes named exist: `POST /api/knowledge/search` (`@router.post("/search", ...)` in `services/knowledge/api/search.py:49`), `GET /api/knowledge/status` (`status.py:60`), gateway prefix [VERIFIED: services/gateway/routing.py:42] `("/api/knowledge", "knowledge"),`.
- Tables, indexes and migration names exist (the ERD guard at `test_phase3_docs.py:449-469` already does this for `erd.md` and `erd.html` once the section is added: revisions regex `\b[a-z]+_\d{4}_[a-z0-9_]+\b`, indexes `ix_*`, `ux_*`, views `v_*`). Add `generations`, `documents`, `chunks`, `dirty_sources`, `processed_events` presence for the knowledge section.
- Settings the README names (`KNOWLEDGE_*`, `EMBEDDER_*`) exist as `validation_alias` in `services/knowledge/config.py` or `services/embedder/config.py` (use the alias regex pattern from :330-333).
- Scripts and modules the runbook names exist: `scripts/pg_backup.sh`, `scripts/replay_dlq.py`, `python -m services.knowledge.ingest_cli`, `python -m services.knowledge.maintenance`, subcommand and flag names parsed from the module source, Schedule ids `knowledge-catalog-sync-full` and `knowledge-catalog-sync-drain` from `schedules.py`.
- Dashboard uid `smarthealth-knowledge-retrieval` is provisioned (extend the uid set check at :472-481, whose regex alternation only covers the four older dashboards).
- `architecture.md` and `architecture.html` name the same set of Part B services and tables (a small cross-check; there is no md/html sync test today).
- Compliance guard: the new docs contain no sentence claiming HIPAA, ISO 27001 or SOC 2 compliance or a control "in place" (regex over the new files).

### Pattern 4: Dashboard edits and the tests they force
The dashboard is edited by hand. Any Part B change breaks these `test_dashboard.py` assertions unless they are rewritten in the same plan:
- `test_version_marker_in_meta_row_and_footer`: [VERIFIED: tests/docs/test_dashboard.py:84-86] `assert html.count("v4 · Phase 3") >= 2` / `assert "v3.1 · Phase 2.1" not in html` / `assert "v3 · Phase 2" not in html`. Changing the marker (for example to `v5 · Part B`) requires editing this test; keep the new marker in the meta row and the footer (lines 385 and 1599).
- `test_roadmap_marks_phase_3_active` (:170-192): requires Phase 3 active and `sum(by_title.values()) == 1`, and the Phase 3 block to say "phase gate" and "pending". v1.0 shipped, so this is stale; rewrite to: Phases 1 to 3 complete, the Part B block(s) present, exactly one active phase (Phase 9 or a single "Part B Week 4" block), and the Part B block must not claim "complete" for Phase 7 (human_needed) or for anything unverified.
- `test_phase3_honesty_items_present` (:316-345) needles (including `"nobody has looked at"`, `"local copies were not built"`, `"no authentication"`) must survive. Do not delete the Phase 3 text that carries them.
- `test_stale_text_removed`, `test_dashboard_never_claims_wire_level_exactly_once`, `test_event_names_the_dashboard_cites_exist_in_the_catalog` (topics and event types must be real, and every catalog event type must still appear somewhere on the page) all keep applying to new text.
New dashboard content should follow the existing grammar: `.card` with `.card-top h3`, `.chip`, `.chosen`, `.kv` rows `Alternatives / Why this / Tradeoff`; flow figures as inline SVG with `role="img"`, `aria-labelledby`, `<title>`, `<desc>` and a unique marker id per figure (`ah-<name>`); no external script, stylesheet, font, `@import` or `url(http...)` (`test_self_contained`); `<section id=...>` blocks are read by regex, so keep that shape. The page needs a visual check by a human (owner), as in every earlier dashboard phase [CITED: tests/docs/test_dashboard.py docstring "Visual quality is a manual check"]. The ROADMAP marks this phase "UI hint: yes" and `workflow.ui_phase` is true; the design system already exists in the file, so a separate UI-SPEC adds little; the planner may skip `/gsd-ui-phase` and record why.

### Anti-Patterns to Avoid
- **Citing a number from memory.** Copy figures from `docs/knowledge-nfr.md`, which a test already ties to `loadtest/knowledge_nfr.json`. Do not restate the 4 req/s or the floors in a new place without a test.
- **Counting from prose.** The README's "20 targets" and "four dashboards" went stale. State counts only if a test derives them from `infra/prometheus.yml` and the dashboards directory, or omit the count.
- **Tagging a requirement "Complete" in the PRD because REQUIREMENTS.md ticks it.** Carry the caveat in the status cell (KOBS-01, KOBS-02, RET-06, RET-08, KNW-05, FRESH-01, FRESH-02).
- **Editing `.planning/REQUIREMENTS.md` checkboxes.** KDOC-01..03 are ticked by the verifier and owner (the v1.0 gate says it "never edit[s] or tick[s] anything in REQUIREMENTS.md" [VERIFIED: tests/docs/test_requirement_traceability.py:123-127 comment]). The stale "human check pending" note in REQUIREMENTS.md is the owner's to correct; list it, do not silently rewrite it.
- **Documenting untested SQL as a rollback step.** See Runbook below.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Requirement list for the gate | A hard-coded list of 26 ids in two places | Parse the v2.0 section of REQUIREMENTS.md (fallback to the archive) and the PRD table | A count of 26 appears in ROADMAP, the criteria and REQUIREMENTS; a drifted copy hides a dropped requirement |
| Compose service, env var, route, topic checks | New YAML or regex machinery | The helpers in `tests/docs/test_phase3_docs.py` (`compose_services`, `backticked`, `source_corpus`, `_setting_tokens`) | They already exist; import or copy the idiom, do not diverge |
| NFR numbers in the PRD | Retyped numbers | A table equal to `loadtest/knowledge_nfr.json` plus verdict words equal to `docs/knowledge-nfr.md`; reuse `TABLE_ROW` from `test_knowledge_nfr_consistency.py` | One registry already owns the numbers (Phase 8 decision 1) |
| Diagram rendering | A new renderer or build step | Mermaid fenced blocks in markdown; hand SVG in the dashboard | The repo has no renderer; adding one adds a dependency and a legitimacy gate |
| A model-change migration tool | A custom re-embed script in this phase | The existing ingest path (content hash includes the model, below) | See OD-9-1; building tooling is a scope decision, not a docs task |

**Key insight:** every earlier documentation phase (2.1-13, 3-18, 3-19, 3-20, 7-04, 8-01) made prose trustworthy by tying each nameable thing to code with a test. Part B prose should follow the same rule, because a mentor will test exactly the claims a README makes.

## Runbook Fact Base (KDOC-02) and OD-9-1

What the code does today, read this session:

1. **A model change is a full re-embed through the normal ingest path, because the model is inside every content hash.** [VERIFIED: services/knowledge/chunking/chunker.py:242] `content_hash=content_hash(text, CHUNKER_VERSION, ctx.model, ctx.audience, ctx.clinic_id, page),` and, for catalog records, [VERIFIED: chunker.py:449] `content_hash=content_hash(text, CHUNKER_VERSION, ctx.model, ctx.audience, record.clinic_id),`. Document-level hash: [VERIFIED: services/knowledge/activities/ingest.py:305] `fields = (entry.sha256, entry.audience, clinic_id or _NO_CLINIC, CHUNKER_VERSION, model)`. `diff_chunks` marks a key "new or changed when absent or its hash differs" [VERIFIED: generations.py:193-194]. So changing the model changes every hash and the next run re-embeds everything. No existing test states this across two models (the only hash test is `tests/knowledge/chunking/test_chunker.py:369`, one model). Add one pure test so the runbook's claim is backed.
2. **What must change together** (a model change touches more than one setting). Embedder image build args [VERIFIED: infra/docker-compose.yml:946-950] `args:` `MODEL_NAME: sentence-transformers/all-MiniLM-L6-v2` `MODEL_REPO: Qdrant/all-MiniLM-L6-v2-onnx` `MODEL_REVISION: d13954661f83248295ba75c1ed411eef3b7b936e` `MODEL_FILES: config.json,model.onnx,special_tokens_map.json,tokenizer.json,tokenizer_config.json`; the Dockerfile bakes the model at build time and sets `EMBEDDER_MODEL_NAME=${MODEL_NAME}` [CITED: services/embedder/Dockerfile:14-17, 43]; `KNOWLEDGE_EMBEDDING_MODEL: sentence-transformers/all-MiniLM-L6-v2` is set only on `knowledge-worker` (compose line 851) while the API and the consumer fall back to the code default [VERIFIED: services/knowledge/config.py:60-61] `embedding_model: str = Field(default="sentence-transformers/all-MiniLM-L6-v2", validation_alias="KNOWLEDGE_EMBEDDING_MODEL"`; a model outside `SUPPORTED_MODELS` is rejected [VERIFIED: libs/embedding.py:47-52] two entries, both `dim=384`. `data/golden/relevance_bar.json` pins model, revision and calibration and `tests/knowledge/relevance/test_bar_pins.py` fails on drift, so the abstain threshold must be re-calibrated and the pin updated on purpose.
3. **Dimension is a one-way door.** [VERIFIED: services/knowledge/repository/models.py:126 and :157] `CheckConstraint("dimension = 384", name="ck_chunks_dimension"),` and `embedding: Mapped[list[float] | None] = mapped_column(Vector(384), nullable=True)`, plus an HNSW index on that column. A model with another dimension needs a migration and an index rebuild; no tooling or test covers it. State that as an unverified limit, not a procedure.
4. **Search does not check the model.** The whole scoped statement was read: it joins active generations, applies `SCOPE_PREDICATE`, orders by `c.embedding <=> CAST(:q AS vector)`, and contains no model predicate [VERIFIED: services/knowledge/search/repository.py:32-62, `ACTIVE_JOIN = "JOIN generations g ON g.id = c.generation_id AND g.status = 'active'"`]. The embedder client rejects a reply whose model differs from the configured one (`embedder_client.py:132-133`, `raise EmbedderContractError("model mismatch")`), which protects ingest and query individually but not the stored mix. Generations activate per source, so during a re-embed some sources hold new-model vectors while others still hold old-model vectors, and a query embedded with the new model is compared against both. The runbook must state this mixed-vector window and that the query path is degraded until the run finishes. Duration estimate: 38,361 chunks at the measured 55.1 chunks per embed-second is about 696 s [CITED: docs/knowledge-nfr.md "Chunk count" bullet], derived, not a measured full re-embed. No full model-change re-embed has been run on the live stack (an absence: I found no record of one in the Phase 4 to 8 summaries I read; treat as unverified).
5. **Rollback semantics today.**
   - A failed or killed run: automatic. `activate_generation` flips in one transaction; "A rollback leaves the previous generation exactly as it was" [VERIFIED: generations.py:392-393]; proven by `tests/knowledge/ingest/test_kill_recovery.py`.
   - After a successful activation: retention is `RETIRED_KEEP: dict[str, int] = {"document": 1, "catalog": 0}` [VERIFIED: services/knowledge/repository/generations.py:75]. Documents keep one retired generation; catalog sources keep none. **No tool re-activates the retired document generation.** Catalog rollback is a re-sync (`test_catalog_rollback_is_a_reingest` per P7.5 [CITED: docs/knowledge-retrieval-decisions.md P7.5]); pre-rollout retired catalog rows are restorable from the 07-07 archive with `restore-purged-catalog` (dry run by default; applied only in an owner-gated step).
   - The honest rollback for a model change is therefore: revert the four build args and the setting, rebuild the embedder, restart the worker, re-ingest (a second full re-embed, because hashes change back). The database-level fallback is `scripts/pg_backup.sh --logical` before the change and a restore of `knowledge_db`; Phase 4's `docs`/summary tested the backup tooling for the image swap, not a `knowledge_db`-only restore (unverified for that use).
6. Other runbook content that exists and can be cited: `python -m services.knowledge.ingest_cli` flags and exit codes 0, 1, 2, 3, 4 [VERIFIED: ingest_cli.py module docstring]; `--catalog-only` equals the scheduled round; `KNOWLEDGE_SEARCH_MODE` `ann` (default) or `exact` as the recall fallback [CITED: docs/knowledge-retrieval-decisions.md section 3]; `scripts/replay_dlq.py --group knowledge-index` for the DLQ [CITED: docs/architecture.md:1134]; Schedules `knowledge-catalog-sync-drain` and `knowledge-catalog-sync-full` and how to delete them [CITED: services/knowledge/schedules.py:38-39]; never `docker compose down -v`, never the bookworm Postgres tag [CITED: ROADMAP Phase 4 notes].

**OD-9-1 (owner decision, recommended default A).** ROADMAP criterion 2 says "rolls back to the previous generation". Option A (recommended): document only what exists (automatic rollback of a failed run; revert-and-re-ingest after activation; restore from backup as the last resort), mark the retired-document-generation case as having no tool and not rehearsed, and record the limit in the decision record. Option B: add a small, tested `maintenance` subcommand that re-activates the retained retired document generation (dry run default; scratch-schema test using the same pattern as `services/knowledge/evaluation/store.py`), then document it. B is product code in a documentation phase: it needs Semgrep, the review gate and an owner go, and it still cannot roll back catalog sources. Plan A as the default path and put B behind a `checkpoint:decision`.

**Rehearsal.** Whether to run the runbook live is an owner decision (a live re-embed rewrites the live index and degrades search for roughly the run time). Default: no live run; the runbook says "not rehearsed on the live stack" and the pure hash-change test plus the kill-recovery and generation tests are the evidence. If the owner wants a rehearsal, run it on a scratch schema, not the live store.

## Candidate Traceability Map (verified to exist)

Built from the Phase 4 to 8 SUMMARY `key-files` and then curated; every path below was confirmed to exist and every test path to define a `def test_` by a script run this session (23 requirements, 0 missing, 0 without tests). The executor must re-run the check. KDOC-01..03 map to the new docs and tests themselves and are filled when those exist (26 rows in total).

| ID | Code | Tests (offline) | Tests (live stack or live gate) |
|----|------|-----------------|---------------------------------|
| KNW-01 | `infra/postgres-init/create-service-databases.sh`, `infra/docker-compose.yml`, `scripts/pg_backup.sh`, `scripts/pg_restore_volume.sh` | `tests/infra/test_pgvector_bootstrap.py`, `tests/infra/test_pg_backup_scripts.py`, `tests/infra/test_db_integrity_snapshot.py` | `tests/e2e/test_knowledge_stack.py` |
| KNW-02 | `services/knowledge/app.py`, `services/knowledge/db.py`, `services/knowledge/api/status.py`, `services/knowledge/migrations/versions/knowledge_0001_baseline.py`, `services/gateway/routing.py` | `tests/knowledge/test_status.py`, `tests/knowledge/test_migrations.py`, `tests/knowledge/test_compose_knowledge.py`, `tests/libs/test_service_isolation.py`, `tests/gateway/test_routing.py` | `tests/e2e/test_knowledge_stack.py` |
| KNW-03 | `services/embedder/app.py`, `services/embedder/Dockerfile`, `libs/embedding.py`, `scripts/embedder_bench.py` | `tests/embedder/test_api.py`, `tests/embedder/test_model.py`, `tests/embedder/test_bench.py`, `tests/embedder/test_compose_limits.py` | none |
| KNW-04 | `services/organization/api/internal.py`, `services/provider/api/internal.py`, `services/knowledge/catalog_client.py`, `libs/auth/internal.py` | `tests/organization/test_catalog_export.py`, `tests/provider/test_catalog_export.py`, `tests/knowledge/test_catalog_client.py`, `tests/knowledge/test_no_patient_client.py`, `tests/identity/test_knowledge_client.py` | none |
| KNW-05 | `infra/docker-compose.yml`, `infra/prometheus.yml`, `scripts/compare_test_outcomes.py` | `tests/libs/test_postgres_registry.py`, `tests/infra/test_prometheus_config.py`, `tests/knowledge/test_compose_knowledge.py` | none (status: accepted as no worse than baseline) |
| ING-01 | `scripts/generate_corpus.py`, `scripts/corpus_content.py`, `services/knowledge/corpus/manifest.py`, `data/corpus/manifest.json` | `tests/knowledge/corpus/test_generator_determinism.py`, `tests/knowledge/corpus/test_manifest.py` | none |
| ING-02 | `services/knowledge/parsing/pdf_parser.py` | `tests/knowledge/parsing/test_corpus_parse.py`, `tests/knowledge/parsing/test_hard_cases.py` | none |
| ING-03 | `services/knowledge/chunking/chunker.py`, `services/knowledge/chunking/tokens.py` | `tests/knowledge/chunking/test_chunker.py`, `tests/knowledge/chunking/test_corpus_budget.py`, `tests/knowledge/chunking/test_tokenizer_asset.py` | none |
| ING-04 | `services/knowledge/records/renderers.py`, `services/knowledge/phi_guard.py`, `services/knowledge/catalog_client.py` | `tests/knowledge/records/test_renderers.py`, `tests/knowledge/test_phi_guard.py`, `tests/knowledge/test_no_patient_client.py` | `tests/e2e/test_knowledge_ingest.py` |
| ING-05 | `services/knowledge/workflows/ingest.py`, `services/knowledge/activities/ingest.py`, `services/knowledge/repository/generations.py`, `services/knowledge/ingest_cli.py` | `tests/knowledge/ingest/test_document_ingest.py`, `tests/knowledge/ingest/test_corpus_workflow.py`, `tests/knowledge/ingest/test_kill_recovery.py`, `tests/knowledge/store/test_generations.py` | `tests/e2e/test_knowledge_ingest.py` |
| ING-06 | `services/knowledge/phi_guard.py`, `services/knowledge/activities/ingest.py` | `tests/knowledge/ingest/test_phi_canary.py`, `tests/knowledge/test_phi_guard.py` | none |
| FRESH-01 | `services/knowledge/workflows/sync.py`, `services/knowledge/activities/sync.py`, `services/knowledge/schedules.py`, `services/knowledge/worker.py` | `tests/knowledge/sync/test_catalog_sync.py`, `tests/knowledge/sync/test_deactivation_hidden.py`, `tests/knowledge/sync/test_schedules.py`, `tests/knowledge/sync/test_single_writer.py` | `tests/e2e/test_knowledge_freshness.py` |
| FRESH-02 | `services/knowledge/consumer.py`, `services/knowledge/repository/dirty.py`, `services/knowledge/migrations/versions/knowledge_0003_freshness.py`, `libs/events/catalog.py` | `tests/knowledge/consumer/test_consumer.py`, `tests/knowledge/consumer/test_consumer_dlq.py`, `tests/knowledge/store/test_dirty_queue.py`, `tests/knowledge/sync/test_burst_coalescing.py`, `tests/knowledge/sync/test_drain_rules.py` | `tests/e2e/test_knowledge_freshness.py` |
| RET-01 | `services/knowledge/api/search.py`, `services/knowledge/search/service.py`, `services/knowledge/search/models.py` | `tests/knowledge/search/test_search_api.py`, `tests/knowledge/search/test_query_canary.py` | none |
| RET-02 | `services/knowledge/scope.py`, `services/knowledge/search/repository.py` | `tests/knowledge/search/test_scope_matrix.py`, `tests/knowledge/test_scope.py` | none |
| RET-03 | `services/knowledge/search/repository.py`, `services/knowledge/search/service.py` | `tests/knowledge/search/test_filtered_hnsw.py`, `tests/knowledge/relevance/test_ann_diagnostic.py` | none (live HNSW recall limit is open, see KNFR-02) |
| RET-04 | `services/knowledge/evaluate.py`, `services/knowledge/evaluation/runner.py`, `services/knowledge/evaluation/bar.py`, `data/golden/golden_queries_v0.yaml`, `data/golden/relevance_bar.json` | `tests/knowledge/relevance/test_broken_embedders.py`, `tests/knowledge/relevance/test_bar_pins.py`, `tests/knowledge/test_golden_set.py` | `tests/knowledge/relevance/test_real_model_bar.py` (needs the stack through `docker compose exec`) |
| RET-05 | `libs/body_limit.py`, `services/knowledge/app.py`, `services/knowledge/search/service.py` | `tests/knowledge/search/test_search_bounds.py` | none |
| RET-06 | `loadtest/knowledge_nfr.json`, `scripts/measure_knowledge_nfr.py`, `scripts/live_golden_score.py`, `docs/knowledge-nfr.md` | `tests/loadtest/test_knowledge_nfr_consistency.py`, `tests/loadtest/test_measure_knowledge_nfr.py`, `tests/knowledge/relevance/test_live_golden_score.py` | none (status: complete as defined; KNFR-02 and KNFR-04 not met) |
| RET-07 | `services/knowledge/retriever.py` | `tests/knowledge/search/test_retriever_adapter.py` | none |
| RET-08 | `tests/e2e/test_knowledge_ingest.py` (the test is the artifact) | none | `tests/e2e/test_knowledge_ingest.py::test_staff_and_public_users_get_cited_correctly_scoped_answers_through_the_gateway` [VERIFIED: tests/e2e/test_knowledge_ingest.py:636] |
| KOBS-01 | `services/knowledge/search/metrics.py`, `services/embedder/app.py`, `infra/prometheus.yml`, `scripts/knowledge_drill.py` | `tests/knowledge/test_metric_labels.py`, `tests/infra/test_prometheus_config.py`, `tests/knowledge/test_knowledge_drill_script.py` | `tests/e2e/test_knowledge_metrics.py`, `tests/e2e/test_knowledge_trace.py` (drills themselves not run) |
| KOBS-02 | `infra/grafana/dashboards/smarthealth-knowledge-retrieval.json` | `tests/infra/test_grafana_provisioning.py` | none (owner checked the rendered dashboard, 08-VERIFICATION) |
| KDOC-01..03 | the new docs listed in the layout | `tests/docs/test_part_b_docs.py`, `tests/docs/test_part_b_traceability.py` | none (dashboard visual check is manual) |

Note for RET-08: a row whose only code artifact is a test file breaks rule (4) "a code path is not under tests/". Map RET-08's code column to the product path the test exercises (`services/knowledge/api/search.py`, `services/knowledge/scope.py`, `services/gateway/routing.py`) and keep the test as its live test.

## Common Pitfalls

### Pitfall 1: Inserting Part B text before section 10, or breaking the heading
**What goes wrong:** `phase3_markdown()` slices from `## 10. Phase 3: event backbone` to the end of the file; a Part B section placed before it is not checked, and renaming or renumbering section 10 fails ~15 tests at once (`test_the_compose_service_table_lists_only_real_services`, the topic, group, event-type, setting and script checks).
**How to avoid:** append `## 11. Part B: knowledge service` after the last section 10 subsection; leave the `## 10.` heading text untouched; retitle the file's H1 only.
**Warning signs:** `architecture.md Phase 3 sections do not name ...` failures.

### Pitfall 2: Backticked tokens that the code does not contain
**What goes wrong:** every backticked `ALL_CAPS_WITH_UNDERSCORE` token (settings) must occur in the lower-cased code corpus; every backticked `*_seconds|_total|_lag` name must exist in code or dashboard JSON; `appointment|visit|provider|patient.<word>` must be a catalog event [VERIFIED: tests/docs/test_phase3_docs.py:231-259, 402-414]. A doc that writes `KNOWLEDGE_HNSW_EF_SEARCH` or `knowledge_search_seconds` that is not exactly in code fails.
**How to avoid:** copy names from code; run the docs suite after each section.

### Pitfall 3: The README settings table markers
**What goes wrong:** the "Phase 3 settings" check parses rows between `### Phase 3 settings` and `Retired in Phase 1.1` [VERIFIED: tests/docs/test_phase3_docs.py:300-312]. A knowledge settings table inserted inside that slice is parsed as Phase 3 rows (and the `len(rows) >= 15` and default-in-code checks apply).
**How to avoid:** add a new `### Part B (knowledge) settings` section after the host-ports paragraph, outside the slice, and give it its own guard in `test_part_b_docs.py`.

### Pitfall 4: A wire-level exactly-once sentence
**What goes wrong:** any sentence containing "exactly once" or "exactly-once" without "effect" or a negation fails `test_no_document_claims_wire_level_exactly_once` for every document in `documents()`, and the dashboard has its own copy of the check. A decision record sentence like "the consumer gives exactly-once indexing" fails.
**How to avoid:** write "at-least-once delivery, idempotent effect" (the FRESH-02 claim is a processed-event claim in the same transaction, [CITED: docs/knowledge-retrieval-decisions.md P7.2]).

### Pitfall 5: Stale-claim regexes and the Phase 7 rewording
**What goes wrong:** `STALE_CLAIMS` includes `published but not consumed` and `schedule_changed[^.]{0,120}(?:nothing|nobody) consumes` [VERIFIED: tests/docs/test_phase3_docs.py:373-377]. New text describing `provider.schedule_changed` must say Scheduling does not consume it and the knowledge-index group does.
**How to avoid:** reuse the architecture.md lines 568, 816 and 1579 phrasing.

### Pitfall 6: Rewriting the dashboard marker without the tests
**What goes wrong:** see Pattern 4. The marker, the single-active-phase rule and the "Phase 3 ... pending" assertions fail the moment the roadmap block is corrected.
**How to avoid:** one plan owns both files; change the tests first (red), then the HTML (green).

### Pitfall 7: Presenting the trace gate as proof of passing
**What goes wrong:** a mentor reads "every requirement maps to a passing test". The gate only proves the file exists and defines tests; Phase 8 ran only targeted suites, the e2e baseline is red at 54 ids, and the real-model gate and e2e tests need the stack.
**How to avoid:** PRD text and a test assert the sentence "existence, not pass or fail", plus the D-15 status; add a "Last verified" cell only from a phase verification file, with its date.

### Pitfall 8: Counting things in prose
**What goes wrong:** stale counts (README "20 targets", "four Grafana dashboards"; decision record "5 targets"; "32 containers" in the NFR host-state note) are all true only at one date.
**How to avoid:** derive counts in a test or state them with the date and the command that produced them.

### Pitfall 9: Mermaid and HTML mirrors drifting
**What goes wrong:** `architecture.md` and `architecture.html`, `erd.md` and `erd.html` are hand mirrors with no sync test; the HTML only has name-level guards.
**How to avoid:** add the cross-check in Pattern 3, and update both files in one plan.

### Pitfall 10: Documenting the embedder's default model wrongly
**What goes wrong:** the embedder Dockerfile ARG default and `services/embedder/config.py` default are `BAAI/bge-small-en-v1.5` [VERIFIED: services/embedder/config.py:20 `model_name: str = Field(default="BAAI/bge-small-en-v1.5", validation_alias="EMBEDDER_MODEL_NAME")`], but the shipped model is all-MiniLM-L6-v2 through Compose build args (04-11). A reader of the code defaults alone gets the wrong model.
**How to avoid:** state the shipped model and where it is set (compose lines 946-950), and mention that the Dockerfile default is the pre-04-11 value.

## Code Examples

### Parse the PRD table and gate it (sketch; adapt, do not copy blindly)
```python
# Source: pattern of tests/docs/test_requirement_traceability.py (v1.0) with the table parsed from the doc
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
PRD = REPO_ROOT / "docs" / "part-b-prd.md"
ROW = re.compile(r"^\|\s*(?P<id>[A-Z]+-\d{2})\s*\|(?P<rest>.*)\|\s*$", re.M)
PATH = re.compile(r"`([A-Za-z0-9_./-]+)`")

def v2_ids() -> set[str]:
    text = (REPO_ROOT / ".planning" / "REQUIREMENTS.md").read_text(encoding="utf-8")  # fall back to the archive
    section = text.split("## v2.0 Requirements", 1)[1].split("## Future Requirements", 1)[0]
    return set(re.findall(r"\*\*([A-Z]+-\d{2})\*\*", section))   # excludes RET-09, RET-10

def test_prd_maps_exactly_the_v2_requirements() -> None:
    rows = {m["id"]: m["rest"] for m in ROW.finditer(PRD.read_text(encoding="utf-8"))}
    assert set(rows) == v2_ids() and len(rows) == 26

def test_every_mapped_path_exists_and_tests_define_tests() -> None:
    for req, rest in {m["id"]: m["rest"] for m in ROW.finditer(PRD.read_text(encoding="utf-8"))}.items():
        cells = [c for c in rest.split("|")]  # status | code | offline tests | live tests
        for path in PATH.findall(" ".join(cells[1:])):
            assert (REPO_ROOT / path).exists(), f"{req}: {path} does not exist"
```

### Drift guard comparing the docs RBAC table to the code
```python
# Source: services/knowledge/scope.py:33-38 is the owner of the table
from services.knowledge.scope import ROLE_AUDIENCES

def test_docs_rbac_table_equals_role_audiences(part_b_text: str) -> None:
    rows = re.findall(r"^\|\s*`?(patient|provider|front_desk|admin)`?\s*\|\s*([a-z, `]+?)\s*\|", part_b_text, re.M)
    parsed = {role: set(re.findall(r"public|staff|admin", cell)) for role, cell in rows}
    assert parsed == {role: set(aud) for role, aud in ROLE_AUDIENCES.items()}
```

### The model-change claim the runbook relies on
```python
# Source: services/knowledge/chunking/chunker.py:124-131 (content_hash signature)
from services.knowledge.chunking.chunker import CHUNKER_VERSION, content_hash

def test_a_model_change_changes_every_content_hash() -> None:
    a = content_hash("text", CHUNKER_VERSION, "BAAI/bge-small-en-v1.5", "public", "clinic-1")
    b = content_hash("text", CHUNKER_VERSION, "sentence-transformers/all-MiniLM-L6-v2", "public", "clinic-1")
    assert a != b   # so diff_chunks (generations.py:185) marks every key changed and the next run re-embeds all
```

## State of the Art

| Old approach (v1.0 docs) | Part B approach | Impact |
|--------------------------|-----------------|--------|
| Traceability maps requirement to test files only | Map to code and tests, parse the table from the PRD, separate offline and live-stack tests | A mentor can open both sides of each requirement; live-stack tests are labelled so a missing stack is not read as a failure |
| Dashboard roadmap marks one phase active | Same rule, but Part B is six phases and v1.0 is shipped | The old test must be rewritten, not bypassed |
| PRD is REQUIREMENTS.md | PRD under `docs/`, requirements file stays the GSD input | Survives milestone archiving |

**Deprecated or stale in the repo today:** the dashboard "Phase 3 active" block; README "20 targets" and "four dashboards"; the "human check pending" wording (P8.3, P8.5 item 6, REQUIREMENTS.md Phase 8 note); the decision record title "Phase 6 to Phase 8".

## Recommended Plan Decomposition (for the planner)

| Plan | Scope | Files owned (no overlap) | Depends on |
|------|-------|--------------------------|------------|
| 09-01 | PRD and traceability gate (KDOC-03), including AI use cases (the five Part B items from `docs/smarthealth_part_b.md`: contextual Q&A, engagement and recommendation, report and summary generation, content-preparation workflow, streaming; only the retrieval foundation is built, the rest is Week 5 and marked not built), functional and non-functional requirements with the Phase 8 verdicts, delivery milestones with the ROADMAP dates (Phase 4 2026-12-08, 5 2026-12-11, 6 2026-12-13, 8 2026-12-14, Phase 7 executed with `human_needed`), the 26-row map, the limits section | `docs/part-b-prd.md`, `tests/docs/test_part_b_traceability.py` | none |
| 09-02 | Architecture md and html Part B section, RBAC, data flow, event flow, limitations; Part B guards | `docs/architecture.md`, `docs/architecture.html`, `tests/docs/test_part_b_docs.py` (architecture part) | none |
| 09-03 | ERD md and html `knowledge_db`; README Part B | `docs/erd.md`, `docs/erd.html`, `README.md` | none |
| 09-04 | Decision record: front section for the nine choices with alternatives, assumptions, tradeoffs, costs and "decided by"; Phase 4 and 5 decisions pulled from `04-CONTEXT.md`, `05-CONTEXT.md` and `PROJECT.md`; stale wording fix in `knowledge-nfr.md` | `docs/knowledge-retrieval-decisions.md`, `docs/knowledge-nfr.md` | none |
| 09-05 | Runbook, OD-9-1 checkpoint, the hash-change test, runbook guards, `documents()` extension | `docs/knowledge-runbook.md`, `tests/docs/test_part_b_docs.py` (runbook part, second class or second file `test_knowledge_runbook.py` to avoid two plans editing one file), `tests/docs/test_phase3_docs.py` | none (OD-9-1) |
| 09-06 | Dashboard: Part B decision cards, three flow figures (search, ingestion, freshness), Q&A, roadmap, marker; rewrite the brittle `test_dashboard.py` assertions first | `docs/architecture-dashboard.html`, `tests/docs/test_dashboard.py` | 09-04, 09-05 (content consistency) |
| 09-07 | Gate: docs suite, new tests, Semgrep on the new Python tests, `atlas-code-reviewer-agent` review, a stale-claim sweep (counts, "pending" wording), owner visual check of the dashboard (human-verify), record that D-15 was not run unless the owner decides otherwise (OD-9-4) | `.planning/phases/09-*/` records only | 09-01..09-06 |

Wave 1: 09-01 to 09-05 in parallel (no shared files once `test_part_b_docs.py` is split). Wave 2: 09-06. Wave 3: 09-07. Suggest the nine decision cards come from one agreed list so the record, the dashboard and the architecture text cite the same names.

### The nine decisions and where their reasons already live (so 09-04 copies, not invents)
| Decision | Existing source of reasons |
|----------|----------------------------|
| pgvector as the Vector DB, in the existing Postgres in its own database | `.planning/research/SUMMARY.md` (Stack), PROJECT.md rows "Postgres image for pgvector (Phase 4, D-03)" and "Knowledge connection pools"; REQUIREMENTS Out of Scope ("A separate vector database") |
| Local embedding model (MiniLM after the 04-11 measurement) | PROJECT.md "Embedder model: all-MiniLM-L6-v2 (Phase 4, D-07 as amended ...)"; `04-EMBEDDER-BENCH.json` figures quoted in that row; REQUIREMENTS Out of Scope ("Hosted embedding APIs") |
| Own retrieval code plus LangChain adapter now, LangGraph and the LLM provider in Week 5 | `docs/knowledge-retrieval-decisions.md` section 9 (OD-4, `langchain-core` 1.9.4 in a separate `retriever` extra, async only, tracing refused); `docs/smarthealth_part_b.md` Tech Stack names LangGraph, LangChain and an LLM provider |
| Temporal over Celery for ingestion and sync | ROADMAP cross-cutting notes; PROJECT.md "Temporal for scheduling orchestration" and the Phase 3 Celery rows; `.planning/research/SUMMARY.md` conflict table ("Temporal only") |
| Separate memory-capped embedder container | PROJECT.md "Embedder topology: separate container (Phase 4, D-08 ...)"; `04-D08-PROJECTION.json`, `04-TOPOLOGY.json` |
| De-identification and the appointment interpretation | `.planning/research/SUMMARY.md` conflict row "Appointments scope"; REQUIREMENTS ING-04 and Out of Scope row; `services/knowledge/phi_guard.py`; `tests/knowledge/ingest/test_phi_canary.py` |
| Availability as templates | ROADMAP Phase 5 criterion 3 and `05-10` (availability export contract); `.planning/research/FEATURES.md` anti-feature on slot rows |
| SQL-level authorization | `docs/knowledge-retrieval-decisions.md` section 6 (OD-2, the rule table and its exception); `services/knowledge/scope.py`; `tests/knowledge/search/test_scope_matrix.py` |
| Sync-plus-event freshness | `docs/knowledge-retrieval-decisions.md` P7.1 to P7.7; PROJECT.md "Index freshness architecture (Phase 7)" |
Alternatives and tradeoffs that must be written next to each: Mongo or a hosted vector service instead of pgvector; bge-small versus MiniLM (the 256-token window cost); LangChain end to end versus own SQL; Celery for ingestion; in-process embedding (the unbuilt D-08 fallback); embedding appointment rows or slot rows; Kafka payload as content versus re-read from export routes; post-filtering versus predicate in the same statement. Each tradeoff the code already records (for example OD-2's clinic-unbound patient exception, catalog keep-0 retention, delta activation deferred, template creation emitting no event) must appear, because they are what a mentor will challenge.

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A1 | No full model-change re-embed was ever run on the live stack (absence in the summaries I read; I did not read every Phase 4 and 5 summary line by line) | Runbook Fact Base 4 | The runbook may understate evidence; low |
| A2 | The 07-07 archive and `restore-purged-catalog` still exist outside the repository and restore as P7.5 states (dry run only was ever checked) | Runbook 5 | The runbook must not promise it; say "dry run verified, restore not applied" as P7.5 does |
| A3 | `scripts/pg_backup.sh --logical` followed by a `knowledge_db`-only restore works as a last-resort rollback; only the full-server image-swap rollback was exercised in Phase 4 | Runbook 5 | Mark unverified in the runbook |
| A4 | Recommended placement of the PRD under `docs/` and the decision record as one extended file is acceptable to the owner | Alternatives, OD-9-2 | Rework of file layout; low |
| A5 | Adding the runbook and PRD to `documents()` in `test_phase3_docs.py` will not trip existing regexes (not run; they must be run) | Pattern 2 | A test fails and the plan adjusts wording |
| A6 | The owner's accepted "checked Grafana" statement in 08-VERIFICATION is enough to state the dashboard was viewed by the owner (it is frontmatter text written by the verifier from the owner's chat answer) | Honest Representation | Wording should say "recorded in 08-VERIFICATION", not "verified by test" |
| A7 | The Emumba SOP structure rule does not apply to a project engineering runbook (see OD-9-3) | Constraints | If it does, the runbook needs the Purpose, Objectives, Scope header with the four functions listed |
| A8 | `.planning/phases/*` evidence will be archived under `.planning/milestones/v2.0-phases/` at milestone close, by analogy with `v1.0-phases` | Pattern 1 | Evidence-path gate wording; low |

## Open Questions (RESOLVED)

Resolutions recorded 2026-12-14 at plan-check revision 1. "Owner" means the owner answered in session; "planner resolution" means the research default is adopted by the plans and stays pending owner acceptance (recorded so in PROJECT.md Key Decisions and decision record P9.1 by plans 09-04 and 09-07, and put to the owner in the 09-07 owner-review human check).

1. **OD-9-1: rollback semantics for the runbook.**
   - Known: no re-activation tool exists; catalog keeps zero retired generations; documents keep one; search ignores `chunks.model`.
   - Unclear: whether the owner reads criterion 2 ("rolls back to the previous generation") as requiring a tool.
   - Recommendation: default to Option A (document what exists, flag the gap); offer Option B as a `checkpoint:decision` and cost it (maintenance subcommand, scratch-schema test, Semgrep, review gate).
   - **RESOLVED (owner, 2026-12-14): Option A, "document what exists, no rollback tool".** No re-activation or rollback tool is built, and the runbook is not rehearsed on the live stack. Option B is not planned. Because ROADMAP criterion 2 says "rolls back to the previous generation", plans 09-05 and 09-07 record this as a known deviation (rollback is met only as the documented revert-and-re-ingest plus the automatic rollback of a failed run) and 09-07 gives the verifier the exact suggested override wording. The ROADMAP criterion text stays unchanged; accepting the deviation is the owner's call.
2. **OD-9-2: PRD location.** Recommend `docs/part-b-prd.md`; REQUIREMENTS.md and README link to it.
   - **RESOLVED (planner resolution, research default, pending owner acceptance):** the PRD is `docs/part-b-prd.md`, the traceability gate parses its table (plan 09-01), the README links it (09-03) and REQUIREMENTS.md gets one link line (09-07).
3. **OD-9-3: audience and structure of the runbook.** Org rule: SOPs and compliance documents use Purpose, Objectives, Scope with Scope listing HR, Admin, Finance, IT and Cyber Security. This runbook is an engineering runbook for a mentor-reviewed assignment on synthetic data, not an Emumba ISMS SOP. Recommend a Purpose, Objectives, Scope header anyway (Scope = the knowledge service stack) and ask once whether it will be filed as an Emumba SOP; if yes, list the four functions in Scope. Audience for all Part B docs is the mentor and engineers; leadership or client readers would want a shorter executive summary at the top of the PRD.
   - **RESOLVED (planner resolution, research default, pending owner acceptance):** the runbook opens with Purpose, Objectives, Scope (plan 09-05). Scope gives the technical scope (the four knowledge services and `knowledge_db`) and, so the header is already correct if the owner files it as an Emumba SOP, also lists HR, Admin, Finance, and IT & Cyber Security as organisational scope, of which only IT & Cyber Security has steps. The runbook calls itself a draft engineering runbook, not an approved SOP, and claims no control. The PRD opens with a short summary for leadership or client readers (plan 09-01). The "will it be filed as an Emumba SOP" question goes to the owner in the 09-07 human check.
4. **OD-9-4: D-15 full regression.** STATE.md says the owner runs it "after all remaining work"; 08-VERIFICATION says "until after the week 5 work". Phase 9 is the last Week 4 phase. Ask whether the full non-e2e and e2e regression runs at the Phase 9 gate. Default: not run, stated plainly in the PRD and decision record.
   - **RESOLVED (owner, 2026-12-14): the full D-15 regression is not run in Phase 9.** The owner runs it after the Week 5 work. The PRD, the decision record, the README and the 09-07 gate record say so plainly (`full_suites_run` false), and 09-07 runs only the targeted commands.
5. **OD-9-5: who corrects the stale "human check pending" note in `.planning/REQUIREMENTS.md`.** The docs fix is in scope; the requirements file is the verifier's and owner's.
   - **RESOLVED (planner resolution, research default, pending owner acceptance):** plans fix the stale wording in `docs/` (plan 09-04). No plan ticks a checkbox or changes a KDOC status in `.planning/REQUIREMENTS.md`; that stays with the verifier and the owner. The one requirements-file text change planned (09-07 Task 2: the KOBS-02 status text and gap (2) of the Phase 8 close-out note, citing 08-VERIFICATION, plus one PRD link line) is not silent: it is listed in decision record P9.2 and put to the owner in the 09-07 human check, who can keep it or revert that single commit.
6. **Pending owner acceptance items (OD-7-2..OD-7-8, P8.6)** remain pending. Optionally ask the owner to answer them at the gate so the decision record can record answers; do not assume.
   - **RESOLVED for Phase 9 planning (no decision made): these remain pending owner decisions, carried forward, not Phase 9 work.** Every Phase 9 doc keeps them as "pending owner acceptance" and a test (09-04) fails if one is rewritten as accepted.
7. **Live ANN recall (KNFR-02 cause).** Still an owner decision (exact mode, REINDEX, a live-recall gate). Phase 9 only documents it.
   - **RESOLVED for Phase 9 planning (no decision made): remains a pending owner decision, carried forward, not Phase 9 work.** The docs state KNFR-02 not met and the cause unproven (live ANN overlap about 0.614).

## Environment Availability

| Dependency | Required By | Available | Version | Fallback |
|------------|------------|-----------|---------|----------|
| `.venv/bin/python` + pytest | All new tests | yes | Python 3.12 venv (system `python3` is 3.14, no pytest) | none needed |
| Docker Desktop and the Compose stack | Only live-stack tests, the real-model gate, optional drill or rehearsal, reading live counts | yes (client 29.1.5; 32 containers up, knowledge containers healthy 16 h; Jaeger up 3 h) | n/a | Docs and gate tests do not need it; mark live tests as such |
| Node | none required (the validation-UI JS tests exist but are unrelated) | yes (v20.20.0) | | |
| Mermaid CLI, HTML linter | optional diagram or HTML checks | no (`mmdc` absent) | | Review by eye; do not add a dependency without the legitimacy gate |
| Grafana UI | the owner's visual check | yes (container up) | | owner action |

**Missing with no fallback:** none. **Missing with fallback:** Mermaid CLI.

I made no live changes. I ran only `docker ps`, `docker info` and read-only test runs.

## Validation Architecture

### Test Framework
| Property | Value |
|----------|-------|
| Framework | pytest with pytest-asyncio (`asyncio_mode = "auto"`), markers `integration` and `e2e` [VERIFIED: pyproject.toml:84-90] |
| Config file | `pyproject.toml` `[tool.pytest.ini_options]`, `testpaths = ["tests"]` |
| Quick run command | `.venv/bin/python -m pytest tests/docs tests/loadtest/test_knowledge_nfr_consistency.py -q -p no:cacheprovider` (189 passed in 1.20 s at the start of this phase) |
| Adjacent non-live guard command | `.venv/bin/python -m pytest tests/knowledge/relevance/test_bar_pins.py tests/infra/test_grafana_provisioning.py tests/infra/test_prometheus_config.py tests/knowledge/test_compose_knowledge.py tests/libs/test_service_isolation.py -q -p no:cacheprovider -m "not e2e"` (113 passed in 3.14 s with the stack up; some need Postgres) |
| Full suite command | `.venv/bin/python -m pytest tests -m "not e2e"` and `-m e2e`, compared with `scripts/compare_test_outcomes.py` against the Phase 4 baseline. NOT part of this phase unless OD-9-4 says so; `tests/knowledge/relevance/test_real_model_bar.py` is unmarked and fails without the stack by design, so a plain `-m "not e2e"` run needs the stack up |

### Phase Requirements to Test Map
| Req ID | Behavior | Test Type | Automated Command | File Exists? |
|--------|----------|-----------|-------------------|-------------|
| KDOC-03 | PRD lists exactly the 26 v2.0 ids; every mapped path exists; tests define tests; offline vs live columns; honesty sentences present (KNFR-02 and KNFR-04 not met, drills not run, Debezium leg unverified, existence-not-pass, D-15 not run) | unit (doc parse) | `.venv/bin/python -m pytest tests/docs/test_part_b_traceability.py -q` | no, Wave 0 |
| KDOC-03 | PRD NFR numbers equal `loadtest/knowledge_nfr.json` and verdict words equal `docs/knowledge-nfr.md` | unit | same file | no, Wave 0 |
| KDOC-01 | Part B services, routes, settings, tables, migrations, metric names, topics, scripts named in architecture, README, ERD exist in code; RBAC table equals `ROLE_AUDIENCES`; md and html name the same services and tables | unit | `.venv/bin/python -m pytest tests/docs/test_part_b_docs.py tests/docs/test_phase3_docs.py -q` | no, Wave 0 (phase3 module exists) |
| KDOC-01 | Decision record names all nine decisions and each has alternatives, assumption and tradeoff lines; pending-owner items not rewritten as accepted; no compliance claim | unit (text) | `tests/docs/test_part_b_docs.py::test_decision_record_*` | no, Wave 0 |
| KDOC-02 | Dashboard carries the nine Part B decision cards, three flow SVGs, honest items (`not met`, `not shown`, `unverified`), the new marker in header and footer, roadmap with Phases 4 to 9 and one active phase; still self-contained and accessible | unit | `.venv/bin/python -m pytest tests/docs/test_dashboard.py -q` | yes, rewrite |
| KDOC-02 | Runbook names only commands, flags, Schedules, settings and scripts that exist; states the mixed-vector window, that no re-activation tool exists (unless OD-9-1 B), and "not rehearsed"; a model change changes every content hash | unit | `tests/docs/test_part_b_docs.py::test_runbook_*` and the hash test | no, Wave 0 |
| KDOC-02 | The rendered dashboard looks right and Grafana-style figures are legible | manual (owner) | open `docs/architecture-dashboard.html` from disk | manual, justified: visual quality was never testable in earlier dashboard phases |

### Sampling Rate
- **Per task commit:** the quick run command (about 1.2 s plus the new modules).
- **Per wave merge:** quick run plus the adjacent non-live guard command.
- **Phase gate:** quick run green, adjacent guards green, Semgrep on the new test files, `atlas-code-reviewer-agent` verdict recorded, owner's dashboard visual check recorded. The full e2e and full non-e2e regression only if OD-9-4 says so.

### Wave 0 Gaps
- [ ] `tests/docs/test_part_b_traceability.py` covers KDOC-03
- [ ] `tests/docs/test_part_b_docs.py` (and `test_knowledge_runbook.py` if split) covers KDOC-01 and KDOC-02
- [ ] A fixture or helper that reads the v2.0 requirement ids with the archive fallback
- [ ] No framework install is needed

## Security Domain

`security_enforcement` is enabled and `security_asvs_level` is 1 [VERIFIED: .planning/config.json]. This phase ships documentation and tests, so most ASVS categories do not apply; the real risks are disclosure and over-claiming.

### Applicable ASVS Categories
| ASVS Category | Applies | Standard Control |
|---------------|---------|-----------------|
| V2 Authentication | no (no runtime change) | n/a |
| V3 Session Management | no | n/a |
| V4 Access Control | documentation only | The RBAC section must match `ROLE_AUDIENCES` and `scope.py`, enforced by a test |
| V5 Input Validation | no new input path | n/a |
| V6 Cryptography | no | n/a (document only that no keys appear in docs) |
| V8 Data Protection / V14 Configuration | yes | No secrets, tokens, real emails, internal hostnames or backup paths beyond what is already published; settings are named, defaults only when placeholders; synthetic data only |

### Known Threat Patterns
| Pattern | STRIDE | Standard Mitigation |
|---------|--------|---------------------|
| Secrets or credentials pasted into docs or the runbook (compose placeholder passwords exist, for example `changeme-knowledge-local-dev-only`) | Information disclosure | Name the variable and "placeholder, local dev only", never print a password; run a grep for `password`, `secret`, `token`, key headers over the new files in the gate |
| Runbook step that destroys data (`docker compose down -v`, `DROP`, purge `--apply` without an archive) | Tampering | Dry-run first, backup first, name `scripts/pg_backup.sh --logical`, state "never `down -v`", never print raw SQL deletes |
| Over-claiming a control ("HIPAA compliant", "PHI-safe", "implemented") | Repudiation, reputational | Say "design intent, synthetic data only, not assessed"; no compliance mapping; regex guard; org rule requires clause IDs and verification if a mapping is ever added |
| Dashboard pulling an external script or font | Spoofing, information disclosure | `test_self_contained` already forbids it; keep it |
| Real internal paths and owner email addresses in docs | Information disclosure | The decision record already names the owner by email in places; do not add more; use "owner" |
| Query text or PHI in examples | Information disclosure | Names golden queries by id only (existing practice); no example with a patient identifier |

## Sources

### Primary (HIGH confidence: read this session)
- `.planning/ROADMAP.md`, `.planning/REQUIREMENTS.md`, `.planning/STATE.md`, `.planning/PROJECT.md`, `.planning/config.json`
- `.planning/phases/08-*/08-VERIFICATION.md`, `.planning/phases/07-index-freshness/07-VERIFICATION.md`, `07-UAT.md`
- `.planning/research/SUMMARY.md` and the headings and gap tables of `.planning/research/ARCHITECTURE.md`
- `docs/knowledge-retrieval-decisions.md`, `docs/knowledge-nfr.md`, `docs/smarthealth_part_b.md`, `docs/smarthealth_execution_guidelines.md` (Part B plan and evaluation), `loadtest/knowledge_nfr.json`
- `tests/docs/test_phase3_docs.py` (full), `tests/docs/test_dashboard.py` (full), `tests/docs/test_requirement_traceability.py` (full), `tests/loadtest/test_knowledge_nfr_consistency.py` (head)
- `services/knowledge/{scope.py, config.py, schedules.py, maintenance.py (docstring and CLI shape), ingest_cli.py (head), chunking/chunker.py (hash call sites), repository/{generations.py, models.py}, search/repository.py, api/*.py, consumer.py}`, `libs/embedding.py`, `infra/docker-compose.yml` (knowledge and embedder blocks), `infra/prometheus.yml` (job names), `services/gateway/routing.py`, `services/embedder/{Dockerfile, config.py}`
- `docs/architecture-dashboard.html` (head, decision card grammar, roadmap, footer), `docs/architecture.md`, `docs/erd.md`, `docs/erd.html`, `README.md` (structure and the sections quoted)
- pytest runs this session: docs and NFR consistency (189 passed), adjacent guards (113 passed)

### Secondary (MEDIUM)
- SUMMARY frontmatter `key-files` of Phases 4 to 8, mechanically extracted then curated (some entries are annotations, not paths)

### Tertiary (LOW)
- none. No web sources used.

## Metadata

**Confidence breakdown:**
- What exists and what is missing: HIGH, each item read or grepped this session.
- Guard-test behaviour and the pitfalls: HIGH, the test sources were read in full.
- Trace map: HIGH that every listed path exists and the tests define test functions; MEDIUM that each pairing is the best evidence per requirement (curated, not exhaustive).
- Runbook semantics: MEDIUM for facts read in code; LOW for backup-restore as a rollback (A3) and for any live rehearsal.
- Plan decomposition: MEDIUM, a recommendation.

**Research date:** 2026-12-14
**Valid until:** 2026-12-21 (the repository is moving daily; re-run the path check and the baseline test command before planning if any file under `docs/`, `tests/docs/` or `services/knowledge/` changes)
