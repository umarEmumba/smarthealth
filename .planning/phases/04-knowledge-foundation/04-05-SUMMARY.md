---
phase: 04-knowledge-foundation
plan: 05
subsystem: embedder
tags: [embedder, fastembed, onnx, bge-small, offline-model, fastapi, docker, knw-03, knw-05]
status: complete
requires:
  - phase: 04-knowledge-foundation
    provides: 04-02 pgvector Postgres swap (no code dependency); 04-06 status probe that calls the embedder URL
provides:
  - libs/embedding.py: shared backend (ModelSpec table, lazy-fastembed FastembedBackend, model_checks) usable by both D-08 topologies
  - services/embedder: POST /embed (document and query modes), /health, /metrics, selfcheck, config
  - Embedder image smarthealth-embedder:phase4 with the model baked at a pinned revision, offline, non-root
  - pyproject extras knowledge (pgvector==0.5.1) and embedder (fastembed==0.9.1); base dependencies unchanged
affects: [04-07, 04-08, 04-09, 04-10, 04-11]
actuals:
  tokens: 11000
  tasks: 3
  commits: 2
plan_head_before: 99296a08b0b8b0b0d40dfec0cb35b7c74845cd97
plan_head_after: 2fb2cef182a9538820e8d1a4210e5ed9d2bf8581
tech-stack:
  added: [fastembed 0.9.1 (extra, owner-approved), pgvector 0.5.1 (extra, owner-approved), onnxruntime 1.32.0 (transitive, never pinned)]
  patterns: [lifespan-loaded single model with /health 503 until warm, asyncio.to_thread under a lock, pure-ASGI body cap, revision-pinned model bake loaded through specific_model_path, selfcheck run at image build]
key-files:
  created:
    - libs/embedding.py
    - services/embedder/__init__.py
    - services/embedder/config.py
    - services/embedder/app.py
    - services/embedder/selfcheck.py
    - services/embedder/Dockerfile
    - tests/embedder/__init__.py
    - tests/embedder/conftest.py
    - tests/embedder/test_api.py
    - tests/embedder/test_model.py
  modified:
    - pyproject.toml
key-decisions:
  - "Backend lives in libs/embedding.py and imports fastembed only inside FastembedBackend.__init__, so the separate container and the 04-10 in-process fallback share one implementation and the host (no extra) still imports it"
  - "The BGE query instruction is applied once, in the app, in query mode only; fastembed applies none. truncated is read from tokenizer overflowing pieces, not from the id count"
  - "Validation errors return loc/msg/type only: FastAPI's default 422 echoes the offending input, which could return a text (D-13)"
  - "The body cap is a pure ASGI middleware that also rewrites FastAPI's 400 (raised while reading a chunked body) to 413"
requirements-partial: [KNW-03, KNW-05]  # embedder service and offline image done; memory limit, compose wiring, measurements (04-09/04-10/04-11) and the post-swap full-suite proof remain
duration: "about 35 min"
completed: 2026-12-08
---

# Phase 4 Plan 05: Embedder service Summary

A single-process FastAPI embedder serving 384-dim unit vectors from `Qdrant/bge-small-en-v1.5-onnx-Q` baked at revision `aa8f8b060edb00e03bfdd08813a2949946c8ba55`, proven end to end inside a `--network none --memory 768m --cpus 2` container, with the model backend placed in `libs/embedding.py` so either D-08 topology can reuse it.

## Package legitimacy gate (Task 1)

Answered by the owner (real user) in the live session, recorded verbatim: **"approved"**. Approved packages: fastembed 0.9.1 and pgvector 0.5.1 (onnxruntime 1.32.0 comes transitively, never pinned directly). No other new package was installed. pgvector is declared in the `knowledge` extra only; it is not installed anywhere in this plan (the knowledge image in 04-08 will install it).

## What was built

- **Task 2 (tracer)** `a9873d3`: extras, `libs/embedding.py`, config, `/health` and `POST /embed`, selfcheck (in-process and `--probe`), Dockerfile, FakeBackend conftest and the first contract tests. The tracer was verified end to end before Task 3 (image build with build-time selfcheck, network-less selfcheck, default-CMD offline probe, non-root uid).
- **Task 3** `2fb2cef`: tests first (7 red), then the 413 body cap, text-free 422/503 mapping, the five `embedder_*` metrics, one text-free log line per request, and `tests/embedder/test_model.py`.

## Verification evidence

- `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/embedder -q`: 27 passed, 1 skipped (test_model.py, no fastembed on the host, as expected). Plan floor was 15 tests in test_api.py; it has 27.
- `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/libs/test_multiprocess_metrics.py -q`: 19 passed.
- Image build (`docker build -q -f services/embedder/Dockerfile -t smarthealth-embedder:phase4 .`) succeeds, rebuilt after each code change; build-time selfcheck passes.
- Image size: 262,389,730 bytes content (1.02 GB as `docker images` reports disk usage on this Docker 29 store); image id after final build `ac1072fb1e53`.
- Network-less selfcheck (`docker run --rm --network none --memory 768m --memory-swap 768m --cpus 2 -e OMP_NUM_THREADS=2 -e EMBEDDER_THREADS=2 ... python -m services.embedder.selfcheck`) exits 0, printing:

```json
{"model": "BAAI/bge-small-en-v1.5", "revision": "aa8f8b060edb00e03bfdd08813a2949946c8ba55", "dim": 384, "checks": ["health", "model_checks", "embed_document", "embed_query", "batch_bound"], "failures": []}
```

- Default-CMD offline proof: container started with its default CMD (uvicorn, one worker) under `--network none --memory 768m --memory-swap 768m --cpus 2`; `docker exec ... python -m services.embedder.selfcheck --probe http://127.0.0.1:8000` printed `{"probe": "http://127.0.0.1:8000", "failures": []}` and exited 0; the container was stopped by name and `docker ps -a --filter name=smarthealth-embedder-offline-probe -q` printed nothing.
- `docker run --rm smarthealth-embedder:phase4 id -u` printed 10001.
- `.venv/bin/python -c "import libs.embedding, services.embedder.app"` succeeds on the host without fastembed (also asserted in a fresh interpreter by a test).
- D-12: the tomllib assertion from the plan exits 0 and no line of the base `dependencies` list changed.

## Semgrep status

Passed. `semgrep --config auto libs/embedding.py services/embedder` (296 rules, 6 files). First run reported 2 findings (`dynamic-urllib-use-detected` on the two `urlopen` calls in `selfcheck.py`); action taken: `probe()` now refuses any URL whose scheme is not http or https (with a test) and the two calls carry a `nosemgrep` marker. Re-run: 0 findings.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 2 - Missing critical functionality] 422 body echoed the input text**
- **Found during:** Task 3 (canary test)
- **Issue:** FastAPI's default validation response includes `input`, so an over-long or invalid text would be returned in an error body, against D-13 and T-04-23.
- **Fix:** a `RequestValidationError` handler returning only loc, msg and type; test `test_validation_errors_do_not_echo_the_input`.
- **Files modified:** services/embedder/app.py, tests/embedder/test_api.py
- **Commit:** 2fb2cef

**2. [Rule 1 - Bug] Chunked oversize body returned 400, not 413**
- **Found during:** Task 3 (first implementation)
- **Issue:** FastAPI converts an exception raised while reading the body into its own 400, so the cap exception was masked.
- **Fix:** the middleware tracks that the cap was exceeded and replaces the outgoing 400 with the 413 response.
- **Files modified:** services/embedder/app.py
- **Commit:** 2fb2cef

**3. [Rule 2 - Security] Semgrep dynamic-urllib finding in selfcheck probe**
- **Found during:** Semgrep run after Task 3
- **Fix:** http/https scheme allow-list in `probe()` plus a test. **Commit:** 2fb2cef

Plan structure notes (not defects): `EmbedderSettings` subclasses `SharedSettings` as the plan specified, although 04-06 moved the knowledge service to `PlatformSettings`; the embedder reaches no peer service, so this inherits unused URLs only and is harmless. The Task 3 behavior-first (TDD) cycle was committed as one task commit with tests and implementation together, as the plan describes a single Task 3 commit.

## Issues Encountered

- With no network (`--network none`) the OpenTelemetry OTLP exporter logs "Failed to export traces to localhost:4317" lines at startup and exit. They are harmless noise (tracing has no collector in that probe) and do not affect serving, exit codes or the selfcheck result. Compose in 04-09 supplies the real OTLP endpoint.
- The host `.venv` has no fastembed, so `tests/embedder/test_model.py` is skipped on the host; the real-model checks run in the container (build-time selfcheck and the verification runs above).

## Authentication Gates

None.

## Known Stubs

None.

## Threat Flags

None beyond the plan's register. The embedder is unauthenticated by design (T-04-25, accepted, no host port until 04-09 asserts it).

## Requirements

Not marked complete, because this plan evidences only part of each:
- KNW-03: the embedder serves embeddings from a locally baked model with no runtime network (proven). Still open: the Compose container under a memory limit and thread caps (04-09 or 04-10), and the measurements and documented fallback (04-11).
- KNW-05: the embedder tests and the multiprocess metrics test pass, but the full-suite proof after the image swap and new containers is later work (04-07, 04-11).

## Self-Check: PASSED

- Files present: libs/embedding.py, services/embedder/{__init__,config,app,selfcheck}.py, services/embedder/Dockerfile, tests/embedder/{__init__,conftest,test_api,test_model}.py, pyproject.toml (modified).
- Commits present: a9873d3, 2fb2cef (`git rev-list --count` from the ledger base = 2).
