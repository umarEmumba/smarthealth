"""End-to-end check of the real model through the HTTP app, with an exit code.

`python -m services.embedder.selfcheck` builds the app against the real baked model (the
Dockerfile runs it at build time and the verification runs it under `--network none`), so a
missing pinned file or a broken offline load fails loudly. With `--probe URL` it instead
polls an already running server (standard library only) until `/health` answers 200 and then
asks for one document vector: this proves the image's default CMD serves with no network.

Output is a JSON summary with no input text.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

from fastapi import FastAPI

PROBE_TEXT = "The clinic opens at 8 am on weekdays."


def run_checks(app_factory: Callable[[], FastAPI] | None = None) -> list[str]:
    """Return failure strings; [] means every check passed. Also usable from pytest."""
    return _run(app_factory)[0]


def _run(app_factory: Callable[[], FastAPI] | None) -> tuple[list[str], dict[str, Any]]:
    from starlette.testclient import TestClient  # noqa: PLC0415

    from libs.embedding import model_checks  # noqa: PLC0415

    if app_factory is None:
        from services.embedder.app import create_app  # noqa: PLC0415

        app_factory = create_app

    failures: list[str] = []
    summary: dict[str, Any] = {}
    # The context manager runs the lifespan: the model is built and warmed here.
    with TestClient(app_factory()) as client:
        backend = client.app.state.backend  # type: ignore[attr-defined]
        health = client.get("/health")
        if health.status_code != 200:
            failures.append(f"/health answered {health.status_code}")
        summary.update(model=backend.model_id, revision=backend.revision, dim=backend.dim)

        failures.extend(model_checks(backend))

        for mode in ("document", "query"):
            response = client.post("/embed", json={"mode": mode, "texts": [PROBE_TEXT, "weekday hours"]})
            if response.status_code != 200:
                failures.append(f"/embed {mode} answered {response.status_code}")
                continue
            payload = response.json()
            if payload["dim"] != 384:
                failures.append(f"/embed {mode} dim {payload['dim']}")
            for vector in payload["vectors"]:
                norm = sum(x * x for x in vector) ** 0.5
                if len(vector) != 384 or abs(norm - 1.0) > 1e-3:
                    failures.append(f"/embed {mode} vector is not 384 unit floats")
                    break

        too_many = client.post("/embed", json={"mode": "document", "texts": ["x"] * 33})
        if too_many.status_code != 422:
            failures.append(f"33 texts answered {too_many.status_code}, expected 422")

    summary["checks"] = ["health", "model_checks", "embed_document", "embed_query", "batch_bound"]
    return failures, summary


def probe(base_url: str, wait_seconds: float = 120) -> list[str]:
    """Poll `/health` until 200 (up to wait_seconds), then require one 384-float vector."""
    # urllib also opens file:// URLs; the probe target is an operator-supplied value, so only
    # http(s) is accepted.
    if urllib.parse.urlparse(base_url).scheme not in ("http", "https"):
        return ["probe URL must be http or https"]
    base = base_url.rstrip("/")
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            with urllib.request.urlopen(f"{base}/health", timeout=5) as response:  # noqa: S310  # nosemgrep: dynamic-urllib-use-detected
                if response.status == 200:
                    break
        except (urllib.error.URLError, OSError):
            pass
        if time.monotonic() >= deadline:
            return [f"/health did not answer 200 within {wait_seconds:g} seconds"]
        time.sleep(2)

    request = urllib.request.Request(  # noqa: S310
        f"{base}/embed",
        data=json.dumps({"mode": "document", "texts": [PROBE_TEXT]}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310  # nosemgrep: dynamic-urllib-use-detected
            status = response.status
            payload = json.loads(response.read())
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return [f"/embed failed: {type(exc).__name__}"]
    if status != 200:
        return [f"/embed answered {status}"]
    vectors = payload.get("vectors")
    if (
        not isinstance(vectors, list)
        or len(vectors) != 1
        or len(vectors[0]) != 384
        or not all(isinstance(x, float) for x in vectors[0])
    ):
        return ["/embed did not return exactly one vector of 384 floats"]
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m services.embedder.selfcheck")
    parser.add_argument("--probe", metavar="URL", help="check an already running server instead")
    args = parser.parse_args(argv)

    if args.probe:
        failures = probe(args.probe)
        print(json.dumps({"probe": args.probe, "failures": failures}))
        return 0 if not failures else 1

    failures, summary = _run(None)
    print(json.dumps({**summary, "failures": failures}))
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
