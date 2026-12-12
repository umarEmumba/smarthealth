"""BM25, seeded random and evaluation-only RRF baselines on toy candidate sets (06-03, RET-04, A10)."""

from __future__ import annotations

import ast
from pathlib import Path

from services.knowledge.evaluation.baselines import BM25, random_rank, rrf_fuse, tokenize
from services.knowledge.evaluation.relevance import RankedItem

REPO_ROOT = Path(__file__).resolve().parents[3]


def _item(document_id: str, ordinal: str, text: str) -> RankedItem:
    return RankedItem(document_id=document_id, ordinal=ordinal, section=None, text=text)


def _toy() -> list[RankedItem]:
    return [
        _item("d1", "0", "clinic opening hours and general information"),
        _item("d2", "0", "parking and directions to the clinic"),
        _item("d3", "0", "late cancellation fee applies within twenty four hours"),
        _item("d4", "0", "clinic visitor information and general hours"),
    ]


def test_tokenize_lowercases_and_splits_on_non_alphanumerics() -> None:
    assert tokenize("Late-cancellation FEE: 24h") == ["late", "cancellation", "fee", "24h"]
    assert tokenize("") == []


def test_bm25_ranks_the_rare_term_item_first() -> None:
    ranked = BM25().rank("cancellation fee", _toy())
    assert ranked[0].document_id == "d3"


def test_bm25_ties_follow_document_id_then_ordinal() -> None:
    candidates = [
        _item("d2", "1", "alpha beta"),
        _item("d2", "0", "alpha beta"),
        _item("d1", "5", "alpha beta"),
    ]
    ranked = BM25().rank("alpha", candidates)
    assert [(i.document_id, i.ordinal) for i in ranked] == [("d1", "5"), ("d2", "0"), ("d2", "1")]


def test_bm25_and_random_are_deterministic() -> None:
    candidates = _toy()
    assert BM25().rank("clinic hours", candidates) == BM25().rank("clinic hours", candidates)
    assert random_rank(candidates, seed=7, query_id="q") == random_rank(candidates, seed=7, query_id="q")


def test_random_rank_depends_on_seed_and_query_id() -> None:
    candidates = [_item(f"d{i:02d}", "0", "t") for i in range(20)]
    base = random_rank(candidates, seed=1, query_id="para-001", depth=20)
    assert base != random_rank(candidates, seed=2, query_id="para-001", depth=20)
    assert base != random_rank(candidates, seed=1, query_id="para-002", depth=20)
    assert sorted(i.document_id for i in base) == [f"d{i:02d}" for i in range(20)]


def test_rrf_fuse_matches_hand_computed_sums() -> None:
    a, b, c, d = (_item(x, "0", x) for x in "abcd")
    fused = rrf_fuse([[a, b, c], [c, a, d]], k=60)
    assert [i.document_id for i in fused] == ["a", "c", "b", "d"]
    # a: 1/61 + 1/62, c: 1/63 + 1/61, b: 1/62, d: 1/63
    assert 1 / 61 + 1 / 62 > 1 / 63 + 1 / 61 > 1 / 62 > 1 / 63


def test_depth_limit_and_inputs_are_not_mutated() -> None:
    candidates = [_item(f"d{i:02d}", "0", "alpha") for i in range(15)]
    snapshot = list(candidates)
    assert len(BM25().rank("alpha", candidates)) == 10
    assert len(random_rank(candidates, seed=1, query_id="q")) == 10
    assert len(rrf_fuse([candidates, candidates])) == 10
    assert len(BM25().rank("alpha", candidates, depth=3)) == 3
    assert candidates == snapshot


def test_search_and_api_modules_never_import_the_evaluation_package() -> None:
    for package in ("search", "api"):
        for path in (REPO_ROOT / "services" / "knowledge" / package).glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom) and node.module:
                    assert not node.module.startswith("services.knowledge.evaluation"), path
                elif isinstance(node, ast.Import):
                    assert not any(a.name.startswith("services.knowledge.evaluation") for a in node.names), path
