---
phase: 07-index-freshness
plan: 07
subsystem: knowledge-service / live Compose rollout
tags: [compose, rollout, backup, archive, kafka, temporal-schedules, freshness, memory, d-08]
requires:
  - phase: 07-index-freshness
    provides: "07-03 archive-retired-catalog and restore-purged-catalog and the keep-0 retention rule; 07-06 Schedules, worker wiring and the knowledge-consumer Compose service"
provides:
  - "Phase 7 running on the live Compose stack: knowledge_db at knowledge_0003, DLQ topic smarthealth.dlq.knowledge-index (3 partitions), Schedules knowledge-catalog-sync-drain and knowledge-catalog-sync-full, knowledge-consumer healthy"
  - "scripts/emit_provider_schedule_changed.py: host-side producer of one ProviderScheduleChanged Avro event (ids only)"
  - "Logical backup and pre-roll archive outside the repository, recorded by path and digest in 07-ROLLOUT.json"
  - "Live memory evidence under the Phase 4 D-08 rule (07-D08.json, 07-DOCKER-STATS-BEFORE/AFTER.json, 07-ROUNDS.json)"
affects: [07-08, 07-09, 08]

actuals:
  tokens: 9000
  tasks: 2
  commits: 3

plan_head_before: 724e632884f2e7dd88b2ccd650b1817d0845792c
plan_head_after: 4e3268f1ff57bbe610c70458618f3b898f5f3d04

tech-stack:
  added: []
  patterns:
    - "Rollout order for a migrating image: backup, archive, D-08 projection, DLQ topic, build one image at a time, API (migration), worker (Schedules), consumer"
    - "Live tracer through a host-side producer when the CDC relay is down"

key-files:
  created:
    - scripts/emit_provider_schedule_changed.py
    - tests/events/test_emit_provider_schedule_changed.py
    - .planning/phases/07-index-freshness/07-ROLLOUT.json
    - .planning/phases/07-index-freshness/07-D08.json
    - .planning/phases/07-index-freshness/07-DOCKER-STATS-BEFORE.json
    - .planning/phases/07-index-freshness/07-DOCKER-STATS-AFTER.json
    - .planning/phases/07-index-freshness/07-ROUNDS.json
  modified: []

key-decisions:
  - "No Compose change: measured consumer idle 86.8 MiB of 192 MiB (45.2 percent, threshold 75) and worker peak 234.2 MiB of 384 MiB (61 percent, threshold 90), so no mem_limit moved"
  - "Containers rolled with --no-deps so no unrelated service was recreated"

requirements-completed: [FRESH-01, FRESH-02]

coverage:
  - id: D1
    description: "Backup and pre-roll archive exist outside the repository before the first container change; the archive restores in dry run (archive_ok true, 3 generations) before and after the roll; 07-ROLLOUT.json records paths, digest, counts and heads only"
    requirement: "FRESH-01"
    verification:
      - kind: other
        ref: "07-ROLLOUT.json assertion command from the plan (head_before knowledge_0002, head_after knowledge_0003, restore dry run archive_ok true, generations 3): ok"
        status: pass
    human_judgment: false
  - id: D2
    description: "Live stack runs Phase 7: knowledge_0003, DLQ topic with 3 partitions, both Schedules described, knowledge-consumer healthy"
    requirement: "FRESH-01"
    verification:
      - kind: other
        ref: "psql alembic_version, kafka-topics --describe, Temporal describe on both Schedules, docker compose ps knowledge-consumer"
        status: pass
    human_judgment: false
  - id: D3
    description: "One produced ProviderScheduleChanged event is claimed (one processed_events row), marks one dirty_sources row, and a drain round clears it 59 s after the produce, inside the 120 s promise"
    requirement: "FRESH-02"
    verification:
      - kind: other
        ref: "live tracer, 07-ROUNDS.json tracer block; drain run knowledge-catalog-sync-drain-run-2026-12-13T17:53:30Z outcome ok"
        status: pass
    human_judgment: false
  - id: D4
    description: "Three consecutive full rounds ok, worker peak below limit, no OOM kill, restart count unchanged; consumer idle memory measured"
    requirement: "FRESH-01"
    verification:
      - kind: other
        ref: "07-ROUNDS.json assertion command from the plan: ok; tests/knowledge/test_compose_knowledge.py and test_compose_connection_budget: 40 passed"
        status: pass
    human_judgment: false
  - id: D5
    description: "The Provider-API-to-index path (Provider outbox, Debezium, Kafka) works on this stack"
    requirement: "FRESH-02"
    verification: []
    human_judgment: true
    rationale: "Debezium is down on this stack (OD-7-3); the event was produced directly, so the outbox-to-Kafka leg is unverified. Repair is a Phase 3 carry-over needing the owner"

duration: about 25 min of rollout and measurement (2026-12-13T17:46Z to 17:58Z by container clocks)
completed: 2026-12-13
status: complete
---

# Phase 7 Plan 07: Live rollout and event-path proof Summary

**Phase 7 now runs on the live Compose stack (knowledge_db at knowledge_0003, DLQ topic, two Schedules, knowledge-consumer healthy): one directly produced `provider.schedule_changed` event was claimed, marked and cleared by a drain round 59 s after the produce (promise 120 s), and three full rounds peaked at 234 MiB of the worker's 384 MiB with no OOM kill and no restart.**

## What this proves and what it does not (OD-7-3)

The event was **produced directly** to `smarthealth.provider.events` with `scripts/emit_provider_schedule_changed.py`. Debezium is down on this stack (all four tasks FAILED, slots lost, a Phase 3 carry-over), so **the Provider-outbox-to-Kafka leg is unverified**. This is not a Provider-API-to-index proof. It proves consumer, marker, drain Schedule, round and clear.

## Task 1 (tracer): roll Phase 7 and carry one event to a cleared marker

Commits `8c47f5b` (emit script and test), `422b791` (rollout and D-08 records).

- **Emit script:** `build_record` and `produce` per the Artifacts table, CLI with `--provider-id`, `--event-id`, `--change-type`, `--template-id`; strict serializer from `libs.events.registry`; keyed by provider id. Test: 3 passed (record validates against the Avro schema, aggregate_id equals provider_id, no field outside the schema, fresh ids unless given). Deviation note below on the registry flag.
- **head_before:** asserted `knowledge_0002` twice (before the backup and again immediately before `up -d knowledge`). Not a stop.
- **Logical backup (outside the repository):** directory `/Users/emumba/smarthealth-backups/phase7-07-07-20261213T174851Z`, checksum file `SHA256SUMS` in it, 12 databases plus globals dumped, files mode 0600 in a 0700 directory (pg_backup.sh exit 0). `git rev-parse` on the parent directory fails ("not a git repository"), so both artifacts lie outside any repository.
- **Pre-roll archive (before any container change):** `/Users/emumba/smarthealth-backups/phase7-07-07-pre-roll-archive.jsonl.gz`, SHA-256 `417f2fbaae6c4ee566dd8aec6a75776ffc7c704e25285b1217fe9152f1602478`, 3 generations, 31,822 chunks, 65,182,433 bytes, mode 0600. The counts equal the 07-03 BEFORE record, which confirms nothing had been pruned yet. `restore-purged-catalog --archive <path>` dry run: exit 0, `archive_ok true`, generations 3, already_present 3 (before the roll). After the roll the same dry run again reports archive_ok true and generations 3, now restorable. Contents are not reproduced here.
- **D-08:** capture `07-DOCKER-STATS-BEFORE.json` (30 containers, 76.45 percent of the 8,217,665,536-byte VM); projection with knowledge-consumer = 201,326,592 bytes: **78.9 percent, outcome separate-container** (bands 83.0/87.0), recorded in `07-D08.json` before the container started.
- **Roll:** `up --no-deps kafka-init` (exit 0, created `smarthealth.dlq.knowledge-index`, PartitionCount 3, replication 1, retention.ms -1); builds one at a time (knowledge, knowledge-worker, knowledge-consumer; network available, so no overlay refresh was needed); `up -d --no-deps knowledge` gave **knowledge_0003** (head_after recorded); `up -d --no-deps knowledge-worker` logged `schedule.registered` for both Schedules (`created: 2`) and both describe (drain every 30 s, full every 900 s, not paused); `up -d --no-deps knowledge-consumer` reached healthy.
- **Tracer:** provider `000221a1-c514-4f21-9dc3-44724d4446dd` (first active `providers` catalog document id), event `5d3d9295-d2c3-4728-9a3c-9ffdf434980b`, delivered to partition 2 offset 114. Polled every 2 s: one `processed_events` row (event, `knowledge-index`) and one `dirty_sources` row (event_count 1) visible at the first poll (1 s), row gone at **59 s** after the produce (promise 120 s; the clock includes about 1 s of script start-up). The drain run `knowledge-catalog-sync-drain-run-2026-12-13T17:53:30Z` COMPLETED, outcome `ok`, cleared 1, embedded 1,649 chunks, 33.8 s; the preceding two drain ticks were `idle`. `dirty_sources` is empty afterwards.

## Task 2: memory over three full rounds and consumer idle

Commit `4e3268f`.

| Round | Run id | Outcome | Duration | Worker peak (docker stats, 1 s samples) | Limit |
|-------|--------|---------|----------|------------------------------------------|-------|
| 1 | 01a2708b-152b-7801-aab1-e2e1d3e141f9 | ok | 11.6 s | 233.9 MiB | 384 MiB |
| 2 | 01a2708b-562e-749a-ac01-e6b11a70e3fb | ok | 10.6 s | 234.2 MiB | 384 MiB |
| 3 | 01a2708b-8dfd-7be6-b29c-e6d6d6e65836 | ok | 11.1 s | 231.8 MiB | 384 MiB |

- OOMKilled false after every round; worker RestartCount 0 before and after (the container was freshly recreated by the roll, so the count baseline is the new container). Consumer OOMKilled false, restarts 0.
- **Heaviest round, for honesty:** the three triggered full rounds found no changed content (embedded 0), so they are light. The heaviest round the new worker ran is the tracer drain round (1,649 chunks embedded); the cgroup `memory.peak` since container start, which covers it and the three rounds, is **249.0 MiB** (261,136,384 bytes), 64.8 percent of 384 MiB. For comparison, 05-08 measured 326.8 MiB for the first large ingest (a different workload). A4 (rounds fit in 384 MiB) is supported for this data; a round that embeds a larger changed set was not measured here.
- **Consumer idle (A7):** 86.8 MiB of 192 MiB (45.2 percent); the post-roll capture shows 91.0 MB bytes-counted by the snapshot script. Below the 75 percent action threshold; cgroup peak 95.3 MiB.
- Post-roll capture: 31 containers, **80.14 percent of the VM** (below the 83.0 percent separate-container ceiling; the projected figure was 78.9 percent, the difference is other containers' use moving between captures).
- **No mem_limit or memswap_limit changed.** `tests/knowledge/test_compose_knowledge.py` and `test_compose_connection_budget`: 40 passed (budget 260 of 297).

## Deviations from Plan

None of Rules 1 to 4 were triggered. Notes:

- The plan's emit CLI takes `--bootstrap` and `--registry`; `produce` sets `shared_settings.schema_registry_url` to the given registry before building the strict serializer (the serializer cache is keyed by that URL), so the flag actually takes effect. Added `--bootstrap` and `--registry` flags exactly as the plan states.
- `scripts/pg_backup.sh` is not executable in the checkout (zsh "permission denied"); it was run as `bash scripts/pg_backup.sh --logical DIR`. No file mode changed.
- Containers were rolled with `--no-deps` so no unrelated service was recreated; the plan's `up -d <svc>` otherwise.
- Measurement and tracer polling used throw-away helper scripts in `/tmp` (not in the repository).

## Live interactions (every one)

- **Postgres (docker exec psql):** read `alembic_version` (x4), counts of `dirty_sources`, `processed_events`, `generations` and `chunks`; `pg_dump`/`pg_dumpall` through pg_backup.sh (read-only on the data). The migration `knowledge_0002 to knowledge_0003` ran through the knowledge image start command (`up -d knowledge`).
- **Archive and restore dry runs** against knowledge_db (read-only).
- **Kafka:** `up kafka-init` created one topic (`smarthealth.dlq.knowledge-index`); one Avro event produced to `smarthealth.provider.events` (partition 2, offset 114); topic list and describe (read).
- **Schema Registry:** subject list read; the strict serializer only reads ids.
- **Temporal (localhost:7233):** the worker created two Schedules; I described them and listed `CatalogSyncWorkflow` runs; the measurement script called `trigger()` on `knowledge-catalog-sync-full` three times.
- **Docker:** built three images; recreated `smarthealth-knowledge-1`, `smarthealth-knowledge-worker-1`, started `smarthealth-knowledge-consumer-1`; `docker stats`, `docker inspect`, cgroup counters read.
- **Not touched:** purge-retired-catalog (07-08), Debezium, any other service, any source file outside the plan.

## Findings the owner and 07-08 need

1. **The first change-bearing activation pruned every retired catalog generation.** The tracer's drain round re-ingested all three catalog sources (content had changed since the last ingest) and each activation logged `pruned: 2`. Live counts now: catalog active 1 generation each (clinics 14,693, departments 10,066, providers 10,157 chunks), catalog **retired 0** (was 3 generations, 31,822 chunks), document sources unchanged (13 active, 13 retired). This is the approved OD-7-1 effect; the pre-roll archive holds the pre-rollout generations and is restorable. **Consequence for 07-08:** `purge-retired-catalog` would now find nothing to purge, and the HNSW AFTER measurement can be taken without it. The owner's separate go/no-go for 07-08 should be reconsidered with this fact.
2. **A full drain activated and pruned within the first minute of the rollout**, not only after the event: the drain round that cleared the tracer marker re-ingested every catalog source because the live Provider/Organization data had changed since the last ingest, so "one provider marked" produced a whole-catalog activation (1,649 chunks embedded). That is the 07-02 design (a round is an ingest-corpus child), worth knowing for RET-06 timing.
3. **Stage failures (observation, not fixed):** the catalog stage log reports 592 clinic, 492 department and 607 provider entities failing to render (`*_failed`; stored entities are 14,693 / 10,066 / 10,157 of 15,285 / 10,558 / 10,764 active). I did not investigate the cause; it is outside this plan and may be pre-existing (05-08 did not record it in the places I read).
4. **Jaeger is not running** on the stack, so the knowledge containers log OTLP export errors to `jaeger:4317` (pre-existing, noise only).
5. **The first full tick** on the 15-minute grid is at :00/:15/:30/:45 UTC; none collided with the three triggered rounds.

## Known Stubs

None.

## Threat Flags

None beyond the register. T-07-27 (D-08 projection, three-round peak, OOMKilled check) and T-07-28 (backup and archive outside the repository, 0600, paths and digests only) are covered. T-07-29: head_before asserted, backup and archive precede the roll. T-07-26: the emit script is dev-only, not in any image, and carries ids only.

## Compliance note

The pre-roll archive holds catalog record text and vectors (clinic, department and provider records, no patient data) and the backup holds the full dataset plus role hashes. Both sit under `/Users/emumba/smarthealth-backups/` (0600). Retention and access for that directory are for the control owner to decide; this summary does not assert any control is in place.

## Next Phase Readiness

07-08 is gated on the owner's separate go/no-go and should be reviewed against finding 1. The live system is ready for 07-09's end-to-end assertion (event path 115 s bound, scheduled path 960 s bound; the measured tracer was 59 s from a single sample).

## Self-Check: PASSED

Created files exist (emit script, test, five phase records); commits `8c47f5b`, `422b791`, `4e3268f` exist in `git log`.
