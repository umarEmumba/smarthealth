"""Score the reviewed golden set on the LIVE index with the production search path (KNFR-02, D-11).

Unlike `services.knowledge.evaluate`, which scores an isolated clean copy of about 262 chunks, this
scores the same golden queries through the production `SearchService` against the live
`knowledge_db` (about 35,000 active chunks) with the Phase 6 helpers (`principal_for`,
`first_relevant_rank`, `aggregate`) and judges the result against `data/golden/relevance_bar.json`.
It reports; it never adjusts a floor.

READ-ONLY. Every database session comes from a private engine built with
`default_transaction_read_only=on`, so Postgres itself rejects any write. The only statements are
SELECTs (the corpus precondition check, one active-chunk count, and the search itself). The module
reuses `services.knowledge.evaluation.store._check_preconditions`, a private but stable helper since
Phase 6, to map the golden clinic slugs to the live clinic UUIDs; that is a deliberate import.

Run it inside the knowledge container without rebuilding the image (stdin carries the script; the
image already holds every module it imports). Run it ONE at a time, never in parallel with another
measurement:

    docker compose -f infra/docker-compose.yml exec -T knowledge \\
        env -u PROMETHEUS_MULTIPROC_DIR python - --embedder service < scripts/live_golden_score.py

PROMETHEUS_MULTIPROC_DIR must be unset: the live knowledge API shares that directory, and a scorer
writing into it would add its 43 searches to the live `knowledge_search_*` series. The script refuses
to run (exit 2, before any service module is imported) when it is set. A `--embedder service` run
makes 43 query embeds that DO count in the live embedder's own `embedder_requests_total` and
`embedder_embed_seconds`; that is expected. `--embedder hash` is a control that makes no embedder call
(its floors are expected to be missed) and is used only for a read-only smoke.

Prints ONE JSON line (sorted keys) on stdout: ids, buckets, roles, clinic slugs, ranks, scores and
counts only, never a golden query text. Logs go to stderr.

Exit codes: 0 every floor met, 1 a floor missed, 2 the golden pin, the live store precondition, the
database or this guard failed, 3 the embedder is unavailable.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import os
import sys
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

MULTIPROC_ENV = "PROMETHEUS_MULTIPROC_DIR"
EXIT_MET = 0
EXIT_FLOOR_MISSED = 1
EXIT_SETUP = 2
EXIT_EMBEDDER_UNAVAILABLE = 3
MODE = "live"


def _error(error_type: str, **extra: Any) -> dict[str, Any]:
    return {"status": "error", "error_type": error_type, **extra}


def _multiprocess_refusal() -> dict[str, Any] | None:
    """The refusal payload when the live API's multiprocess metrics directory is in the environment."""
    if os.environ.get(MULTIPROC_ENV):
        return _error(
            "MultiprocessMetricsDirSet",
            message=f"unset {MULTIPROC_ENV} (env -u {MULTIPROC_ENV}) so searches stay out of the live metrics",
        )
    return None


if __name__ == "__main__":  # before any service module is imported: importing creates metric files
    _refusal = _multiprocess_refusal()
    if _refusal is not None:
        print(json.dumps(_refusal, sort_keys=True))
        raise SystemExit(EXIT_SETUP)

import structlog  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

from services.knowledge.config import settings  # noqa: E402
from services.knowledge.corpus.manifest import load_manifest  # noqa: E402
from services.knowledge.embedder_client import (  # noqa: E402
    EmbedderContractError,
    EmbedderUnavailable,
    build_search_embedder_client,
)
from services.knowledge.evaluation.bar import load_relevance_bar  # noqa: E402
from services.knowledge.evaluation.metrics import (  # noqa: E402
    RANK_DEPTH,
    SCORED_BUCKETS,
    QueryScore,
    aggregate,
    first_relevant_rank,
)
from services.knowledge.evaluation.relevance import RankedItem  # noqa: E402
from services.knowledge.evaluation.runner import (  # noqa: E402
    CachingEmbedder,
    GoldenPinMismatch,
    HashEmbedder,
    check_golden_pin,
    principal_for,
)
from services.knowledge.evaluation.store import EvalStoreUnavailable, _check_preconditions  # noqa: E402
from services.knowledge.golden import GoldenQuery, load_golden  # noqa: E402
from services.knowledge.scope import Principal  # noqa: E402
from services.knowledge.search.models import SearchRequest  # noqa: E402
from services.knowledge.search.service import SearchService, SearchUnavailable  # noqa: E402

FLOOR_KEYS = (("hit_at_3", "hit@3"), ("hit_at_5", "hit@5"), ("mrr", "mrr"))
ACTIVE_CHUNKS = text(
    "SELECT count(*) AS n FROM public.chunks c "
    "JOIN public.generations g ON g.id = c.generation_id AND g.status = 'active'"
)

SearchCall = Callable[[Principal, SearchRequest], Awaitable[Any]]


def build_read_only_session_factory(database_url: str) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    """A private engine whose every transaction is read-only at the Postgres level."""
    engine = create_async_engine(
        database_url,
        poolclass=NullPool,
        connect_args={"server_settings": {"default_transaction_read_only": "on"}},
    )
    return engine, async_sessionmaker(engine, expire_on_commit=False)


async def count_active_chunks(session_factory: Callable[[], AsyncSession]) -> int:
    async with session_factory() as session:
        async with session.begin():
            return int((await session.execute(ACTIVE_CHUNKS)).scalar_one())


async def score_live(
    queries: Sequence[GoldenQuery],
    search: SearchCall,
    clinic_ids: Mapping[str, uuid.UUID],
    floors: Mapping[str, float],
) -> dict[str, Any]:
    """Score every query in order through `search` and judge the floors. No query text is returned."""
    scores: list[QueryScore] = []
    records: list[dict[str, Any]] = []
    in_scope_abstained = 0
    for query in queries:
        principal = principal_for(query, clinic_ids)
        response = await search(principal, SearchRequest(query=query.query, k=RANK_DEPTH))
        items = [
            RankedItem(
                document_id=hit.citation.document_id,
                ordinal=hit.ordinal,
                section=hit.citation.section,
                text=hit.text,
                score=hit.score,
            )
            for hit in response.results
        ]
        rank = first_relevant_rank(items, query)
        top1 = items[0].score if items else None
        scores.append(QueryScore(query_id=query.id, bucket=query.bucket, rank=rank, top_score=top1))
        if query.bucket in SCORED_BUCKETS and response.abstain:
            in_scope_abstained += 1
        records.append(
            {
                "id": query.id,
                "bucket": query.bucket,
                "role": query.role,
                "clinic": query.clinic,
                "rank": rank,
                "top1": None if top1 is None else round(top1, 4),
                "abstain": bool(response.abstain),
            }
        )

    metrics = aggregate(scores)
    overall = metrics["overall"]
    floor_check = {
        name: {"value": overall[metric], "floor": floors[name], "met": overall[metric] >= floors[name]}
        for name, metric in FLOOR_KEYS
    }
    return {
        "metrics": metrics,
        "floors": dict(floors),
        "floor_check": floor_check,
        "all_floors_met": all(check["met"] for check in floor_check.values()),
        "in_scope_abstained": in_scope_abstained,
        "queries": records,
    }


def assemble_report(
    scored: dict[str, Any],
    *,
    embedder: str,
    search_mode: str,
    ef_search: int,
    golden_version: int,
    active_chunks: int,
) -> dict[str, Any]:
    return {
        "mode": MODE,
        "embedder": embedder,
        "search_mode": search_mode,
        "ef_search": ef_search,
        "golden_version": golden_version,
        "active_chunks": active_chunks,
        "measured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **scored,
    }


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="live_golden_score.py",
        description="Score the golden set on the live knowledge index (read-only).",
    )
    parser.add_argument("--embedder", choices=("service", "hash"), default="service")
    parser.add_argument("--format", choices=("json",), default="json")
    return parser.parse_args(argv)


async def run(args: argparse.Namespace) -> dict[str, Any]:
    """Score the live index. Failures raise; `main` maps them to exit codes."""
    golden = load_golden()
    check_golden_pin(golden)  # before the embedder or the store is touched (D-36)
    bar = load_relevance_bar()
    manifest = load_manifest(settings.corpus_root)

    engine, session_factory = build_read_only_session_factory(settings.database_url)
    try:
        clinic_ids = await _check_preconditions(engine, manifest, settings.embedding_model)
        active_chunks = await count_active_chunks(session_factory)
        inner: Any = build_search_embedder_client(settings) if args.embedder == "service" else HashEmbedder()
        service = SearchService(
            CachingEmbedder(inner),
            session_factory,
            mode=settings.search_mode,
            ef_search=settings.hnsw_ef_search,
            abstain_threshold=bar.abstain_threshold,
        )
        scored = await score_live(golden.queries, service.search, clinic_ids, bar.floors.model_dump())
    finally:
        await engine.dispose()
    return assemble_report(
        scored,
        embedder=args.embedder,
        search_mode=settings.search_mode,
        ef_search=settings.hnsw_ef_search,
        golden_version=golden.version,
        active_chunks=active_chunks,
    )


def _logs_to_stderr() -> None:
    """Library and structlog output must never reach stdout, which carries the report only."""
    for handler in logging.getLogger().handlers:
        if isinstance(handler, logging.StreamHandler) and handler.stream in (sys.stdout, sys.__stdout__):
            handler.setStream(sys.stderr)
    structlog.configure(logger_factory=structlog.PrintLoggerFactory(file=sys.stderr))
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    refusal = _multiprocess_refusal()
    if refusal is not None:
        print(json.dumps(refusal, sort_keys=True))
        return EXIT_SETUP
    _logs_to_stderr()
    try:
        with contextlib.redirect_stdout(sys.stderr):
            report = asyncio.run(run(args))
        code = EXIT_MET if report["all_floors_met"] else EXIT_FLOOR_MISSED
        payload: dict[str, Any] = report
    except EvalStoreUnavailable as exc:
        code, payload = EXIT_SETUP, _error("EvalStoreUnavailable", message=str(exc))
    except GoldenPinMismatch:
        code, payload = EXIT_SETUP, _error("GoldenPinMismatch")
    except (EmbedderUnavailable, EmbedderContractError) as exc:
        code, payload = EXIT_EMBEDDER_UNAVAILABLE, _error(type(exc).__name__)
    except SearchUnavailable as exc:
        code = EXIT_EMBEDDER_UNAVAILABLE if exc.reason == "embedder" else EXIT_SETUP
        payload = _error("SearchUnavailable", reason=exc.reason)
    print(json.dumps(payload, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
