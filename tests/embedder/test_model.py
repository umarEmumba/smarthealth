"""Real-model checks: run only where fastembed and the baked model directory exist.

The authoritative run is inside the container (the Dockerfile's build-time selfcheck and the
`--network none` verification). A host with the `embedder` extra installed and
EMBEDDER_MODEL_PATH pointing at a snapshot directory runs the very same checks here.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

pytest.importorskip("fastembed")

_MODEL_PATH = os.environ.get("EMBEDDER_MODEL_PATH", "/opt/model")
pytestmark = pytest.mark.skipif(
    not Path(_MODEL_PATH).is_dir(), reason=f"no baked model directory at {_MODEL_PATH}"
)


def test_real_model_passes_the_selfcheck() -> None:
    from services.embedder.selfcheck import run_checks

    assert run_checks() == []
