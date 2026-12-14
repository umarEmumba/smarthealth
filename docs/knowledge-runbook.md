# Knowledge service runbook: re-embed after a model change, and roll back

This runbook covers the Part B knowledge service on the local Compose stack with synthetic data. Every command,
flag, setting, Compose build argument, script and Schedule id it names exists in the repository, and
`tests/docs/test_knowledge_runbook.py` fails when one of them stops existing.

## Purpose

To say how to re-embed the knowledge index after the embedding model changes, and how to roll back, on this
synthetic-data local stack, using only commands that exist. It also says plainly what cannot be rolled back and which
parts were never rehearsed, so a reader can judge ROADMAP Phase 9 criterion 2 against what the code does.

## Objectives

- Re-embed the corpus and the catalog after a model change without losing the previous visible generation when a run
  fails or is killed.
- Know exactly what can be rolled back, by which steps, and what cannot be rolled back at all.
- Never destroy data: every step that could is guarded by a backup, a dry run or the word "never".

## Scope

Technical scope: the four Part B services `knowledge`, `knowledge-worker`, `knowledge-consumer` and `embedder`, and the
database `knowledge_db`. The services share one Postgres server with the Part A databases.

Organisational scope, as Emumba's document structure asks: HR, Admin, Finance, and IT & Cyber Security. Only IT & Cyber
Security has steps in this procedure; HR, Admin and Finance have none. This is a draft engineering runbook for a
mentor-reviewed assignment, not an approved Emumba SOP, and it claims no control. Whether any part of it fits Emumba's
ISMS is for the control owner to decide.

## Re-embed after a model change

### What changes together

A model change is more than one edit. Change all of these together, or the stack disagrees with itself:

1. The four embedder build arguments under `services.embedder.build.args` in `infra/docker-compose.yml`:
   `MODEL_NAME`, `MODEL_REPO`, `MODEL_REVISION` and `MODEL_FILES`. The embedder image bakes the model at build time at a
   pinned revision and never contacts the model hub at run time. The Dockerfile and `services/embedder/config.py`
   still carry a different default model (bge-small) from before the switch to the shipped one; the Compose build
   arguments are what the running stack uses.
2. `KNOWLEDGE_EMBEDDING_MODEL` on `knowledge-worker` and also on `knowledge`. Compose sets it only on the worker today;
   the API falls back to the code default. This matters because the search path builds its embedder client with
   `build_search_embedder_client`, which passes that value as `expected_model`, and the client rejects a reply from any
   other model, so a mismatch fails every search. The `knowledge-consumer` never calls the embedder, so it needs no change.
3. The model must be an entry of `SUPPORTED_MODELS` in `libs/embedding.py` with dimension 384 (see the dimension
   section below). A model outside that table is rejected.
4. `data/golden/relevance_bar.json` pins the model and its revision, and `tests/knowledge/relevance/test_bar_pins.py`
   fails until the pins are updated and the abstain threshold is re-calibrated, on purpose, on the new model. The
   calibrated `KNOWLEDGE_ABSTAIN_THRESHOLD` is a property of the model it was fitted on.

### Before you start

- Take a logical backup to a directory outside the repository with `scripts/pg_backup.sh --logical DIR`. The script refuses a destination inside the repository, because the files hold the full dataset.
- Never run `docker compose down -v`: it deletes the named volume that holds every database.
- Never switch the Postgres image to the bookworm tag; the stack pins the trixie tag.
- Expect search quality to be degraded while the run is in progress (see the mixed-vector window below).

### Steps

1. Edit the four build arguments and `KNOWLEDGE_EMBEDDING_MODEL` as above.
2. Rebuild the embedder image: `docker compose -f infra/docker-compose.yml build embedder`.
3. Recreate the services that read the changed values:
   `docker compose -f infra/docker-compose.yml up -d embedder knowledge knowledge-worker`.
4. Start one full run inside the `knowledge-worker` container, as the README documents:
   `docker compose -f infra/docker-compose.yml exec knowledge-worker python -m services.knowledge.ingest_cli`.
   With no flag it ingests the whole corpus and the catalog. It waits for the run and prints one JSON object (ids,
   statuses and counts only); read the exit code too (see Other operations).
5. A narrower run such as `python -m services.knowledge.ingest_cli --document ID` is not enough after a model change:
   a document that is not named keeps its old-model vectors.
6. When the run reports completed, run a search through the gateway as a staff user and the real-model relevance gate
   named in the README, and compare against the pins you updated.

### Why every chunk is re-embedded

The model is one of the fields of every chunk content hash (`content_hash` in `services/knowledge/chunking/chunker.py`)
and of every document hash (`_document_hash` in `services/knowledge/activities/ingest.py`). `diff_chunks` treats a key
whose hash differs as new or changed, so after a model change no chunk is carried over and the next run embeds
everything. `tests/knowledge/chunking/test_model_change_hash.py` proves this for both supported models, with and
without a clinic and a page. It is a test of the two pure hash functions, not of a live re-embed.

### The mixed-vector window

Generations activate one source at a time. While a re-embed runs, some sources hold new-model vectors and others still
hold old-model vectors, and a query embedded with the new model is compared against both. Search quality is degraded
until the run finishes. Search does not filter by `chunks.model`, so nothing keeps the two apart.

Duration: the live index held 38,361 chunks when measured, and the measured embed rate was 55.1 chunks per embed-second
(KNFR-03 in `docs/knowledge-nfr.md`), so a full re-embed would take about 696 s, a derived estimate and not measured.
No full model-change re-embed has been run on the live stack.

### The vector dimension is a one-way door

The `chunks.embedding` column is `vector(384)`, with the `ck_chunks_dimension` check constraint and an HNSW index on that
column. A model of another dimension needs a migration and an index rebuild. No procedure and no test exists for that,
so it is unverified and this runbook does not give one.

## Roll back

This section describes rollback as it exists today (OD-9-1, an owner decision of 2026-12-14: document what exists,
build no tool, run no rehearsal). There are three different cases.

### A failed or killed run rolls back by itself

Activation flips a source's generation in one transaction, so a run that fails or is killed before the flip leaves the
previous generation exactly as it was and still visible. `tests/knowledge/ingest/test_kill_recovery.py` kills the worker at three
crash points and checks that the active chunk set is unchanged. Nothing needs to be done except to run the ingestion again once the cause is fixed.

### After a successful activation: revert and re-ingest

If the new model turns out to be worse after the run completed, the rollback is to revert the four build arguments and
`KNOWLEDGE_EMBEDDING_MODEL` (and the relevance pins), rebuild the embedder, recreate the services as in the steps above,
and re-ingest. This is a second full re-embed, because every hash changes back. It builds a new generation with the
previous model's content; it does not bring back the old generation.

### What is retained and what is not

| Source kind | Retired generations kept |
|---|---|
| document | 1 |
| catalog | 0 |

The table is `RETIRED_KEEP` in `services/knowledge/repository/generations.py`; a test compares them. Documents keep one retired
generation, but no tool re-activates a retired generation, so that copy cannot be put back by any command in this
repository. Catalog sources keep none, so their rollback is a re-sync: `python -m services.knowledge.ingest_cli --catalog-only`
(or one run of the full Schedule) rebuilds the catalog from the owners' exports.

`python -m services.knowledge.maintenance restore-purged-catalog` applies only to the pre-rollout archive written in
plan 07-07 (written by `archive-retired-catalog`, which deletes nothing), and it is a dry run by default. Its restore was only
ever checked by dry run and never applied. It does not help with a model change.

The last resort is restoring `knowledge_db` from the logical backup taken before the change. That is unverified for a
`knowledge_db`-only restore: only the full-server image-swap rollback was exercised in Phase 4, with `scripts/pg_restore_volume.sh`,
which is a dry run by default and restores a cold tarball of the whole volume, a different thing.

## Other operations

- `python -m services.knowledge.ingest_cli --catalog-only` runs the same catalog round that the Schedules run. Exit codes
  as its module docstring defines them: 0 completed, 1 the run failed, 2 bad arguments, 3 a run is already in
  progress (a second start while one runs fails), 4 Temporal unreachable.
- The worker registers two Temporal Schedules at start, `knowledge-catalog-sync-drain` (every 30 s) and
  `knowledge-catalog-sync-full` (every 900 s). A worker restart never changes an existing Schedule, so a changed
  interval does not reach it. Delete the Schedule with the Temporal CLI (check the flags of your CLI version, as
  `services/knowledge/schedules.py` says) and restart the worker; the next start recreates it from the settings.
- `KNOWLEDGE_SEARCH_MODE` is `ann` by default; `exact` switches the whole service to an exact scan, as the recall
  fallback (decision record, section 3). It trades latency for recall and is a setting, not a rollback.
- Dead-lettered index events are replayed with `scripts/replay_dlq.py --group knowledge-index`, which is a dry run unless told otherwise.
- Never add `--apply` to a `scripts/replay_dlq.py` run unless `--event-id` or `--error-type` narrows the replay.
- `purge-retired-catalog` deletes only after an `--archive` is written; the default is a dry run. The purge was skipped in Phase 7 because there was nothing left to purge.

## Known deviation from ROADMAP Phase 9 criterion 2

ROADMAP Phase 9 criterion 2 says, in its second sentence: "Following the runbook re-embeds the corpus after a model
change and rolls back to the previous generation."

Per OD-9-1 (owner decision, 2026-12-14), the criterion's "rolls back to the previous generation" is met only in two
forms: (a) the automatic rollback of a failed or killed run, where the previous generation stays visible; and (b) after
a successful activation, the documented revert of the four build arguments and `KNOWLEDGE_EMBEDDING_MODEL` followed by a
full re-ingest, which builds a new generation with the previous model's content rather than re-activating the old one.

No tool re-activates the retained retired document generation, and catalog sources keep none. The procedure was not
rehearsed on the live stack. This is recorded as a known deviation for the owner to accept or reject at the phase
review; the ROADMAP text is unchanged.

## Evidence and limits

- Not rehearsed on the live stack (OD-9-1). A live re-embed rewrites the live index and degrades search for about the run time.
- No full model-change re-embed has been run live, as far as the Phase 4 to Phase 8 records show.
- Backed by tests: the model change changes every hash (`tests/knowledge/chunking/test_model_change_hash.py`), a killed
  run leaves the previous generation (`tests/knowledge/ingest/test_kill_recovery.py`), and every name in this runbook
  exists (`tests/docs/test_knowledge_runbook.py`).
- Not backed by any test: a `knowledge_db`-only restore, a model of another dimension, and any procedure that re-activates
  a retired generation, because none exists.
