# Knowledge service runbook: re-embed after a model change, and roll back

This runbook covers the Part B knowledge service on the local Compose stack with synthetic data. Every command,
flag, setting, Compose build argument and script it names exists in the repository, and
`tests/docs/test_knowledge_runbook.py` fails when one of them stops existing.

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

- Take a logical backup to a directory outside the repository: `scripts/pg_backup.sh --logical DIR`. The script refuses a
  destination inside the repository, and the files hold the full dataset.
- Never run `docker compose down -v`: it deletes the named volume that holds every database. Never switch the Postgres
  image to the bookworm tag; the stack pins the trixie tag.
- Expect search quality to be degraded while the run is in progress (see the mixed-vector window below).

### Steps

1. Edit the four build arguments and `KNOWLEDGE_EMBEDDING_MODEL` as above.
2. Rebuild the embedder image: `docker compose -f infra/docker-compose.yml build embedder`.
3. Recreate the services that read the changed values:
   `docker compose -f infra/docker-compose.yml up -d embedder knowledge knowledge-worker`.
4. Start one full run inside the `knowledge-worker` container, as the README documents:
   `docker compose -f infra/docker-compose.yml exec knowledge-worker python -m services.knowledge.ingest_cli`.
   With no flag it ingests the whole corpus and the catalog. It waits for the run and prints one JSON object (ids,
   statuses and counts only); read the exit code too: 0 completed, 1 the run failed, 3 a run is already in progress,
   4 Temporal unreachable.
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
