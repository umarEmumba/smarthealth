"""Regression tests for fixes made at the Phase 5 gate (05-09 Task 3, A26d).

Each test names the fix it guards.

1. `services/knowledge/ingest_cli.py` (05-08) classified a failed workflow start with an
   `isinstance(exc, (RPCError, OSError, ...))` test. `tests/events/test_classify.py::
   test_no_transient_classifier_outside_classify` forbids a transient-class `isinstance` test
   outside `libs/events/classify.py`, and failed in the full non-e2e run. The CLI now maps a
   failed start to its exit codes with separate `except` clauses; behavior is unchanged.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import pytest
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError, RPCStatusCode

from services.knowledge import ingest_cli
from tests.events.test_classify import scan_source

CLI_PATH = Path(ingest_cli.__file__)


def test_ingest_cli_has_no_transient_classification_shape() -> None:
    """The scan that failed in the full run is clean for the CLI module."""
    assert scan_source(CLI_PATH.read_text(encoding="utf-8"), "services/knowledge/ingest_cli.py") == []


class _FailingStart:
    """Replaces `start_ingest` with one that raises `error`."""

    def __init__(self, error: BaseException) -> None:
        self.error = error

    async def __call__(self, *args: Any, **kwargs: Any) -> Any:
        raise self.error


async def _run_with_start_error(monkeypatch: pytest.MonkeyPatch, error: BaseException) -> tuple[int, dict[str, Any]]:
    async def connect(*, lazy: bool = False) -> object:
        return object()

    monkeypatch.setattr(ingest_cli, "connect_client", connect)
    monkeypatch.setattr(ingest_cli, "start_ingest", _FailingStart(error))
    monkeypatch.setattr(ingest_cli, "build_input", lambda args: object())
    return await ingest_cli.run(argparse.Namespace())


async def test_failed_start_keeps_its_exit_codes(monkeypatch: pytest.MonkeyPatch) -> None:
    code, payload = await _run_with_start_error(
        monkeypatch, WorkflowAlreadyStartedError("ingest-corpus", "IngestCorpusWorkflow")
    )
    assert code == ingest_cli.EXIT_IN_PROGRESS and payload["status"] == "in_progress"

    for error in (RPCError("down", RPCStatusCode.UNAVAILABLE, b""), OSError("refused"), TimeoutError(), RuntimeError("closed")):
        code, payload = await _run_with_start_error(monkeypatch, error)
        assert code == ingest_cli.EXIT_TEMPORAL_UNREACHABLE
        assert payload == {"status": "error", "error_type": type(error).__name__}


async def test_an_unrelated_start_error_still_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="boom"):
        await _run_with_start_error(monkeypatch, ValueError("boom"))
