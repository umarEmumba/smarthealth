"""First-relevant rank, hit@k, reciprocal rank and per-bucket aggregation (RET-04).

Out-of-scope queries are excluded from hit@k and MRR: they have no relevant item by design and
are scored by the abstain calibration instead (bar.py).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from services.knowledge.evaluation.relevance import RankedItem, is_relevant
from services.knowledge.golden import GoldenQuery

RANK_DEPTH = 10
SCORED_BUCKETS = ("paraphrase", "exact_term", "cross_document", "filtered")


@dataclass(frozen=True, slots=True)
class QueryScore:
    query_id: str
    bucket: str
    rank: int | None
    top_score: float | None


def first_relevant_rank(
    ranked: Sequence[RankedItem], query: GoldenQuery, depth: int = RANK_DEPTH
) -> int | None:
    """1-based rank of the first relevant item within `depth`, else None (A16)."""
    for position, item in enumerate(ranked[:depth], start=1):
        if is_relevant(item, query):
            return position
    return None


def hit_at_k(rank: int | None, k: int) -> bool:
    return rank is not None and rank <= k


def reciprocal_rank(rank: int | None) -> float:
    return 0.0 if rank is None else 1.0 / rank


def _summarise(scores: Sequence[QueryScore]) -> dict[str, float | int]:
    n = len(scores)
    if n == 0:
        return {"n": 0, "hit@1": 0.0, "hit@3": 0.0, "hit@5": 0.0, "mrr": 0.0}

    def share(k: int) -> float:
        return round(sum(1 for s in scores if hit_at_k(s.rank, k)) / n, 4)

    return {
        "n": n,
        "hit@1": share(1),
        "hit@3": share(3),
        "hit@5": share(5),
        "mrr": round(sum(reciprocal_rank(s.rank) for s in scores) / n, 4),
    }


def aggregate(scores: Sequence[QueryScore]) -> dict:
    """Overall and per-bucket metrics over SCORED_BUCKETS only (out_of_scope is excluded)."""
    scored = [s for s in scores if s.bucket in SCORED_BUCKETS]
    return {
        "overall": _summarise(scored),
        "by_bucket": {
            bucket: _summarise([s for s in scored if s.bucket == bucket]) for bucket in SCORED_BUCKETS
        },
    }
