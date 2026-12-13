# Knowledge retrieval: Phase 6 decision record

Scoped semantic search over the knowledge store (RET-01 to RET-05, RET-07). This file records the
decisions taken in Phase 6 with the numbers that justify them. Every number names its source:
**run** is the real-model evaluation of plan 06-09 on 2026-12-13 (`python -m services.knowledge.evaluate
--format json --live-diagnostic`, inside the `knowledge` container, embedder service, model
`sentence-transformers/all-MiniLM-L6-v2`, revision `d13954661f83248295ba75c1ed411eef3b7b936e`); **preview** is the
research spike of 2026-12-11 (a throwaway probe, not the shipped pipeline, so its values differ slightly from the run);
**06-NN** is a plan summary. The document names golden queries by id only and quotes no query text.

All data is synthetic. Nothing here is claimed as production-hardened.

## 1. Decisions summary

| # | Decision | Outcome | Evidence |
|---|----------|---------|----------|
| 1 | RET-09 hybrid search (tsvector plus RRF) | **Defer, flagged for the owner**: the measured RRF gain is larger than the preview predicted, so the owner may want to revisit | section 2 |
| 2 | Live store pollution and OD-1 | Gate on an isolated clean eval store; exact-scan fallback; `KNOWLEDGE_SEARCH_MODE` switch; shipped default is `KNOWLEDGE_SEARCH_MODE=ann`; live data untouched | section 3 |
| 3 | Filtered HNSW (RET-03) | `relaxed_order` and `ef_search` 40 set per transaction with `set_config`, materialized re-sort, no index or migration change | section 4 |
| 4 | Chunk size tuning | No lever on this corpus; no change made | section 5 |
| 5 | Scope rule (OD-2, RET-02) | Table in section 6, with an explicit exception for clinic-unbound patients and a fail-closed rule for a malformed claim | section 6 |
| 6 | Abstain operating point (A6) | 0.55 on top-1 cosine similarity, advisory only; 7 of 7 out-of-scope queries below it, 8 of 36 in-scope queries also below it | section 7 |
| 7 | Request bounds (A2) | query 500 characters, k default 5 and maximum 20, body 8 KiB, embed timeout 2 s, one attempt | section 8 |
| 8 | Retriever adapter and tracing (OD-4) | `langchain-core` 1.9.4 in a separate `retriever` extra, async only, refuses to run with tracing variables set | section 9 |
| 9 | Real-model gate topology (OD-3) | CLI runs inside the `knowledge` container, pytest shells out with `docker compose exec -T`, fails rather than skips, no embedder host port | section 10 |

## 2. RET-09 hybrid search

The roadmap asked for the eval numbers to decide whether hybrid search is worth a later pass. `rrf_fuse` (k 60) exists only
inside the evaluation; the search API never calls it. Numbers from the **run**, clean eval store (262 chunks), 36 scored
queries (12 paraphrase, 8 exact-term, 8 cross-document, 8 filtered; 7 out-of-scope queries are held out). Each query is
2.8 points of an overall rate. "BM25" is the Python keyword baseline over the same scoped candidate set, with no stemming
and no stop words.

| Ranker | hit@1 | hit@3 | hit@5 | MRR |
|--------|-------|-------|-------|-----|
| Dense (shipped) | 0.6667 | 0.8889 | 0.9722 | 0.8003 |
| BM25 | 0.6944 | 0.7500 | 0.8611 | 0.7529 |
| RRF (dense + BM25) | 0.7500 | 0.9722 | 1.0000 | 0.8542 |
| Random (seed 20261211) | 0.1389 | 0.1944 | 0.2778 | 0.1944 |
| Exact scan (same as dense on this store) | 0.6667 | 0.8889 | 0.9722 | 0.8003 |

Per bucket, MRR (hit@1 in brackets):

| Bucket (n) | Dense | BM25 | RRF |
|------------|-------|------|-----|
| paraphrase (12) | 0.8917 (0.8333) | 0.5702 (0.5000) | 0.7500 (0.5833) |
| exact_term (8) | 0.8264 (0.7500) | 1.0000 (1.0000) | 1.0000 (1.0000) |
| cross_document (8) | 0.6250 (0.3750) | 0.6326 (0.5000) | 0.7812 (0.6250) |
| filtered (8) | 0.8125 (0.6250) | 0.9000 (0.8750) | 0.9375 (0.8750) |

Preview (research, for comparison only): dense hit@1/3/5 and MRR 0.69 / 0.94 / 0.97 / 0.828, RRF 0.78 / 0.92 / 0.97 / 0.864,
BM25 0.69 / 0.81 / 0.89 / 0.764.

**Decision: defer, and mark it for the owner.** The research recommendation (assumption A10) was "defer" because the RRF
gain was 0.036 MRR and paraphrase queries regressed. The run does not fully agree: the RRF gain is 0.054 MRR and 0.083 at
hit@3 (three queries), and RRF does not lose at hit@3 or hit@5 in the paraphrase bucket (hit@3 0.9167 to 1.0). What still
holds: paraphrase hit@1 falls from 0.8333 to 0.5833 (three queries: para-001, para-006 and para-008 move from rank 1 to
rank 2 or 3), and the one clear and unambiguous win is the exact-term bucket, where BM25 and RRF both reach 1.0
(exact-003 and exact-004 are dense misses at rank 2 and 9). Dense already clears the committed bar and beats BM25 on
MRR and hit@3, so no Phase 6 requirement needs hybrid. Deferring costs nothing against the requirements; adopting it
would add a tsvector column, an index and a fusion path to the search statement and a second set of scope tests.

Because the measured outcome is better than the preview for RRF, this is a recommendation, not a closed question. The
owner can reasonably choose to schedule it. **Revisit condition:** add a stemmed tsvector leg (the BM25 here has no
stemming, which probably understates a database full-text leg), re-run the same gate, and adopt hybrid only if the
paraphrase bucket does not regress at hit@1 while exact-term stays at 1.0. With n = 36 a one-query change is 2.8 points,
so a decision on a margin this small should not be treated as statistically firm.

## 3. Live store pollution and OD-1

**Finding (research, 2026-12-11).** The live `knowledge_db` holds 32,066 active chunks: 244 document chunks plus 31,822
catalog chunks, of which about 21,706 are test-fixture records ("Seed Clinic", "Pagination Invalid", "Analytics
Clinic"). On that index, preview HNSW search (relaxed, `ef_search` 40) scored MRR 0.617 against 0.828 for an exact scan,
and returned fewer than 10 rows for 2 of 43 queries. For some queries the graph neighbourhood is a closed cluster of
near-duplicates and the iterative scan stops early.

**Live diagnostic: the first result was invalid, the corrected one shows recall loss (06-REVIEW CR-01, fixed).** The
diagnostic originally reported `overlap_at_10_mean` 1.0, `ann_short_results` 0 and `fallback_needed` 0 and was recorded
here as "no recall loss observed". That figure was produced by a bug and is void. The runner ran the exact search and
then the "ann" search in the same transaction; the exact path turns index scans off with a transaction-local
`set_config`, the ann path never turns them back on, so the "ann" statement was an exact scan too and the overlap was
1.0 by construction. The same bug made the eval-store overlap (A27) vacuous. The runner now runs each mode in its own
transaction and gives the ann leg `enable_seqscan` and `enable_sort` off (transaction-local, diagnostic only; production
never sets them), because at a few hundred rows the planner otherwise prefers the `generation_id` index plus a sort,
which is again an exact scan. A regression test (`tests/knowledge/relevance/test_ann_diagnostic.py`) fails on the old
code and checks the planner state and that the plan uses `ix_chunks_embedding_hnsw` for every ann leg.

Corrected numbers (43 golden queries, 2026-12-13, `ef_search` 40, ANN without fallback versus exact; the live store now
holds 33,267 active catalog chunks and 244 active document chunks, and 31,822 retired catalog chunks that HNSW still
indexes):

| Measurement | overlap@10 mean | short results | fallback needed |
|---|---|---|---|
| Eval store, ann leg forced onto HNSW (262 chunks) | 1.0 (min 1.0) | 0 | n/a |
| Live store, transactions split, planner's own plan (single run, plan not recorded) | 0.9465 | 0 | 0 |
| Live store, ann leg forced onto HNSW (three runs) | 0.4465, 0.4488, 0.4488 | 1 | 1 |

So the research preview's recall loss is reproduced on the live store when the query goes through the HNSW graph: only
about 45 percent of the exact top 10 comes back on average, and one query returns a short result that the fallback
would repair. The first and third rows differ because the planner does not always pick the index for a scoped statement
on the live store; which statements it picks is not recorded, so how much of production traffic sees the 0.45 figure is
not measured. The eval-store row is now a real HNSW measurement but at 262 chunks the graph is close to exact, so it is a
weak guard and says nothing about the live store. The live figure is not gated by any test. No default was changed:
`KNOWLEDGE_SEARCH_MODE` stays `ann`, `relevance_bar.json`, the golden set and the calibrated threshold are untouched.
The decision to keep `ann` as the default, or to switch to `exact`, deserves the owner's re-evaluation in the light of
these numbers.

**Resolution taken (OD-1).**

- The relevance gate runs on an isolated clean eval store: a schema `eval_<hex>` built from the live store (13 manifest
  documents, 244 document chunks, plus 18 catalog chunks of the two corpus clinics; embeddings copied), dropped
  afterwards. Live data is never modified, deactivated or re-ingested; the live diagnostic is read only. 06-08 proved
  this with before and after snapshots of `public.chunks`, `generations` and `documents`.
- `scoped_search` falls back to an exact scan when the ANN statement returns fewer than k rows
  (`knowledge_search_fallback_total` counts it) and `KNOWLEDGE_SEARCH_MODE` switches the whole service between `ann` and
  `exact`.

**The shipped default is `KNOWLEDGE_SEARCH_MODE=ann`.** On the live store a search therefore returns k rows through the
HNSW graph whenever the graph yields k rows. The fallback repairs short answers only. A full answer can still have the
lower recall the research measured on the polluted index (06-05, A4). The relevance gate does not cover this, because it
runs on the clean eval store, where the graph and an exact scan agree (ANN-vs-exact overlap@10 mean 1.0 and minimum 1.0
with the ann leg forced onto HNSW; at 262 rows the graph is close to exact, so this says nothing about HNSW recall on
the live store, where the corrected diagnostic above measured about 0.45). An operator who needs exact recall on the live store, for example for a mentor demo, sets
`KNOWLEDGE_SEARCH_MODE=exact`; exact scans measured 18 to 102 ms at 32k rows (preview) against 2 to 70 ms for ANN.

**Options not taken (owner options for a later pass):** re-ingest the corpus with a corpus-clinics-only catalog scope
(removes the 21,706 fixture records from the index); deactivate the fixture clinics' catalog generations; default the
service to `exact`. None was done: OD-1 forbids modifying live data in this phase.

## 4. Filtered HNSW settings (RET-03)

`scoped_search` runs one statement. `hnsw.iterative_scan` is set to `relaxed_order` and `hnsw.ef_search` to 40 with
`set_config(name, value, true)`, so they revert at the end of the transaction and cannot leak through a pooled
connection (06-05 proves the settings are back at their prior values on the next use of the same backend). Relaxed order
can return rows slightly out of distance order, so the ANN select is wrapped in
`WITH hits AS MATERIALIZED (... ORDER BY c.embedding <=> CAST(:q AS vector) LIMIT :k) SELECT * FROM hits ORDER BY distance,
document_id, ordinal`; the preview found 0 of 43 out of order on the clean store and 1 of 43 on the live store without it.
Evidence pattern (06-05): 3,000 seeded unit vectors, 45 rows in scope for a patient of clinic A, `k` 10: `relaxed_order`
returns 10 rows, iterative scan off returns 1, and `EXPLAIN (FORMAT JSON)` lists `ix_chunks_embedding_hnsw`. The test
forces the index with `enable_seqscan` and `enable_sort` off, because on 3,000 rows the planner otherwise picks a
sequential scan and the proof would pass for the wrong reason; production never sets either. No index parameter (`m`,
`ef_construction`) and no btree on `(clinic_id, audience)` was changed (A3, A18): no migration in Phase 6. The preview
saw no benefit from `m` 32 and `ef_construction` 200 on the polluted index.

## 5. Chunk size

The roadmap asked to tune chunk size on the golden set. Document chunks are p50 39, p90 63 and at most 188 tokens, and
only 2 of 244 are above 150 (research, measured on the live store). Changing the chunker budget would change almost
nothing on this corpus, so there is no lever to tune against and no tuning change was made.

## 6. Scope rule (OD-2, RET-02)

Scope is derived only from the verified token (role and clinic claim) plus, at most, a requested clinic. The rule table,
evaluated in this order (`services/knowledge/scope.py`):

| Caller | Scope | Result |
|--------|-------|--------|
| role outside the four known roles | none | `ScopeDenied`, 403 |
| admin, no requested clinic | every audience, every clinic, whatever its clinic claim | allowed |
| admin, requested clinic X | admin audiences, clinic X plus network-wide rows | allowed |
| non-admin, clinic claim present but malformed | none | **403, fail closed** (owner amendment 2026-12-12) |
| non-admin with clinic C | role audiences, clinic C plus network-wide rows | allowed; requesting any other clinic is 403 |
| patient, claim absent | public rows across all clinics | allowed (exception below) |
| provider or front_desk, claim absent | network-wide rows only | allowed |
| non-admin, claim absent, requests a clinic | none | 403 |

Audiences per role: patient `public`; provider and front_desk `public`, `staff`; admin all three.

**OD-2 is an explicit exception to the RET-02 and ROADMAP success-criterion-2 wording "none from another clinic".** A
clinic-unbound patient (an absent clinic claim) sees public-audience rows of every clinic, because the reviewed golden
queries exact-007 and cross-003 ask as a patient with no clinic and expect clinic-specific (Riverside) public documents.
Staff and admin-audience rows never cross clinics for any non-admin. Every clinic-bound caller in the 4 roles by 2
clinics matrix (06-04) still sees nothing from another clinic, and admin is unrestricted by design. The malformed-claim
rule closes the other way: a claim that is present but unparseable is never read as "no clinic", so a broken token cannot
widen a clinic-bound caller to the unbound rows. Only an absent claim follows the unbound rows. 06-04 proves the oracle
with its own literal audience table, the 403s before embedding, and that every statement touching `chunks` carries the
audience, clinic and active-generation predicates.

## 7. Abstain operating point

`abstain` is advisory (A12): results are always returned and the response carries `abstain: true` when the top-1 cosine
similarity is below the threshold. The calibration rule (A6) is the lowest 0.01-grid value strictly above every
out-of-scope top-1.

Out-of-scope top-1 similarities (run): oos-006 0.2832, oos-004 0.3358, oos-003 0.4688, oos-005 0.4700, oos-002 0.4775,
oos-001 0.5304, oos-007 0.5447. The lowest in-scope top-1 is 0.3253 (exact-003). Sweep (run):

| Threshold | Out-of-scope abstain rate (of 7) | In-scope false-abstain rate (of 36) | Balanced accuracy |
|-----------|----------------------------------|-------------------------------------|-------------------|
| 0.30 | 0.1429 | 0.0000 | 0.5714 |
| 0.35 | 0.2857 | 0.0278 | 0.6290 |
| 0.40 | 0.2857 | 0.0556 | 0.6151 |
| 0.45 | 0.2857 | 0.0833 | 0.6012 |
| 0.50 | 0.7143 | 0.1389 | 0.7877 |
| **0.55** | **1.0000** | **0.2222** | **0.8889** |
| 0.60 | 1.0000 | 0.3889 | 0.8056 |

The calibrated threshold is **0.55**, equal to the research default, recorded in `data/golden/relevance_bar.json` with
the model, model revision, golden version and corpus manifest SHA-256 it was calibrated on. All 7 out-of-scope queries
fall below it, at the cost of 8 of 36 valid queries (0.2222) also falling below it. **Caveat (Pitfall 9, T-6-36):** the
threshold was fitted on the same 43 queries it is scored on, with only 7 out-of-scope ones, so it is a recorded
operating point, not a generalisation claim, and the false-abstain rate is high enough that a consumer should treat
`abstain` as a hint. `tests/knowledge/relevance/test_bar_pins.py` fails if the model, the manifest, the golden version or
the code default in `services/knowledge/config.py` drifts from the bar file.

## 8. Request bounds (A2)

| Bound | Value | Behaviour |
|-------|-------|-----------|
| query length | 500 characters | longer is 422; a query the embedder reports as truncated is 422 `query_too_long` (A13) |
| `k` | default 5, maximum 20 | outside the range is 422 |
| body | 8 KiB | declared or streamed oversize is 413 from the shared `BodyLimitMiddleware` (`libs/body_limit.py`, 06-06) |
| embed timeout | 2.0 s, one attempt | any embedder failure is 503 with `Retry-After`, never a 200 |

Validation errors carry only `loc`, `msg` and `type`; no response, log, span or metric carries the query text (06-07
canary over seven sinks).

## 9. Retriever adapter and tracing (OD-4)

`ScopedKnowledgeRetriever` (06-07) wraps the same `SearchService` the API uses, takes a `Principal` rather than a token,
and returns the same scoped results. `langchain-core` 1.9.4 lives in a separate `retriever` extra, installed in the host
virtual environment only; no service image installs it (the Week 5 assistant image will). The pin and the 13-package tree
were approved per package at the 06-02 gate on 2026-12-12. LangSmith tracing stays off: the adapter refuses to construct
and refuses every `ainvoke` when `LANGSMITH_TRACING`, `LANGSMITH_TRACING_V2`, `LANGCHAIN_TRACING_V2` or
`LANGCHAIN_TRACING` is truthy; no Compose service or `.env.example` sets a LangChain or LangSmith variable (static test).
It is async only (A21), converts bounds errors into a fixed message with no cause (A22), and an explicit callback handler
would still receive the query by framework design, which is why the default configuration has none.

## 10. Real-model gate topology (OD-3)

The embedder container publishes no host port, and the compose tests assert that. The real-model gate therefore runs where
the embedder is reachable: `python -m services.knowledge.evaluate --format json --live-diagnostic` inside the `knowledge`
container, started by `tests/knowledge/relevance/test_real_model_bar.py` with `docker compose -f infra/docker-compose.yml
exec -T knowledge ...`. The test has no marker and no skip; a missing Docker, a stopped stack, stdout that is not exactly
one JSON line, or a stale image (the report's `bar_sha256` differs from the working tree's bar file, which names the
rebuild command) fails the test (T-6-35, T-6-37). The CLI exits 0 when the bar passes, 1 when it fails, 2 for a store
precondition or golden pin failure, 3 for an unavailable embedder. Run result on 2026-12-13: exit 0, dense hit@3 0.8889
against the 0.85 floor, hit@5 0.9722 against 0.90, MRR 0.8003 against 0.75, dense above BM25 on MRR and hit@3, and above
random on every metric; broken controls (06-08) fail the same bar: hash embedder dense MRR 0.1519, constant embedder 0.0418.
The bar floors were chosen before the run (A5) and were not changed, and the golden set was not edited (D-36).

## 11. Assumptions with final values

| # | Assumption | Final value |
|---|------------|-------------|
| A1 | scope for callers without a clinic claim | OD-2 table in section 6, amended 2026-12-12 |
| A2 | request bounds | section 8 |
| A3 | `ef_search` and iterative scan | 40, `relaxed_order`, no index parameter change |
| A4 | fallback and mode switch | fallback on `len(rows) < k` in `ann` mode; `KNOWLEDGE_SEARCH_MODE` `ann` (default) or `exact` |
| A5 | quality floors | hit@3 0.85, hit@5 0.90, MRR 0.75, dense at least BM25 on MRR and hit@3; unchanged |
| A6 | abstain threshold | 0.55, calibrated on the real model; false-abstain rate 0.2222 recorded |
| A7 | `retriever` extra | separate extra, in no image |
| A8 | `langchain-core` pin | 1.9.4, owner approved |
| A9 | gate location | inside the `knowledge` container, via `docker compose exec -T` |
| A10 | RET-09 | defer, flagged for the owner (section 2) |
| A11 | eval store | 244 document chunks plus 18 catalog chunks of the two corpus clinics |
| A12 | abstain is advisory | unchanged; results are always returned |
| A13 | truncated query | 422 `query_too_long` |
| A14 | query vector binding | text parameter cast in SQL; the API import graph never imports pgvector |
| A15 | response fields | no clinic id and no audience |
| A16 | rank depth | 10; no relevant item in the top 10 scores 0 |
| A17 | fallback trigger | `len(rows) < k` in `ann` mode only |
| A18 | btree on clinic and audience | not added; no migration |
| A19 | body cap scope | whole knowledge app |
| A20 | middleware limit | read per request |
| A21 | retriever sync call | raises `NotImplementedError` |
| A22 | retriever bounds errors | fixed message, no cause |
| A23 | corpus clinic ids | one UUID per manifest clinic slug or the precondition fails |
| A24 | golden role and clinic | the token claims of a `Principal`, never a requested clinic |
| A25 | random baseline seed and RRF | seed 20261211, RRF k 60, evaluation only |
| A26 | CLI exit codes | 0 passed, 1 bar failed, 2 store or pin, 3 embedder |
| A27 | ANN vs exact on the eval store | mean overlap at least 0.95, minimum at least 0.8; run 1.0 and 1.0 (valid only after the CR-01 fix: before it the ann leg was an exact scan; at 262 chunks it is a weak guard) |
| A28 | image rebuilds | one image at a time (see the build note in the 06-09 summary) |
| A29, A30 | baseline and Semgrep configuration | owned by 06-10 |
