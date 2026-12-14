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
| KNFR-01 | Search latency | p95 at most 200 ms and p99 at most 500 ms through the gateway, error rate at most 1 percent, at 4 requests per second for 120 s, 3 runs, 5 results per search | `scripts/measure_knowledge_nfr.py search` sends the reviewed golden-set queries through the gateway at `search_rate_rps` for `search_duration_s`, `search_runs` times, open loop; nearest-rank percentiles; every run is reported | **Measured 2026-12-14, met**: p95 67.8, 53.2 and 51.0 ms against 200 ms; p99 245.2, 284.5 and 152.5 ms against 500 ms; error rate 0, 0 and 0 percent against 1 percent; no 429 | n=3 runs of 480 requests each (quiet), plus n=1 during-sync run of 240 requests (single sample, see Single samples) |
| KNFR-02 | Golden relevance on the live index | hit@3, hit@5 and MRR at or above the floors in `relevance_bar.json` (0.85, 0.9, 0.75) | the live scorer of plan 08-02 runs the reviewed golden set through the production search path, mode ann, ef_search 40, against the live index | **Measured 2026-12-14, not met**: hit@3 0.6389 against 0.85, hit@5 0.6944 against 0.9, MRR 0.5542 against 0.75 on the live index (mode ann, ef_search 40, 38361 active chunks); 17 of the 36 in-scope queries abstained. The live ANN-vs-exact overlap (about 0.614 in 07-VERIFICATION) is the leading suspect, not proven here; exact mode or a REINDEX is an owner decision (D-16). For context only, the Phase 6 clean-store run scored 0.889, 0.972 and 0.800 on the same golden set (not re-run) | n=3 runs over the 36 in-scope golden queries (43 with the 7 out-of-scope), identical because the index did not change between them (three reads of one state) |
| KNFR-03 | Ingest throughput | embed stage at least 10 chunks per embed-second; full sync rounds finish within the 60 s round allowance | `scripts/measure_knowledge_nfr.py prom` reads Prometheus history: chunks embedded divided by embed-stage seconds, and the share of full sync rounds finishing within the allowance | **Measured 2026-12-14, met**: 55.1 chunks per embed-second against 10; 98.5 percent of full sync rounds (about 67 of 68) finished within the 60 s allowance against 95 percent; full-round p95 29.4 s | n=41630 chunks over 755 embed-seconds (144 embed calls) from Prometheus history, and n=68 full rounds since the Schedule started on 2026-12-13 (the 7-day window holds about 14 h of round history; counts are Prometheus increase() values) |
| KNFR-04 | Freshness delay | event path searchable within 120 s of the Kafka produce; scheduled path within 960 s | the event path is timed from the Kafka produce to searchable, including the overlap case with a full round in progress, once with the Schedules unpaused; the scheduled bound is derived from the measured full-round cadence and round time, because the 900 s wait itself is not observed end to end | **Measured 2026-12-14, not met**: the event path took 43.8 s and the overlap case (a full round open at the produce) 13.8 s, both inside 120 s, and 98.5 percent of full rounds finished within the allowance; but only 68 ok full rounds are recorded in the last 24 h against the required 90 of 96 because the full Schedule has run for about 14 h, so cadence over 24 h is not shown. The 960 s scheduled path is derived from cadence and round time, not observed end to end | n=1 event-path sample and n=1 overlap sample (single samples; Phase 7 measured n=4 earlier: 59, 54.4, 51.7 and 64.4 s), n=68 full rounds in 24 h |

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

- **Live ANN overlap (now seen in the measurement).** After Phase 7 the live ANN-vs-exact overlap was about 0.614 in ann mode at ef_search 40 (a single read-only measurement). The golden floors were set on a near-exact clean eval store, and KNFR-02 on the live index missed all three floors (hit@3 0.6389, hit@5 0.6944, MRR 0.5542; 17 of 36 in-scope queries abstained against about 0.22 on the clean store). The overlap is the leading suspect and is not proven. Choosing exact mode or a REINDEX is an owner decision (D-16), not a step of this phase, and no floor was lowered.
- **Catalog entities failing the name-safety rule.** 1,691 catalog entities (592 clinics, 492 departments and 607 providers) are absent from the index because their names fail the name-safety rule (no patient-shaped digit runs, no `@`, no phone). This was established in `07-VERIFICATION.md` as predating Phase 7, from Phase 5 records. It is a deliberate PHI safeguard, visible as the "records failed by type" panel, and it is not counted as an ingest error.
- **A flaky Phase 7 test.** `test_deactivated_clinic_leaves_search` is flaky and is carried forward unexplained; it passed on the one Phase 8 run (25.0 s), which does not explain the flakiness. The likely contributor is the retrieval quality limit above, not a freshness defect, but that is unproven.
- **Unverified first leg of the event path.** The measured event path starts at the Kafka produce. The Provider-outbox-to-Kafka leg is unverified while Debezium is down (OD-7-3), so the 120 s promise is measured from the produce, not from the database commit.
- **Gateway budget.** The gateway's per-client budget caps any single-client through-gateway load at 5 requests per second, so KNFR-01 cannot be measured above that rate through the gateway from one client.
- **Cadence over 24 h is not shown.** KNFR-04 is not met on the fixed cadence rule (68 ok full rounds in the last 24 h against 90 of 96) because the full Schedule had run for only about 14.2 h. This is a duration condition and not necessarily a defect; re-measure after 24 h with both Schedules unpaused. The 900 s wait is derived, not observed.
- **One full round over the allowance.** 0.98529 of full rounds (about 67 of 68) finished within 60 s; one did not, and its cause was not examined.
- **Chunk count.** The registry justification for KNFR-03 quotes about 35,160 active chunks; the live index held 38,361 when measured. A full re-embed at 55.1 chunks per embed-second is about 696 s, still inside the one-hour reasoning.
- **Idle drain cost.** 756.284 drain Schedule executions were recorded in the last 24 h (the Schedule existed for about 14.2 h of them), fewer than the 30 s interval alone would give; the reason was not examined and Temporal history volume was not measured.
- **Four older Freshness test clinics** from Phase 7 are still active and indexed; they were only read.
- **Failure diagnosis was not exercised.** The embedder outage and slow-stage drills were not run (owner declined); see "How a failure is localised".
- **Jaeger keeps traces in memory** (unverified: no storage variable is set in the Compose service and the all-in-one image defaults to memory).

## How a failure is localised

The dashboard is `smarthealth-knowledge-retrieval` ("SmartHealth · Knowledge retrieval", file `infra/grafana/dashboards/smarthealth-knowledge-retrieval.json`, provisioned from files, default range the last 6 hours, Grafana on `127.0.0.1:3001`). It has 19 panels built only on metrics the services already emit. Read them in this order, which follows the pipeline:

1. **Up · knowledge scrape targets.** A target at 0 is a dead service (the knowledge API, the embedder, the worker or the consumer).
2. **Search · stage latency p50/p95/p99** and the two KNFR-01 total-latency panels. Compare the `embed` stage with the `db` stage: whichever has grown is where the time went. The `total` stage carries the KNFR-01 thresholds.
3. **Search · requests by outcome** and **Search · embed stage p95 by outcome.** A rise in a non-ok outcome points at the stage that produced it; an embedder outage shows as the embed stage failing.
4. **Search · empty-result rate** and **top-score distribution.** These show quality moving without an error (relevant to KNFR-02).
5. **Embedder · embed latency p95 by mode** and **requests by mode and outcome.** The embedder's own view, to tell a slow or failing embedder from a slow client call to it.
6. **Ingest** panels (stage time, KNFR-03 throughput and round time, records failed by type) and **Freshness** panels (dirty backlog, KNFR-04 oldest dirty marker age and time since last successful full round, rounds by mode and outcome, consumer lag).

A trace then names the stage: one search is one trace across the gateway, knowledge and the embedder, with child spans `knowledge.search.embed` and `knowledge.search.db` under `knowledge.search`, carrying counts and enums only, never query text. Open the trace in the Jaeger UI (port 16686) and look for the child span with the error status or the long duration.

**What the evidence shows, and what it does not.** Shown (`08-LIVE-PROOF.json`): the dashboard is served and all 19 panel expressions returned series for healthy searches; one search produced one connected 21-span trace (id `05921f64b8f353dfcbdb9b0565fa7270`) across the embedder, gateway, identity and knowledge services. **Not shown:** the embedder outage drill and the slow-stage drill were not run, because the owner declined them in plan 08-08 (`08-DRILLS.json`: both `executed` false, status "not shown"). No failing search has been traced on the live stack, and the search outcome series carried only `ok` at the time of the proof. So the reading order above is the design of the dashboard, not a demonstrated diagnosis, and the visual check of the dashboard is an owner statement, not a test: the owner checked the Grafana dashboard "SmartHealth · Knowledge retrieval" and found it visible and showing data (`08-VERIFICATION.md`, `owner_resolutions`, 2026-12-14). The drill steps, rollbacks and preconditions to run them later are in `08-08-SUMMARY.md`.

## Host state

Every number here was measured on one developer host: macOS with a Docker Desktop VM of 8 CPUs and 7.65 GiB, all 32 containers of the Compose stack on it (gateway, knowledge, embedder and Postgres included). It is a laptop-class host, not production hardware, and the load generator ran on the same host.

- **KNFR-01, 2026-12-14 07:48 UTC, classified quiet:** load averages 2.49 / 4.86 / 5.63 (1, 5 and 15 minutes) on 8 CPUs; no other test, load, drill or ingest run in progress; `docker stats` idle for the gateway (0.74 percent CPU, 162 MiB), knowledge (0.62 percent, 217 MiB of 384), embedder (0.43 percent, 274 MiB of 768) and Postgres (0.32 percent, 387 MiB). The three quiet runs were about 65 s apart so the gateway's per-minute budget window reset between them. The raw record is `.planning/phases/08-retrieval-observability-and-measured-nfrs/08-NFR-MEASUREMENTS.json`.
- **KNFR-02 and KNFR-03, 2026-12-14 about 08:09 UTC:** the host was busy (1-minute load 13 to 16 on 8 CPUs, host Spotlight indexing and window server; the containers were idle). Relevance and Prometheus history do not depend on timing, so these two are not affected, but the host is labelled contended for that moment.
- **KNFR-04, 2026-12-14 08:36 UTC:** after about 25 minutes of waiting for the load to fall, the 1-minute load average was 5.44 (5 and 15 minutes: 11.27 and 12.57, still elevated by the earlier host activity) on 8 CPUs, containers idle, so the run is classified quiet by the plan's rule at its start and the elevated longer averages are stated here. After the run: 1.80 / 7.41 / 10.76.

## Single samples

Each is one measurement, listed with its date, count and what it is. A single sample never changes a verdict.

- **KNFR-01, during a full sync round (2026-12-14):** one run of 240 searches at 4 per second for 60 s, started 1 s after the full Schedule was triggered. The triggered round took 13.1 s (07:58:55 to 07:59:08 UTC) and overlapped the first 13 s of the run (about 52 of the 240 searches). p95 43.8 ms, p99 127.3 ms, max 339.2 ms, error rate 0, no 429. The round changed nothing in the index (0 generations created), so it was a light round; a round that re-embeds many records would load the embedder and could look different.
- **KNFR-04, event path (2026-12-14):** 43.8 s from the Kafka produce to the edit being searchable through the gateway (promise 120 s). One sample on a dev machine; the Provider outbox to Kafka leg is not part of it.
- **KNFR-04, overlap case (2026-12-14):** 13.8 s with a full round open at the produce (`ingest-corpus` running, 0 drain ticks counted busy). One sample.
- **KNFR-04, deactivation (2026-12-14):** the deactivated clinic left search 25.0 s after the deactivation. One sample; the Phase 7 test that did this is flaky and passed on this run, which does not explain the flakiness.
- **Earlier, Phase 7:** event path 59, 54.4, 51.7 and 64.4 s (07-VERIFICATION).

## The honesty rule

A missed target is recorded as not met, with the number, and is never lowered to pass: the targets are pinned by a test, the floors by `test_bar_pins.py`, and a change to either is a visible edit.
