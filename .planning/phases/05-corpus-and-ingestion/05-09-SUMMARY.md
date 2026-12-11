---
phase: 05-corpus-and-ingestion
plan: 09
subsystem: knowledge
tags: [phi-canary, kill-test, crash-switch, regression-gate, semgrep, code-review, ing-05, ing-06]

requires:
  - phase: 05-corpus-and-ingestion
    provides: ingestion workflows and activities (05-07), worker, CLI and live ingestion (05-08), chunk store (05-06), manifest and detector (05-01, 05-04)
provides:
  - "tests/knowledge/ingest/test_phi_canary.py: six planting channels, seven sinks, positive controls, log-shape and history rules, default run (no marker)"
  - "services/knowledge/activities/ingest.py: CRASH_ENV, CRASH_POINTS, _crash_point (test-only os._exit(137) switch)"
  - "tests/knowledge/ingest/crash_runner.py and test_kill_recovery.py: real process kill at three points with active-set equality and convergence"
  - "no-Patient architecture test over every Phase 5 module, scripts and a nested positive control; Compose pin that the crash switch is set nowhere"
  - "05-TEST-FINAL.txt (no new failure against 04-TEST-FINAL.txt) and 05-SECURITY-GATE.json (Semgrep Passed, atlas-code-reviewer-agent APPROVED)"
affects: [06 retrieval]

actuals:
  tokens: 40000
  tasks: 3
  commits: 5

plan_head_before: 80c8c3140b588bc005a4126faad1c5cf5b0032c7
plan_head_after: 4283c2a0b7b40f297e84cd3321b0c3f144119f66

tech-stack:
  added: []
  patterns:
    - "Canary harness: one detector over named sinks, with controls that plant the canary in each sink kind and a control that proves the pdfminer DEBUG leak the worker's logger pin prevents"
    - "Temporal history sink is base64-decoded before it is searched (proto JSON hides payload text)"
    - "Kill test: subprocess runs the real activity bodies against a test schema, dies with os._exit(137), parent asserts on the store"

key-files:
  created:
    - tests/knowledge/ingest/test_phi_canary.py
    - tests/knowledge/ingest/test_kill_recovery.py
    - tests/knowledge/ingest/crash_runner.py
    - tests/knowledge/test_phase5_gate_fixes.py
    - .planning/phases/05-corpus-and-ingestion/05-TEST-FINAL.txt
    - .planning/phases/05-corpus-and-ingestion/05-SECURITY-GATE.json
  modified:
    - services/knowledge/activities/ingest.py
    - services/knowledge/ingest_cli.py
    - tests/knowledge/test_no_patient_client.py
    - tests/knowledge/test_compose_knowledge.py

key-decisions:
  - "ING-05 and ING-06 closed here: the canary and the kill test are the last clauses of each requirement"
  - "Canary table dump excludes the vector column (floats are not text and only add false digit matches)"
  - "Code review was run through the read-only CLI (claude -p --agent atlas-code-reviewer-agent with Read and read-only git/grep/cat allowed) because this executor had no Agent tool"

requirements-completed: [ING-05, ING-06]

duration: about 5.5 h wall (two 35 to 42 minute regression runs, one repeated; a rate-limit pause)
completed: 2026-12-11
status: complete
---

# Phase 5 Plan 09: PHI Canary, Kill Test and Phase Gate Summary

**A planted fake patient never reaches any table, log, Temporal history, metric or CLI output through six input channels, a worker killed at three points never hides the previous generation, and the phase gates are clean (no new test failure, Semgrep Passed, code review APPROVED).**

## Task 1 (tracer, `4afc2b6`): PHI canary

Canary values: name "Zebulon Quixleyfarthing", MRN "MRN 83920417", phone "+1 555 014 7293". Each channel runs `IngestCorpusWorkflow` on the real worker code, a test schema, the fake embedder and a fresh corpus copy and fake catalog. Seven sinks after every run: table dump (chunks, documents, generations, vector column omitted), `capture_logs`, stdout and stderr (`capsys`), `caplog` at DEBUG, decoded Temporal histories of the parent and every child started, `generate_latest()`, and the CLI's `format_result`/`format_failure`.

| Channel | Outcome (asserted) |
|---------|--------------------|
| 1 catalog decoy keys on every row of four exports | run completes, 16 sources created, no record failure |
| 2 hash-mismatched PDF | only clinic-a-faq fails, `ManifestHashMismatch`; other 15 sources created; nothing stored for it |
| 3 un-manifested `canary-stray.pdf` | `plan_run` fails `UnmanifestedFile`; no child started; 0 chunks |
| 4 manifest entry with `patient_id` | `plan_run` fails `ManifestInvalid`; no child started; 0 chunks |
| 5 provider name holding the MRN digits | run completes; providers `failed_count` 1, `failed_sample` that id as `UnsafeField`; `entities_active - entities_stored` 1; no part stored |
| 6 manifest-pinned canary PDF (hash verifies) | only clinic-a-faq fails with `PatientShapedText` from the staging detector; 0 chunks and 0 generations for it; run ends failed |

No canary value, nor the MRN digits or phone digits alone, appeared in any sink in any channel. No production leak was found, so no production code changed for the canary.

Controls: the canary is present in every planted input (catalog rows, canary PDF text read back with pdfplumber, the modified manifest); a deliberate leak is found through structlog, stdlib logging, stdout, stderr, a table row, a metrics label and a base64 Temporal payload; and, with the `pdfminer` logger at DEBUG, parsing the canary PDF leaks the text into `caplog`, which is what `worker.quiet_third_party_loggers` prevents (the test applies that same pin, T-05-34). Log-shape rule (D-34): every `knowledge.*` event over a run that exercises success, refusal and record-failure paths (more than 20 events, covering plan_run, stage_document, embed, activate and record_failed) has only bool/int/float/None or strings matching `^[A-Za-z0-9_.:/=-]{0,128}$` and renders in at most 512 characters; the shape function is shown to reject a sentence, a 129-character token and a list. A8: the first answer sentence of network-faq is found in the stored chunks (control) and in no history, log, metrics text or CLI output. The module has no pytest marker (checked by the plan's `ast` command).

The tracer gate ran: automated verify re-run after commit, 8 passed, then expansion.

## Task 2: kill test and guards (`ea23e05` RED, `5d57b87` GREEN)

`_crash_point(name)` calls `os._exit(137)` only when `KNOWLEDGE_TEST_CRASH_AT` equals `name`, at `after_stage` (after the staged generation commits), `after_embed_batch_1` and `before_activate` (before the activation transaction). `crash_runner` runs prepare, stage, embed loop and activate with batch size 8 so batch 1 is mid-embedding.

| Crash point | Exit code | Active chunks before | Active chunks after kill | Active chunks after clean re-run | Kill left |
|-------------|-----------|----------------------|--------------------------|----------------------------------|-----------|
| after_stage | 137 | 24 | 24 (ids and hashes equal G1's) | 24 | 1 active + 1 building |
| after_embed_batch_1 | 137 | 24 | 24 (equal) | 24 | 1 active + 1 building |
| before_activate | 137 | 24 | 24 (equal) | 24 | 1 active + 1 building |

After each clean re-run: status `replaced`, the edited chunk's new hash is active, unchanged chunks carried, no `(document_id, ordinal)` twice, no building generation. `ACTIVE_CHUNKS_SQL` count unchanged after each kill. Unset, empty or other values never exit. No-Patient scan covers every subpackage, the five modules and the three scripts, and a bad file two levels deep in a copied package is flagged. Compose pins that `KNOWLEDGE_TEST_CRASH_AT` appears nowhere (text and every service environment).

## Task 3: phase gate

TASK3_BASE (`git rev-parse HEAD` before Task 3's first commit): `5d57b873261749a24ccaadec0676627f5e5f8cd0`. `git diff --name-only "$TASK3_BASE"..HEAD` lists only `services/knowledge/ingest_cli.py` and `tests/knowledge/test_phase5_gate_fixes.py` (fix scope, A26d) and the two recorded files `05-TEST-FINAL.txt` and `05-SECURITY-GATE.json`.

**Regression against 04-TEST-FINAL.txt** (full stack up, AC power, `caffeinate -i`, nothing else running):

| Section | 04-TEST-FINAL | 05-TEST-FINAL |
|---------|---------------|---------------|
| non-e2e | 15 failed, 2353 passed | 15 failed, 2748 passed (13 skipped, 108 deselected), 33 min 46 s |
| e2e | 34 failed, 20 errors, 50 passed | 33 failed, 21 errors, 53 passed, 41 min 54 s |

`scripts/compare_test_outcomes.py` prints "no new failures" (exit 0). In e2e one id moved from FAILED to ERROR (`test_phase3_trace.py::test_one_booking_is_one_connected_trace...`), one id set unchanged; `tests/e2e/test_knowledge_ingest.py` passes, and all of `tests/knowledge` (429 tests before the gate fix) passed.

**Gate fix:** the first full non-e2e run showed one new failure, `tests/events/test_classify.py::test_no_transient_classifier_outside_classify`, on `services/knowledge/ingest_cli.py:189` (a transient-class `isinstance` in the CLI, from 05-08). It is deterministic (reproduced in isolation), not a flake. Fixed inside fix scope (`f4a91e6`): the CLI now maps a failed start with separate `except` clauses; exit codes are unchanged. Regression tests in `tests/knowledge/test_phase5_gate_fixes.py` (the scan is clean for the module; each failed-start type keeps its exit code; an unrelated error propagates). The non-e2e section was then re-run in full from scratch and recorded; that run has the 15 baseline failures only. The knowledge-worker container still runs the image built before `f4a91e6` (behavior identical, rebuild not needed).

**Semgrep: Passed.** `semgrep --config p/python --metrics=off` over services/knowledge, the two provider files, libs/temporal.py, libs/temporal_policies.py, libs/embedding.py, the three scripts and infra/docker-compose.yml: 42 files, 0 findings, 0 errors; `--config p/docker-compose` over the Compose file: 0 findings; the fixed CLI and the new test re-scanned clean. The plan's `--config auto` is rejected with `--metrics=off`. No action needed.

**Code review: APPROVED** by atlas-code-reviewer-agent (38 files read, every production file in scope; no critical, high or medium finding). Audit posture re-verified: ingestion tables hold only detector-checked corpus text and allow-listed public catalog fields, one audit entry per run (counts only), reads unaudited per the Phase 1 convention. Minor follow-ups (not fixed here): KNOWLEDGE_CATALOG_SCOPE=all to revisit for Phase 6 audience filtering; the embedder-client `httpx.AsyncClient` has no explicit close; `_message` falls back to `str(exc)` for ManifestInvalid, CatalogPagingError and EmbedderContractError, safe only while those modules keep their message discipline. The review ran before `f4a91e6` (a six-line CLI change, re-scanned by Semgrep and covered by the regression test).

## Deviations from Plan

**1. [Rule 3 - Blocking] Reviewer spawned through the CLI.** This executor had no Agent tool, so the read-only review ran as `claude -p --agent atlas-code-reviewer-agent` with Read and read-only git/grep/cat/ls/wc tools only and Write/Edit disallowed. The repository was unchanged by it.

**2. [Rule 1 - Bug] ingest_cli transient-class isinstance (05-08), fixed at `f4a91e6`** as described above.

**3. [Rule 3 - Blocking] Verify command order.** The literal Task 2 verify command interleaves files of `tests/knowledge/ingest` with files of `tests/knowledge`; pytest 9.1.1 then loses the ingest conftest fixtures for the later ingest file (`fixture 'activities_env' not found`; reproduced with 05-07 files only, unrelated to this plan). The same files pass when grouped by directory, and `pytest tests/knowledge` passes in full.

**4. Crash runner output.** The runner prints a `RESULT {json}` line because structured logs share stdout; the plan only said "prints the outcome".

**5. Environment.** The first non-e2e run was started on battery power; the Mac was on AC for the later runs and the recorded runs. The first non-e2e run (16 failed) is not the recorded one; the recorded run is the post-fix full re-run.

## Rollback

- Remove the crash switch: `git revert 5d57b87` (the kill test then fails to import by design). Tests only otherwise: `git revert 4afc2b6 ea23e05`. The CLI fix: `git revert f4a91e6` (reintroduces the failing classify scan).
- No data, migration or Compose change was made in this plan; the live stack, index and image are untouched. Test schemas are dropped by the fixture.

## Known Stubs

None.

## Threat Surface

T-05-35 and T-05-36 mitigated and proven (canary, log-shape). T-05-37 mitigated (Compose pin; switch read only from `KNOWLEDGE_TEST_CRASH_AT`). T-05-38 mitigated (three kills, active-set equality, convergence). T-05-39 mitigated (security gate file with triaged Semgrep and APPROVED verdict). No new endpoint, auth path or schema.

## Live stack

After the e2e and non-e2e runs: 27 containers healthy; grafana, prometheus and temporal-ui have no healthcheck and are up. Jaeger is not running and `connect-init` is an old one-shot exit (both pre-existing and noted in 05-08).

## Self-Check: PASSED

- Files exist: test_phi_canary.py, test_kill_recovery.py, crash_runner.py, test_phase5_gate_fixes.py, 05-TEST-FINAL.txt, 05-SECURITY-GATE.json.
- Commits found: 4afc2b6, ea23e05, 5d57b87, f4a91e6, 4283c2a (`git rev-list --count` from the persisted ledger: 5 before this summary).
