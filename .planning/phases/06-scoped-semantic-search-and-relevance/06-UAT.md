---
status: testing
phase: 06-scoped-semantic-search-and-relevance
source: [06-VERIFICATION.md]
started: 2026-12-13T09:21:45Z
updated: 2026-12-13T09:21:45Z
---

## Current Test

number: 1
name: Owner acknowledges KNOWLEDGE_SEARCH_MODE=ann stays the default despite measured HNSW recall loss
expected: |
  Owner confirms keeping the ann default (with exact fallback on short results) given the corrected live diagnostic:
  overlap@10 about 0.9465 on the planner's own plan (single run) and about 0.45 when the ANN leg is forced onto HNSW.
  The recall loss and the unmeasured production plan mix are tracked as an open follow-up.
  (The owner already chose "complete phase, record as open item" in the execute-phase session; this records it formally.)
awaiting: user response

## Tests

### 1. Owner acknowledges KNOWLEDGE_SEARCH_MODE=ann stays the default despite measured HNSW recall loss
expected: Owner confirms the ann default and the tracked follow-up (see Current Test).
result: [pending]

### 2. Clean image build of the knowledge service
expected: |
  `docker compose build knowledge knowledge-worker` completes from scratch (no overlay or docker cp), the services come up healthy,
  and `python -m services.knowledge.evaluate --format json` still passes the relevance bar inside the rebuilt container.
  Background: the running image was refreshed by overlay because four builds failed on network errors during pip install.
result: [pending]

## Summary

total: 2
passed: 0
issues: 0
pending: 2
skipped: 0
blocked: 0

## Gaps
