"""Run the golden set through the production search path on the eval store (Phase 6, RET-04).

Every golden query is scored through the production `SearchService` (same `resolve_scope`, same
SQL) with its role and clinic slug mapped to a `Principal`. The golden clinic slug becomes the
TOKEN clinic of the principal, never a requested clinic, so the gate runs the same scope rows as
production (research Pitfall 8, A24).

The report carries query ids, buckets, roles, clinic slugs, ranks and scores only. A golden
query text is never written into it (T-6-31), and the golden manifest pin is checked before any
embed call (D-36, T-6-34).
"""

from __future__ import annotations

import dataclasses
import hashlib
import math
import random
import uuid
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import Boolean, Text, bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession

from libs.auth.roles import Role
from services.knowledge.config import settings
from services.knowledge.corpus.manifest import MANIFEST_NAME
from services.knowledge.evaluation.bar import (
    RelevanceBar,
    choose_threshold,
    meets_bar,
    sweep_thresholds,
)
from services.knowledge.evaluation.baselines import BM25, random_rank, rrf_fuse
from services.knowledge.evaluation.metrics import (
    RANK_DEPTH,
    SCORED_BUCKETS,
    QueryScore,
    aggregate,
    first_relevant_rank,
)
from services.knowledge.evaluation.relevance import RankedItem
from services.knowledge.evaluation.store import EvalStore
from services.knowledge.golden import GoldenQuery, GoldenSet
from services.knowledge.scope import Principal, SearchScope, resolve_scope
from services.knowledge.search.models import SearchRequest
from services.knowledge.search.repository import (
    ACTIVE_JOIN,
    SCOPE_PREDICATE,
    SearchRows,
    scope_params,
    scoped_search,
)
from services.knowledge.search.service import QueryEmbedder, SearchService

DIM = 384
INDEX_PROBE_SETTINGS: tuple[tuple[str, str], ...] = (("enable_seqscan", "off"), ("enable_sort", "off"))
"""Planner settings that leave the HNSW index as the only ordered path for the ANN diagnostic leg."""
SWEEP_THRESHOLDS: tuple[float, ...] = tuple(round(0.30 + 0.05 * step, 2) for step in range(7))
"""0.30 to 0.60 in 0.05 steps."""


class GoldenPinMismatch(Exception):
    """The golden set was reviewed against a different corpus manifest (D-36). Fixed message."""

    def __init__(self) -> None:
        super().__init__("golden corpus_manifest_sha256 does not match the corpus manifest")


def manifest_sha256(corpus_root: Path | None = None) -> str:
    root = Path(corpus_root) if corpus_root is not None else Path(settings.corpus_root)
    return hashlib.sha256((root / MANIFEST_NAME).read_bytes()).hexdigest()


def check_golden_pin(golden: GoldenSet, corpus_root: Path | None = None) -> str:
    """Return the manifest hash, or raise `GoldenPinMismatch` before anything is embedded."""
    actual = manifest_sha256(corpus_root)
    if golden.corpus_manifest_sha256 != actual:
        raise GoldenPinMismatch
    return actual


def principal_for(query: GoldenQuery, clinic_ids: Mapping[str, uuid.UUID]) -> Principal:
    """The golden role and clinic slug as the verified-token claims search scope depends on."""
    clinic = str(clinic_ids[query.clinic]) if query.clinic is not None else None
    return Principal(role=Role(query.role), clinic_id=clinic)


_CANDIDATES = text(
    "SELECT c.id, c.document_id, c.ordinal, c.section, c.text "
    f"FROM chunks c {ACTIVE_JOIN} "
    f"WHERE {SCOPE_PREDICATE} "
    "ORDER BY c.document_id, c.ordinal"
).bindparams(
    bindparam("audiences", type_=ARRAY(Text)),
    bindparam("clinic_all", type_=Boolean),
    bindparam("clinic_id", type_=PG_UUID(as_uuid=True)),
)


async def candidates_for(session: AsyncSession, scope: Any) -> list[RankedItem]:
    """Every chunk the scope may see: the candidate set BM25 and random rank (like for like)."""
    result = await session.execute(_CANDIDATES, scope_params(scope))
    return [
        RankedItem(document_id=row.document_id, ordinal=row.ordinal, section=row.section, text=row.text)
        for row in result
    ]


class CachingEmbedder:
    """Embeds each distinct query once, so dense, exact and ANN comparisons share one vector."""

    def __init__(self, inner: QueryEmbedder) -> None:
        self._inner = inner
        self._cache: dict[str, list[float]] = {}
        self.calls = 0

    async def embed_query(self, query: str) -> list[float]:
        if query not in self._cache:
            self.calls += 1
            self._cache[query] = await self._inner.embed_query(query)
        return self._cache[query]


class HashEmbedder:
    """Deterministic pseudo-random unit vectors from a hash of the text: a broken embedder control."""

    def __init__(self, seed: int = 7) -> None:
        self.seed = seed
        self.calls = 0

    def vector(self, value: str) -> list[float]:
        digest = hashlib.sha256(f"{self.seed}:{value}".encode()).digest()
        rng = random.Random(int.from_bytes(digest[:8], "big"))
        raw = [rng.gauss(0.0, 1.0) for _ in range(DIM)]
        norm = math.sqrt(sum(x * x for x in raw))
        return [x / norm for x in raw]

    async def embed_query(self, query: str) -> list[float]:
        self.calls += 1
        return self.vector(query)


class ConstantEmbedder:
    """The same unit vector for every text: the other broken embedder control."""

    def __init__(self) -> None:
        self.calls = 0

    def vector(self, value: str = "") -> list[float]:
        return [1.0 / math.sqrt(DIM)] * DIM

    async def embed_query(self, query: str) -> list[float]:
        self.calls += 1
        return self.vector(query)


def _item(row: Any) -> RankedItem:
    return RankedItem(
        document_id=row.document_id,
        ordinal=row.ordinal,
        section=row.section,
        text=row.text,
        score=round(1.0 - row.distance, 4),
    )


def _key(item: RankedItem) -> tuple[str, str]:
    return (item.document_id, item.ordinal)


async def _exact_and_ann(
    session_factory: Callable[[], AsyncSession],
    scope: SearchScope,
    vector: Sequence[float],
    ef_search: int,
) -> tuple[SearchRows, SearchRows]:
    """The exact search and the ANN-without-fallback search, each in its OWN transaction.

    `scoped_search(mode="exact")` turns index scans off with a transaction-local `set_config`
    that lasts until the transaction ends, and the ann path never turns them back on. Running
    both in one transaction therefore made the "ann" statement an exact scan too, and the
    ANN-vs-exact overlap was 1.0 by construction (06-REVIEW CR-01). Separate transactions give
    the ann statement the planner state production has.

    The ann leg also makes the HNSW index its only ordered path (`enable_seqscan` and
    `enable_sort` off, transaction-local). At a few hundred chunks the planner otherwise prefers
    the `generation_id` index plus a top-N sort, which is an exact scan, so the overlap would
    again say nothing about the index. Production never sets these; this is a measuring probe.
    """
    async with session_factory() as session:
        async with session.begin():
            exact = await scoped_search(session, scope, vector, RANK_DEPTH, ef_search=ef_search, mode="exact")
    async with session_factory() as session:
        async with session.begin():
            for name, value in INDEX_PROBE_SETTINGS:
                await session.execute(text("SELECT set_config(:name, :value, true)"), {"name": name, "value": value})
            ann = await scoped_search(
                session, scope, vector, RANK_DEPTH, ef_search=ef_search, mode="ann", allow_fallback=False
            )
    return exact, ann


async def run_evaluation(
    store: EvalStore,
    golden: GoldenSet,
    embedder: QueryEmbedder,
    *,
    bar: RelevanceBar,
    bar_sha256: str,
    embedder_name: str,
    ef_search: int,
    seed: int = 20261211,
    live_session_factory: Callable[[], AsyncSession] | None = None,
    model_revision: str = "control",
    corpus_root: Path | None = None,
) -> dict[str, Any]:
    """Score every golden query and return the report (ids, buckets, ranks and scores only)."""
    corpus_hash = check_golden_pin(golden, corpus_root)  # before any embed call (D-36)

    caching = CachingEmbedder(embedder)
    service = SearchService(
        caching,
        store.session_factory,
        mode=settings.search_mode,
        ef_search=ef_search,
        abstain_threshold=bar.abstain_threshold,
    )
    bm25 = BM25()

    scores: dict[str, list[QueryScore]] = {name: [] for name in ("dense", "bm25", "random", "rrf", "exact")}
    records: list[dict[str, Any]] = []
    top1_by_id: dict[str, float | None] = {}
    overlaps: list[float] = []
    ann_short = 0
    queries = list(golden.queries)

    for query in queries:
        principal = principal_for(query, store.clinic_ids)
        response = await service.search(principal, SearchRequest(query=query.query, k=RANK_DEPTH))
        dense = [
            RankedItem(
                document_id=hit.citation.document_id,
                ordinal=hit.ordinal,
                section=hit.citation.section,
                text=hit.text,
                score=hit.score,
            )
            for hit in response.results
        ]
        scope = resolve_scope(principal, None)
        vector = await caching.embed_query(query.query)
        async with store.session_factory() as session:
            async with session.begin():
                candidates = await candidates_for(session, scope)
        exact_rows, ann_rows = await _exact_and_ann(store.session_factory, scope, vector, ef_search)
        exact = [_item(row) for row in exact_rows.rows]
        ann = [_item(row) for row in ann_rows.rows]
        keyword = bm25.rank(query.query, candidates)
        shuffled = random_rank(candidates, seed=seed, query_id=query.id)
        fused = rrf_fuse([dense, keyword])

        exact_keys = {_key(item) for item in exact}
        overlaps.append(len(exact_keys & {_key(item) for item in ann}) / len(exact_keys) if exact_keys else 1.0)
        if len(ann) < len(exact):
            ann_short += 1

        rankings = {"dense": dense, "bm25": keyword, "random": shuffled, "rrf": fused, "exact": exact}
        ranks = {name: first_relevant_rank(items, query) for name, items in rankings.items()}
        top1 = dense[0].score if dense else None
        top1_by_id[query.id] = top1
        for name in scores:
            scores[name].append(
                QueryScore(
                    query_id=query.id,
                    bucket=query.bucket,
                    rank=ranks[name],
                    top_score=top1 if name == "dense" else None,
                )
            )
        records.append(
            {
                "id": query.id,
                "bucket": query.bucket,
                "role": query.role,
                "clinic": query.clinic,
                "ranks": ranks,
                "top1": None if top1 is None else round(top1, 4),
                "abstain": response.abstain,
            }
        )

    metrics = {name: aggregate(items) for name, items in scores.items()}
    verdict = meets_bar(metrics["dense"]["overall"], metrics["bm25"]["overall"], bar)

    oos = [(q.id, top1_by_id[q.id]) for q in queries if q.bucket == "out_of_scope"]
    scored_tops = [top1_by_id[q.id] for q in queries if q.bucket in SCORED_BUCKETS]
    oos_values = [value for _, value in oos if value is not None]
    in_scope_values = [value for value in scored_tops if value is not None]
    threshold = bar.abstain_threshold
    proposed = choose_threshold(oos_values, in_scope_values) if oos_values else None
    abstain = {
        "threshold": threshold,
        "oos_top1": [{"id": qid, "top1": None if value is None else round(value, 4)} for qid, value in oos],
        "in_scope_top1_min": round(min(in_scope_values), 4) if in_scope_values else None,
        "oos_below_threshold": all(value is None or value < threshold for _, value in oos),
        "in_scope_false_abstain_rate": round(
            sum(1 for value in scored_tops if value is None or value < threshold) / len(scored_tops), 4
        )
        if scored_tops
        else 0.0,
        "proposed": dataclasses.asdict(proposed) if proposed is not None else None,
        "sweep": [dataclasses.asdict(point) for point in sweep_thresholds(oos_values, in_scope_values, SWEEP_THRESHOLDS)],
    }

    report: dict[str, Any] = {
        "golden_version": golden.version,
        "golden_status": golden.status,
        "corpus_manifest_sha256": corpus_hash,
        "model": store.model,
        "model_revision": model_revision,
        "embedder": embedder_name,
        "bar_sha256": bar_sha256,
        "bar_status": bar.status,
        "search_mode": settings.search_mode,
        "ef_search": ef_search,
        "store": {"document_chunks": store.document_chunks, "catalog_chunks": store.catalog_chunks},
        "metrics": metrics,
        "verdict": {"passed": verdict.passed, "failures": list(verdict.failures)},
        "abstain": abstain,
        "ann_vs_exact": {
            "overlap_at_10_mean": round(sum(overlaps) / len(overlaps), 4) if overlaps else 1.0,
            "overlap_at_10_min": round(min(overlaps), 4) if overlaps else 1.0,
            "ann_short_results": ann_short,
        },
        "queries": records,
    }
    if live_session_factory is not None:
        report["live_diagnostic"] = await _live_diagnostic(
            live_session_factory, store, queries, caching, ef_search
        )
    return report


async def _live_diagnostic(
    session_factory: Callable[[], AsyncSession],
    store: EvalStore,
    queries: Sequence[GoldenQuery],
    embedder: CachingEmbedder,
    ef_search: int,
) -> dict[str, Any]:
    """Read-only ANN-without-fallback versus exact searches on the live (public) store."""
    overlaps: list[float] = []
    short = 0
    fallback_needed = 0
    for query in queries:
        scope = resolve_scope(principal_for(query, store.clinic_ids), None)
        vector = await embedder.embed_query(query.query)
        exact, ann = await _exact_and_ann(session_factory, scope, vector, ef_search)
        exact_keys = {(row.document_id, row.ordinal) for row in exact.rows}
        ann_keys = {(row.document_id, row.ordinal) for row in ann.rows}
        overlaps.append(len(exact_keys & ann_keys) / len(exact_keys) if exact_keys else 1.0)
        if len(ann.rows) < len(exact.rows):
            short += 1
            fallback_needed += 1
    return {
        "overlap_at_10_mean": round(sum(overlaps) / len(overlaps), 4) if overlaps else 1.0,
        "ann_short_results": short,
        "fallback_needed": fallback_needed,
    }


__all__ = [
    "CachingEmbedder",
    "ConstantEmbedder",
    "GoldenPinMismatch",
    "HashEmbedder",
    "candidates_for",
    "check_golden_pin",
    "principal_for",
    "run_evaluation",
]
