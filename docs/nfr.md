# Non-functional requirements and the load test

This page explains the quantified non-functional requirements (NFR-01 to NFR-08) in the PRD (`.planning/REQUIREMENTS.md`), the demand model behind the numbers, the load profiles that apply them, and, plainly, which parts are verified today and which are only targets.

## Purpose

The project's core value is that booking, updating and completing an appointment stays reliable and consistent under load. That claim needs numbers: how much load, how fast, how available, and what must still be correct. The mentor review (D1, D2) asked for those numbers and for a repeatable way to apply them. This page and `loadtest/` are the answer. Phase 3 built the observability that reads the numbers (a histogram or metric and a Grafana panel per NFR, see "How each NFR is observed" below); running the full profiles against the finished stack is still to be done.

## Single source of the numbers

`loadtest/nfr.json` is the one place the numbers live. The machine-readable table in `.planning/REQUIREMENTS.md`, the table in this page and the k6 thresholds in `loadtest/booking.js` all derive from it, and `tests/loadtest/test_nfr_consistency.py` fails if the PRD table or this page's table drifts from the JSON, or if the k6 script copies a number instead of reading it. To change a target, edit `nfr.json` first, then the two tables.

## Demand model

The project constraint is "tens of thousands of appointment requests, concurrent provider schedule updates, peak booking windows, and multi-clinic operations". The model turns that into a rate:

- 50,000 booking requests per day.
- 60 percent of them fall inside a 2-hour peak: 30,000 / 7,200 s is about 4.2 requests per second on average in the peak.
- A 5x peak minute is about 21 requests per second, rounded up to **25** for margin. This is the sustained profile (NFR-01).
- A **100 requests per second** burst for 60 s models an opening-time spike, for example a clinic network releasing a day's slots at once (NFR-02).
- Reads follow bookings: every booking is followed by status polls, so read latency is held to a tighter bound than write latency would suggest (NFR-04).

The figures are an engineering estimate, not observed traffic. If the real demand model differs, change `nfr.json` and re-run.

## The requirements

| ID | Requirement | Target | How it will be measured | Status |
|----|-------------|--------|-------------------------|--------|
| NFR-01 | Sustained booking intake | 25 req/s for 600 s (15,000 requests), at least 99 percent answered 202 | k6 `sustained` profile, `http_req_failed` on the booking endpoint | **Measured 2026-11-26 and re-measured 2026-12-02, not met on the local stack**: on 2026-12-02 (quiet host) 99.98 percent of bookings were answered 202 (3 of 14,798 failed, 0.02 percent against under 1 percent), but 203 iterations were dropped, so the stack did not take the full 25 req/s for 600 s; on 2026-11-26, 8.81 percent of bookings were not accepted and 1,444 iterations were dropped (see "Full-profile run" and "Sustained re-run") |
| NFR-02 | Peak-window burst | 100 req/s for 60 s (6,000 requests), 5xx below 1 percent | k6 `burst` profile | **Measured 2026-11-26, not met** (not re-run on 2026-12-02): 69.3 percent of bookings not accepted (any non-202; the 5xx share was not separated), 3,586 dropped iterations |
| NFR-03 | Booking accept latency under NFR-01 load | `POST /api/appointments` p95 <= 300 ms, p99 <= 800 ms | k6 Trend tagged `endpoint:book` | **Measured 2026-11-26 and re-measured 2026-12-02, not met**: 2026-12-02 accept p95 810 ms, p99 1.63 s; 2026-11-26 accept p95 10.79 s, p99 13.2 s |
| NFR-04 | Read latency under NFR-01 load | `GET /api/appointments/{id}` and `GET /api/slots` p95 <= 200 ms, p99 <= 500 ms | k6 Trends tagged `read_appointment`, `read_slots` | **Measured 2026-11-26 and re-measured 2026-12-02, not met**: 2026-12-02 appointment read p95 449 ms / p99 735 ms, slot list p95 345 ms / p99 642 ms; 2026-11-26 appointment read p95 4.97 s / p99 9.66 s, slot list p95 6.06 s / p99 10.43 s |
| NFR-05 | Saga completion under NFR-01 load | 202 to terminal status p95 <= 5 s, p99 <= 15 s; every accepted booking terminal within 15 minutes across a worker restart | k6 custom Trend `booking_confirm_seconds`; the restart case by the existing worker-crash e2e test and Phase 3 dashboards | **Measured 2026-11-26 and re-measured 2026-12-02, not met**: 2026-12-02, 1,444 sampled bookings still pending after 30 s and about 6,400 appointments pending right after the run; 2026-11-26, 1,201 sampled bookings still pending after 30 s; the restart case is covered by an existing e2e test |
| NFR-06 | Availability | 99.9 percent per month (at most 43.8 minutes); Temporal outage still accepts bookings and recovers within 5 minutes; Billing outage compensates cleanly | Phase 3 availability dashboards and outage drills; the outage behaviours are covered by existing workflow tests | Target defined; not yet measured |
| NFR-07 | Correctness under contention | 200 concurrent requests for one slot give exactly one active appointment; no duplicate side effect under retry | k6 `contention` profile with a teardown check; the concurrency pytest suites and `scripts/demo_concurrent_booking.py` | **Measured 2026-11-26, met** (not re-run on 2026-12-02): 200 concurrent requests gave exactly one active appointment and the retry returned the same one; also covered by the concurrency suites |
| NFR-08 | Durability | RPO 0 for an accepted appointment, RTO at most 15 minutes | Design property (commit before 202); recovery drills in Phase 3 | Target defined; RTO not yet measured |

The targets are checked against the same keys in this table, which must equal `loadtest/nfr.json`:

| key | value | unit |
|-----|-------|------|
| sustained_rps | 25 | requests per second |
| sustained_seconds | 600 | seconds |
| burst_rps | 100 | requests per second |
| burst_seconds | 60 | seconds |
| contention_requests | 200 | concurrent requests |
| book_p95_ms | 300 | milliseconds |
| book_p99_ms | 800 | milliseconds |
| read_p95_ms | 200 | milliseconds |
| read_p99_ms | 500 | milliseconds |
| confirm_p95_s | 5 | seconds |
| confirm_p99_s | 15 | seconds |
| error_rate_max | 0.01 | ratio |
| availability_pct | 99.9 | percent per month |

## How each NFR is observed (Phase 3)

Phase 3 added Prometheus histograms on the NFR-relevant paths and the Grafana dashboard `smarthealth-booking-nfr` (provisioned from `infra/grafana/dashboards`), whose threshold lines are generated from `loadtest/nfr.json` and checked against it by a test. The second column names what measures the NFR; the third says honestly whether a panel exists today. The statuses below come from the k6 figures of the 2026-11-26 full-profile run and the 2026-12-02 sustained re-run (see the dated sections at the end), not from these panels: the Grafana panels were not analysed for the 2026-11-26 run.

| ID | Metric (Prometheus) | Dashboard panel (`smarthealth-booking-nfr`) |
|----|---------------------|---------------------------------------------|
| NFR-01 | none in Prometheus; the k6 `sustained` profile's `http_req_failed` on the booking endpoint | No panel; k6 only |
| NFR-02 | `http_requests_total{status="5xx"}` ratio on the gateway job | "NFR-02 gateway 5xx ratio", threshold 0.01 |
| NFR-03 | `http_request_duration_seconds` for `POST /api/appointments` on the scheduling job | "NFR-03 booking accept latency p95" and "p99", thresholds 0.3 s and 0.8 s |
| NFR-04 | `http_request_duration_seconds` for `GET /api/appointments/{id}` and `GET /api/slots` on the scheduling job | "NFR-04 read latency p95" and "p99", thresholds 0.2 s and 0.5 s |
| NFR-05 | `booking_saga_seconds{outcome="confirmed"}` from the scheduling worker (row creation to confirm on the database clock; k6's `booking_confirm_seconds` measures the 202 to the observed final status, polling included) | "NFR-05 booking saga completion p95" and "p99", thresholds 5 s and 15 s |
| NFR-06 | `up` per scrape job exists, but there is no availability panel or month-long record | No panel; the outage behaviours are covered by the existing workflow tests and by the Phase 3 kill and outage e2e tests (Connect, consumers, the committing process) |
| NFR-07 | none; the k6 `contention` profile's teardown check, the concurrency suites and `scripts/demo_concurrent_booking.py` | No panel |
| NFR-08 | none; a design property (commit before 202), supported by the kill-after-commit tests | No panel; RTO not measured |

The booking path's own added cost is observable too: `outbox_insert_seconds{event_type}` (the only synchronous addition to booking, inside the confirm step, never on the 202 path) is on the same dashboard as "Outbox insert p95 (write-path cost)". For `appointment.booked` it read about 1 ms at p95 and about 3 ms at p99 after the Phase 3 smoke run.

**Histogram resolution.** The per-handler HTTP histogram has buckets 0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 0.8, 1, 2.5 and 5 seconds, with an edge on every NFR latency threshold (one shared helper, tested). That makes a panel reliable for "above or below the threshold line"; it does not make a plotted quantile exact (a quantile with few samples in a bucket reads near that bucket's upper edge: the accept p95 plotted about 0.098 s while k6 measured 49 ms). Only `scheduling`, the service the booking panels read, was rebuilt with the new buckets; the other services pick them up on their next rebuild. (Plan 03-25 rebuilt the other seven APIs on 2026-11-12, so all nine now carry the finer buckets.)

## Load profiles

`loadtest/booking.js` is a k6 script. Pick a profile with the `PROFILE` environment variable (`loadtest/run.sh <profile>`). Each profile is its own k6 run and stays under 12 minutes, because the front-desk access token lives 15 minutes.

| Profile | What it applies | Maps to |
|---------|-----------------|---------|
| `smoke` | 5 booking requests per second for 30 s (150 requests): checks the plumbing and the thresholds on a small stack | plumbing check; crossed the latency thresholds twice in plan 02.1-13, then passed every threshold in five runs (2026-11-10, two on 2026-11-11, 2026-11-12 and 2026-12-02, see below) |
| `sustained` | `sustained_rps` for `sustained_seconds` | NFR-01, NFR-03, NFR-04, NFR-05 |
| `burst` | `burst_rps` for `burst_seconds` | NFR-02 |
| `contention` | `contention_requests` virtual users, one request each, all for one slot with distinct patients and distinct idempotency keys; passes on 202 or 409, and a teardown check fails unless exactly one appointment is active | NFR-07 |

In the booking profiles every iteration books the next entry of a pre-built plan (a slot and a patient that never overlaps another of that patient's slots), expects 202 only, and for about 10 percent of iterations polls the appointment every 500 ms for up to 30 s to record how long it took to reach a terminal status. A share of iterations also read `GET /api/slots` and `GET /api/appointments/{id}`. The plan is built by `scripts/loadtest_seed.py` through the gateway; see `loadtest/README.md` for the commands.

## What is verified and what is only a target

This section is deliberately blunt.

- **Delivered and verified by tests in this repository:** the numbers are single-sourced (consistency test), the seed script builds a collision-free booking plan (property tests), the seed can build a world through the gateway (integration test), and the k6 script and runner are checked statically (thresholds read from `nfr.json`, a pinned k6 image, every profile and endpoint tag present).
- **Runnable but not run here as a gate:** the k6 profiles (`smoke` has been run by hand several times and `sustained`, `burst` and `contention` once on 2026-11-26, and `smoke` and `sustained` were run again on 2026-12-02, see the dated notes below). A smoke test runs `loadtest/run.sh smoke` when Docker and the full Compose stack are available, and skips otherwise.
- **Measured on 2026-11-26 and partly re-measured on 2026-12-02, with a caveat:** NFR-01 to NFR-05 and NFR-07 were measured against the real stack (see "Full-profile run (2026-11-26)": NFR-07 met, the others not met). On 2026-12-02 `smoke` and `sustained` were re-run on a quiet host (see "Sustained re-run (2026-12-02)"); intake and latency were about an order of magnitude better, but NFR-01, NFR-03, NFR-04 and NFR-05 are still not met, and `burst` and `contention` were not re-run. NFR-06 and the RTO half of NFR-08 are still not measured. Earlier history: the local Compose stack is one instance of each service, with two gunicorn workers per API, a single Postgres and a single Temporal server. The `smoke` profile was run against it twice in plan 02.1-13 (through `tests/e2e/test_loadtest_smoke.py`) and **crossed its latency thresholds both times**: booking accept p95 2.0 to 6.0 s against 300 ms, saga completion p95 16.7 to 28.5 s against 5 s, reads p95 about 1 to 1.8 s against 200 ms, and in the second run 2 of 151 accepts were not 202 (the first run had 0 failed accepts and 6 dropped iterations). Every accepted booking still confirmed and none timed out. Both runs were on a developer laptop under heavy load (load average about 18, Spotlight and antivirus busy) with no Jaeger collector running, so they are two uncontrolled observations, not a measurement. The stack is **not** claimed to meet NFR-01 or NFR-02, and the full profiles were run later (2026-11-26) and also crossed their thresholds. Phase 3 built the observability (Prometheus, Grafana, Jaeger) that should now be used to find the bottleneck and size replicas; that analysis has not been done.
- **Existing evidence that is not the load test:** the concurrency suites and `scripts/demo_concurrent_booking.py` (50 parallel bookings for one slot) already show that the database arbitrates a single slot correctly. NFR-07 asks for the same at 200-way, which the `contention` profile does.

## Running it safely

The load test sends thousands of requests and must only target a local or dedicated test stack. It needs the gateway rate budgets raised for the run; never do that on a shared or production environment. See `loadtest/README.md` for prerequisites, the exact commands and how to read the thresholds.

**Latest smoke run (2026-11-10):** all thresholds passed on a quiet host (accept p95 21.8 ms, saga completion p95 0.52 s, 0 errors); the two earlier misses in plan 02.1-13 were taken on a heavily loaded laptop. `sustained`, `burst` and `contention` are deferred until after Phase 3, so NFR-01..08 stay unmeasured targets. Details: `loadtest/README.md`.

**Smoke run notes (2026-11-11, Phase 3).** The `smoke` profile (5 requests per second for 30 s, a seeded small world, gateway budgets raised) was run twice more, after the Phase 3 changes. **Every threshold passed both times, with 0 errors, 0 dropped iterations and 0 confirm timeouts.** The dated notes are kept, not merged, because the host load differed between them:

| Run | Booking accept p95 / p99 | Saga completion p95 | Reads p95 | Host |
|-----|--------------------------|---------------------|-----------|------|
| 2026-11-10, before Phase 3 (baseline above) | 21.8 / 78.9 ms | 0.52 s | 9 to 13 ms | quiet laptop |
| 2026-11-11, after the producers (plan 03-11) | 29.3 / 170.0 ms | 0.519 s | appointment 9.7 ms, slots 15.3 ms | load average about 3 |
| 2026-11-11, on the finished Phase 3 stack (plan 03-16) | 49.1 / 200.8 ms | 0.519 s | appointment 9.2 ms, slots 28.7 ms | load average 3.4 / 5.8 / 6.3 |
| 2026-11-12, all nine APIs in Prometheus multiprocess mode (plan 03-25) | 41.9 / 245.5 ms | 0.533 s (k6 confirm time) | appointment 15.6 ms, slots 14.7 ms | load average 2.7 / 4.3 / 4.4 |
| 2026-12-02 (see "Sustained re-run (2026-12-02)") | 28.7 / 141 ms | 0.59 s (k6 confirm time) | appointment 12.4 ms, slots 16 ms | quiet host |
| Thresholds | 300 / 800 ms | 5 s (p99 15 s) | 200 ms (p99 500 ms) | |

Honest reading: accept latency is higher in each later run (p95 49.1 ms is about 2.2 times the quiet-host figure and p99 about 2.5 times), but still about 6 times and 4 times under the thresholds, and **accept latency crept up across the three runs, so it is the number to watch.** The host was busier than for the baseline and each run has only 151 booking samples, so a p99 is the slowest request or two. The cause was not isolated: the outbox insert measured about 1 ms at p95 and sits at the confirm step in the worker, not on the 202 path, so it cannot explain tens of milliseconds, and the finer histogram buckets add no work per request; but there was no A/B run. Saga completion time is unchanged. Read from Prometheus for the last run's window (bucket-interpolated, so approximate): accept p95 about 41 ms and p99 about 171 ms; saga p95 about 0.46 s and p99 about 0.60 s; end-to-end event lag p95 about 2.1 s for `analytics-projection` and 2.9 s for `notification-trigger`; notification delivery p95 about 0.05 s.

**Smoke run on the corrected metrics stack (2026-11-12, plan 03-25).** Verification gap CR-02 (HTTP counters that reset or jumped because each scrape reached one of two gunicorn workers) was closed by running all nine APIs in Prometheus multiprocess mode: two workers each, every scrape is the sum over both. The `smoke` profile was run once on that stack (small seeded world, gateway budgets raised, quiet host, load average 2.7 / 4.3 / 4.4, 19:56 UTC). **k6 exit 0, every threshold passed**: 151 iterations, 0 dropped, 0 failed booking accepts (0 of 252 requests failed), 0 confirm timeouts. k6: booking accept p95 41.85 ms / p99 245.49 ms (max 789.5 ms, one request) against 300 / 800 ms; booking confirm time p95 0.533 s / p99 0.543 s against 5 s; reads p95 15.6 ms (appointment) and 14.7 ms (slots). This is the first smoke run whose Prometheus view comes from correct counters: over the run window the per-job reset count was 0 for all nine API jobs. Read from Prometheus (bucket-interpolated, approximate, window = run plus 30 to 90 s): accept p95 about 36 to 47 ms and p99 about 170 to 540 ms (the p99 sits in the 0.3 to 0.8 s buckets with only a few samples, so it is mostly interpolation); `booking_saga_seconds` p95 about 0.45 s and p99 about 0.71 to 0.72 s; no 5xx series on the gateway.

Did the multiprocess writes change the accept path? Not measurably, within what one 30 s run can show. Each metric update in a worker is now a write to a memory-mapped file, but accept p95 (41.9 ms) lies between the two earlier Phase 3 runs (29.3 and 49.1 ms), so it is inside the run-to-run spread. The p99 (245.5 ms) is the highest of the three Phase 3 runs (170.0 and 200.8 ms before), but a p99 over 151 booking samples is the slowest one or two requests, and this run's slowest was a single 789.5 ms outlier; the tail is not shown to be worse, and it is not shown to be the same. There was no A/B run with and without multiprocess mode, so a small cost per request cannot be excluded; no threshold was crossed. Against the quiet-host baseline of 2026-11-10 (21.8 / 78.9 ms) accept latency is still about 1.9 times higher at p95. Postgres connections stayed at the earlier level (peak sampled 91 during the run, 93 idle before the rebuild; the 5 + 5 pool values and the engine registry did not raise it). Accept latency remains the number to watch.

`sustained`, `burst` and `contention` were run later, on 2026-11-26 (next section). The Phase 3 smoke runs are evidence that the added outbox insert and the event pipeline did not break the plumbing or the smoke thresholds, not that the stack meets any profile.

## Full-profile run (2026-11-26)

The first run of `sustained`, `burst` and `contention` (they had been deferred until after Phase 3). Result: **NFR-07 holds; NFR-01 to NFR-05 were not met on this stack.** These are measurements of one local, single-instance Compose stack on a busy laptop, not a statement about the design's ceiling.

**Conditions.** One instance of each of about 27 containers on an 8-core laptop with a 7.65 GiB Docker VM. The host load average was **22.5 / 21.4 / 17.0 before the first request**, so the machine was already saturated. Seed: 5 providers, 600 booking patients plus 200 for contention, 28 days (26,880 slots, a 26,389-entry plan). Gateway budgets raised for the run and restored afterwards. k6 1.8.2 in Docker, each profile its own run.

| Profile | Applied | Outcome (k6 exit code) |
|---------|---------|------------------------|
| `sustained` | 25 req/s for 600 s | All seven thresholds crossed (99) |
| `burst` | 100 req/s for 60 s | All seven thresholds crossed (99) |
| `contention` | 200 concurrent requests, one slot | Passed (0), on the third attempt (see below) |

**Sustained (NFR-01, 03, 04, 05).** 13,546 iterations completed, 1,444 dropped (k6 could not start them at the target rate). Booking accepted (202): 91.2 percent (12,362 of 13,557), a failure share of **8.81 percent against under 1 percent**. Booking accept p95 **10.79 s** / p99 13.2 s (targets 300 / 800 ms). Appointment read p95 4.97 s / p99 9.66 s and slot list p95 6.06 s / p99 10.43 s (targets 200 / 500 ms). Saga completion: **1,201 sampled bookings were still pending after 30 s** (the sampled confirm time is capped at 30 s, so its p95 reads 30 s; target p95 5 s).

**Burst (NFR-02).** 2,394 iterations completed, 3,586 dropped. k6's failed-request share for booking (any non-202, timeouts included) was **69.3 percent against a 1 percent limit**; the 5xx share alone was not separated out. Booking accept p95 56.5 s, 55 sampled bookings timed out waiting to confirm. The stack saturated and shed load rather than corrupting anything, but it did not meet the target.

**Contention (NFR-07).** 200 concurrent requests for one slot with distinct patients and distinct idempotency keys: exactly **one** was accepted, every other request was refused with 409, the same-key retry returned the same appointment, and the teardown check found exactly one active appointment on the slot. The first two attempts did not reach the test: `setup()` got a 504 on the front-desk login. The first was right after the burst while the stack was saturated; the second was still a 504 with the host load down to about 6, and Identity itself answered a direct login in 0.2 s. Recreating the gateway container cleared it (see "What the run exposed"), and the third attempt passed. The 0 violations printed by the two aborted attempts are not a result: no booking request was sent.

**What the run exposed.**

- The host, not only the code, was the limit: the machine was already at load 22 before the run, and Docker had under 8 GiB for the whole stack. Do not read these numbers as the design's ceiling. A quiet host, more memory and more replicas are the first things to change before a re-run, and the bottleneck was **not** isolated here (the Grafana booking dashboard was not analysed).
- The in-memory Jaeger was OOM-killed during the run (exit 137) and had to be restarted.
- After the burst, the gateway's calls to Identity's login route kept timing out (504 after the 10 s upstream timeout) while Identity answered the same login directly in 0.2 s, until the gateway container was recreated. Likely cause: stuck connections to Identity after saturation. It is a recovery gap worth investigating; it was not root-caused here.
- During seeding, a burst of concurrent requests against a service with a cold signing-key cache got `503 authentication keys unavailable`: `libs/auth/jwks_client.py` refuses concurrent requests while the first fetch is in flight. Rerunning the seed once the keys were cached passed. Not fixed.

**Status.** NFR-07 is met. NFR-01 to NFR-05 are measured and **not met on this stack**. NFR-06 (availability) and the RTO half of NFR-08 are **not yet measured**.

## Sustained re-run (2026-12-02)

A re-run of `smoke` and `sustained` on a quiet host, to separate the host from the stack after the 2026-11-26 run, which was taken at a load average of 22. Result: **intake and latency were about an order of magnitude better than on 2026-11-26, but NFR-01, NFR-03, NFR-04 and NFR-05 are still not met; saga completion is the limit that remains.** `burst` and `contention` were not re-run. As on 2026-11-26, these are measurements of one local, single-instance-per-service Compose stack on a laptop, not a statement about the design's ceiling. The scheduling worker ran as a single container.

**Conditions.** The host load average was 2.1 at the start of the sustained run and about 10.6 at its end, on an 8-core laptop with a 7.65 GiB Docker VM. ESET antivirus was active (about 33 percent CPU earlier in the day). The unrelated `tjo-api` and `tjo-postgres` containers were stopped for the run. Fresh seed through `scripts/loadtest_seed.py`: 5 providers, 800 patients (600 booking plus 200 contention), 26,880 slots, a 25,919-entry plan. Gateway rate budgets were raised through shell environment variables for the run (`infra/.env` untouched) and restored to the defaults (300 and 20 per minute) afterwards. k6 1.8.2, each profile its own run. The seed's admin login was a throwaway test account whose password was reset directly in the database, bypassing the application's audit trail; see `loadtest/README.md`.

| Profile | Applied | Outcome (k6 exit code) |
|---------|---------|------------------------|
| `smoke` | 5 req/s for 30 s | Passed every threshold |
| `sustained` | 25 req/s for 600 s | Exit code 99: the booking failure-rate threshold passed; the latency, confirm-time, confirm-timeout and dropped-iteration thresholds were crossed |
| `burst` | not re-run | NFR-02 stays as measured on 2026-11-26 |
| `contention` | not re-run | NFR-07 stays as measured on 2026-11-26 |

**Smoke.** 150 iterations, 0 dropped, 0 errors, 0 confirm timeouts. Booking accept p95 28.7 ms / p99 141 ms; confirm time p95 0.59 s / p99 0.67 s; reads p95 12.4 ms (appointment) and 16 ms (slots).

**Sustained (NFR-01, 03, 04, 05).** 14,796 iterations completed, 203 dropped (k6 could not start them at the target rate). Booking answered 202: 99.98 percent (3 of 14,798 failed, `http_req_failed{endpoint:book}` 0.02 percent, which passes the under 1 percent threshold). NFR-01 is still not met because 203 iterations were dropped, so the full 25 req/s for 600 s was not applied. Booking accept p95 **810 ms** / p99 1.63 s (targets 300 / 800 ms). Appointment read p95 449 ms / p99 735 ms and slot list p95 345 ms / p99 642 ms (targets 200 / 500 ms). Saga completion: **1,444 sampled bookings were still pending after 30 s** (`booking_confirm_seconds` p95 reads 30 s because it is capped at the 30 s poll limit; target p95 5 s).

**Compared with 2026-11-26.**

| Measure | 2026-11-26 | 2026-12-02 | Target |
|---------|------------|------------|--------|
| Host load average at the start | 22.5 | 2.1 | n/a |
| Bookings answered 202 | 91.2 percent | 99.98 percent | at least 99 percent |
| Dropped iterations | 1,444 | 203 | 0 |
| Accept p95 / p99 | 10.79 s / 13.2 s | 810 ms / 1.63 s | 300 / 800 ms |
| Appointment read p95 / p99 | 4.97 s / 9.66 s | 449 ms / 735 ms | 200 / 500 ms |
| Slot list p95 / p99 | 6.06 s / 10.43 s | 345 ms / 642 ms | 200 / 500 ms |
| Sampled bookings pending after 30 s | 1,201 | 1,444 | 0 |

At p95, accept latency is about 13 times lower, appointment reads about 11 times and slot lists about 18 times lower, and the accepted share is above the 99 percent target; so most of the 2026-11-26 failure was host saturation (load average 22 then), not the code. Saga completion did not improve: 1,444 sampled bookings were still pending after 30 s, against 1,201 on 2026-11-26.

**Saga backlog.** Right after the run about 6,400 appointments were still pending in `scheduling_db`, draining at roughly 10 per second, against an arrival rate of 25 per second during the run; the pending count includes older leftovers from earlier runs. One `docker stats` snapshot taken after the run (approximate, a single sample): the scheduling worker, a single container, at about 130 percent CPU, Temporal at about 97 percent and Postgres at about 90 percent.

**Hypothesis (not proven).** Saga throughput is limited by the single scheduling-worker process plus the per-booking Temporal and Postgres cost. It has not been tested. The experiment that would discriminate: re-run `sustained` with three scheduling-worker replicas and tuned Temporal worker concurrency; if throughput roughly scales, the design scales horizontally, and if it does not, the cap is Postgres, Temporal or the machine's cores. This experiment has not been run.

**Not re-run.** `burst` (NFR-02): it would fail on saga throughput and the backlog would confound it, so NFR-02 stays as measured on 2026-11-26, not met. `contention` (NFR-07): stays met from 2026-11-26.

**Status.** NFR-01, NFR-03, NFR-04 and NFR-05 were re-measured on 2026-12-02 and are still **not met** (NFR-01: the accept share passed, but 203 iterations were dropped). NFR-02 stays not met (2026-11-26, not re-run). NFR-07 stays met (2026-11-26, not re-run). NFR-06 (availability) and the RTO half of NFR-08 are still **not yet measured**.
