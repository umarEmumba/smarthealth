---
status: testing
phase: 06-scoped-semantic-search-and-relevance
source: [06-VERIFICATION.md]
started: 2026-12-13T09:21:45Z
updated: 2026-12-13T09:48:28Z
---

## Current Test

number: 2
name: Clean image build of the knowledge service
expected: |
  `docker compose build knowledge knowledge-worker` completes from scratch (no overlay or docker cp), services healthy,
  and `python -m services.knowledge.evaluate --format json` still passes the relevance bar inside the rebuilt container.
awaiting: user response

## Tests

### 1. Owner acknowledges KNOWLEDGE_SEARCH_MODE=ann stays the default despite measured HNSW recall loss
expected: Owner confirms the ann default and the tracked follow-up.
result: pass

### 2. Clean image build of the knowledge service
expected: |
  `docker compose build knowledge knowledge-worker` completes from scratch (no overlay or docker cp), the services come up healthy,
  and `python -m services.knowledge.evaluate --format json` still passes the relevance bar inside the rebuilt container.
  Background: the running image was refreshed by overlay because four builds failed on network errors during pip install.
result: [pending]

## Summary

total: 2
passed: 1
issues: 0
pending: 1
skipped: 0
blocked: 0

## Gaps
