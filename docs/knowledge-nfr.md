# Knowledge retrieval: non-functional requirements

This page defines the quantified requirements for the Part B knowledge retrieval service (KNFR-01 to KNFR-04), the demand model behind them, how each one is measured, and, plainly, which are measured and which are only targets. Part A's booking requirements (NFR-01 to NFR-08) live in `docs/nfr.md` and are unchanged. The numbers here are proposals defended by measurement in plan 08-07, not promises: a number that is missed is recorded as missed.

## Single source of the numbers

`loadtest/knowledge_nfr.json` is the one registry of the retrieval numbers. New numbers live under its `targets`; every key, referenced or not, has a unit and a one-line justification. Numbers that already have an owning file are listed under `references` and are never copied into the registry:

- the relevance floors (hit@3, hit@5 and MRR) are owned by `data/golden/relevance_bar.json` and pinned by `tests/knowledge/relevance/test_bar_pins.py`;
- the event-path promise (120 s), the round allowance (60 s) and the scheduled bound (the full interval of 900 s plus the round allowance, 960 s) are shipped code in `services/knowledge/schedules.py`.

`tests/loadtest/test_knowledge_nfr_consistency.py` resolves each reference against its owner and fails if the machine-readable table below drifts from the registry or from an owner, if a referenced number is copied into `targets`, if a headline target is changed, or if a key collides with the Part A `loadtest/nfr.json`. To change a target, edit `knowledge_nfr.json`, the table below and the pinning test as a deliberate, visible change.

## Demand model

The Part A model is 50,000 bookings a day with 60 percent of them in a 2-hour peak. With at most one knowledge search per booking, that gives 30,000 / 7,200 s, about 4.2 searches per second at peak. The search load profile therefore applies 4 requests per second, which is also the highest rate a single client can send through the gateway's per-client budget (300 per minute) without being throttled, so no 429 is mixed into a latency result.

The figures are an engineering estimate, not observed traffic. If the real demand differs, change `knowledge_nfr.json` and re-measure.

## The requirements

| ID | Requirement | Target | How it is measured | Status | Samples |
|----|-------------|--------|--------------------|--------|---------|
| KNFR-01 | Search latency | p95 at most 200 ms and p99 at most 500 ms through the gateway, error rate at most 1 percent, at 4 requests per second for 120 s, 3 runs, 5 results per search | `scripts/measure_knowledge_nfr.py search` sends the reviewed golden-set queries through the gateway at `search_rate_rps` for `search_duration_s`, `search_runs` times, open loop; nearest-rank percentiles; every run is reported | Not yet measured (plan 08-07 measures it) | none yet |
| KNFR-02 | Golden relevance on the live index | hit@3, hit@5 and MRR at or above the floors in `relevance_bar.json` (0.85, 0.9, 0.75) | the live scorer of plan 08-02 runs the reviewed golden set through the production search path, mode ann, ef_search 40, against the live index | Not yet measured (plan 08-07 measures it) | none yet |
| KNFR-03 | Ingest throughput | embed stage at least 10 chunks per embed-second; full sync rounds finish within the 60 s round allowance | `scripts/measure_knowledge_nfr.py prom` reads Prometheus history: chunks embedded divided by embed-stage seconds, and the share of full sync rounds finishing within the allowance | Not yet measured (plan 08-07 measures it) | none yet |
| KNFR-04 | Freshness delay | event path searchable within 120 s of the Kafka produce; scheduled path within 960 s | the event path is timed from the Kafka produce to searchable, including the overlap case with a full round in progress, once with the Schedules unpaused; the scheduled bound is derived from the measured full-round cadence and round time, because the 900 s wait itself is not observed end to end | Not yet measured (plan 08-07 measures it) | none yet |

The targets are checked against the same keys in this table, which must equal `loadtest/knowledge_nfr.json` (new numbers) and the referenced owners (floors, promise, round allowance, scheduled bound):

| key | value | unit |
|-----|-------|------|
| search_rate_rps | 4 | requests per second |
| search_duration_s | 120 | seconds |
| search_runs | 3 | runs |
| search_k | 5 | results |
| search_p95_ms | 200 | milliseconds |
| search_p99_ms | 500 | milliseconds |
| search_error_rate_max | 0.01 | ratio |
| ingest_embed_chunks_per_s_min | 10 | chunks per second |
| golden_hit_at_3 | 0.85 | ratio |
| golden_hit_at_5 | 0.9 | ratio |
| golden_mrr | 0.75 | ratio |
| freshness_event_promise_s | 120 | seconds |
| freshness_scheduled_bound_s | 960 | seconds |
| ingest_round_p95_s_max | 60 | seconds |

## Known limits

These are stated now so a miss later is read against them and not explained away.

- **Live ANN overlap.** After Phase 7 the live ANN-vs-exact overlap was about 0.614 in ann mode at ef_search 40 (a single read-only measurement). The golden floors were set on a near-exact clean eval store, so a live miss on KNFR-02 is plausible and will be recorded as not met. Choosing exact mode or a REINDEX is an owner decision (D-16), not a step of this phase.
- **Catalog entities failing the name-safety rule.** 1,691 catalog entities (592 clinics, 492 departments and 607 providers) are absent from the index because their names fail the name-safety rule (no patient-shaped digit runs, no `@`, no phone). This was established in `07-VERIFICATION.md` as predating Phase 7, from Phase 5 records. It is a deliberate PHI safeguard, visible as the "records failed by type" panel, and it is not counted as an ingest error.
- **A flaky Phase 7 test.** `test_deactivated_clinic_leaves_search` is flaky and is carried forward unexplained; the likely contributor is the retrieval quality limit above, not a freshness defect.
- **Unverified first leg of the event path.** The measured event path starts at the Kafka produce. The Provider-outbox-to-Kafka leg is unverified while Debezium is down (OD-7-3), so the 120 s promise is measured from the produce, not from the database commit.
- **Gateway budget.** The gateway's per-client budget caps any single-client through-gateway load at 5 requests per second, so KNFR-01 cannot be measured above that rate through the gateway from one client.

## Single samples

None yet. Plan 08-07 records every run here with its date, count and verdict, including the runs that miss.

## The honesty rule

A missed target is recorded as not met, with the number, and is never lowered to pass: the targets are pinned by a test, the floors by `test_bar_pins.py`, and a change to either is a visible edit.
