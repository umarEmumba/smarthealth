"""Static and pure checks for the knowledge worker and the ingest CLI (plan 05-08, D-27, D-30, D-31).

No Temporal server and no Docker: `worker_kwargs`, the quiet loggers, the Dockerfile and the CLI's
argument, input and output shaping are all pure.
"""

from __future__ import annotations

import ast
import logging
from pathlib import Path

import pytest
from temporalio.client import WorkflowFailureError
from temporalio.exceptions import ActivityError, ApplicationError

from services.knowledge import ingest_cli, worker
from services.knowledge.activities.ingest import build_parse_pool
from services.knowledge.activities.sync import SyncActivities
from services.knowledge.config import settings
from services.knowledge.workflows.contracts import (
    CATALOG_ENTITY_TYPES,
    CORPUS_WORKFLOW_ID,
    ERROR_TYPES,
    RECORD_FAILURE_SAMPLE,
    RUN_FAILED_TYPE,
    CorpusResult,
    DocumentResult,
    FailedRecordRef,
    catalog_only_input,
)
from services.knowledge.workflows.ingest import WORKFLOWS
from services.knowledge.workflows.sync import SYNC_WORKFLOWS

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = REPO_ROOT / "services" / "knowledge" / "Dockerfile"


# --- worker ---------------------------------------------------------------------------------


def test_worker_kwargs_pool_is_the_executor_and_the_concurrency_cap() -> None:
    pool = build_parse_pool(settings.parse_workers)
    try:
        kwargs = worker.worker_kwargs(pool, settings)
        assert kwargs["activity_executor"] is pool
        assert kwargs["max_concurrent_activities"] == pool._max_workers == settings.parse_workers
        assert kwargs["task_queue"] == "knowledge-tq"
    finally:
        pool.shutdown(wait=False)


def test_worker_registers_the_ingestion_and_the_sync_workflows() -> None:
    """07-06: IngestCorpus, IngestDocument, IngestCatalog and CatalogSync on one worker."""
    pool = build_parse_pool(1)
    try:
        registered = worker.worker_kwargs(pool, settings)["workflows"]
    finally:
        pool.shutdown(wait=False)
    assert registered == [*WORKFLOWS, *SYNC_WORKFLOWS]
    assert len(WORKFLOWS) == 3
    assert len(registered) == 4
    assert {w.__name__ for w in registered} == {
        "IngestCorpusWorkflow",
        "IngestDocumentWorkflow",
        "IngestCatalogWorkflow",
        "CatalogSyncWorkflow",
    }


def test_worker_activity_list_includes_the_sync_activities() -> None:
    """The names the workflows schedule must exist in the list `main` hands to Worker."""
    import temporalio.activity as temporal_activity

    sync_names = {
        temporal_activity._Definition.must_from_callable(fn).name  # type: ignore[attr-defined]
        for fn in SyncActivities(lambda: None).all()
    }
    assert {"knowledge.sync_begin", "knowledge.sync_finish"} <= sync_names
    assert worker.build_sync_activities.__name__ == "build_sync_activities"


def _call_names_in_order(function: ast.AsyncFunctionDef) -> list[str]:
    calls: list[tuple[int, int, str]] = []
    for node in ast.walk(function):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            calls.append((node.lineno, node.col_offset, name))
    return [name for _, _, name in sorted(calls)]


def test_main_ensures_the_schedules_before_constructing_the_worker() -> None:
    tree = ast.parse(Path(worker.__file__).read_text())
    main = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "main")
    order = _call_names_in_order(main)
    assert "ensure_schedules" in order and "Worker" in order
    assert order.index("ensure_schedules") < order.index("Worker")
    # and after the connection
    assert order.index("_connect_with_retry") < order.index("ensure_schedules")


def test_a_failed_schedule_registration_exits_one() -> None:
    """worker.main returns 1 when ensure_schedules raises an RPCError (only the class is logged)."""
    import asyncio

    from temporalio.service import RPCError, RPCStatusCode

    async def fake_connect() -> object:
        return object()

    async def failing(_client: object) -> list[str]:
        raise RPCError("nope", RPCStatusCode.UNAVAILABLE, b"")

    class _Pool:
        def shutdown(self, wait: bool = True) -> None:  # pragma: no cover - never reached
            raise AssertionError("pool must not be built after a failed registration")

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(worker, "configure_logging", lambda: None)
        mp.setattr(worker, "configure_tracer_provider", lambda *_: None)
        mp.setattr(worker, "start_worker_metrics_server", lambda: None)
        mp.setattr(worker, "_connect_with_retry", fake_connect)
        mp.setattr(worker, "ensure_schedules", failing)
        mp.setattr(worker, "build_parse_pool", lambda *_: _Pool())
        assert asyncio.run(worker.main()) == 1


def test_quiet_third_party_loggers_sets_warning_or_higher() -> None:
    names = list(worker.QUIET_LOGGERS)
    previous = [logging.getLogger(name).level for name in names]
    try:
        for name in names:
            logging.getLogger(name).setLevel(logging.DEBUG)
        worker.quiet_third_party_loggers()
        for name in names:
            assert logging.getLogger(name).level >= logging.WARNING, name
    finally:
        for name, level in zip(names, previous, strict=True):
            logging.getLogger(name).setLevel(level)
    assert {"pdfminer", "pdfplumber", "PIL", "httpx", "httpcore"} == set(names)


def test_heartbeat_path_name() -> None:
    assert worker.HEARTBEAT_PATH == Path("/tmp/knowledge-worker.alive")


def test_dockerfile_carries_the_corpus_and_keeps_one_cmd_and_the_extra() -> None:
    text = DOCKERFILE.read_text()
    assert "COPY data/corpus ./data/corpus" in text
    assert text.count("\nCMD ") == 1
    assert 'pip install --no-cache-dir ".[knowledge]"' in text
    assert text.index("COPY data/corpus") < text.index("pip install")
    assert text.count("COPY data/golden ./data/golden") == 1
    assert text.index("COPY data/corpus") < text.index("COPY data/golden") < text.index("pip install")


# --- ingest CLI: arguments and input ---------------------------------------------------------


def test_parse_args_defaults() -> None:
    args = ingest_cli.parse_args([])
    assert args.document is None
    assert args.catalog is False
    assert args.include_image_only is False


def test_parse_args_document_is_repeatable_and_flags_are_read() -> None:
    args = ingest_cli.parse_args(["--document", "a", "--document", "b", "--catalog", "--include-image-only"])
    assert args.document == ["a", "b"]
    assert args.catalog is True
    assert args.include_image_only is True


def test_build_input_without_arguments_is_a_full_run_with_the_catalog() -> None:
    inp = ingest_cli.build_input(ingest_cli.parse_args([]))
    assert inp.document_ids is None
    assert inp.include_catalog is True
    assert inp.include_image_only is False


def test_build_input_with_documents_skips_the_catalog_unless_asked() -> None:
    inp = ingest_cli.build_input(ingest_cli.parse_args(["--document", "x", "--document", "y"]))
    assert inp.document_ids == ["x", "y"]
    assert inp.include_catalog is False
    with_catalog = ingest_cli.build_input(ingest_cli.parse_args(["--document", "x", "--catalog"]))
    assert with_catalog.document_ids == ["x"]
    assert with_catalog.include_catalog is True


def test_build_input_image_only_flag() -> None:
    assert ingest_cli.build_input(ingest_cli.parse_args(["--include-image-only"])).include_image_only is True


def test_build_input_sets_the_catalog_stage_timeout_from_settings() -> None:
    inp = ingest_cli.build_input(ingest_cli.parse_args([]))
    assert inp.catalog_stage_timeout_seconds == settings.catalog_stage_timeout_seconds


def test_parse_args_catalog_only_flag() -> None:
    assert ingest_cli.parse_args([]).catalog_only is False
    assert ingest_cli.parse_args(["--catalog-only"]).catalog_only is True


def test_build_input_catalog_only_is_the_sync_round_input() -> None:
    inp = ingest_cli.build_input(ingest_cli.parse_args(["--catalog-only"]))
    assert inp == catalog_only_input(settings.catalog_stage_timeout_seconds)
    assert inp.document_ids == [] and inp.include_catalog is True and inp.include_image_only is False
    assert inp.catalog_stage_timeout_seconds == settings.catalog_stage_timeout_seconds


def test_catalog_only_with_document_exits_2() -> None:
    with pytest.raises(SystemExit) as excinfo:
        ingest_cli.parse_args(["--catalog-only", "--document", "network-faq"])
    assert excinfo.value.code == 2


# --- ingest CLI: output ---------------------------------------------------------------------


def _catalog_result(entity: str, active: int, stored: int, sample: int = 0) -> DocumentResult:
    failed = active - stored
    return DocumentResult(
        "catalog",
        entity,
        "created",
        chunks=stored,
        embedded=stored,
        entities_active=active,
        entities_stored=stored,
        failed_count=failed,
        failed_by_type={"UnsafeField": failed} if failed else {},
        failed_sample=[FailedRecordRef(f"{entity}-{i}", "UnsafeField") for i in range(min(sample, failed))],
    )


def _corpus(results: list[DocumentResult], *, failures: list[str] | None = None) -> CorpusResult:
    by_type: dict[str, int] = {}
    sample: list[str] = []
    count = 0
    for result in results:
        count += result.failed_count
        for key, value in result.failed_by_type.items():
            by_type[key] = by_type.get(key, 0) + value
        for failed in result.failed_sample:
            sample.append(f"{result.source_id}:{failed.entity_id}:{failed.error_type}")
    return CorpusResult(
        workflow_id=CORPUS_WORKFLOW_ID,
        results=results,
        failures=failures or [],
        record_failure_count=count,
        record_failures_by_type=by_type,
        record_failure_sample=sample,
    )


def test_format_result_has_exactly_the_published_keys() -> None:
    out = ingest_cli.format_result(
        _corpus([DocumentResult("document", "network-faq", "created", chunks=13, embedded=13)]),
        run_id="r1",
    )
    assert set(out) == {
        "workflow_id",
        "run_id",
        "status",
        "results",
        "failures",
        "record_failures",
        "catalog_counts",
    }
    assert out["status"] == "completed"
    assert out["run_id"] == "r1"
    assert out["workflow_id"] == "ingest-corpus"


def test_format_result_caps_the_record_failure_sample_at_twenty() -> None:
    results = [_catalog_result("clinics", active=40, stored=15, sample=25)]
    corpus = _corpus(results)
    corpus.record_failure_sample = [f"clinics:c{i}:UnsafeField" for i in range(25)]
    out = ingest_cli.format_result(corpus)
    failures = out["record_failures"]
    assert set(failures) == {"count", "by_type", "sample"}
    assert failures["count"] == 25
    assert failures["by_type"] == {"UnsafeField": 25}
    assert len(failures["sample"]) <= RECORD_FAILURE_SAMPLE == 20


def test_catalog_counts_has_the_three_types_with_active_minus_stored_equal_failed() -> None:
    results = [
        _catalog_result("clinics", 10, 9),
        _catalog_result("departments", 20, 20),
        _catalog_result("providers", 30, 27),
        DocumentResult("document", "network-faq", "created", chunks=13, embedded=13),
    ]
    out = ingest_cli.format_result(_corpus(results))
    counts = out["catalog_counts"]
    assert set(counts) == set(CATALOG_ENTITY_TYPES)
    for entity in CATALOG_ENTITY_TYPES:
        assert set(counts[entity]) == {"active", "stored", "failed"}
        assert counts[entity]["active"] - counts[entity]["stored"] == counts[entity]["failed"]
    assert counts["providers"] == {"active": 30, "stored": 27, "failed": 3}


def test_format_result_error_types_are_values_of_the_error_vocabulary() -> None:
    vocabulary = set(ERROR_TYPES.values())
    results = [
        DocumentResult("document", "a", "failed", error_type="OcrRequired"),
        DocumentResult("document", "b", "failed", error_type="PatientShapedText"),
        DocumentResult("catalog", "clinics", "failed", error_type="CatalogPaging"),
        DocumentResult("document", "c", "created", chunks=1, embedded=1),
    ]
    out = ingest_cli.format_result(_corpus(results, failures=["a:OcrRequired"]), status="failed")
    types = [row["error_type"] for row in out["results"]]
    assert types == ["OcrRequired", "PatientShapedText", "CatalogPaging", None]
    assert {t for t in types if t is not None} <= vocabulary


def test_format_result_prints_no_text_vectors_or_failed_record_bodies() -> None:
    out = ingest_cli.format_result(_corpus([_catalog_result("clinics", 5, 3, sample=2)]))
    row = out["results"][0]
    assert set(row) == {"source_kind", "source_id", "status", "chunks", "embedded", "error_type", "page"}


def test_a_run_failed_error_prints_its_results_and_type() -> None:
    corpus = _corpus(
        [
            DocumentResult("document", "a", "failed", error_type="OcrRequired"),
            DocumentResult("document", "b", "created", chunks=2, embedded=2),
        ],
        failures=["a:OcrRequired"],
    )
    import dataclasses

    cause = ApplicationError("ingest run failed", dataclasses.asdict(corpus), type=RUN_FAILED_TYPE, non_retryable=True)
    error = WorkflowFailureError(cause=cause)
    out = ingest_cli.format_failure(error, run_id="r9")
    assert out["status"] == "failed"
    assert out["error_type"] == RUN_FAILED_TYPE
    assert out["failures"] == ["a:OcrRequired"]
    assert [row["error_type"] for row in out["results"]] == ["OcrRequired", None]


def test_an_unmanifested_file_failure_prints_its_own_type() -> None:
    cause = ApplicationError("unmanifested", type="UnmanifestedFile", non_retryable=True)
    out = ingest_cli.format_failure(WorkflowFailureError(cause=cause), run_id="r2")
    assert out["error_type"] == "UnmanifestedFile"
    assert out["status"] == "failed"
    assert out["results"] == []


def _activity_error(inner: BaseException) -> ActivityError:
    """The shape Temporal gives a workflow that fails in an activity: the ApplicationError sits
    inside an ActivityError."""
    error = ActivityError(
        "Activity task failed",
        scheduled_event_id=5,
        started_event_id=6,
        identity="worker",
        activity_type="plan_run",
        activity_id="1",
        retry_state=None,
    )
    error.__cause__ = inner
    return error


def test_a_failure_inside_an_activity_prints_the_application_error_type_not_activity() -> None:
    """05 review WR-06: WorkflowFailureError > ActivityError > ApplicationError."""
    inner = ApplicationError("run plan failed", type="UnknownDocument", non_retryable=True)
    error = WorkflowFailureError(cause=_activity_error(inner))
    assert error.cause is not None and type(error.cause).__name__ == "ActivityError"
    out = ingest_cli.format_failure(error, run_id="r3")
    assert out["error_type"] == "UnknownDocument"
    assert out["status"] == "failed" and out["results"] == []


def test_an_activity_failure_with_a_non_application_cause_prints_that_cause() -> None:
    class OcrRequiredError(Exception):
        pass

    out = ingest_cli.format_failure(WorkflowFailureError(cause=_activity_error(OcrRequiredError("x"))))
    assert out["error_type"] == "OcrRequired"


def test_an_activity_error_with_no_cause_prints_its_own_class_vocabulary_type() -> None:
    error = _activity_error(None)  # type: ignore[arg-type]
    out = ingest_cli.format_failure(WorkflowFailureError(cause=error))
    assert out["error_type"] == "Activity"


def test_a_non_application_cause_prints_the_vocabulary_type_of_its_class() -> None:
    class OcrRequiredError(Exception):
        pass

    out = ingest_cli.format_failure(WorkflowFailureError(cause=OcrRequiredError("x")))  # type: ignore[arg-type]
    assert out["error_type"] == "OcrRequired"


def test_exit_codes_are_the_published_values() -> None:
    assert (
        ingest_cli.EXIT_COMPLETED,
        ingest_cli.EXIT_RUN_FAILED,
        ingest_cli.EXIT_IN_PROGRESS,
        ingest_cli.EXIT_TEMPORAL_UNREACHABLE,
    ) == (0, 1, 3, 4)


def test_no_arguments_argparse_exits_two_on_bad_flag() -> None:
    with pytest.raises(SystemExit) as raised:
        ingest_cli.parse_args(["--nope"])
    assert raised.value.code == 2
