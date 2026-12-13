"""Knowledge's Temporal worker: `python -m services.knowledge.worker` (plan 05-08, D-27, D-30).

A separate process from the Knowledge API (same image, command override in Compose). It polls
`knowledge-tq`, runs the three ingestion workflows (`IngestCorpusWorkflow`,
`IngestDocumentWorkflow`, `IngestCatalogWorkflow`) with `IngestActivities` and, since Phase 7
(plan 07-06), `CatalogSyncWorkflow` with `SyncActivities`. Ingestion is started by the admin CLI
and by two Temporal Schedules (`knowledge-catalog-sync-drain` and `knowledge-catalog-sync-full`,
see `services/knowledge/schedules.py`) that `main` ensures right after the connection and before
polling; a failed registration exits 1. The CLI and every scheduled round share the
`ingest-corpus` workflow id, so they never write at the same time. The worker never runs database
migrations (the API container owns them) and never waits for the embedder (an embed call that
cannot be served is a retryable activity failure, not a start-up condition).

Start-up: logging (third-party PDF and HTTP loggers pinned to WARNING so a library can never
echo document content, T-05-34), then an EAGER Temporal connection retried every 2 s for up to
60 s; after that the process exits non-zero and the orchestrator restarts it. A client secret
that cannot be read is logged as a fact (never the value) and exits 1.

Concurrency (D-30): parsing and chunking are CPU-bound pure Python and run on a small thread pool
(`settings.parse_workers`, default 2). That pool is also the Worker's `activity_executor`, and
`max_concurrent_activities` equals its size, so at most that many activities run at once.

Shutdown: SIGTERM/SIGINT set a stop event; the worker stops polling and gives running activities
`graceful_shutdown_timeout` to finish (every activity is idempotent, so an interrupted one is
simply retried). The parse pool is shut down after the Worker exits.

Liveness: a heartbeat file (`HEARTBEAT_PATH`) is touched every 10 s while the worker runs, for
the Compose healthcheck.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from typing import Any

from temporalio.client import Client
from temporalio.service import RPCError
from temporalio.worker import Worker

from libs.audit.mongo_indexes import ensure_audit_indexes
from libs.config import shared_settings
from libs.db.mongo import get_mongo_client
from libs.db.postgres import get_session_factory
from libs.http import _get_default_client
from libs.observability.logging import configure_logging, get_logger
from libs.observability.otel import configure_tracer_provider
from libs.temporal import connect_client, metrics_runtime, start_worker_metrics_server
from libs.temporal_policies import KNOWLEDGE_TASK_QUEUE
from libs.auth.service_tokens import ServiceTokenUnavailable
from services.knowledge.activities.ingest import (
    CatalogClientSource,
    IngestActivities,
    build_parse_pool,
)
from services.knowledge.activities.sync import SyncActivities
from services.knowledge.catalog_client import build_catalog_client
from services.knowledge.chunking.tokens import load_token_counter
from services.knowledge.config import settings
from services.knowledge.embedder_client import build_embedder_client
from services.knowledge.schedules import ensure_schedules
from services.knowledge.workflows.ingest import WORKFLOWS
from services.knowledge.workflows.sync import SYNC_WORKFLOWS

log = get_logger(__name__)

HEARTBEAT_PATH = Path("/tmp/knowledge-worker.alive")
HEARTBEAT_INTERVAL_SECONDS = 10
CONNECT_RETRY_SECONDS = 2
CONNECT_DEADLINE_SECONDS = 60
GRACEFUL_SHUTDOWN = timedelta(seconds=30)

# T-05-34 / Pitfall 13: libraries that can log document or request content at INFO or DEBUG.
QUIET_LOGGERS: tuple[str, ...] = ("pdfminer", "pdfplumber", "PIL", "httpx", "httpcore")


def quiet_third_party_loggers() -> None:
    """Raise every QUIET_LOGGERS logger to at least WARNING (never lowers a stricter level)."""
    for name in QUIET_LOGGERS:
        logger = logging.getLogger(name)
        if logger.level < logging.WARNING:  # NOTSET (0) included
            logger.setLevel(logging.WARNING)


def worker_kwargs(pool: ThreadPoolExecutor, settings_: Any) -> dict[str, Any]:
    """The Worker arguments that do not depend on a live client or activity instance.

    `max_concurrent_activities` equals the pool size: temporalio only warns when they differ, so
    a unit test guards the equality (D-30).
    """
    return {
        "task_queue": KNOWLEDGE_TASK_QUEUE,
        "workflows": [*WORKFLOWS, *SYNC_WORKFLOWS],
        "activity_executor": pool,
        "max_concurrent_activities": settings_.parse_workers,
        "graceful_shutdown_timeout": GRACEFUL_SHUTDOWN,
    }


def build_activities(pool: ThreadPoolExecutor) -> IngestActivities:
    """Production wiring: knowledge_db sessions, the validating embedder client, the catalog
    client over the process-default HTTP client with Knowledge's own service tokens, the verified
    token counter, the corpus baked into the image, and Mongo for the run audit."""
    http = _get_default_client()
    catalog = CatalogClientSource(build_catalog_client(settings, http))
    return IngestActivities(
        get_session_factory(settings.database_url),
        build_embedder_client(settings),
        catalog,
        load_token_counter(),
        settings.corpus_root,
        pool,
        settings.embedding_model,
        catalog_scope=settings.catalog_scope,
        mongo=get_mongo_client(),
        embed_batch_size=settings.embed_batch_size,
    )


def build_sync_activities() -> SyncActivities:
    """The sync activities share the ingest activities' knowledge_db session factory settings:
    they read and clear the dirty queue only and call no peer, no embedder and no Mongo."""
    return SyncActivities(get_session_factory(settings.database_url))


async def _connect_with_retry() -> Client:
    deadline = time.monotonic() + CONNECT_DEADLINE_SECONDS
    attempt = 0
    while True:
        attempt += 1
        try:
            return await connect_client(
                lazy=False, runtime=metrics_runtime(shared_settings.temporal_sdk_metrics_bind)
            )
        except Exception as exc:  # noqa: BLE001 - any connect failure is retried, then fatal
            if time.monotonic() >= deadline:
                log.error("worker.temporal_connect_failed", attempts=attempt, error=type(exc).__name__)
                raise
            log.warning("worker.temporal_connect_retry", attempt=attempt, error=type(exc).__name__)
            await asyncio.sleep(CONNECT_RETRY_SECONDS)


async def _heartbeat(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            HEARTBEAT_PATH.touch()
        except OSError as exc:
            log.warning("worker.heartbeat_failed", error=type(exc).__name__)
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=HEARTBEAT_INTERVAL_SECONDS)


async def main() -> int:
    configure_logging()
    quiet_third_party_loggers()
    configure_tracer_provider("smarthealth-knowledge-worker")
    # Application metrics on WORKER_METRICS_PORT; the Temporal SDK's own metrics are served by
    # the client runtime on TEMPORAL_SDK_METRICS_BIND.
    start_worker_metrics_server()

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop.set)

    try:
        client = await _connect_with_retry()
    except Exception:  # noqa: BLE001 - logged above
        return 1

    # 07-06: register the drain and full Schedules before polling. An RPC failure is a failed
    # start (the orchestrator restarts the process); only the error class is logged.
    try:
        created = await ensure_schedules(client)
    except RPCError as exc:
        log.error("worker.schedules_failed", error=type(exc).__name__)
        return 1
    log.info("worker.schedules_ensured", created=len(created))

    pool = build_parse_pool(settings.parse_workers)
    try:
        try:
            activities = build_activities(pool)
        except ServiceTokenUnavailable:
            # The secret is never logged; only the fact that it could not be read.
            log.error("worker.client_secret_unavailable")
            return 1
        await ensure_audit_indexes(get_mongo_client())
        all_activities = [*activities.all(), *build_sync_activities().all()]

        heartbeat = asyncio.create_task(_heartbeat(stop))
        try:
            async with Worker(client, activities=all_activities, **worker_kwargs(pool, settings)):
                log.info(
                    "worker.started",
                    task_queue=KNOWLEDGE_TASK_QUEUE,
                    parse_workers=settings.parse_workers,
                    catalog_scope=settings.catalog_scope,
                )
                await stop.wait()
                log.info("worker.stopping")
        finally:
            stop.set()
            await heartbeat
    finally:
        pool.shutdown(wait=True)
    log.info("worker.stopped")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
