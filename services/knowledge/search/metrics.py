"""Search metrics with labels from fixed sets only (Phase 6, 06-05, T-6-19).

Everything here is created on the default `prometheus_client` registry, so the multiprocess
collector in `libs/observability/http_metrics.py` exposes it with the HTTP metrics. A label
value never comes from a request: `record_outcome` and `observe_stage` refuse anything outside
`STAGES`, `OUTCOMES` and `ROLES` (a `ValueError` is a programming error, never reachable from
user input because the service passes constants and the verified role). Nothing here sees the
query, a vector, a clinic or a document identifier.
"""

from __future__ import annotations

from prometheus_client import Counter, Histogram

from libs.auth.roles import Role

STAGES: frozenset[str] = frozenset({"embed", "db", "total"})
OUTCOMES: frozenset[str] = frozenset({"ok", "empty", "denied", "unavailable", "query_too_long"})
ROLES: frozenset[str] = frozenset(role.value for role in Role)

# Seconds; edges on the read-path latency thresholds used elsewhere (0.2, 0.5) with finer buckets
# below them for the embed and db stages.
_STAGE_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 0.8, 1.0, 2.5, 5.0)

SEARCH_STAGE_SECONDS = Histogram(
    "knowledge_search_stage_seconds",
    "Seconds spent in one search stage (embed, db, total), by request outcome.",
    ["stage", "outcome"],
    buckets=_STAGE_BUCKETS,
)
SEARCH_REQUESTS = Counter(
    "knowledge_search_requests_total",
    "Search requests by outcome and caller role.",
    ["outcome", "role"],
)
SEARCH_TOP_SCORE = Histogram(
    "knowledge_search_top_score",
    "Top-1 cosine similarity of each search that returned results.",
    buckets=(0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0),
)
SEARCH_EMPTY = Counter("knowledge_search_empty_total", "Searches that returned no results.")
SEARCH_FALLBACK = Counter(
    "knowledge_search_fallback_total",
    "ANN searches that returned fewer than k rows and re-ran as an exact scan.",
)


def record_outcome(outcome: str, role: str) -> None:
    """Count one request; raises `ValueError` for a label outside the fixed sets."""
    if outcome not in OUTCOMES:
        raise ValueError("unknown search outcome label")
    if role not in ROLES:
        raise ValueError("unknown search role label")
    SEARCH_REQUESTS.labels(outcome=outcome, role=role).inc()


def observe_stage(stage: str, outcome: str, seconds: float) -> None:
    """Record one stage duration; raises `ValueError` for a label outside the fixed sets."""
    if stage not in STAGES:
        raise ValueError("unknown search stage label")
    if outcome not in OUTCOMES:
        raise ValueError("unknown search outcome label")
    SEARCH_STAGE_SECONDS.labels(stage=stage, outcome=outcome).observe(seconds)


__all__ = [
    "OUTCOMES",
    "ROLES",
    "SEARCH_EMPTY",
    "SEARCH_FALLBACK",
    "SEARCH_REQUESTS",
    "SEARCH_STAGE_SECONDS",
    "SEARCH_TOP_SCORE",
    "STAGES",
    "observe_stage",
    "record_outcome",
]
