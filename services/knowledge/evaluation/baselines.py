"""Keyword and random baselines over a scoped candidate set, plus evaluation-only RRF (RET-04).

`BM25` and `random_rank` rank the same candidate set the dense retriever saw, so the comparison
is like for like. `rrf_fuse` exists only so the evaluation can report fused numbers as decision
input for the deferred RET-09 hybrid search (A10); the search API never calls it.
"""

from __future__ import annotations

import math
import random
import re
from collections import Counter
from collections.abc import Sequence

from services.knowledge.evaluation.metrics import RANK_DEPTH
from services.knowledge.evaluation.relevance import RankedItem

_TOKEN = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


def _tie_key(item: RankedItem) -> tuple[str, str]:
    return (item.document_id, item.ordinal)


class BM25:
    """Okapi BM25 with statistics computed over the candidates given to `rank`."""

    def __init__(self, k1: float = 1.2, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b

    def rank(
        self, query: str, candidates: Sequence[RankedItem], depth: int = RANK_DEPTH
    ) -> list[RankedItem]:
        if not candidates:
            return []
        documents = [tokenize(item.text) for item in candidates]
        n = len(documents)
        average_length = sum(len(tokens) for tokens in documents) / n or 1.0
        document_frequency: Counter[str] = Counter()
        for tokens in documents:
            document_frequency.update(set(tokens))
        terms = tokenize(query)

        def score(tokens: list[str]) -> float:
            frequencies = Counter(tokens)
            total = 0.0
            for term in terms:
                tf = frequencies.get(term, 0)
                if tf == 0:
                    continue
                df = document_frequency[term]
                idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
                norm = tf + self.k1 * (1 - self.b + self.b * len(tokens) / average_length)
                total += idf * tf * (self.k1 + 1) / norm
            return total

        scored = [(score(tokens), item) for tokens, item in zip(documents, candidates, strict=True)]
        scored.sort(key=lambda pair: (-pair[0], *_tie_key(pair[1])))
        return [item for _, item in scored[:depth]]


def random_rank(
    candidates: Sequence[RankedItem], *, seed: int, query_id: str, depth: int = RANK_DEPTH
) -> list[RankedItem]:
    """Seeded shuffle of the candidates, pre-sorted so the order never depends on input order."""
    ordered = sorted(candidates, key=_tie_key)
    random.Random(f"{seed}:{query_id}").shuffle(ordered)
    return ordered[:depth]


def rrf_fuse(
    rankings: Sequence[Sequence[RankedItem]], *, k: int = 60, depth: int = RANK_DEPTH
) -> list[RankedItem]:
    """Reciprocal-rank fusion. Evaluation-only decision input for RET-09 (A10)."""
    scores: dict[tuple[str, str], float] = {}
    items: dict[tuple[str, str], RankedItem] = {}
    for ranking in rankings:
        for position, item in enumerate(ranking, start=1):
            key = _tie_key(item)
            items.setdefault(key, item)
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + position)
    ordered = sorted(scores, key=lambda key: (-scores[key], key))
    return [items[key] for key in ordered[:depth]]
