# OD-7-1 decision record (Phase 7, plan 07-03, Task 0)

- Question: how should catalog sources treat retired generations, which the HNSW index keeps traversing?
- Answer: **b-and-c** (zero retired generations for catalog sources, plus the one-time owner-gated purge tool).
- Decision-maker: the project owner, umar.hanif@emumba.com (answered through the orchestrator).
- Date: 2026-12-13.
- Effect: Phase 5 D-25 ("keep the active generation and the most recent retired one") is amended for catalog sources only; documents keep one retired generation.
- Plans affected: 07-03 Task 1 (retention rule), 07-03 Task 2 (purge, archive and restore tools, BEFORE records), 07-07 (pre-roll archive via archive-retired-catalog), 07-08 (applies the purge, only after a second go/no-go and a fresh backup).
- Not authorised here: running the purge against the live store in 07-03. The 07-03 live reads are read-only.
- Accepted by the owner: a catalog generation superseded after the rollout is deleted in the same transaction that activates its successor and is not recoverable; active catalog content is recovered by a catalog-only re-sync; pre-rollout retired generations are recoverable from the 07-07 pre-roll archive with restore-purged-catalog.
