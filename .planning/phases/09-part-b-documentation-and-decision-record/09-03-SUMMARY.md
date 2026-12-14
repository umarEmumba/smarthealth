---
phase: 09-part-b-documentation-and-decision-record
plan: 03
subsystem: documentation
tags: [erd, readme, drift-guards, pytest, part-b, pgvector]

requires:
  - phase: 08-retrieval-observability-and-measured-nfrs
    provides: measured KNFR verdicts, dashboard uid smarthealth-knowledge-retrieval
  - phase: 09-part-b-documentation-and-decision-record
    provides: plan 09-02 architecture section 11 and tests/docs/test_part_b_docs.py (helpers imported)
provides:
  - knowledge_db section in docs/erd.md (Mermaid) and docs/erd.html
  - README Part B content (intro, what exists, service map, routes, RBAC summary, ingest and test, settings, stack, limitations)
  - tests/docs/test_part_b_readme_erd.py (ERD and README drift guards)
affects: [09-07]

actuals:
  tokens: 21000
  tasks: 2
  commits: 2
plan_head_before: e707fdee2f08f8eedeb79f8e922af43e03dd4546
plan_head_after: 05efa20f30af85902670cd80a7466eb2c76be5c5

tech-stack:
  added: []
  patterns:
    - "ERD section sliced heading-to-next-heading in md and html and compared name-for-name (constraints, indexes, revisions) with each other and with models.py and the migrations"
    - "README settings table parsed outside the Phase 3 slice and compared with the validation_alias values and with the field defaults the settings classes declare"

key-files:
  created:
    - tests/docs/test_part_b_readme_erd.py
  modified:
    - docs/erd.md
    - docs/erd.html
    - README.md

key-decisions:
  - "tests/docs/test_phase3_docs.py was not edited; the new module imports its helpers and two helpers from tests/docs/test_part_b_docs.py"
  - "README defaults are compared with the field defaults declared by KnowledgeSettings and EmbedderSettings (not only with a text search of the code corpus), so a wrong default fails"
  - "Part B README settings table sits after the host-ports paragraph and before ## Technology stack, outside the Phase 3 settings slice"

requirements-completed: []

coverage:
  - id: D1
    description: "knowledge_db sections in erd.md and erd.html name the five tables, vector(384), the HNSW index, every named constraint and the three migrations; names equal the models and migration files and each other"
    requirement: KDOC-01
    verification:
      - kind: unit
        ref: "tests/docs/test_part_b_readme_erd.py tests/docs/test_phase3_docs.py"
        status: pass
    human_judgment: false
  - id: D2
    description: "README Part B settings table equals the KNOWLEDGE_ and EMBEDDER_ validation_alias set of the two config files and its defaults equal the declared defaults"
    requirement: KDOC-01
    verification:
      - kind: unit
        ref: "tests/docs/test_part_b_readme_erd.py"
        status: pass
    human_judgment: false
  - id: D3
    description: "README routes exist, stale scrape-target and dashboard counts are gone, every provisioned dashboard uid is named, RBAC summary equals ROLE_AUDIENCES, Part B limits carry the not-met and not-run items, no compliance claim or secret"
    requirement: KDOC-01
    verification:
      - kind: unit
        ref: "tests/docs/test_part_b_readme_erd.py"
        status: pass
    human_judgment: false
  - id: D4
    description: "Whether a newcomer finds the README Part B content clear and correctly placed; Mermaid rendering and HTML layout of the ERD section"
    verification: []
    human_judgment: true
    rationale: "No test renders the Mermaid block or the HTML page; readability is an editorial judgment"

duration: about 20 minutes
completed: 2026-12-14
status: complete
---

# Phase 9 Plan 03: knowledge_db in the ERD and Part B in the README Summary

**The ERD (md and html) shows knowledge_db as built (five tables, vector(384) with its HNSW cosine index, named constraints, three migrations) and the README describes Part B, its two routes, its settings, how to ingest and test it and what is not met, with a new test module tying every name, setting, default, route, dashboard and count to the code.**

## Accomplishments

- `docs/erd.md`: `## knowledge_db (Part B, Phases 4 to 7)` between the MongoDB section and the cross-service references: a Mermaid erDiagram of `generations`, `documents`, `chunks`, `dirty_sources`, `processed_events`; a table role per table; notes on the vector extension (created at bootstrap by `infra/postgres-init/create-service-databases.sh`, only verified by `knowledge_0001_baseline`), the HNSW index parameters, the 384 dimension as a one-way door, all eleven check constraints, generation activation and `RETIRED_KEEP`, id-only references to Organization and Provider, and no patient-linked field. Added a cross-service reference row and a design note.
- `docs/erd.html`: the same section in the file's markup (five entity cards), a dashed cross-service line.
- `README.md`: title and intro for Part A and Part B; What-exists rows for the knowledge API, embedder, ingestion, freshness and observability; the Jaeger/Prometheus/Grafana row rewritten without a scrape-target count and naming all five dashboards by uid; service-map lines; API rows for `POST /api/knowledge/search` and `GET /api/knowledge/status`; a RBAC summary equal to `ROLE_AUDIENCES`; `### Part B: ingest and test`; `### Part B (knowledge) settings` (every `KNOWLEDGE_` and `EMBEDDER_` alias, 34 variables) between the host-ports paragraph and `## Technology stack`; a Part B stack line; a Part B limitations block (KNFR-02 and KNFR-04 not met, drills not run, D-15 not run, Debezium leg unverified, Phase 7 `human_needed`, no re-activation tool, synthetic data only).
- `tests/docs/test_part_b_readme_erd.py` (27 tests): ERD section names versus models and migration files, md and html name-set equality, dimension equality, reverse check that every model constraint is named; README settings versus both config files (aliases both ways, defaults versus declared defaults), routes, stale counts, dashboard uids and any stated dashboard count, limitation needles, sibling links, ingest and test subsection (modules, flags, test paths exist), RBAC summary, compliance and secret sweeps. Bite checks were run by mutating the md section and the README and observing failures.

## Task Commits

1. **Task 1 (tracer): knowledge_db in the ERD (md and html) with drift guards** - `03b5c11` (red run observed first: 10 failed; green after content; tracer verify re-run green, expansion continued)
2. **Task 2: README Part B** - `05efa20` (red run observed first: 14 failed; green after content)

## Verification run

- `.venv/bin/python -m pytest tests/docs tests/loadtest/test_knowledge_nfr_consistency.py -q`: 275 passed (includes the plan's verify command, `tests/docs/test_part_b_readme_erd.py` and `tests/docs/test_phase3_docs.py`, passing together; also `tests/docs/test_part_b_docs.py` from plan 09-02).

## Verification skipped (owner directive, OD-9-4)

Not run: the full non-e2e and e2e suites, any live-stack test, Docker Compose, the real-model gate, load tests, live rehearsals. The README commands for the real-model gate and the e2e tests were written, not executed. The tests here read files and import small pure modules; they prove names, settings and counts match the code, not that the described behaviour holds. Semgrep and the code-review gate for the new Python test module belong to plan 09-07 and were not run. No Mermaid renderer exists in the repo, so the ERD diagram was not rendered, and neither HTML nor README was viewed in a renderer.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug in plan text] The ingest command has no `run` subcommand**
- **Found during:** Task 2
- **Issue:** The plan says to document "`python -m services.knowledge.ingest_cli run`". `services/knowledge/ingest_cli.py` defines no subcommand; a documented `run` would fail with exit code 2.
- **Fix:** The README documents the real invocation (`python -m services.knowledge.ingest_cli`, with `--document`, `--catalog`, `--catalog-only`, `--include-image-only` and exit codes 0 to 4) and a test checks every flag against the module.
- **Files modified:** README.md, tests/docs/test_part_b_readme_erd.py
- **Commit:** 05efa20

**2. [Rule 1 - Accuracy] Part B suites not described as offline**
- **Found during:** Task 2
- **Issue:** The plan asks for "the offline Part B suites". The knowledge store tests create a per-test schema in the Compose Postgres, so `tests/knowledge` is not offline.
- **Fix:** README separates the documentation tests (no stack) from `tests/knowledge tests/embedder` (need the Compose containers).
- **Commit:** 05efa20

## Known Stubs

None.

## Issues Encountered

- `docs/knowledge-runbook.md` (plan 09-05) did not exist when this plan ran for the README link; the README names it by path and the test checks only that the path is written, as the plan specifies (09-07 tests the links). The README test does check that `docs/knowledge-retrieval-decisions.md`, `docs/knowledge-nfr.md` and `docs/architecture.md` exist.
- The stale "human check pending" wording in older docs is outside this plan's files and was not touched.

## Threat Flags

None. Documentation and a read-only test module only; the README prints database URLs with the angle-bracket password placeholder and names secret files by path; a test rejects PEM headers and non-placeholder URL passwords.

## Next Phase Readiness

Ready for 09-07. KDOC-01 is not marked complete (OD-5/OD-9-5: plan 09-07 completes the KDOC rows after the phase gate).

## Self-Check: PASSED

- docs/erd.md, docs/erd.html, README.md, tests/docs/test_part_b_readme_erd.py: FOUND
- commits 03b5c11 and 05efa20: FOUND
