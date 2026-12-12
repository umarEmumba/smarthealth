"""RET-04 evaluation CLI (plan 06-08).

    python -m services.knowledge.evaluate [--format json|table] [--embedder service|hash|constant]
                                          [--live-diagnostic] [--bar PATH] [--seed INT]

Builds the clean eval store from the live store (OD-1), scores the golden set through the
production search path and prints the report. `--format json` prints exactly ONE JSON line on
stdout (sorted keys): ids, buckets, ranks and scores only, never a golden query text. Logs go to
stderr. Run it inside the `knowledge` container for the real-model gate (OD-3).

Exit codes (A26): 0 the bar passed, 1 the bar failed, 2 the eval store precondition or the
golden pin failed (or the database was unreachable), 3 the embedder is unavailable. Argparse
usage errors exit 2 as usual.

`--embedder hash` and `--embedder constant` are controls: the stored vectors in the eval schema
and the query vectors both come from the broken function, and the run is expected to fail the
bar (exit 1). They need no embedder container.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import json
import logging
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx
import structlog

from libs.db.postgres import get_session_factory
from services.knowledge.config import settings
from services.knowledge.corpus.manifest import load_manifest
from services.knowledge.embedder_client import (
    EmbedderContractError,
    EmbedderUnavailable,
    build_search_embedder_client,
)
from services.knowledge.evaluation.bar import BAR_PATH, load_relevance_bar
from services.knowledge.evaluation.runner import (
    ConstantEmbedder,
    GoldenPinMismatch,
    HashEmbedder,
    check_golden_pin,
    run_evaluation,
)
from services.knowledge.evaluation.store import EvalStoreUnavailable, eval_store, replace_embeddings
from services.knowledge.golden import load_golden
from services.knowledge.search.service import SearchUnavailable

EXIT_PASSED = 0
EXIT_BAR_FAILED = 1
EXIT_STORE_OR_PIN = 2
EXIT_EMBEDDER_UNAVAILABLE = 3
DEFAULT_SEED = 20261211


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m services.knowledge.evaluate",
        description="Score the golden query set against the knowledge search and print the report.",
    )
    parser.add_argument("--format", choices=("json", "table"), default="table")
    parser.add_argument("--embedder", choices=("service", "hash", "constant"), default="service")
    parser.add_argument(
        "--live-diagnostic",
        action="store_true",
        help="also compare ANN (no fallback) with exact search on the live store, read only",
    )
    parser.add_argument("--bar", type=Path, default=BAR_PATH, metavar="PATH")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    return parser.parse_args(argv)


def _row(name: str, metrics: dict[str, Any]) -> str:
    overall = metrics["overall"]
    return (
        f"{name:<8}{overall['hit@1']:>8.4f}{overall['hit@3']:>8.4f}"
        f"{overall['hit@5']:>8.4f}{overall['mrr']:>8.4f}"
    )


def format_report(report: dict[str, Any], fmt: str) -> str:
    """One sorted-key JSON line, or a readable table. Neither carries a query text."""
    if fmt == "json":
        return json.dumps(report, sort_keys=True)
    lines = [
        f"embedder {report['embedder']}  model {report['model']}  revision {report['model_revision']}",
        f"golden v{report['golden_version']} {report['golden_status']}  bar {report['bar_status']}  "
        f"mode {report['search_mode']}  ef_search {report['ef_search']}",
        f"store: {report['store']['document_chunks']} document chunks, "
        f"{report['store']['catalog_chunks']} catalog chunks",
        "",
        f"{'':<8}{'hit@1':>8}{'hit@3':>8}{'hit@5':>8}{'mrr':>8}",
    ]
    for name in ("dense", "bm25", "random", "rrf", "exact"):
        lines.append(_row(name, report["metrics"][name]))
    overlap = report["ann_vs_exact"]
    lines += [
        "",
        f"ann vs exact overlap@10: mean {overlap['overlap_at_10_mean']} min {overlap['overlap_at_10_min']} "
        f"short {overlap['ann_short_results']}",
        f"abstain threshold {report['abstain']['threshold']}  "
        f"out-of-scope all below: {report['abstain']['oos_below_threshold']}  "
        f"in-scope false abstain rate {report['abstain']['in_scope_false_abstain_rate']}",
        f"verdict: {'PASSED' if report['verdict']['passed'] else 'FAILED'}",
    ]
    lines += [f"  - {failure}" for failure in report["verdict"]["failures"]]
    return "\n".join(lines)


async def _service_revision() -> str:
    """The embedder's `/health` revision, fetched once. The model must be the configured one."""
    url = settings.embedder_url.rstrip("/") + "/health"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(settings.search_embed_timeout_seconds)) as http:
            response = await http.get(url)
    except httpx.HTTPError as exc:
        raise EmbedderUnavailable(type(exc).__name__) from None
    if response.status_code != 200:
        raise EmbedderUnavailable("health not ok", response.status_code)
    try:
        body = response.json()
    except ValueError:
        raise EmbedderContractError("health is not JSON") from None
    if not isinstance(body, dict) or body.get("model") != settings.embedding_model:
        raise EmbedderContractError("model mismatch")
    revision = body.get("revision")
    return revision if isinstance(revision, str) and revision else "unknown"


async def run(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    """Run the evaluation. Failures raise; `main` maps them to exit codes."""
    golden = load_golden()
    bar = load_relevance_bar(args.bar)
    bar_sha256 = hashlib.sha256(Path(args.bar).read_bytes()).hexdigest()
    manifest = load_manifest(settings.corpus_root)
    check_golden_pin(golden)  # before the embedder or the store is touched (D-36)

    revision = "control"
    embedder: Any
    if args.embedder == "service":
        revision = await _service_revision()
        embedder = build_search_embedder_client(settings)
    else:
        embedder = HashEmbedder() if args.embedder == "hash" else ConstantEmbedder()

    async with eval_store(
        settings.database_url, manifest=manifest, expected_model=settings.embedding_model
    ) as store:
        if args.embedder != "service":
            await replace_embeddings(store, embedder.vector)
        report = await run_evaluation(
            store,
            golden,
            embedder,
            bar=bar,
            bar_sha256=bar_sha256,
            embedder_name=args.embedder,
            ef_search=settings.hnsw_ef_search,
            seed=args.seed,
            live_session_factory=get_session_factory(settings.database_url) if args.live_diagnostic else None,
            model_revision=revision,
        )
    return (EXIT_PASSED if report["verdict"]["passed"] else EXIT_BAR_FAILED), report


def _logs_to_stderr() -> None:
    """Library and structlog output must never reach stdout, which carries the report only."""
    for handler in logging.getLogger().handlers:
        if isinstance(handler, logging.StreamHandler) and handler.stream in (sys.stdout, sys.__stdout__):
            handler.setStream(sys.stderr)
    structlog.configure(logger_factory=structlog.PrintLoggerFactory(file=sys.stderr))
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


def _error(error_type: str, **extra: Any) -> dict[str, Any]:
    return {"status": "error", "error_type": error_type, **extra}


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    _logs_to_stderr()
    try:
        with contextlib.redirect_stdout(sys.stderr):
            code, payload = asyncio.run(run(args))
    except EvalStoreUnavailable as exc:
        code, payload = EXIT_STORE_OR_PIN, _error("EvalStoreUnavailable", message=str(exc))
    except GoldenPinMismatch:
        code, payload = EXIT_STORE_OR_PIN, _error("GoldenPinMismatch")
    except (EmbedderUnavailable, EmbedderContractError) as exc:
        code, payload = EXIT_EMBEDDER_UNAVAILABLE, _error(type(exc).__name__)
    except SearchUnavailable as exc:
        code = EXIT_EMBEDDER_UNAVAILABLE if exc.reason == "embedder" else EXIT_STORE_OR_PIN
        payload = _error("SearchUnavailable", reason=exc.reason)
    if payload.get("status") == "error":
        print(json.dumps(payload, sort_keys=True))
    else:
        print(format_report(payload, args.format))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
