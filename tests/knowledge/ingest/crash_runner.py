"""Subprocess entry for the kill test (05-09, ING-05).

    python -m tests.knowledge.ingest.crash_runner --schema S --document D --corpus-root R

Runs the activity bodies of one document in the order `IngestDocumentWorkflow` uses them
(prepare, stage, embed loop, activate) directly against the test schema S, with the in-process
fake embedder, and prints one `RESULT {json}` line. With `KNOWLEDGE_TEST_CRASH_AT` set to a crash point
the activity code calls `os._exit(137)` and the process dies without cleanup, which models a
killed worker. The runner never sets the variable; the test passes it in the environment.

Embedding uses a small batch (default 8) so the first batch leaves rows pending and the
`after_embed_batch_1` point really is mid-embedding.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from services.knowledge.activities.ingest import IngestActivities, build_parse_pool
from services.knowledge.chunking import load_token_counter
from services.knowledge.config import settings
from services.knowledge.workflows.contracts import (
    EMBED_BATCHES_PER_CALL,
    ActivateInput,
    DocumentRef,
    EmbedInput,
    StageDocumentInput,
    StatusInput,
)
from tests.knowledge.ingest.conftest import MODEL, FakeCatalog, FakeEmbedder

DEFAULT_BATCH_SIZE = 8
RESULT_PREFIX = "RESULT "  # the structured log lines share stdout; the outcome line carries this prefix


async def run_document(schema: str, document_id: str, corpus_root: Path, batch_size: int) -> dict[str, object]:
    engine = create_async_engine(
        settings.database_url,
        poolclass=NullPool,
        hide_parameters=True,
        connect_args={"server_settings": {"search_path": f"{schema},public"}},
    )
    pool = build_parse_pool(1)
    try:
        activities = IngestActivities(
            async_sessionmaker(bind=engine, expire_on_commit=False),
            FakeEmbedder().client(),
            FakeCatalog.seeded(),
            load_token_counter(),
            corpus_root,
            pool,
            MODEL,
            embed_batch_size=batch_size,
        )
        ref = DocumentRef(document_id)
        prepared = await activities.prepare_document(ref)
        if prepared.status == "unchanged":
            await activities.record_status(StatusInput("document", document_id, "unchanged", None, None))
            return {"status": "unchanged"}
        staged = await activities.stage_document(StageDocumentInput(ref, prepared.document_hash))
        if staged.generation_id is None:
            await activities.record_status(
                StatusInput("document", document_id, "unchanged", None, prepared.document_hash)
            )
            return {"status": "unchanged", "total": staged.total}
        while True:
            embedded = await activities.embed_chunks(EmbedInput(staged.generation_id, EMBED_BATCHES_PER_CALL))
            if embedded.remaining == 0:
                break
        activated = await activities.activate_generation(
            ActivateInput(staged.generation_id, "document", document_id, None, prepared.document_hash)
        )
        return {
            "status": activated.status,
            "total": staged.total,
            "to_embed": staged.to_embed,
            "carried": activated.carried,
            "removed": activated.removed,
        }
    finally:
        pool.shutdown(wait=True)
        await engine.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="crash_runner")
    parser.add_argument("--schema", required=True)
    parser.add_argument("--document", required=True)
    parser.add_argument("--corpus-root", required=True, type=Path)
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    args = parser.parse_args(argv)
    outcome = asyncio.run(run_document(args.schema, args.document, args.corpus_root, args.batch_size))
    sys.stdout.write(RESULT_PREFIX + json.dumps(outcome, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
