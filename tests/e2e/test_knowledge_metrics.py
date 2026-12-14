"""Live, read-only KOBS-01 checks against Prometheus (plan 08-03, D-01, D-02).

What this proves, on the real stack:

* the four knowledge jobs (API, embedder, Temporal worker, Kafka consumer) are scraped and up;
* every KOBS-01 metric family has at least one series on the job that owns it;
* no knowledge series carries an id or free-text label (bounded cardinality, T-08-09);
* the search `stage` and `outcome` label values come from the fixed sets in
  `services.knowledge.search.metrics` (`STAGES`, `OUTCOMES`).

Everything here is a read-only HTTP query to the published Prometheus. Nothing is restarted,
written or printed except counts. The consumer job is in `infra/prometheus.yml` but only a running
Prometheus that has been reloaded (plan 08-05) scrapes it, so `test_the_four_knowledge_jobs_are_scraped_and_up`
needs that reload; before it, deselect it with `-k "not four_knowledge_jobs"`.

Run (stack up):
    SMARTHEALTH_E2E_REQUIRE_STACK=1 OTEL_SDK_DISABLED=true pytest tests/e2e/test_knowledge_metrics.py -m e2e

Without a reachable Prometheus the tests skip, unless `SMARTHEALTH_E2E_REQUIRE_STACK=1`, in which
case they fail so a missing stack is never green.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from typing import Any

import pytest

from services.knowledge.search.metrics import OUTCOMES, STAGES
from tests.e2e.test_phase3_metrics import prom_query, prom_targets, wait_until

pytestmark = pytest.mark.e2e

JOBS_UP_DEADLINE_SECONDS = 90
FAMILY_DEADLINE_SECONDS = 120

KNOWLEDGE_JOBS = (
    "smarthealth-knowledge",
    "smarthealth-embedder",
    "smarthealth-knowledge-worker",
    "smarthealth-knowledge-consumer",
)
WORKER_PORTS = {"9100", "9464"}

# Metric family -> the job that owns it (KOBS-01).
FAMILIES_BY_JOB: dict[str, tuple[str, ...]] = {
    "smarthealth-knowledge": (
        "knowledge_search_stage_seconds_bucket",
        "knowledge_search_top_score_bucket",
        "knowledge_search_empty_total",
        "knowledge_search_requests_total",
    ),
    "smarthealth-knowledge-worker": (
        "knowledge_ingest_stage_seconds_bucket",
        "knowledge_ingest_chunks_embedded_total",
        "knowledge_sync_dirty_backlog",
        "knowledge_sync_dirty_oldest_seconds",
        "knowledge_sync_last_success_timestamp_seconds",
        "knowledge_sync_rounds_total",
    ),
    "smarthealth-embedder": (
        "embedder_embed_seconds_bucket",
        "embedder_requests_total",
    ),
}
FORBIDDEN_LABELS = (
    "document_id",
    "chunk_id",
    "source_id",
    "user_id",
    "provider_id",
    "clinic_id",
    "patient_id",
    "appointment_id",
    "query",
    "text",
    "email",
)


@pytest.fixture(scope="module", autouse=True)
def _prometheus_ready() -> None:
    try:
        prom_targets()
    except (OSError, subprocess.SubprocessError, AssertionError, ValueError) as exc:
        message = f"Prometheus is not reachable ({type(exc).__name__}); start the stack first"
        if os.environ.get("SMARTHEALTH_E2E_REQUIRE_STACK") == "1":
            pytest.fail(message)
        pytest.skip(message)


def _port_of(target: dict[str, Any]) -> str:
    return target["scrapeUrl"].split("//", 1)[1].split("/", 1)[0].rsplit(":", 1)[-1]


def _jobs_regex() -> str:
    return "|".join(KNOWLEDGE_JOBS)


def test_the_four_knowledge_jobs_are_scraped_and_up() -> None:
    """Needs the Prometheus reload of 08-05 for the consumer job."""

    def all_up() -> list[dict[str, Any]] | None:
        targets = [t for t in prom_targets() if t["labels"]["job"] in KNOWLEDGE_JOBS]
        jobs = {t["labels"]["job"] for t in targets}
        down = [t for t in targets if t["health"] != "up"]
        return targets if set(KNOWLEDGE_JOBS) <= jobs and not down else None

    targets = wait_until(all_up, timeout=JOBS_UP_DEADLINE_SECONDS)
    worker_ports = {_port_of(t) for t in targets if t["labels"]["job"] == "smarthealth-knowledge-worker"}
    assert worker_ports == WORKER_PORTS, worker_ports

    def lag_present() -> list[dict[str, Any]] | None:
        return prom_query('kafka_consumer_lag{job="smarthealth-knowledge-consumer",group="knowledge-index"}') or None

    series = wait_until(lag_present, timeout=JOBS_UP_DEADLINE_SECONDS)
    assert len(series) >= 1
    print(f"\nknowledge_jobs_up={len(targets)} consumer_lag_series={len(series)}")  # noqa: T201


def test_every_kobs01_metric_family_has_a_series() -> None:
    for job, families in FAMILIES_BY_JOB.items():
        for family in families:
            expr = f'count({{__name__="{family}",job="{job}"}})'

            def present(expr: str = expr) -> list[dict[str, Any]] | None:
                return prom_query(expr) or None

            try:
                wait_until(present, timeout=FAMILY_DEADLINE_SECONDS)
            except pytest.fail.Exception:
                pytest.fail(f"metric family {family} has no series on job {job} within {FAMILY_DEADLINE_SECONDS}s")
    print(f"\nkobs01_families_checked={sum(len(v) for v in FAMILIES_BY_JOB.values())}")  # noqa: T201


def test_no_knowledge_series_is_labelled_by_an_id_or_text() -> None:
    offenders: dict[str, int] = {}
    for label in FORBIDDEN_LABELS:
        result = prom_query(f'count({{job=~"{_jobs_regex()}",{label}!=""}})')
        if result:
            offenders[label] = int(float(result[0]["value"][1]))
    assert not offenders, f"knowledge series carry id or text labels: {offenders}"


def test_search_stage_and_outcome_labels_come_from_the_fixed_sets() -> None:
    result: Callable[[], list[dict[str, Any]]] = lambda: prom_query(  # noqa: E731
        'count by (stage, outcome) (knowledge_search_stage_seconds_bucket{job="smarthealth-knowledge"})'
    )
    series = result()
    assert series, "knowledge_search_stage_seconds_bucket has no series to check"
    stages = {s["metric"]["stage"] for s in series}
    outcomes = {s["metric"]["outcome"] for s in series}
    assert stages <= STAGES, sorted(stages - STAGES)
    assert outcomes <= OUTCOMES, sorted(outcomes - OUTCOMES)
    print(f"\nsearch_stage_values={sorted(stages)} search_outcome_values={sorted(outcomes)}")  # noqa: T201
