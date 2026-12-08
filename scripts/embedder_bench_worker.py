"""Measure one embedding model inside its own container (plan 04-11, D-07, KNW-03).

Runs INSIDE the embedder image, as the image user, started by `scripts/embedder_bench.py` with
`--network none --memory 768m --memory-swap 768m --cpus 2`. It builds the same
`libs.embedding.FastembedBackend` the embedder service uses, from the EMBEDDER_* environment,
and prints exactly one JSON object: load time, throughput on chunks of about 250 tokens, warm
query latency, dimension and norm checks, sanity-set hit@1 with and without the query
instruction, peak RSS and the cgroup memory peak. It prints no passage or query text.

The helper functions are pure and import no third-party package, so the host tests load this
module without the `embedder` extra; the backend is imported inside `main` only.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import resource
import sys
import time
from pathlib import Path
from typing import Any, Protocol

CHUNK_TOKEN_MIN = 240
CHUNK_TOKEN_MAX = 260
WARMUP_QUERIES = 5
NORM_TOLERANCE = 1e-3
CGROUP_PEAK = Path("/sys/fs/cgroup/memory.peak")

# Fixed vocabulary: clinic-operations words only, so the text is synthetic and carries no
# person or patient data. The same seed gives the same chunks for both models.
VOCABULARY = (
    "appointment provider clinic schedule patient booking slot reminder cancellation "
    "reception billing insurance referral laboratory sample telemedicine visit summary "
    "waiting room front desk guardian consent prescription pharmacy imaging location "
    "calendar specialist invoice portal message notification interpreter parking entrance "
    "morning afternoon weekday holiday approval payment coverage document identity form "
    "follow up review request update confirm reschedule available earliest policy hours"
).split()


class TokenCounter(Protocol):
    def token_count(self, text: str) -> int: ...


def make_chunks(backend: TokenCounter, n: int, target_tokens: int, seed: int) -> list[str]:
    """Deterministic clinic-operations chunks whose token count is 240 to 260 (target 250)."""
    rng = random.Random(seed)  # noqa: S311  # nosemgrep: insecure-random  (benchmark text, not a secret)
    chunks: list[str] = []
    for _ in range(n):
        words: list[str] = []
        while backend.token_count(" ".join(words)) < CHUNK_TOKEN_MIN:
            words.extend(rng.choice(VOCABULARY) for _ in range(max(1, target_tokens // 25)))
        # Step down a word at a time if the coarse growth overshot the upper bound.
        while len(words) > 1 and backend.token_count(" ".join(words)) > CHUNK_TOKEN_MAX:
            words.pop()
        chunks.append(" ".join(words))
    return chunks


def percentile(values: list[float], p: float) -> float:
    """Linear-interpolation percentile, p in [0, 100]."""
    if not values:
        raise ValueError("percentile of an empty list")
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (len(ordered) - 1) * (p / 100.0)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return float(ordered[int(rank)])
    return float(ordered[low] + (ordered[high] - ordered[low]) * (rank - low))


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def hit_at_1(
    chunk_vectors: list[list[float]], query_vectors: list[list[float]], labels: list[int]
) -> int:
    """Number of queries whose highest-cosine chunk is the labelled one (labels are chunk indexes)."""
    if len(query_vectors) != len(labels):
        raise ValueError("one label per query is required")
    hits = 0
    for vector, label in zip(query_vectors, labels, strict=True):
        scores = [_cosine(vector, chunk) for chunk in chunk_vectors]
        if scores.index(max(scores)) == label:
            hits += 1
    return hits


def peak_rss_mib() -> float:
    """Peak resident set of this process in MiB (ru_maxrss is KiB on Linux)."""
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def cgroup_peak_mib() -> float | None:
    """The container cgroup's memory high-water mark in MiB, or None when the file is absent."""
    try:
        return int(CGROUP_PEAK.read_text(encoding="utf-8").strip()) / (1024 * 1024)
    except (OSError, ValueError):
        return None


def vector_checks(vectors: list[list[float]], dim: int) -> dict[str, Any]:
    """Dimension and unit-norm check over every vector."""
    bad_dim = sum(1 for v in vectors if len(v) != dim)
    max_dev = max((abs(math.sqrt(sum(x * x for x in v)) - 1.0) for v in vectors), default=0.0)
    return {
        "dim_ok": bad_dim == 0,
        "norm_ok": max_dev <= NORM_TOLERANCE,
        "max_norm_deviation": max_dev,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="measure one embedding model in this container")
    parser.add_argument("--label", required=True)
    parser.add_argument("--chunks", type=int, default=128)
    parser.add_argument("--chunk-tokens", type=int, default=250)
    parser.add_argument("--queries", type=int, default=200)
    parser.add_argument("--sanity", required=True, help="path to embedder_sanity_set.json")
    args = parser.parse_args(argv)

    from libs.embedding import FastembedBackend  # noqa: PLC0415
    from services.embedder.config import EmbedderSettings  # noqa: PLC0415

    settings = EmbedderSettings()
    started = time.perf_counter()
    backend = FastembedBackend(
        settings.model_name,
        settings.model_path,
        settings.model_revision,
        threads=settings.threads,
        batch_size=settings.batch_size,
    )
    backend.warm()
    load_seconds = time.perf_counter() - started

    sanity = json.loads(Path(args.sanity).read_text(encoding="utf-8"))

    # Throughput: one embed call over all chunks, the internal batch is EMBEDDER_BATCH_SIZE.
    chunks = make_chunks(backend, args.chunks, args.chunk_tokens, seed=20261208)
    token_counts = [backend.token_count(c) for c in chunks]
    started = time.perf_counter()
    chunk_vectors, _ = backend.embed(chunks)
    embed_seconds = time.perf_counter() - started
    throughput = len(chunks) / embed_seconds

    # Warm query latency: the model's instruction plus a short question, one text per call.
    questions = [q["text"] for q in sanity["queries"]]
    for i in range(WARMUP_QUERIES):
        backend.embed([backend.query_instruction + questions[i % len(questions)]])
    latencies_ms: list[float] = []
    for i in range(args.queries):
        text = backend.query_instruction + questions[i % len(questions)]
        t0 = time.perf_counter()
        backend.embed([text])
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)

    # Sanity hit@1 with and without the instruction; passages in document mode.
    passages = [c["text"] for c in sanity["chunks"]]
    ids = [c["id"] for c in sanity["chunks"]]
    labels = [ids.index(q["relevant"]) for q in sanity["queries"]]
    passage_vectors, _ = backend.embed(passages)
    with_instruction, _ = backend.embed([backend.query_instruction + q for q in questions])
    without_instruction, _ = backend.embed(questions)

    checks = vector_checks(
        chunk_vectors + passage_vectors + with_instruction + without_instruction, backend.dim
    )

    result = {
        "label": args.label,
        "model": backend.model_id,
        "revision": backend.revision,
        "dim": backend.dim,
        "threads": settings.threads,
        "batch_size": settings.batch_size,
        "chunks": len(chunks),
        "chunk_tokens_mean": sum(token_counts) / len(token_counts),
        "chunk_tokens_min": min(token_counts),
        "chunk_tokens_max": max(token_counts),
        "load_seconds": load_seconds,
        "embed_seconds": embed_seconds,
        "throughput_chunks_per_s": throughput,
        "query_count": len(latencies_ms),
        "query_p50_ms": percentile(latencies_ms, 50),
        "query_p95_ms": percentile(latencies_ms, 95),
        "dim_ok": checks["dim_ok"],
        "norm_ok": checks["norm_ok"],
        "max_norm_deviation": checks["max_norm_deviation"],
        "hit_at_1_with_instruction": hit_at_1(passage_vectors, with_instruction, labels),
        "hit_at_1_without_instruction": hit_at_1(passage_vectors, without_instruction, labels),
        "sanity_queries": len(labels),
        "peak_rss_mib": peak_rss_mib(),
        "cgroup_peak_mib": cgroup_peak_mib(),
    }
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
