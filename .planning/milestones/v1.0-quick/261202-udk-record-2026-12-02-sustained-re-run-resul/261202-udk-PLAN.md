---
phase: 261202-udk-record-2026-12-02-sustained-re-run-resul
plan: 01
type: execute
wave: 1
depends_on: []
files_modified:
  - docs/nfr.md
  - loadtest/README.md
autonomous: true
requirements: [NFR-01, NFR-02, NFR-03, NFR-04, NFR-05, NFR-07]

estimate:
  tokens: 35000
  raw_tokens: 35000
  tasks: 2
  confidence: low

must_haves:
  truths:
    - "docs/nfr.md and loadtest/README.md each end with a new dated section `## Sustained re-run (2026-12-02)` that records the conditions, the smoke result, the sustained result (14,796 iterations completed, 203 dropped; 99.98 percent answered 202, 3 of 14,798 failed; accept p95 810 ms / p99 1.63 s; appointment read p95 449 ms / p99 735 ms; slot list p95 345 ms / p99 642 ms; confirm p95 capped at 30 s with 1,444 sampled bookings still pending after 30 s; k6 exit code 99), a comparison with 2026-11-26, the saga backlog observation (about 6,400 pending, draining at roughly 10 per second against 25 per second arrival, leftovers included), the one docker stats snapshot, and what was not re-run. Every number comes from the source data in this plan; none is invented"
    - "The NFR table in docs/nfr.md shows NFR-01, NFR-03, NFR-04 and NFR-05 as measured 2026-11-26 AND re-measured 2026-12-02, still not met, with the 2026-12-02 figures added and the 2026-11-26 figures kept; NFR-02 and NFR-07 say they were not re-run on 2026-12-02 and keep their 2026-11-26 status; the NFR-06 and NFR-08 rows are byte-for-byte unchanged"
    - "NFR-01 is stated honestly: the 202 share passed (0.02 percent failed against under 1 percent) but 203 iterations were dropped, so the stack did not take the full 25 requests per second for 600 s and NFR-01 is not met"
    - "The saga-throughput explanation is labelled a hypothesis that is not proven, and the discriminating experiment (three scheduling-worker replicas plus tuned Temporal worker concurrency) is described as not run"
    - "loadtest/README.md records the operational note: the throwaway account loadtest-admin-b9fa127eb5ac@example.com had its password reset directly in identity_db with the app's own bcrypt hash function, bypassing the app and its audit trail; the new password lives only in loadtest/data/admin.pw (mode 0600, gitignored). No password appears in either file"
    - "loadtest/nfr.json, .planning/REQUIREMENTS.md and all code are untouched; tests/loadtest/test_nfr_consistency.py, tests/docs/test_phase3_docs.py, tests/loadtest/test_loadtest_assets.py and tests/docs/test_phase21_traceability.py pass (baseline 162 passed)"
  artifacts:
    - path: docs/nfr.md
      provides: "Updated NFR status column, updated smoke history, new 'Sustained re-run (2026-12-02)' section"
      contains: "## Sustained re-run (2026-12-02)"
    - path: loadtest/README.md
      provides: "Updated intro and smoke history, new 'Sustained re-run (2026-12-02)' section with the operational note on the seed admin account"
      contains: "loadtest/data/admin.pw"
  key_links:
    - from: docs/nfr.md (NFR table Status column)
      to: docs/nfr.md (Sustained re-run (2026-12-02) section)
      via: "the same 2026-12-02 figures in both places"
      pattern: "810 ms"
    - from: loadtest/README.md (Sustained re-run (2026-12-02) section)
      to: docs/nfr.md (Sustained re-run (2026-12-02) section)
      via: "mirrored text and figures, as the two files already mirror the 2026-11-26 section"
      pattern: "14,796 iterations completed, 203 dropped"
    - from: docs/nfr.md (key | value | unit table)
      to: loadtest/nfr.json
      via: "tests/loadtest/test_nfr_consistency.py TABLE_ROW parse; the table is not edited and no new table row may start with an nfr.json key"
      pattern: "sustained_rps"
---

<objective>
Record the 2026-12-02 re-run of the `smoke` and `sustained` load profiles in `docs/nfr.md` and `loadtest/README.md`, in the same blunt, dated style as the existing "Full-profile run (2026-11-26)" section, and update the NFR status text so it says honestly what the re-run changed and what it did not.

Purpose: the 2026-11-26 run was taken on a saturated host (load average 22), so its failures could not be attributed to the stack. The 2026-12-02 re-run on a quiet host separates the two: intake and latency improved by about an order of magnitude, but NFR-01, NFR-03, NFR-04 and NFR-05 are still not met and saga completion is the remaining limit. The docs must say exactly that, keep the 2026-11-26 history, and label the saga-throughput explanation as an untested hypothesis.

Output: two edited Markdown files. Docs only. No change to `loadtest/nfr.json`, `.planning/REQUIREMENTS.md` or any code.
</objective>

<execution_context>
@.claude/gsd-core/workflows/execute-plan.md
@.claude/gsd-core/templates/summary.md
</execution_context>

<context>
@.planning/STATE.md
@docs/nfr.md
@loadtest/README.md
@tests/loadtest/test_nfr_consistency.py

Docs-to-code tests that read these two files (all pass today, 162 passed in total):
- `tests/loadtest/test_nfr_consistency.py`: parses every Markdown table row in `docs/nfr.md` whose first cell is an `nfr.json` key (lowercase identifier) and a second cell that is a plain number (regex `TABLE_ROW`); a duplicate row fails. Also requires the phrase "not yet measured", "Phase 3", "50,000", "Demand model", "nfr.json" and every NFR id in `docs/nfr.md`.
- `tests/docs/test_phase3_docs.py`: every backticked token in either file that looks like a metric (`*_seconds`, `*_total`, `*_lag`) must exist in the code or `loadtest/booking.js`; backticked `<word>-downstream|-trigger|-projection` tokens and "group `x`" phrases must be real consumer groups; `smarthealth.*` names must be real topics; both files must keep the smoke figures 21.8, 29.3, 49.1, 200.8, 170.0, the phrase "not run" (or "not been run") and `smarthealth-booking-nfr`; `docs/nfr.md` must keep `booking_saga_seconds` and "not yet measured"; a list of stale claims must not appear.
- `tests/loadtest/test_loadtest_assets.py`: `loadtest/README.md` must keep the profile names, `GATEWAY_RATE_LIMIT_DEFAULT_PER_MINUTE`, `GATEWAY_RATE_LIMIT_AUTH_PER_MINUTE`, `scripts/bootstrap_admin.py`, `scripts/loadtest_seed.py`, `docs/nfr.md`, "12 minutes", "docker manifest inspect", "local", the pinned `grafana/k6:` tag and a "verified ... YYYY-MM-DD" line.
- `tests/docs/test_phase21_traceability.py`: both files must exist.

Base commit for the diff gates: `ad35255` (HEAD when this plan was written; outside `.planning/` the tree was clean against it). The gates diff against `ad35255` so they stay valid after the per-task commits.
</context>

<source_data>
These are the ONLY facts to record. Do not add numbers, causes or claims beyond them. Arithmetic ratios between two given numbers are allowed where the action prescribes them.

Conditions (2026-12-02): quiet host, load average 2.1 at the start of the sustained run and about 10.6 at its end; Docker VM 7.65 GiB; 8 cores; ESET antivirus active (about 33 percent CPU earlier in the day). Fresh seed via `scripts/loadtest_seed.py`: 5 providers, 800 patients (600 booking plus 200 contention), 26,880 slots, a 25,919-entry plan. Gateway rate budgets raised through shell environment variables for the run (`infra/.env` untouched) and restored to the defaults (300 and 20 per minute) afterwards. Unrelated `tjo-api` and `tjo-postgres` containers were stopped for the run. k6 1.8.2, each profile its own run. The scheduling worker ran as a single container.

Smoke (2026-12-02): passed every threshold; 150 iterations, 0 dropped; accept p95 28.7 ms / p99 141 ms; confirm p95 0.59 s / p99 0.67 s; reads p95 12.4 ms (appointment) and 16 ms (slots); 0 errors; 0 confirm timeouts.

Sustained (25 req/s for 600 s), k6 exit code 99: 14,796 iterations completed, 203 dropped. Booking answered 202: 99.98 percent (3 of 14,798 failed; `http_req_failed{endpoint:book}` 0.02 percent, which passes the under 1 percent threshold). Accept p95 810 ms / p99 1.63 s (targets 300 / 800 ms). Appointment read p95 449 ms / p99 735 ms; slot list p95 345 ms / p99 642 ms (targets 200 / 500 ms). `booking_confirm_seconds` p95 30 s (capped at the 30 s poll limit; target 5 s); 1,444 sampled bookings still pending after 30 s (confirm timeouts). Thresholds: the booking failure-rate threshold passed; the accept-latency, read-latency, confirm-time, confirm-timeout and dropped-iteration thresholds were crossed. Do not state a count of thresholds.

Comparison with 2026-11-26 (all from the existing 2026-11-26 section): host load average 22.5 before the first request; 91.2 percent answered 202 (8.81 percent failed); 1,444 dropped iterations; accept p95 10.79 s / p99 13.2 s; appointment read p95 4.97 s / p99 9.66 s; slot list p95 6.06 s / p99 10.43 s; 1,201 sampled bookings still pending after 30 s. Ratios at p95 (allowed arithmetic): accept about 13 times lower, appointment read about 11 times lower, slot list about 18 times lower. Reading: intake and latency improved by about an order of magnitude, so most of the 2026-11-26 failure was host saturation; saga completion is still the bottleneck.

Saga backlog: immediately after the sustained run about 6,400 appointments were still pending in `scheduling_db`, draining at roughly 10 per second against an arrival rate of 25 per second during the run; the pending count includes older leftovers from earlier runs. One `docker stats` snapshot taken after the run (approximate, a single sample): scheduling worker (a single container) about 130 percent CPU, Temporal about 97 percent, Postgres about 90 percent.

Not re-run: `burst` (NFR-02), because it would fail on saga throughput and the backlog would confound it; NFR-02 stays as measured 2026-11-26, not met. `contention` (NFR-07): stays met from the 2026-11-26 measurement. NFR-06 and the RTO half of NFR-08 remain not yet measured.

Hypothesis, NOT proven: saga throughput is limited by the single scheduling-worker process plus the per-booking Temporal and Postgres cost. Discriminating experiment, NOT run: re-run `sustained` with three scheduling-worker replicas and tuned Temporal worker concurrency. If throughput roughly scales, the design scales horizontally; if it does not, the cap is Postgres, Temporal or the machine's cores.

Operational note: to run the seed, the password of the throwaway test account `loadtest-admin-b9fa127eb5ac@example.com` was reset directly in `identity_db` (a bcrypt hash made with the application's own hash function), bypassing the application and its audit trail. The new password is stored only in `loadtest/data/admin.pw` (mode 0600, gitignored). Never open, print, quote or copy that file's content.
</source_data>

<tasks>

<task type="tracer">
  <name>Task 1: Record the 2026-12-02 re-run in docs/nfr.md (status column, smoke history, new dated section) and prove the docs-to-code tests still pass</name>
  <files>docs/nfr.md</files>
  <read_first>docs/nfr.md (whole file, one read), tests/loadtest/test_nfr_consistency.py (TABLE_ROW regex), the source_data block of this plan</read_first>
  <action>
Edit `docs/nfr.md` with scoped Edit calls only. Use only the numbers in source_data. Keep the existing tone: short factual sentences, "percent" spelled out, bold for the verdict, dates as YYYY-MM-DD. Do not touch the `key | value | unit` table, the Demand model, the "How each NFR is observed" metric table rows, or any dated section before 2026-12-02 except the specific lines named below.

1. NFR table (section "The requirements"), Status column only, other columns unchanged:
   - NFR-01: replace the cell with: **Measured 2026-11-26 and re-measured 2026-12-02, not met on the local stack**: on 2026-12-02 (quiet host) 99.98 percent of bookings were answered 202 (3 of 14,798 failed, 0.02 percent against under 1 percent), but 203 iterations were dropped, so the stack did not take the full 25 req/s for 600 s; on 2026-11-26, 8.81 percent of bookings were not accepted and 1,444 iterations were dropped (see "Full-profile run" and "Sustained re-run").
   - NFR-02: keep the existing text and insert "(not re-run on 2026-12-02)" right after "**Measured 2026-11-26, not met**".
   - NFR-03: **Measured 2026-11-26 and re-measured 2026-12-02, not met**: 2026-12-02 accept p95 810 ms, p99 1.63 s; 2026-11-26 accept p95 10.79 s, p99 13.2 s.
   - NFR-04: **Measured 2026-11-26 and re-measured 2026-12-02, not met**: 2026-12-02 appointment read p95 449 ms / p99 735 ms, slot list p95 345 ms / p99 642 ms; 2026-11-26 appointment read p95 4.97 s / p99 9.66 s, slot list p95 6.06 s / p99 10.43 s.
   - NFR-05: **Measured 2026-11-26 and re-measured 2026-12-02, not met**: 2026-12-02, 1,444 sampled bookings still pending after 30 s and about 6,400 appointments pending right after the run; 2026-11-26, 1,201 sampled bookings still pending after 30 s; the restart case is covered by an existing e2e test.
   - NFR-07: keep the existing text and insert "(not re-run on 2026-12-02)" right after "**Measured 2026-11-26, met**".
   - NFR-06 and NFR-08: leave byte-for-byte unchanged.
2. Section "How each NFR is observed (Phase 3)", the sentence that begins "The statuses below come from the 2026-11-26 full-profile run": change it to say the statuses come from the k6 figures of the 2026-11-26 full-profile run and the 2026-12-02 sustained re-run (see the dated sections at the end), not from these panels, and that the Grafana panels were not analysed for the 2026-11-26 run. Do not claim anything about Grafana for 2026-12-02.
3. Section "Load profiles", `smoke` row, last cell: change the passing-run count to "then passed every threshold in five runs (2026-11-10, two on 2026-11-11, 2026-11-12 and 2026-12-02, see below)". Keep the "crossed the latency thresholds twice in plan 02.1-13" part.
4. Section "What is verified and what is only a target":
   - In the "Runnable but not run here as a gate" bullet, after the 2026-11-26 clause, add that `smoke` and `sustained` were run again on 2026-12-02.
   - Rename the bold lead "Measured on 2026-11-26, with a caveat:" to "Measured on 2026-11-26 and partly re-measured on 2026-12-02, with a caveat:" and add, right after its first sentence, one sentence: on 2026-12-02 `smoke` and `sustained` were re-run on a quiet host (see "Sustained re-run (2026-12-02)"); intake and latency were about an order of magnitude better, but NFR-01, NFR-03, NFR-04 and NFR-05 are still not met, and `burst` and `contention` were not re-run. Keep every other sentence of that bullet.
5. Smoke history table (under "Smoke run notes (2026-11-11, Phase 3)"): add one row directly above the "Thresholds" row: first cell `2026-12-02 (see "Sustained re-run (2026-12-02)")`, then `28.7 / 141 ms`, then `0.59 s (k6 confirm time)`, then `appointment 12.4 ms, slots 16 ms`, then `quiet host`. Do not attribute the 2.1 load average to the smoke run.
6. Append a new section at the end of the file, after the 2026-11-26 "**Status.**" paragraph, headed exactly `## Sustained re-run (2026-12-02)`, mirroring the structure of "Full-profile run (2026-11-26)". Paragraphs, in order:
   - Intro: a re-run of `smoke` and `sustained` on a quiet host, to separate the host from the stack after the 2026-11-26 run. Result in bold: intake and latency were about an order of magnitude better than on 2026-11-26, but NFR-01, NFR-03, NFR-04 and NFR-05 are still not met; saga completion is the limit that remains. State that `burst` and `contention` were not re-run. Add the same caveat as 2026-11-26: one local, single-instance-per-service Compose stack on a laptop, not a statement about the design's ceiling. (Do not claim replica counts other than: the scheduling worker ran as a single container.)
   - **Conditions.** All condition facts from source_data (load average 2.1 at the start of the sustained run and about 10.6 at its end; 8 cores; 7.65 GiB Docker VM; ESET antivirus active, about 33 percent CPU earlier; `tjo-api` and `tjo-postgres` stopped; fresh seed with 5 providers, 800 patients (600 booking plus 200 contention), 26,880 slots, a 25,919-entry plan; gateway budgets raised through shell environment variables, `infra/.env` untouched, restored to the defaults 300 and 20 per minute afterwards; k6 1.8.2, each profile its own run). One sentence: the seed's admin login was a throwaway test account whose password was reset directly in the database, bypassing the application's audit trail; see `loadtest/README.md`. Do not put the account address or any password in this file.
   - Outcome table with columns Profile | Applied | Outcome (k6 exit code): `smoke` | 5 req/s for 30 s | Passed every threshold; `sustained` | 25 req/s for 600 s | Exit code 99: the booking failure-rate threshold passed; the latency, confirm-time, confirm-timeout and dropped-iteration thresholds were crossed; `burst` | not re-run | NFR-02 stays as measured on 2026-11-26; `contention` | not re-run | NFR-07 stays as measured on 2026-11-26. No table row may start with an `nfr.json` key.
   - **Smoke.** 150 iterations, 0 dropped, 0 errors, 0 confirm timeouts; accept p95 28.7 ms / p99 141 ms; confirm time p95 0.59 s / p99 0.67 s; reads p95 12.4 ms (appointment) and 16 ms (slots).
   - **Sustained (NFR-01, 03, 04, 05).** Use exactly the phrase "14,796 iterations completed, 203 dropped (k6 could not start them at the target rate)". Then: booking answered 202: 99.98 percent (3 of 14,798 failed, `http_req_failed{endpoint:book}` 0.02 percent, which passes the under 1 percent threshold); NFR-01 is still not met because 203 iterations were dropped, so the full 25 req/s for 600 s was not applied. Accept p95 **810 ms** / p99 1.63 s (targets 300 / 800 ms). Appointment read p95 449 ms / p99 735 ms and slot list p95 345 ms / p99 642 ms (targets 200 / 500 ms). Saga completion: use exactly the phrase "1,444 sampled bookings were still pending after 30 s" and say `booking_confirm_seconds` p95 reads 30 s because it is capped at the 30 s poll limit (target p95 5 s).
   - **Compared with 2026-11-26.** A table with columns Measure | 2026-11-26 | 2026-12-02 | Target and these rows (first cells are prose, never an `nfr.json` key): Host load average at the start | 22.5 | 2.1 | n/a; Bookings answered 202 | 91.2 percent | 99.98 percent | at least 99 percent; Dropped iterations | 1,444 | 203 | 0; Accept p95 / p99 | 10.79 s / 13.2 s | 810 ms / 1.63 s | 300 / 800 ms; Appointment read p95 / p99 | 4.97 s / 9.66 s | 449 ms / 735 ms | 200 / 500 ms; Slot list p95 / p99 | 6.06 s / 10.43 s | 345 ms / 642 ms | 200 / 500 ms; Sampled bookings pending after 30 s | 1,201 | 1,444 | 0. Then the reading: at p95, accept latency is about 13 times lower, appointment reads about 11 times and slot lists about 18 times lower, and the accepted share is above the 99 percent target; so most of the 2026-11-26 failure was host saturation (load average 22 then), not the code. Saga completion did not improve: 1,444 sampled bookings were still pending after 30 s, against 1,201 on 2026-11-26. Do not add a causal "because" to that comparison.
   - **Saga backlog.** Right after the run about 6,400 appointments were still pending in `scheduling_db`, draining at roughly 10 per second, against an arrival rate of 25 per second during the run; the pending count includes older leftovers from earlier runs. One `docker stats` snapshot taken after the run (approximate, a single sample): the scheduling worker, a single container, at about 130 percent CPU, Temporal at about 97 percent and Postgres at about 90 percent.
   - **Hypothesis (not proven).** Saga throughput is limited by the single scheduling-worker process plus the per-booking Temporal and Postgres cost. It has not been tested. The experiment that would discriminate: re-run `sustained` with three scheduling-worker replicas and tuned Temporal worker concurrency; if throughput roughly scales, the design scales horizontally, and if it does not, the cap is Postgres, Temporal or the machine's cores. State plainly that this experiment has not been run.
   - **Not re-run.** `burst` (NFR-02): it would fail on saga throughput and the backlog would confound it, so NFR-02 stays as measured on 2026-11-26, not met. `contention` (NFR-07): stays met from 2026-11-26.
   - **Status.** NFR-01, NFR-03, NFR-04 and NFR-05 were re-measured on 2026-12-02 and are still **not met** (NFR-01: the accept share passed, but 203 iterations were dropped). NFR-02 stays not met (2026-11-26, not re-run). NFR-07 stays met (2026-11-26, not re-run). NFR-06 (availability) and the RTO half of NFR-08 are still not yet measured.
   Only backtick metric names the file already uses (`booking_confirm_seconds`, `http_req_failed{endpoint:book}`, `booking_saga_seconds`); do not backtick new `*_seconds`, `*_total` or `*_lag` tokens. Do not write `.planning/REQUIREMENTS.md` or `loadtest/nfr.json`.
  </action>
  <verify>
    <automated>.venv/bin/python -m pytest tests/loadtest/test_nfr_consistency.py tests/docs/test_phase3_docs.py tests/loadtest/test_loadtest_assets.py tests/docs/test_phase21_traceability.py -q</automated>
    <automated>missing=$(for s in "## Sustained re-run (2026-12-02)" "14,796 iterations completed, 203 dropped" "3 of 14,798" "99.98 percent" "810 ms" "1.63 s" "449 ms" "735 ms" "345 ms" "642 ms" "1,444 sampled bookings" "6,400" "25,919" "Hypothesis (not proven)" "three scheduling-worker replicas" "not re-run" "five runs (2026-11-10, two on 2026-11-11, 2026-11-12 and 2026-12-02" "partly re-measured on 2026-12-02"; do grep -qF -- "$s" docs/nfr.md || echo "MISSING: $s"; done); test -z "$missing" || { echo "$missing"; false; }</automated>
    <automated>bad=""; for pair in "01:2026-12-02" "03:2026-12-02" "04:2026-12-02" "05:2026-12-02" "01:8.81 percent" "03:10.79 s" "04:4.97 s" "05:1,201" "02:not re-run" "07:not re-run"; do id=${pair%%:*}; s=${pair#*:}; grep -E "^\| NFR-$id \|" docs/nfr.md | grep -qF -- "$s" || bad="$bad NFR-$id:[$s]"; done; d=$(git diff -U0 ad35255 -- docs/nfr.md) || bad="$bad git-diff-failed"; if printf '%s\n' "$d" | grep -qE '^[-+]\| NFR-0[68] '; then bad="$bad NFR-06/08-row-changed"; fi; git diff --quiet ad35255 -- loadtest/nfr.json .planning/REQUIREMENTS.md || bad="$bad nfr.json-or-REQUIREMENTS-changed"; test -z "$bad" || { echo "FAIL:$bad"; false; }</automated>
  </verify>
  <done>docs/nfr.md carries the updated status cells (2026-12-02 figures added, 2026-11-26 figures kept, NFR-06/08 unchanged), the five-run smoke count, the new smoke-history row, the updated "What is verified" bullets and the new `## Sustained re-run (2026-12-02)` section; the four docs-to-code test files pass (162 or more passed, 0 failed); nfr.json and REQUIREMENTS.md are unchanged.</done>
</task>

<task type="auto">
  <name>Task 2: Mirror the re-run in loadtest/README.md with the operational note on the seed admin account, then gate scope and the no-password rule</name>
  <files>loadtest/README.md</files>
  <read_first>loadtest/README.md (whole file, one read), the new `## Sustained re-run (2026-12-02)` section written in Task 1 in docs/nfr.md (read only that section via Grep line numbers plus a ranged Read)</read_first>
  <precondition>loadtest/data/admin.pw exists locally (it is used only by the no-leak check below, which reads it inside Python and prints nothing; never open, print or quote it).</precondition>
  <action>
Edit `loadtest/README.md` with scoped Edit calls only; same tone and numbers as Task 1. Do not touch the Prerequisites, Seed, Run, How to read, Grafana or Recording sections, nor the pinned-image paragraph.

1. Intro paragraph ("**What this is and is not.**"): change "then passed every threshold in three runs (see the dated notes at the end)" to say five runs, and after the 2026-11-26 clause add: `smoke` and `sustained` were run again on 2026-12-02 on a quiet host; `sustained` again crossed its latency, confirm-time, confirm-timeout and dropped-iteration thresholds while its booking failure rate passed, see "Sustained re-run (2026-12-02)". Keep the rest of the paragraph.
2. "Run a profile" table, `smoke` row, last cell: change the count to "passed every threshold in five later runs (dated notes below)".
3. Smoke table under "Smoke results after Phase 3 (2026-11-11)": add one row directly above the "Threshold" row: first cell `2026-12-02 (see "Sustained re-run (2026-12-02)")`, then `28.7 / 141 ms`, then `0.59 / 0.67 s (k6 confirm time)`, then `12.4 ms / n.r.`, then `16 ms / n.r.`, then `quiet host`.
4. Append a new section at the very end of the file (after the "To repeat a run" paragraph), headed exactly `## Sustained re-run (2026-12-02)`. Its body mirrors the Task 1 section in `docs/nfr.md` paragraph for paragraph and figure for figure (intro, Conditions, outcome table, Smoke, Sustained, Compared with 2026-11-26, Saga backlog, Hypothesis (not proven), Not re-run, Status), the same way the two files already mirror the 2026-11-26 section. Two differences:
   - In Conditions, replace the one-sentence pointer about the admin account with a separate bold paragraph "**Operational note: the seed's admin account.**" stating: to run the seed, the password of the throwaway test account `loadtest-admin-b9fa127eb5ac@example.com` was reset directly in `identity_db` (a bcrypt hash made with the application's own hash function); this bypassed the application and its audit trail, so no audit record of the change exists; the new password is stored only in `loadtest/data/admin.pw` (mode 0600, gitignored) and is not reproduced in this file or anywhere else; never do this on a shared or production environment. Do not write any password, hash or partial secret.
   - End the section with one sentence that this run followed the 2026-11-26 repeat notes for the reseed, the quiet host and the shell-variable budgets. Do not claim the signing-key caches were warmed.
   Apply the same backtick rule as Task 1 (no new backticked `*_seconds`, `*_total` or `*_lag` tokens; no table row starting with an `nfr.json` key). Do not write `loadtest/nfr.json`, `.planning/REQUIREMENTS.md` or any code.
  </action>
  <verify>
    <automated>.venv/bin/python -m pytest tests/loadtest/test_nfr_consistency.py tests/docs/test_phase3_docs.py tests/loadtest/test_loadtest_assets.py tests/docs/test_phase21_traceability.py -q</automated>
    <automated>missing=$(for f in docs/nfr.md loadtest/README.md; do for s in "## Sustained re-run (2026-12-02)" "14,796 iterations completed, 203 dropped" "3 of 14,798" "99.98 percent" "810 ms" "1.63 s" "449 ms" "735 ms" "345 ms" "642 ms" "1,444 sampled bookings" "6,400" "25,919" "Hypothesis (not proven)" "three scheduling-worker replicas" "not re-run"; do grep -qF -- "$s" "$f" || echo "MISSING in $f: $s"; done; done; for s in "loadtest-admin-b9fa127eb5ac@example.com" "identity_db" "loadtest/data/admin.pw" "audit trail" "five later runs"; do grep -qF -- "$s" loadtest/README.md || echo "MISSING in README: $s"; done); test -z "$missing" || { echo "$missing"; false; }</automated>
    <automated>.venv/bin/python -c "import pathlib,sys; pw=pathlib.Path('loadtest/data/admin.pw').read_text(encoding='utf-8').strip(); sys.exit(0 if pw and not any(pw in pathlib.Path(p).read_text(encoding='utf-8') for p in ('docs/nfr.md','loadtest/README.md')) else 1)"</automated>
    <automated>bad=""; n=$(git diff --name-only ad35255 -- . ':(exclude).planning') || bad="$bad git-diff-failed"; test "$(printf '%s\n' "$n" | sort | tr '\n' ' ')" = "docs/nfr.md loadtest/README.md " || bad="$bad unexpected-files:[$n]"; git diff --quiet ad35255 -- loadtest/nfr.json .planning/REQUIREMENTS.md || bad="$bad nfr.json-or-REQUIREMENTS-changed"; test -z "$bad" || { echo "FAIL:$bad"; false; }</automated>
  </verify>
  <done>loadtest/README.md carries the updated intro, the five-run smoke count, the new smoke-table row and a `## Sustained re-run (2026-12-02)` section that matches docs/nfr.md figure for figure and adds the operational note on the throwaway admin account; no password appears in either file (Python check exits 0); outside `.planning/`, the only tracked changes are docs/nfr.md and loadtest/README.md; the four docs-to-code test files pass.</done>
</task>

</tasks>

<threat_model>
## Trust Boundaries

| Boundary | Description |
|----------|-------------|
| local secret file -> committed docs | `loadtest/data/admin.pw` (gitignored, mode 0600) holds a live credential for the local stack; the docs are committed and shared with the mentor |
| measured data -> published claims | NFR status text is a graded deliverable; a claim beyond the data misleads the reviewer |

## STRIDE Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation Plan |
|-----------|----------|-----------|----------|-------------|-----------------|
| T-261202-udk-01 | Information disclosure | loadtest/README.md, docs/nfr.md | high | mitigate | The executor never opens or prints `loadtest/data/admin.pw`; Task 2's Python check reads it in-process and fails if its content appears in either file, printing nothing; the account address (a synthetic example.com test account) is the only identifier written |
| T-261202-udk-02 | Repudiation | identity_db password reset outside the app | medium | mitigate | The bypass of the application's audit trail is recorded in loadtest/README.md (Task 2 operational note), so the out-of-band change is documented in the repository even though no audit event exists |
| T-261202-udk-03 | Tampering (integrity of claims) | NFR status column and dated sections | medium | mitigate | Numbers come only from the plan's source_data; the hypothesis is labelled "not proven" and the replica experiment "not run"; grep gates check the exact figures; the 2026-11-26 history is kept and the NFR-06/08 rows are diff-checked as unchanged |
| T-261202-udk-04 | Tampering | docs/nfr.md key/value table vs loadtest/nfr.json | low | mitigate | The table is not edited; no new row starts with an nfr.json key; tests/loadtest/test_nfr_consistency.py runs in both tasks; `git diff --quiet` on nfr.json and REQUIREMENTS.md |
| T-261202-udk-SC | Tampering | npm/pip/cargo installs | high | accept | No package is installed by this plan (docs-only); nothing to audit |
</threat_model>

<verification>
- `.venv/bin/python -m pytest tests/loadtest/test_nfr_consistency.py tests/docs/test_phase3_docs.py tests/loadtest/test_loadtest_assets.py tests/docs/test_phase21_traceability.py -q` passes (baseline before the edit: 162 passed).
- Both files contain `## Sustained re-run (2026-12-02)` with the same figures; the NFR-01/03/04/05 status cells carry both dates; NFR-02 and NFR-07 say "not re-run"; NFR-06/08 rows unchanged.
- No password in either file (Python check); outside `.planning/`, only docs/nfr.md and loadtest/README.md changed; loadtest/nfr.json and .planning/REQUIREMENTS.md unchanged.
</verification>

<success_criteria>
- A reader of docs/nfr.md sees, in one place, that the 2026-12-02 quiet-host re-run improved intake and latency by about an order of magnitude, that NFR-01, NFR-03, NFR-04 and NFR-05 are still not met, why NFR-01 is not met despite a passing accept share (203 dropped iterations), that saga completion is the remaining limit, and that the single-worker explanation is an untested hypothesis with a named experiment that has not been run.
- An operator reading loadtest/README.md sees the same result plus the out-of-band password reset of the throwaway admin account and where its password lives, without the password itself.
- All docs-to-code tests pass; no number appears that is not in source_data (except the three prescribed p95 ratios).
</success_criteria>

<output>
Create `.planning/quick/261202-udk-record-2026-12-02-sustained-re-run-resul/261202-udk-SUMMARY.md` when done
</output>
