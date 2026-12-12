"""Fixtures of the live relevance evaluation (Phase 6, 06-08).

`live_eval_store` builds the clean eval schema from the live knowledge_db and drops it afterwards.
When the live store lacks the Phase 5 corpus the fixture FAILS with the ingest instruction: a
quality gate that skips when its data is missing is no gate (RET-04, never skip).
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio

from services.knowledge.config import settings
from services.knowledge.corpus.manifest import load_manifest
from services.knowledge.evaluation.store import EvalStore, EvalStoreUnavailable, eval_store
from services.knowledge.golden import GoldenSet, load_golden


@pytest.fixture(scope="session")
def golden_set() -> GoldenSet:
    return load_golden()


@pytest_asyncio.fixture
async def live_eval_store() -> AsyncIterator[EvalStore]:
    manifest = load_manifest(settings.corpus_root)
    try:
        async with eval_store(
            settings.database_url, manifest=manifest, expected_model=settings.embedding_model
        ) as store:
            yield store
    except EvalStoreUnavailable as exc:
        pytest.fail(str(exc), pytrace=False)
