"""Regression for 06-REVIEW CR-01: the ANN-vs-exact diagnostic must really run the ANN statement.

`scoped_search(mode="exact")` disables index scans with a transaction-local `set_config` that
lasts until the transaction ends. The runner used to run the exact search and then the "ann"
search in the SAME transaction, so the "ann" statement was an exact scan too and the overlap was
1.0 whatever the index recall. These tests spy on the runner's ann calls and check the planner
state and the plan the ann statement actually runs under, in both the scored run and the live
diagnostic. Integration tests against the live `knowledge_db` (read-only on `public`).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest
from sqlalchemy import Boolean, Integer, Text, bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID

from services.knowledge.config import settings
from services.knowledge.evaluation import runner
from services.knowledge.evaluation.bar import BAR_PATH, load_relevance_bar
from services.knowledge.evaluation.runner import HashEmbedder, run_evaluation
from services.knowledge.evaluation.store import EvalStore, replace_embeddings
from services.knowledge.search.repository import search_params, search_statement

BAR = load_relevance_bar()
BAR_SHA = hashlib.sha256(BAR_PATH.read_bytes()).hexdigest()
HNSW_INDEX = "ix_chunks_embedding_hnsw"


def _index_names(node: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(node, dict):
        name = node.get("Index Name")
        if isinstance(name, str):
            found.add(name)
        for value in node.values():
            found |= _index_names(value)
    elif isinstance(node, list):
        for value in node:
            found |= _index_names(value)
    return found


async def _setting(session: Any, name: str) -> str:
    return (await session.execute(text("SELECT current_setting(:name)"), {"name": name})).scalar_one()


async def _plan_indexes(session: Any, scope: Any, vector: Any, k: int) -> set[str]:
    statement = search_statement()
    explain = text("EXPLAIN (FORMAT JSON) " + statement.text).bindparams(
        bindparam("q", type_=Text),
        bindparam("audiences", type_=ARRAY(Text)),
        bindparam("clinic_all", type_=Boolean),
        bindparam("clinic_id", type_=PG_UUID(as_uuid=True)),
        bindparam("k", type_=Integer),
    )
    raw = (await session.execute(explain, search_params(scope, vector, k))).scalar_one()
    return _index_names(json.loads(raw) if isinstance(raw, str) else raw)


@pytest.fixture
def spy(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[Any]]:
    """Record the planner state and plan of every `scoped_search` call the runner makes."""
    seen: dict[str, list[Any]] = {"exact": [], "ann": []}
    real = runner.scoped_search

    async def spying(session: Any, scope: Any, vector: Any, k: int, **kwargs: Any) -> Any:
        mode = kwargs["mode"]
        if mode == "exact":
            # The exact statement sets its own settings first; record the call only.
            result = await real(session, scope, vector, k, **kwargs)
            seen["exact"].append(None)
            return result
        record = {
            "enable_indexscan": await _setting(session, "enable_indexscan"),
            "enable_bitmapscan": await _setting(session, "enable_bitmapscan"),
            "allow_fallback": kwargs.get("allow_fallback"),
        }
        record["plan_indexes"] = await _plan_indexes(session, scope, vector, k)
        seen["ann"].append(record)
        return await real(session, scope, vector, k, **kwargs)

    monkeypatch.setattr(runner, "scoped_search", spying)
    return seen


def _assert_ann_legs_use_the_hnsw_index(calls: list[dict[str, Any]], expected: int) -> None:
    assert len(calls) == expected
    for record in calls:
        assert record["allow_fallback"] is False
        assert record["enable_indexscan"] == "on", record
        assert record["enable_bitmapscan"] == "on", record
        assert HNSW_INDEX in record["plan_indexes"], record


async def test_ann_leg_runs_with_index_scans_on_and_uses_the_hnsw_index(
    live_eval_store: EvalStore, golden_set: Any, spy: dict[str, list[Any]]
) -> None:
    control = HashEmbedder()
    await replace_embeddings(live_eval_store, control.vector)
    await run_evaluation(
        live_eval_store,
        golden_set,
        control,
        bar=BAR,
        bar_sha256=BAR_SHA,
        embedder_name="hash",
        ef_search=settings.hnsw_ef_search,
    )
    queries = len(golden_set.queries)
    # positive control: the exact leg ran for every query too, so a vacuous spy cannot pass
    assert len(spy["exact"]) == queries
    _assert_ann_legs_use_the_hnsw_index(spy["ann"], queries)


async def test_live_diagnostic_ann_leg_runs_with_index_scans_on(
    live_eval_store: EvalStore, golden_set: Any, spy: dict[str, list[Any]]
) -> None:
    control = HashEmbedder()
    await replace_embeddings(live_eval_store, control.vector)
    report = await run_evaluation(
        live_eval_store,
        golden_set,
        control,
        bar=BAR,
        bar_sha256=BAR_SHA,
        embedder_name="hash",
        ef_search=settings.hnsw_ef_search,
        live_session_factory=live_eval_store.session_factory,
    )
    queries = len(golden_set.queries)
    # the scored run and the live diagnostic each run one ann leg per query
    assert len(spy["exact"]) == 2 * queries
    _assert_ann_legs_use_the_hnsw_index(spy["ann"], 2 * queries)
    assert 0.0 <= report["live_diagnostic"]["overlap_at_10_mean"] <= 1.0
