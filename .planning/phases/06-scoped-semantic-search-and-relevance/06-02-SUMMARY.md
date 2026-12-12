---
phase: 06-scoped-semantic-search-and-relevance
plan: 02
subsystem: infra
tags: [dependencies, supply-chain, langchain-core, retriever-extra, package-legitimacy-gate]
status: complete

requires:
  - phase: 05-ingestion-and-chunk-store
    provides: extras layout in pyproject.toml and tests/libs/test_dependency_extras.py (05-01)
provides:
  - "`retriever` optional extra holding exactly langchain-core==1.9.4, with the owner verdicts recorded verbatim"
  - "langchain-core 1.9.4 and its approved 12-package tree installed in the host .venv (BaseRetriever and Document import cleanly)"
  - "static guards: retriever pin, no service image installs the extra, no LANGSMITH_ or LANGCHAIN_ variable in Compose or env examples"
affects: [06-07, phase-08-RET-07]

actuals:
  tokens: 4200
  tasks: 2
  commits: 1
plan_head_before: 92ef50c615813f7ceba144110c6ad866134cf727
plan_head_after: a00280b487831424671845f525bf36bb9f74a510
commits: 1

tech-stack:
  added: [langchain-core==1.9.4]
  patterns:
    - "per-package blocking-human legitimacy gate, verdict line recorded verbatim in a pyproject.toml comment"
    - "static guard tests over pyproject.toml, service Dockerfiles and Compose environment (no Docker needed)"

key-files:
  created: []
  modified:
    - pyproject.toml
    - tests/libs/test_dependency_extras.py

key-decisions:
  - "retriever extra is separate from knowledge, corpus and embedder; no service image gains it (OD-4, A7)"
  - "pin 1.9.4: the owner gave verdicts but did not state the pin explicitly; 1.9.4 is the version whose 13-package dry-run tree was shown and approved"
  - "LangSmith tracing stays off, enforced statically by scanning Compose services, x- anchors and both .env.example files"

requirements-completed: []
requirements-enabled: [RET-07]

duration: 6min
completed: 2026-12-12
---

# Phase 6 Plan 02: langchain-core dependency gate Summary

**langchain-core 1.9.4 added through a dedicated `retriever` extra after a per-package owner gate, installed in the host venv only, with static tests proving no service image or Compose environment picks it up or enables LangSmith tracing.**

## Gate outcome (Task 1, blocking-human, resolved by the owner)

Verdict line, recorded verbatim (also in the pyproject.toml comment above the `retriever` extra):

`pin=1.9.4 langchain-core=approved langsmith=approved langchain-protocol=approved meteorjson=approved uuid-utils=approved jsonpatch=approved jsonpointer=approved zstandard=approved xxhash=approved requests-toolbelt=approved certifi=approved distro=approved sniffio=approved`

Note: the owner gave verdicts but did not state the pin explicitly. 1.9.4 was used because it is the version whose dry-run tree (13 packages) was shown to and approved by the owner. Nothing was rejected.

## Accomplishments

- Re-ran `pip install --dry-run "langchain-core==1.9.4"` before installing: it would add exactly the approved 13 (certifi 2026.11.20, distro 1.9.0, jsonpatch 1.48, jsonpointer 3.12, langchain-core 1.9.4, langchain-protocol 0.0.22, langsmith 0.16.12, meteorjson 3.13.0, requests-toolbelt 1.0.0, sniffio 1.3.1, uuid_utils 0.20.0, xxhash 4.1.0, zstandard 0.26.0). The tree matched, so the install proceeded.
- Installed by explicit pin only: `.venv/bin/pip install "langchain-core==1.9.4"`. `pip check` reports no broken requirements.
- Resolved versions added (from `pip freeze` before and after; 132 lines before):
  - added (12): distro==1.9.0, jsonpatch==1.48, jsonpointer==3.12, langchain-core==1.9.4, langchain-protocol==0.0.22, langsmith==0.16.12, meteorjson==3.13.0, requests-toolbelt==1.0.0, sniffio==1.3.1, uuid_utils==0.20.0, xxhash==4.1.0, zstandard==0.26.0
  - upgraded (1): certifi 2026.7.22 to 2026.11.20 (the approved version; certifi was already present)
  - no other package changed.
- `pyproject.toml`: `retriever = ["langchain-core==1.9.4"]` after the `embedder` extra, preceded by a comment block (plan 06-02, OD-4, gate date, verdict line verbatim). `dependencies`, `knowledge`, `corpus`, `embedder` untouched.
- `tests/libs/test_dependency_extras.py`: `FORBIDDEN_IN_BASE` gains `langchain-core` and `langsmith`; new `test_the_retriever_extra_is_exactly_the_approved_pin`, `test_no_dockerfile_installs_the_retriever_extra`, `test_compose_sets_no_langchain_tracing_variables` (walks every Compose service environment mapping or list, top-level `x-` anchors, and both tracked `.env.example` files; asserts keys were parsed so the guard cannot pass vacuously). `test_the_knowledge_image_installs_its_own_extra` is unchanged.

## Verification

- `OTEL_SDK_DISABLED=true .venv/bin/python -m pytest tests/libs/test_dependency_extras.py -q`: 22 passed.
- `.venv/bin/python -c "from langchain_core.retrievers import BaseRetriever; from langchain_core.documents import Document; print('ok')"`: ok.
- tomllib acceptance check (retriever single langchain-core pin, knowledge extra unchanged): passes.
- `.venv/bin/pip check`: exit 0.
- `git status --short services infra`: empty; no Dockerfile or Compose file changed.

## Deviations from Plan

None - plan executed exactly as written (Task 1 gate resolved by the owner before this run; Task 2 executed after a dry-run tree check against the approved list).

## Known Stubs

None.

## Threat Flags

None. T-6-08, T-6-09 and T-6-SC are mitigated as planned: per-package verdicts before install, exact pin, `pip check`, versions recorded above, extra kept out of every image and tracing variables kept out of Compose by static tests. Residual note: a compiled extension (meteorjson) now exists in the host venv by owner approval; it is not present in any container image.

## Self-Check: PASSED

- pyproject.toml and tests/libs/test_dependency_extras.py modified: FOUND
- commit a00280b: FOUND
