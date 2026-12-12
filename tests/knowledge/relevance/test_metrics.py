"""Relevance judgement, rank, hit@k, MRR and per-bucket aggregation on hand-built lists (06-03, RET-04).

No database, no embedder: every expected number is computed by hand.
"""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

import pytest

from services.knowledge.evaluation.bar import load_relevance_bar, meets_bar
from services.knowledge.evaluation.metrics import (
    SCORED_BUCKETS,
    QueryScore,
    aggregate,
    first_relevant_rank,
    hit_at_k,
    reciprocal_rank,
)
from services.knowledge.evaluation.relevance import RankedItem, is_relevant
from services.knowledge.golden import (
    ExpectedDocument,
    ExpectedEntity,
    GoldenQuery,
    load_golden,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
GOLDEN = load_golden()
BY_ID = {q.id: q for q in GOLDEN.queries}


def _item(document_id: str, section: str | None = None, text: str = "x", ordinal: str = "0") -> RankedItem:
    return RankedItem(document_id=document_id, ordinal=ordinal, section=section, text=text)


def _query(*expected: ExpectedDocument | ExpectedEntity, bucket: str = "paraphrase") -> GoldenQuery:
    return GoldenQuery(
        id="para-900",
        bucket=bucket,
        query="q",
        expected=list(expected),
        role="patient",
        notes="n",
    )


def _doc(document_id: str, section: str | None = None) -> ExpectedDocument:
    return ExpectedDocument(document_id=document_id, section=section, grade=3)


def _entity(entity_type: str, name: str) -> ExpectedEntity:
    return ExpectedEntity(entity_type=entity_type, entity_name=name, grade=3)


def test_score_two_golden_queries_end_to_end() -> None:
    doc_query = BY_ID["para-001"]
    entity_query = next(
        q for q in GOLDEN.queries if any(isinstance(e, ExpectedEntity) for e in q.expected)
    )
    entity_expected = next(e for e in entity_query.expected if isinstance(e, ExpectedEntity))
    doc_expected = doc_query.expected[0]
    assert isinstance(doc_expected, ExpectedDocument)

    doc_ranked = [
        _item("unrelated-doc", "Intro"),
        _item(doc_expected.document_id, f"Policy > {doc_expected.section}"),
        _item("another-doc", None),
    ]
    entity_ranked = [
        _item("unrelated-doc", "Intro"),
        _item("another-doc", "provider", text="Provider: Somebody Else, X department, Y."),
    ]
    doc_rank = first_relevant_rank(doc_ranked, doc_query)
    entity_rank = first_relevant_rank(entity_ranked, entity_query)
    assert doc_rank == 2
    assert entity_rank is None
    assert entity_expected.entity_name  # the catalog query really carries an entity expectation

    scores = [
        QueryScore(doc_query.id, doc_query.bucket, doc_rank, None),
        QueryScore(entity_query.id, entity_query.bucket, entity_rank, None),
    ]
    overall = aggregate(scores)["overall"]
    assert overall == {"n": 2, "hit@1": 0.0, "hit@3": 0.5, "hit@5": 0.5, "mrr": 0.25}

    bar = load_relevance_bar()
    verdict = meets_bar(overall, {"hit@3": 0.0, "hit@5": 0.0, "mrr": 0.0}, bar)
    assert not verdict.passed
    assert len(verdict.failures) == 3  # the three floors; relative bars hold against a zero baseline


def test_hand_cases_for_ranks() -> None:
    ranks = [1, 3, None, 6]
    scores = [QueryScore(f"para-{i}", "paraphrase", r, None) for i, r in enumerate(ranks)]
    overall = aggregate(scores)["overall"]
    assert overall["hit@1"] == 0.25
    assert overall["hit@3"] == 0.5
    assert overall["hit@5"] == 0.5
    assert overall["mrr"] == 0.375
    assert hit_at_k(None, 5) is False
    assert reciprocal_rank(None) == 0.0
    assert reciprocal_rank(4) == 0.25


def test_rank_depth_limits_the_search() -> None:
    query = _query(_doc("d1"))
    ranked = [_item("other") for _ in range(10)] + [_item("d1")]
    assert first_relevant_rank(ranked, query) is None
    assert first_relevant_rank(ranked, query, depth=11) == 11


def test_section_segment_matching() -> None:
    query = _query(_doc("policy", "3. Cancellation"))
    assert is_relevant(_item("policy", "Billing policy > 3. Cancellation"), query)
    assert is_relevant(_item("policy", "3. Cancellation"), query)
    assert not is_relevant(_item("policy", "3. Cancellation fees"), query)
    assert not is_relevant(_item("policy", None), query)
    assert not is_relevant(_item("other", "3. Cancellation"), query)


def test_expected_section_none_matches_any_chunk_of_the_document() -> None:
    query = _query(_doc("catalogue"))
    assert is_relevant(_item("catalogue", None), query)
    assert is_relevant(_item("catalogue", "Anything > Deep"), query)
    assert not is_relevant(_item("other", None), query)


def test_entity_head_matching() -> None:
    query = _query(_entity("provider", "Dr. Sana Malik"))
    assert is_relevant(_item("c", "provider", text="Provider: Dr. Sana Malik, Paediatrics department."), query)
    assert not is_relevant(_item("c", "provider", text="Provider: Dr. Sana Malikova, Paediatrics."), query)
    assert not is_relevant(_item("c", "department", text="Provider: Dr. Sana Malik, X."), query)

    clinic = _query(_entity("clinic", "Northbridge"))
    assert is_relevant(_item("c", "clinic", text="Clinic: Northbridge. Time zone: UTC."), clinic)
    assert not is_relevant(_item("c", "clinic", text="Clinic: Northbridge East. Time zone: UTC."), clinic)


def test_out_of_scope_never_enters_the_aggregate() -> None:
    scores = [
        QueryScore("para-1", "paraphrase", 1, 0.9),
        QueryScore("oos-1", "out_of_scope", 1, 0.9),
        QueryScore("oos-2", "out_of_scope", None, 0.4),
    ]
    result = aggregate(scores)
    assert result["overall"]["n"] == 1
    assert set(result["by_bucket"]) == set(SCORED_BUCKETS)
    assert result["by_bucket"]["paraphrase"]["n"] == 1
    assert result["by_bucket"]["filtered"]["n"] == 0


def test_committed_golden_set_bucket_counts() -> None:
    counts = Counter(q.bucket for q in GOLDEN.queries)
    scored = sum(counts[b] for b in SCORED_BUCKETS)
    assert scored == 36
    assert counts["out_of_scope"] == 7
    assert [counts[b] for b in SCORED_BUCKETS] == [12, 8, 8, 8]


@pytest.mark.parametrize("module", ["relevance", "metrics", "bar"])
def test_scoring_modules_import_no_storage_or_http_library(module: str) -> None:
    path = REPO_ROOT / "services" / "knowledge" / "evaluation" / f"{module}.py"
    forbidden = {"sqlalchemy", "httpx", "asyncpg", "temporalio", "pgvector"}
    imported: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported.isdisjoint(forbidden)
