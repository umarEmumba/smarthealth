"""A worker process killed mid-run never hides the previous generation (05-09 Task 2, ING-05, D-24, C6).

For each crash point the test ingests `network-appointment-policy` cleanly (generation G1 is
active), edits one word of it in the corpus copy, runs the ingestion again in a SUBPROCESS with
`KNOWLEDGE_TEST_CRASH_AT` set so the activity code calls `os._exit(137)`, and then checks the
store from the parent process: the active chunk set (id and content hash) and the visibility query
count are exactly G1's. A clean re-run then converges: it reports `replaced`, the active
generation holds the edited chunk's new hash, no (document_id, ordinal) appears twice among active
rows and no building generation remains.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from services.knowledge.activities import ingest as activities_module
from services.knowledge.activities.ingest import CRASH_ENV, CRASH_POINTS, _crash_point
from services.knowledge.repository.generations import ACTIVE_CHUNKS_SQL
from tests.knowledge.ingest.conftest import edit_clause
from tests.knowledge.ingest.crash_runner import RESULT_PREFIX

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[3]
DOCUMENT = "network-appointment-policy"
KILLED = 137

ACTIVE_SET_SQL = (
    "SELECT c.id::text, c.content_hash, c.document_id, c.ordinal FROM chunks c "
    "JOIN generations g ON g.id = c.generation_id "
    "WHERE g.status = 'active' AND g.source_kind = 'document' AND g.source_id = :sid "
    "ORDER BY c.document_id, c.ordinal"
)


def run_runner(schema: str, corpus_root: Path, crash_at: str | None) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if key != CRASH_ENV}
    env["OTEL_SDK_DISABLED"] = "true"
    if crash_at is not None:
        env[CRASH_ENV] = crash_at
    return subprocess.run(  # noqa: S603 - fixed argv, test-only
        [
            sys.executable,
            "-m",
            "tests.knowledge.ingest.crash_runner",
            "--schema",
            schema,
            "--document",
            DOCUMENT,
            "--corpus-root",
            str(corpus_root),
        ],
        env=env,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def outcome(process: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    assert process.returncode == 0, process.stderr[-2000:]
    lines = [line for line in process.stdout.splitlines() if line.startswith(RESULT_PREFIX)]
    assert len(lines) == 1, process.stdout[-2000:]
    return json.loads(lines[0].removeprefix(RESULT_PREFIX))


async def active_set(db: Any) -> list[tuple[str, str, str, str]]:
    async with db.session_factory() as session:
        rows = await session.execute(text(ACTIVE_SET_SQL), {"sid": DOCUMENT})
        return [tuple(row) for row in rows]


async def visible_count(db: Any) -> int:
    async with db.session_factory() as session:
        return (await session.execute(text(ACTIVE_CHUNKS_SQL))).scalar_one()


async def generation_counts(db: Any) -> dict[str, int]:
    async with db.session_factory() as session:
        rows = await session.execute(
            text("SELECT status, count(*) FROM generations WHERE source_id = :sid GROUP BY status"),
            {"sid": DOCUMENT},
        )
        return {status: count for status, count in rows}


@pytest.mark.parametrize("crash_at", CRASH_POINTS)
async def test_killed_run_keeps_the_previous_generation_visible_and_a_rerun_converges(
    crash_at: str, knowledge_schema: Any, corpus_copy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    schema = knowledge_schema.schema

    # G1: a clean first ingestion.
    assert outcome(run_runner(schema, corpus_copy, None))["status"] == "created"
    before = await active_set(knowledge_schema)
    assert len(before) > 8, "more than one embed batch, so after_embed_batch_1 is mid-embedding"
    visible_before = await visible_count(knowledge_schema)
    assert visible_before == len(before)

    # An edit of one word, then a run killed at `crash_at`.
    edit_clause(corpus_copy, DOCUMENT, "reservable period", "reservable window")
    killed = run_runner(schema, corpus_copy, crash_at)
    assert killed.returncode == KILLED, (killed.returncode, killed.stderr[-2000:])
    assert RESULT_PREFIX not in killed.stdout, "the process died before it could report"

    after_kill = await active_set(knowledge_schema)
    assert after_kill == before, "the visible chunk set (ids and hashes) is exactly G1's"
    assert await visible_count(knowledge_schema) == visible_before
    counts = await generation_counts(knowledge_schema)
    assert counts.get("active") == 1 and counts.get("building", 0) == 1, counts  # the staged new one

    # A clean re-run converges.
    done = outcome(run_runner(schema, corpus_copy, None))
    assert done["status"] == "replaced"
    after = await active_set(knowledge_schema)
    old_hashes = {row[1] for row in before}
    new_hashes = {row[1] for row in after}
    assert new_hashes - old_hashes, "the active generation holds the edited chunk's new hash"
    assert old_hashes & new_hashes, "unchanged chunks are carried over"
    keys = [(row[2], row[3]) for row in after]
    assert len(keys) == len(set(keys)), "no (document_id, ordinal) appears twice among active rows"
    counts = await generation_counts(knowledge_schema)
    assert counts.get("active") == 1 and counts.get("building", 0) == 0, counts
    assert await visible_count(knowledge_schema) == len(after)

    # Visible per-point numbers for the plan summary (read with -s or from the report).
    with capsys.disabled():
        print(f"[kill] {crash_at}: active chunks before={len(before)} after_kill={len(after_kill)} after_rerun={len(after)}")


def test_crash_point_exits_137_only_when_the_name_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    exits: list[int] = []

    def fake_exit(code: int) -> None:
        exits.append(code)

    monkeypatch.setattr(activities_module.os, "_exit", fake_exit)
    assert CRASH_POINTS == ("after_stage", "after_embed_batch_1", "before_activate")

    monkeypatch.delenv(CRASH_ENV, raising=False)
    for name in CRASH_POINTS:
        _crash_point(name)
    assert exits == [], "unset: never exits"

    monkeypatch.setenv(CRASH_ENV, "some_other_point")
    for name in CRASH_POINTS:
        _crash_point(name)
    assert exits == [], "a different point: never exits"

    monkeypatch.setenv(CRASH_ENV, "before_activate")
    for name in CRASH_POINTS:
        _crash_point(name)
    assert exits == [KILLED], "only the named point exits, with 137"

    monkeypatch.setenv(CRASH_ENV, "")
    _crash_point("before_activate")
    assert exits == [KILLED], "an empty value is the same as unset"
