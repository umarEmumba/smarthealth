---
phase: 05-corpus-and-ingestion
reviewed: 2026-12-11T00:00:00Z
depth: standard
files_reviewed: 28
files_reviewed_list:
  - services/knowledge/activities/ingest.py
  - services/knowledge/repository/generations.py
  - services/knowledge/repository/models.py
  - services/knowledge/migrations/versions/knowledge_0002_chunks.py
  - services/knowledge/workflows/ingest.py
  - services/knowledge/workflows/contracts.py
  - services/knowledge/worker.py
  - services/knowledge/config.py
  - services/knowledge/ingest_cli.py
  - services/knowledge/embedder_client.py
  - services/knowledge/catalog_client.py
  - services/knowledge/phi_guard.py
  - services/knowledge/corpus/manifest.py
  - services/knowledge/parsing/pdf_parser.py
  - services/knowledge/chunking/chunker.py
  - services/knowledge/chunking/tokens.py
  - services/knowledge/records/renderers.py
  - services/knowledge/records/clinic_resolver.py
  - services/knowledge/golden.py
  - services/provider/api/internal.py
  - services/provider/repository/provider_repo.py
  - libs/temporal.py
  - libs/temporal_policies.py
  - libs/embedding.py
  - scripts/seed_corpus_clinics.py
  - infra/docker-compose.yml
  - tests/knowledge/test_compose_knowledge.py
  - tests/knowledge/ingest/test_kill_recovery.py
findings:
  critical: 0
  warning: 6
  info: 7
  total: 13
status: issues_found
---

# Phase 5: Code Review Report

**Reviewed:** 2026-12-11
**Depth:** standard
**Files Reviewed:** 28 (production files read in full; `tests/knowledge/ingest/test_phi_canary.py`, `crash_runner.py` and `tests/e2e/test_knowledge_ingest.py` skimmed; `scripts/corpus_content.py`, `scripts/generate_corpus.py` and the remaining unit tests only grepped)
**Status:** issues_found

## Summary

The ingestion design holds up well. Every `text()` statement is a literal with bound parameters, and the only concatenation is a constant suffix in `active_chunk_count`. Generation activation is a single transaction that row-locks the building and active generations. It carries unchanged rows, retires the old generation and checks the candidate-key count before it flips status. Engine parameters are hidden (`libs/db/postgres.py` sets `hide_parameters=True`), so a failing INSERT does not put chunk text into Temporal history. The new Provider export is gated to the `knowledge` service token with `aud=provider` and gives no route to users. The Knowledge settings class has no Patient URL. Domain errors carry ids and counts only.

I found no data-loss or authentication defects, so there are no BLOCKERs. The warnings are controls that can be bypassed or that silently lose data (the test-only crash switch, the render-mode-3 hidden-text check, the patient-shape detector, an empty-manifest wipe, stale `page` on carried chunks, and a wrong error type in the CLI). The three follow-ups already in `05-SECURITY-GATE.json` are not repeated here.

## Warnings

### WR-01: The test-only `os._exit` switch lives in the production module, is armed by an environment variable alone, and its Compose guard does not cover `env_file`

**File:** `services/knowledge/activities/ingest.py:313-325` (call sites at 603, 671, 737); `tests/knowledge/test_compose_knowledge.py:162-170`; `infra/docker-compose.yml:793-870`
**Issue:** `_crash_point` kills the worker process with `os._exit(137)` when `KNOWLEDGE_TEST_CRASH_AT` equals a point name. The code has no second condition, and `worker.py` does not refuse to start when the variable is set. The only guard is `test_the_crash_switch_is_set_in_no_service_environment`. It checks the compose file text and each service's `environment:` mapping. Both `knowledge` and `knowledge-worker` also load `env_file: infra/.env` (`required: false`), and every other service in the stack does the same. The test never reads that file. A stray `KNOWLEDGE_TEST_CRASH_AT=...` in a developer's or deployer's `.env`, or in an orchestrator-injected env, would make the production worker die at a chosen stage on every run. With `restart: unless-stopped` it would do so in a crash loop. I did not read `infra/.env` because it is a protected secret file.
**Fix:** Do not read process environment inside the production activity path. Inject the hook through the constructor so only test wiring can arm it:
```python
class IngestActivities:
    def __init__(..., crash_hook: Callable[[str], None] | None = None) -> None:
        self._crash = crash_hook or (lambda name: None)
# call sites: self._crash("after_stage") ...
# crash_runner.py builds a hook that reads KNOWLEDGE_TEST_CRASH_AT and calls os._exit.
```
If an env switch must stay, add a startup check in `worker.main()` that exits non-zero when `KNOWLEDGE_TEST_CRASH_AT` is set. Extend the Compose test to parse `env_file` targets and `infra/.env.example`.

### WR-02: `content_hash` excludes `page`, so a carried chunk keeps a stale page and the repin never repairs it

**File:** `services/knowledge/chunking/chunker.py:124-127, 213-228`; `services/knowledge/repository/generations.py:177-180, 335-343`; `services/knowledge/activities/ingest.py:592-593, 770-781`
**Issue:** A chunk's hash is `SHA-256(text, chunker_version, model, audience, clinic_id)`. Page is not part of it. When a PDF is re-pinned and a paragraph moves to another page with the same heading path and the same text, the ordinal and hash are unchanged. `diff_chunks` calls the chunk unchanged, and `_CARRY_SQL` moves the old row, with its old `page`, into the new generation. If every chunk is in that state, `diff.is_empty` is true, no generation is staged, and `record_status` writes the new document hash. After that `prepare_document` reports the document unchanged, so the wrong `page` stays until the next `CHUNKER_VERSION` bump. `page` is the provenance column Phase 6 cites, so a wrong value is a silent citation error.
**Fix:** Include `page` in the hash:
```python
fields = (text, chunker_version, model, audience, clinic_id_token, "" if page is None else str(page))
```
Bump `CHUNKER_VERSION` in the same change. Catalog parts have `page=None` and are unaffected. As an alternative, make `diff_chunks` compare `(content_hash, page)`.

### WR-03: A valid but empty or truncated manifest retires every ingested document

**File:** `services/knowledge/corpus/manifest.py:98-121`; `services/knowledge/activities/ingest.py:518-523`; `services/knowledge/workflows/ingest.py:282-292`
**Issue:** `CorpusManifest.documents` has no `min_length`, and the manifest file itself is not hash-pinned. `{"version":1,"seed":1,"generator":"x","clinics":{},"documents":[]}` passes validation. `plan_run` then computes `vanished = every active document`, and `IngestCorpusWorkflow` calls `retire_source` for each one. One bad commit, a partial `COPY` into the image, or a manifest regenerated with the wrong filter would flip the whole knowledge base to `retired` (invisible to retrieval) with a successful-looking run. `retire_source` also keeps the retired generation and its text.
**Fix:** Require `documents: list[...] = Field(min_length=1)`. In `plan_run`, refuse a retirement set that covers all active sources (or more than a configured fraction) unless an explicit flag is passed. Raise `ManifestInvalid("retirement would remove every document")`.

### WR-04: The hidden-text (render mode 3) scan misses legal whitespace variants

**File:** `services/knowledge/parsing/pdf_parser.py:67, 169-179`
**Issue:** `_RENDER_MODE_3 = rb"(?<![\w.])3 Tr\b"` demands exactly one space between the operand and the operator. PDF allows any whitespace run (spaces, tabs, CR, LF, FF) between tokens. I confirmed that `b"BT 3\nTr (x) Tj ET"`, `b"3  Tr"` and `b"3\r\nTr"` all fail to match. This scan is the control that stops invisible text, such as an injected instruction, from reaching embeddings (A4). A PDF written by another producer can hide text with `3\nTr`. The manifest hash pin limits this to PDFs the team already approved, but the check does not do what its docstring says.
**Fix:** `re.compile(rb"(?<![\w.])3[ \t\r\n\f\x00]+Tr(?![\w])")`. Add `3\nTr`, `3  Tr` and `3\r\nTr` cases to `test_hard_cases`. A tokenised walk of the content stream (pdfminer's `PSBaseParser`) would be more robust.

### WR-05: The patient-shape detector has easy bypasses, and the canary test only exercises formats it already catches

**File:** `services/knowledge/phi_guard.py:35-43`; `tests/knowledge/ingest/test_phi_canary.py:70-72`
**Issue:** I ran the patterns. These return `None` (not detected): `123-45-6789` (a dashed national id), `(555)123-4567` (no separator after the parenthesis), `MRN 12-34-56`, `MRN 1234 5678`, `555-1234`, and `Patient: Jane Doe DOB 03/04/1980`. Only an unbroken run of six or more digits, an `@`, or a separated 3-3-4 phone is caught. This detector is the last layer before text is embedded, and the module docstring accepts that names are undetectable. It does not call out digit groups that people routinely use for identifiers. The canary test plants `MRN 83920417` (an unbroken digit run) and `+1 555 014 7293`, so it cannot fail on these formats and gives false confidence.
**Fix:** Add `r"\b\d{3}-\d{2}-\d{4}\b"`. Add a digit-group pattern (a run of 7 or more digits after ignoring single spaces and dashes). Relax the phone pattern to `\(\d{3}\)\s?\d{3}[ .-]\d{4}`. Add a date-of-birth pattern (`\b\d{1,2}/\d{1,2}/\d{2,4}\b` next to DOB/born). Add the formats to the canary test, with false-positive checks against the corpus text such as "09:00 to 13:00".

### WR-06: The CLI reports `error_type: "Activity"` for run-level failures raised in `plan_run`

**File:** `services/knowledge/ingest_cli.py:151-164`; `services/knowledge/workflows/ingest.py:217`; `tests/knowledge/test_worker_config.py:245-264`
**Issue:** `IngestCorpusWorkflow` calls `plan_run` without catching `ActivityError`. A failure there (`UnknownDocument`, `UnmanifestedFile`, `ManifestInvalid`, `UnknownClinic` from `--document`) fails the workflow with the `ActivityError`. `format_failure` reads only `error.cause`. That is the `ActivityError`, not the `ApplicationError` inside it. So it prints `error_type_of("ActivityError")`, which is `"Activity"`. The module docstring promises the real type. The unit tests build `WorkflowFailureError(cause=ApplicationError(...))` directly, and `test_corpus_workflow.py:315` shows the real shape is `ActivityError` wrapping `ApplicationError`. A plan failure also writes no audit entry, because `audit_run` only runs at the end of a successful plan.
**Fix:** Unwrap in `format_failure`:
```python
cause = error.cause
while isinstance(cause, FailureError) and not isinstance(cause, ApplicationError) and cause.cause is not None:
    cause = cause.cause
```
Add a test that feeds the real nesting. Optionally catch `ActivityError` around `plan_run`, write the failure audit entry, then re-raise.

## Info

### IN-01: `stage_generation`'s `ON CONFLICT DO UPDATE` is dead code and would leave a stale vector if it ever fired

**File:** `services/knowledge/repository/generations.py:271-281`
**Issue:** Every call inserts into a fresh `uuid4()` generation after the duplicate-key check, so the conflict branch cannot trigger. If it ever did, it updates `text` and `content_hash` but not `embedding`, which would leave a vector that no longer matches the stored text.
**Fix:** Remove the clause, or add `"embedding": None` to `set_`.

### IN-02: The `unchanged` and `activate` paths do not refresh `documents.title`, and the title is not in the document hash

**File:** `services/knowledge/activities/ingest.py:303-306, 770-781`
**Issue:** `_document_hash` covers sha256, audience, clinic, chunker version and model. If only a manifest `title` changes, `prepare_document` reports unchanged and `record_status` updates only `content_hash`. The stored title stays stale.
**Fix:** Add `entry.title` to the hash fields. Alternatively let `record_document_status` update the title.

### IN-03: A failed `record_status("unchanged")` flips a healthy document to a failed result

**File:** `services/knowledge/workflows/ingest.py:123-125, 151-160`
**Issue:** The `record_status` call for the unchanged case sits inside the `try`. After retries, an `ActivityError` from that bookkeeping write falls into the `except` branch. The branch tries to write `failed` and returns `DocumentResult(status="failed")`, which fails the whole run, although the active generation is current. The same applies after `activate_generation` has committed, if the result mapping raises `ActivityError`.
**Fix:** Move the unchanged-path `record_status` out of the `try`, or catch its `ActivityError` separately and keep the `unchanged` result.

### IN-04: Retired generations keep chunk text and vectors indefinitely for retired sources

**File:** `services/knowledge/repository/generations.py:533-595`
**Issue:** `retire_source` flips the active generation to `retired`, and `prune_retired` always keeps the most recent retired one (D-25). A document removed from the corpus for a content or safety reason still has its text in `chunks` and in the HNSW index. Retrieval is protected only by the Phase 6 `status = 'active'` join.
**Fix:** For `retire_source`, delete the source's retired chunks, or add an explicit purge operation. Record the retention behaviour in the Phase 6 retrieval contract.

### IN-05: The ingest CLI waits with no timeout

**File:** `services/knowledge/ingest_cli.py:194-197`
**Issue:** `handle.result()` blocks forever when no worker is polling `knowledge-tq`. The e2e test needs its own hang guard.
**Fix:** Add `--timeout-seconds` and wrap the wait in `asyncio.wait_for`. Print `status: running` and the workflow id on timeout, and exit with a distinct code.

### IN-06: The seed script sends admin credentials to any `--gateway-url` and has no local-only guard

**File:** `scripts/seed_corpus_clinics.py:26, 310-317`
**Issue:** The docstring says "LOCAL STACK ONLY", but the script accepts any URL (or `SMARTHEALTH_GATEWAY_URL`) and posts the admin password in the login body. Pointed at a shared environment by mistake, it would create clinics, providers and templates there and send the credentials over plain HTTP if the URL is `http://`.
**Fix:** Refuse non-loopback hosts unless `--i-know-this-is-not-local` is passed, and reject `http://` for non-loopback hosts.

### IN-07: Private cross-module import and a literal default database credential

**File:** `services/knowledge/worker.py:47`; `services/knowledge/config.py:35-38`
**Issue:** `worker.py` imports the underscore-private `libs.http._get_default_client`. `config.py` ships a default connection URL containing `changeme-knowledge-local-dev-only`. It is documented as a local placeholder and Compose overrides it, but a deployment that forgets `KNOWLEDGE_DATABASE_URL` would start with a known credential instead of failing.
**Fix:** Export a public accessor from `libs.http`. For the credential, make the default empty and fail fast outside local dev.

---

_Reviewed: 2026-12-11_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
