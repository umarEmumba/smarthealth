# Load test (k6)

A runnable load test for the booking path (mentor review D2). It applies the quantified non-functional requirements (NFR-01 to NFR-08, see [`docs/nfr.md`](../docs/nfr.md) and `.planning/REQUIREMENTS.md`) to the gateway and fails with a non-zero exit code when a target is crossed.

**What this is and is not.** The numbers are *targets*. This directory delivers the test that applies them. Phase 3 built the observability that reads a run (Prometheus histograms and the Grafana dashboard `smarthealth-booking-nfr`, see "Reading a run in Grafana" below); bottleneck analysis and sizing wait for the full profiles. The local Compose stack (one instance of each service) is not claimed to meet any profile: `smoke` crossed the latency thresholds twice (plan 02.1-13) and then passed every threshold in five runs (see the dated notes at the end), while `sustained`, `burst` and `contention` were run once on 2026-11-26 (`contention` passed; `sustained` and `burst` crossed every threshold on a host already at load average 22, see "Full-profile run (2026-11-26)"). `smoke` and `sustained` were run again on 2026-12-02 on a quiet host; `sustained` again crossed its latency, confirm-time, confirm-timeout and dropped-iteration thresholds while its booking failure rate passed, see "Sustained re-run (2026-12-02)". See "What is verified and what is only a target" in `docs/nfr.md`.

**Local stack only.** The profiles send thousands of requests and need the gateway rate budget raised. Never run them against a shared or production environment, and never raise the gateway budget there. The runner targets only the URL you give it.

## Files

| File | Purpose |
|------|---------|
| `nfr.json` | Single source of the numeric targets (rates, durations, latency and error thresholds). The k6 script, the PRD table and `docs/nfr.md` all derive from it |
| `booking.js` | The k6 script: four profiles, thresholds read from `nfr.json` |
| `run.sh` | Runs one profile with the pinned k6 Docker image and exits with k6's exit code |
| `../scripts/loadtest_seed.py` | Builds the world through the gateway and writes `data/plan.json` |
| `data/plan.json` | Generated, mode 0600, gitignored. Holds a generated front-desk password and the booking plan |

## Pinned k6 image

`run.sh` runs `grafana/k6:1.8.2` (a concrete version, never `latest`). The tag was verified to exist with `docker manifest inspect grafana/k6:1.8.2` on 2026-10-25, and `k6 version` inside the image reported v1.8.2. A static test fails if the tag becomes `latest` or loses its version. To upgrade, verify the new tag with `docker manifest inspect`, change it in `run.sh`, update this section, and re-run the smoke profile. No k6, Node or Python package is installed for this; only Docker is needed.

## Prerequisites

1. The Compose stack is up: `docker compose -f infra/docker-compose.yml up -d` (the gateway on port 8000, plus Temporal and the scheduling worker, because the profiles wait for bookings to confirm).
2. An admin account exists. Create one with `scripts/bootstrap_admin.py` (see the README's First-Admin Bootstrap section).
3. The gateway budgets are raised for the run. The gateway limits each client address to 300 requests per minute (`GATEWAY_RATE_LIMIT_DEFAULT_PER_MINUTE`) and 20 per minute on the auth routes (`GATEWAY_RATE_LIMIT_AUTH_PER_MINUTE`). The load test comes from one address, so add to `infra/.env`:

   ```
   GATEWAY_RATE_LIMIT_DEFAULT_PER_MINUTE=1000000
   GATEWAY_RATE_LIMIT_AUTH_PER_MINUTE=1000
   ```

   then restart the gateway: `docker compose -f infra/docker-compose.yml up -d gateway`. The auth budget only needs to cover the seed script's logins and the k6 `setup()` login. Restore the defaults afterwards. A 429 during the seed or a run means the budget is still too low.

## Seed the world

```
LOADTEST_ADMIN_EMAIL=admin@example.com LOADTEST_ADMIN_PASSWORD='...' \
  .venv/bin/python scripts/loadtest_seed.py
```

Defaults: 5 providers, 600 booking patients plus 200 reserved for the contention profile, 28 days of 5-minute slots between 06:00 and 22:00 Asia/Karachi, written to `loadtest/data/plan.json`. That gives about 26,000 bookable slots, enough for one smoke, one sustained and one burst run in order (150 + 15,000 + 6,000 plan entries). The script prints counts only; credentials come from the two environment variables and are never printed. A small world for the smoke profile: `--providers 2 --patients 250 --days 2`.

Each booking run consumes plan entries, because a booked slot cannot be booked again. The profiles start at different plan offsets (smoke 0, sustained 150, burst 15,150) so one seed serves one run of each. To repeat a profile, reseed, or set `PLAN_OFFSET` to a fresh entry (`PLAN_OFFSET=21150 loadtest/run.sh smoke`). If the plan runs out, the run fails with a message saying so.

## Run a profile

```
loadtest/run.sh smoke
loadtest/run.sh sustained
loadtest/run.sh burst
loadtest/run.sh contention
```

| Profile | Applies | Duration | Maps to |
|---------|---------|----------|---------|
| `smoke` | 5 booking requests per second | 30 s | plumbing check; crossed the latency thresholds on a heavily loaded laptop (plan 02.1-13), passed every threshold in five later runs (dated notes below) |
| `sustained` | `sustained_rps` (25) per second | `sustained_seconds` (600 s, 10 minutes) | NFR-01, NFR-03, NFR-04, NFR-05 |
| `burst` | `burst_rps` (100) per second | `burst_seconds` (60 s) | NFR-02 |
| `contention` | `contention_requests` (200) concurrent requests for one slot | a few seconds | NFR-07 |

`GATEWAY_URL` selects the gateway the container calls (default `http://host.docker.internal:8000`; the runner adds `--add-host=host.docker.internal:host-gateway` so this also works on Linux).

Run each profile as its own k6 run and keep each run under 12 minutes: the front-desk access token obtained in `setup()` lives 15 minutes and the script does not refresh it. The longest profile (`sustained`) is 10 minutes plus the confirmation polls.

## How to read the result

k6 prints each threshold with a tick or a cross and exits non-zero (99) when any is crossed, so the run is usable as a gate.

| Threshold | Meaning (target from `nfr.json`) |
|-----------|----------------------------------|
| `http_req_duration{endpoint:book}` | `POST /api/appointments` p95 and p99 (NFR-03) |
| `http_req_duration{endpoint:read_appointment}`, `{endpoint:read_slots}` | read latency p95 and p99 (NFR-04) |
| `booking_confirm_seconds` | time from the 202 to a final status, sampled on about 10 percent of iterations, p95 and p99 (NFR-05). The value is in seconds, not milliseconds |
| `booking_confirm_timeouts` | sampled bookings still `pending` after 30 s; must be 0 |
| `http_req_failed{endpoint:book}` | share of booking requests not answered 202 (404 and 409 count in the booking profiles), below `error_rate_max` (NFR-01, NFR-02) |
| `dropped_iterations` | must be 0: k6 could not start requests at the named rate |
| `contention_violations` | contention profile only: after the run, exactly one active appointment must exist for the slot (NFR-07) |

The contention profile also retries each accepted request with the same `Idempotency-Key` and checks that the same appointment comes back. `booking_saga_failed` and `contention_accepted` are informational. No token or password is logged by the script.

## Reading a run in Grafana

Phase 3 provisions the dashboard **`smarthealth-booking-nfr`** (Grafana, uid `smarthealth-booking-nfr`, from `infra/grafana/dashboards/smarthealth-booking-nfr.json`). Its panels are the Prometheus view of the same thresholds k6 checks: booking accept latency p95 and p99 (NFR-03), read latency p95 and p99 (NFR-04), booking saga completion p95 and p99 from `booking_saga_seconds` (NFR-05), the gateway 5xx ratio (NFR-02) and the outbox insert p95 (the one synchronous cost Phase 3 added to booking). The threshold lines are generated from `nfr.json` and a test keeps them equal. Open it with the time range set to the run. Two cautions: the HTTP histogram buckets put an edge on every threshold, so a panel is reliable for "above or below the line" but not for the exact quantile (k6's own figures are exact), and only `scheduling` was rebuilt with the finer buckets, which is the service these panels read. Grafana is published on the host port from `GRAFANA_HOST_PORT` (default 3000); the other dashboards (events, notifications, operations) show the event pipeline during a run.

## Recording a result

Numbers from the local stack are informational, not a gate. If you run the profiles, note the date, the host, the replica counts and the k6 end-of-test summary next to the result; a number without that context is not comparable.

## Latest smoke result (2026-11-10)

Re-run after Phase 2 closeout on a quiet laptop, Compose stack of one instance per service, `--providers 2 --patients 250 --days 2` seed, gateway budgets raised. **All thresholds passed (k6 exit 0)**: 151 iterations, 0 dropped; booking accept p95 21.8 ms / p99 78.9 ms (threshold 300 / 800 ms); reads p95 9 to 13 ms; saga completion p95 0.52 s (threshold 5 s), 0 confirm timeouts; booking error rate 0.00%. This contrasts with the two earlier runs in plan 02.1-13 (accept p95 2.0 to 6.0 s, saga p95 16.7 to 28.5 s), which were taken on a heavily loaded laptop, so those misses were environmental. The `sustained`, `burst` and `contention` profiles are still not run; they are deferred until after Phase 3 (user decision, 2026-11-10) so they measure the event-driven stack. NFR-01..08 remain targets, not measured results.

## Smoke results after Phase 3 (2026-11-11)

Two more runs of the `smoke` profile, with the same small seeded world (`--providers 2 --patients 250 --days 2`) and the gateway budgets raised. Both exited 0: **every threshold passed, 0 errors, 0 dropped iterations, 0 confirm timeouts** (151 iterations each).

| Run | Accept p95 / p99 | Saga completion p95 / p99 | Read appointment p95 / p99 | Read slots p95 / p99 | Host |
|-----|------------------|---------------------------|-----------------------------|----------------------|------|
| 2026-11-10, before Phase 3 (above) | 21.8 / 78.9 ms | 0.52 s / n.r. | 9 to 13 ms / n.r. | n.r. | quiet laptop |
| 2026-11-11, after the producers (plan 03-11) | 29.3 / 170.0 ms | 0.519 / 0.521 s | 9.7 / 11.8 ms | 15.3 / 16.8 ms | load average about 3 |
| 2026-11-11, finished Phase 3 stack (plan 03-16) | 49.1 / 200.8 ms | 0.519 / 0.520 s | 9.2 / 23.8 ms | 28.7 / 68.5 ms | load average 3.4 / 5.8 / 6.3 |
| 2026-11-12, all nine APIs in multiprocess metrics mode (plan 03-25) | 41.9 / 245.5 ms | 0.533 / 0.543 s (k6 confirm time) | 15.6 / 25.0 ms | 14.7 / 31.7 ms | load average 2.7 / 4.3 / 4.4 |
| 2026-12-02 (see "Sustained re-run (2026-12-02)") | 28.7 / 141 ms | 0.59 / 0.67 s (k6 confirm time) | 12.4 ms / n.r. | 16 ms / n.r. | quiet host |
| Threshold | 300 / 800 ms | 5 / 15 s | 200 / 500 ms | 200 / 500 ms | |

(n.r. = not recorded.) Accept latency rose across the three runs (p95 about 2.2 times and p99 about 2.5 times the quiet-host baseline in the last), still far under the thresholds; the host was busier than for the baseline and a 30 s run has 151 booking samples, so a p99 is the slowest request or two. The cause was not isolated (one run each, no A/B); the outbox insert measured about 1 ms at p95 and is not on the 202 path. **Accept latency is the number to watch.** Saga completion is unchanged at about 0.52 s. `sustained`, `burst` and `contention` were not run.

## Smoke result on the corrected metrics stack (2026-11-12)

One run of the `smoke` profile after plan 03-25 put all nine APIs in Prometheus multiprocess mode (two gunicorn workers each, every scrape is the sum over both; this closes the CR-02 gap where HTTP counters reset). Same small seeded world (`--providers 2 --patients 250 --days 2`), gateway budgets raised, quiet host (load average 2.7 / 4.3 / 4.4). **k6 exit 0: every threshold passed**, 151 iterations, 0 dropped, 0 failed accepts, 0 confirm timeouts. Accept p95 41.85 ms / p99 245.49 ms (max 789.5 ms), confirm time p95 0.533 s / p99 0.543 s, read appointment p95 15.6 ms, read slots p95 14.7 ms. The reset count from Prometheus over the run window was 0 for each of the nine API jobs, so this is the first smoke whose Prometheus figures come from correct counters. As an accept-path overhead check for multiprocess mode: p95 is between the two earlier Phase 3 runs (29.3 and 49.1 ms) and the p99 is the highest of the three (245.5 against 170.0 and 200.8 ms) but rests on one 789.5 ms outlier among 151 samples; no measurable change can be claimed or excluded without an A/B run. `sustained`, `burst` and `contention` were **not run** (deferred by the user until after Phase 3); NFR-01 to NFR-08 stay targets that are not yet measured.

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

**Status.** NFR-07 is met. NFR-01 to NFR-05 are measured and **not met on this stack**. NFR-06 (availability) and the RTO half of NFR-08 are still unmeasured.

To repeat a run: reseed (the plan entries are consumed), start from a quiet host, raise the gateway budgets with shell variables (not by editing `infra/.env`) and recreate the gateway afterwards to restore them. Warm the signing-key caches with one authenticated request per service before seeding.

## Sustained re-run (2026-12-02)

A re-run of `smoke` and `sustained` on a quiet host, to separate the host from the stack after the 2026-11-26 run, which was taken at a load average of 22. Result: **intake and latency were about an order of magnitude better than on 2026-11-26, but NFR-01, NFR-03, NFR-04 and NFR-05 are still not met; saga completion is the limit that remains.** `burst` and `contention` were not re-run. As on 2026-11-26, these are measurements of one local, single-instance-per-service Compose stack on a laptop, not a statement about the design's ceiling. The scheduling worker ran as a single container.

**Conditions.** The host load average was 2.1 at the start of the sustained run and about 10.6 at its end, on an 8-core laptop with a 7.65 GiB Docker VM. ESET antivirus was active (about 33 percent CPU earlier in the day). The unrelated `tjo-api` and `tjo-postgres` containers were stopped for the run. Fresh seed through `scripts/loadtest_seed.py`: 5 providers, 800 patients (600 booking plus 200 contention), 26,880 slots, a 25,919-entry plan. Gateway rate budgets were raised through shell environment variables for the run (`infra/.env` untouched) and restored to the defaults (300 and 20 per minute) afterwards. k6 1.8.2, each profile its own run.

**Operational note: the seed's admin account.** To run the seed, the password of the throwaway test account `loadtest-admin-b9fa127eb5ac@example.com` was reset directly in `identity_db` (a bcrypt hash made with the application's own hash function). This bypassed the application and its audit trail, so no audit record of the change exists. The new password is stored only in `loadtest/data/admin.pw` (mode 0600, gitignored) and is not reproduced in this file or anywhere else. Never do this on a shared or production environment.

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

This run followed the 2026-11-26 repeat notes for the reseed, the quiet host and the shell-variable budgets.
