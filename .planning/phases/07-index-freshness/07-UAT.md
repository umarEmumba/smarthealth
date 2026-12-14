---
status: testing
phase: 07-index-freshness
source: [07-VERIFICATION.md]
started: 2026-12-14T00:00:00Z
updated: 2026-12-14T00:00:00Z
---

## Current Test

number: 2
name: Provider API -> outbox -> Debezium -> Kafka -> knowledge-index leg (OD-7-3)
expected: |
  After Debezium is repaired (Phase 3 carry-over), a real PATCH of an availability template through the gateway reaches the index within 120 s with no hand-produced event. Until then template edits reach the index via the scheduled path (up to about 960 s, derived).
awaiting: user response

## Tests

### 1. Owner disposition of the flaky e2e (test_deactivated_clinic_leaves_search)
expected: recorded owner answer (override or follow-up)
result: passed - owner chose carry-forward on 2026-12-14; override applied in 07-VERIFICATION.md

### 2. Provider API -> outbox -> Debezium -> Kafka -> knowledge-index leg (OD-7-3)
expected: real gateway PATCH reaches the index within 120 s after Debezium is repaired
result: [pending]

### 3. Event-path delay with the full Schedule running (overlap case)
expected: still searchable within 120 s, or the promise wording changes
result: [pending]

### 4. Live HNSW recall as it bears on "searchable"
expected: owner decides: keep ann (live overlap 0.614), try exact mode, or REINDEX CONCURRENTLY, and whether to add a live-recall gate
result: [pending]

### 5. Planner resolutions OD-7-2 and OD-7-3 to OD-7-8
expected: owner answers recorded in the decision record
result: [pending]

### 6. Leftover test artefacts from 07-10's killed runs
expected: removed or consciously kept
result: partial - throwaway admin phase7-e2e-throwaway-6b622e2f@example.com deleted by explicit owner approval on 2026-12-14 (verified 0 rows). Still present: six p3test.* Kafka topics, one dirty_sources marker, active "Freshness ..." entities.

## Summary

total: 6
passed: 1
issues: 0
pending: 4
skipped: 0
blocked: 0
partial: 1

## Gaps
