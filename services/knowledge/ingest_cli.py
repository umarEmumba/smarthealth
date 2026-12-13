"""Admin CLI that starts one ingestion run and reports it (plan 05-08, D-31).

    python -m services.knowledge.ingest_cli [--document ID]... [--catalog] [--include-image-only]
    python -m services.knowledge.ingest_cli --catalog-only

The only trigger for ingestion (no HTTP upload route exists). It runs inside the
knowledge-worker container (or anywhere with access to Temporal), starts
`IngestCorpusWorkflow` under the fixed id `ingest-corpus` through `libs.temporal.start_ingest`
(a second start while one runs FAILS, A11), waits for the result and prints ONE JSON object on
stdout: ids, statuses, counts and error-type strings only. Never text, tokens or secrets
(T-05-32). Logs go to stderr.

Exit codes: 0 completed, 1 the run failed, 2 bad arguments (argparse), 3 a run is already in
progress, 4 Temporal unreachable.

`error_type` values are copied unchanged from the results, which carry the `ERROR_TYPES`
vocabulary (A26a); a run-level failure prints the ApplicationError's own type, and any other
cause prints `error_type_of(class name)`.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import dataclasses
import json
import sys
from collections.abc import Mapping, Sequence
from typing import Any

from temporalio.client import WorkflowFailureError
from temporalio.exceptions import ApplicationError, WorkflowAlreadyStartedError
from temporalio.service import RPCError

from libs.temporal import connect_client, start_ingest
from libs.temporal_policies import KNOWLEDGE_TASK_QUEUE
from services.knowledge.config import settings
from services.knowledge.workflows.contracts import (
    CATALOG_ENTITY_TYPES,
    CORPUS_WORKFLOW_ID,
    RECORD_FAILURE_SAMPLE,
    RUN_FAILED_TYPE,
    CorpusResult,
    IngestCorpusInput,
    catalog_only_input,
    error_type_of,
)
from services.knowledge.workflows.ingest import IngestCorpusWorkflow

EXIT_COMPLETED = 0
EXIT_RUN_FAILED = 1
EXIT_IN_PROGRESS = 3
EXIT_TEMPORAL_UNREACHABLE = 4


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m services.knowledge.ingest_cli",
        description="Start one knowledge ingestion run and print its result as JSON.",
    )
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument(
        "--document",
        action="append",
        default=None,
        metavar="ID",
        help="ingest only this manifest document id (repeatable); without it the whole corpus runs",
    )
    scope.add_argument(
        "--catalog-only",
        action="store_true",
        help="run the catalog only (no document is read), the same round the scheduled sync runs",
    )
    parser.add_argument(
        "--catalog",
        action="store_true",
        help="with --document, also ingest the catalog (a full run always does)",
    )
    parser.add_argument(
        "--include-image-only",
        action="store_true",
        help="include the image-only fixture documents",
    )
    return parser.parse_args(argv)


def build_input(args: argparse.Namespace) -> IngestCorpusInput:
    """No `--document`: a full run with the catalog. With `--document`: those documents, and the
    catalog only with `--catalog`. `--catalog-only`: the catalog and no document (the scheduled sync's
    round). The catalog-staging timeout always comes from the settings (A21)."""
    if args.catalog_only:
        return catalog_only_input(settings.catalog_stage_timeout_seconds)
    documents = list(args.document) if args.document else None
    return IngestCorpusInput(
        document_ids=documents,
        include_catalog=True if documents is None else bool(args.catalog),
        include_image_only=bool(args.include_image_only),
        catalog_stage_timeout_seconds=settings.catalog_stage_timeout_seconds,
    )


def _plain(value: Any) -> dict[str, Any]:
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return dataclasses.asdict(value)
    if isinstance(value, Mapping):
        return dict(value)
    return {}


def _result_row(result: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "source_kind": result.get("source_kind"),
        "source_id": result.get("source_id"),
        "status": result.get("status"),
        "chunks": result.get("chunks", 0),
        "embedded": result.get("embedded", 0),
        "error_type": result.get("error_type"),
        "page": result.get("page"),
    }


def _catalog_counts(results: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, int]]:
    counts: dict[str, dict[str, int]] = {}
    for entity in CATALOG_ENTITY_TYPES:
        for result in results:
            if result.get("source_kind") == "catalog" and result.get("source_id") == entity:
                counts[entity] = {
                    "active": int(result.get("entities_active", 0)),
                    "stored": int(result.get("entities_stored", 0)),
                    "failed": int(result.get("failed_count", 0)),
                }
    return counts


def format_result(
    result: CorpusResult | Mapping[str, Any],
    *,
    run_id: str = "",
    status: str = "completed",
) -> dict[str, Any]:
    """The printed object. `result` is a CorpusResult, or its dict form from an
    `IngestRunFailed` error's details. Keys: workflow_id, run_id, status, results, failures,
    record_failures {count, by_type, sample (at most 20)}, catalog_counts."""
    body = _plain(result)
    results = [_plain(item) for item in body.get("results", [])]
    return {
        "workflow_id": body.get("workflow_id", CORPUS_WORKFLOW_ID),
        "run_id": run_id,
        "status": status,
        "results": [_result_row(item) for item in results],
        "failures": list(body.get("failures", [])),
        "record_failures": {
            "count": int(body.get("record_failure_count", 0)),
            "by_type": dict(body.get("record_failures_by_type", {})),
            "sample": list(body.get("record_failure_sample", []))[:RECORD_FAILURE_SAMPLE],
        },
        "catalog_counts": _catalog_counts(results),
    }


def _root_cause(error: WorkflowFailureError) -> BaseException | None:
    """Unwrap the Temporal cause chain to the first ApplicationError, else to its last link.

    A run that fails in an activity (plan_run) surfaces as `WorkflowFailureError(cause=ActivityError(
    cause=ApplicationError(type=...)))`; the type the docstring promises lives on the innermost
    ApplicationError, not on the ActivityError wrapper (05 review WR-06)."""
    cause: BaseException | None = error.cause
    while cause is not None and not isinstance(cause, ApplicationError):
        inner = getattr(cause, "cause", None)
        if inner is None:
            break
        cause = inner
    return cause


def format_failure(error: WorkflowFailureError, *, run_id: str = "") -> dict[str, Any]:
    """A failed run. `IngestRunFailed` carries the per-document results in its details; any other
    cause prints its own type (an ApplicationError's type, else error_type_of(class name))."""
    cause = _root_cause(error)
    if isinstance(cause, ApplicationError):
        error_type = cause.type or error_type_of(type(cause).__name__)
    else:
        error_type = error_type_of(type(cause).__name__ if cause is not None else type(error).__name__)
    details: Any = None
    if isinstance(cause, ApplicationError) and cause.type == RUN_FAILED_TYPE and cause.details:
        details = cause.details[0]
    out = format_result(details if isinstance(details, Mapping) else {}, run_id=run_id, status="failed")
    out["error_type"] = error_type
    return out


async def run(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    """Start the run and wait for it. Returns (exit code, the object to print)."""
    try:
        client = await connect_client(lazy=False)
    except Exception as exc:  # noqa: BLE001 - any connection failure is exit 4
        return EXIT_TEMPORAL_UNREACHABLE, {"status": "error", "error_type": type(exc).__name__}

    try:
        handle = await start_ingest(
            client,
            IngestCorpusWorkflow.run,
            build_input(args),
            workflow_id=CORPUS_WORKFLOW_ID,
            task_queue=KNOWLEDGE_TASK_QUEUE,
        )
    except WorkflowAlreadyStartedError:
        return EXIT_IN_PROGRESS, {
            "workflow_id": CORPUS_WORKFLOW_ID,
            "status": "in_progress",
            "error_type": "WorkflowAlreadyStarted",
        }
    except (RPCError, OSError, TimeoutError, RuntimeError) as exc:
        # Reachability only: this maps a failed start to exit 4. It is not a retry verdict
        # (the classifier for consumers lives in libs/events/classify.py); anything else propagates.
        return EXIT_TEMPORAL_UNREACHABLE, {"status": "error", "error_type": type(exc).__name__}

    run_id = handle.result_run_id or ""
    try:
        result = await handle.result()
    except WorkflowFailureError as error:
        return EXIT_RUN_FAILED, format_failure(error, run_id=run_id)
    except (RPCError, OSError, TimeoutError):
        return EXIT_TEMPORAL_UNREACHABLE, {
            "workflow_id": CORPUS_WORKFLOW_ID,
            "run_id": run_id,
            "status": "error",
            "error_type": "TemporalUnreachable",
        }
    return EXIT_COMPLETED, format_result(result, run_id=run_id)


def main(argv: Sequence[str] | None = None) -> int:
    from services.knowledge.worker import quiet_third_party_loggers  # noqa: PLC0415

    args = parse_args(argv)
    quiet_third_party_loggers()
    # stdout carries the one JSON object only: anything the libraries print goes to stderr.
    with contextlib.redirect_stdout(sys.stderr):
        code, payload = asyncio.run(run(args))
    print(json.dumps(payload))
    return code


if __name__ == "__main__":
    sys.exit(main())
