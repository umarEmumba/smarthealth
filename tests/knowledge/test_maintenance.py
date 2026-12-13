"""Retired-catalog maintenance CLI: purge, archive, restore (07-03, OD-7-1 b-and-c).

Every test runs on the `knowledge_schema` fixture (a private schema in knowledge_db), so
the live `public` tables are never touched. "Unchanged" is proven with row snapshots
(id, xmin) and, for the restore, with `to_jsonb(row)::text` so embeddings are compared in SQL.
"""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import stat
import subprocess
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from services.knowledge.maintenance import (
    archive_retired_catalog,
    main,
    purge_retired_catalog,
    restore_purged_catalog,
    retired_catalog_summary,
    vacuum_chunks,
)
from tests.knowledge.conftest import KnowledgeTestDB

pytestmark = pytest.mark.integration

MODEL = "sentence-transformers/all-MiniLM-L6-v2"
REPO = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True).stdout.strip())


def _vector(index: int) -> str:
    values = [0.0] * 384
    values[index % 384] = 1.0
    values[(index + 7) % 384] = 0.25
    return "[" + ",".join(str(v) for v in values) + "]"


async def _generation(db: KnowledgeTestDB, kind: str, source: str, status: str) -> uuid.UUID:
    async with db.session_factory() as session, session.begin():
        row = await session.execute(
            text(
                "INSERT INTO generations (source_kind, source_id, status, activated_at, candidate_keys) "
                "VALUES (:k, :s, :st, CASE WHEN :st = 'building' THEN NULL ELSE now() END, "
                "CAST('[[\"x\",\"record\"]]' AS jsonb)) RETURNING id"
            ),
            {"k": kind, "s": source, "st": status},
        )
        return row.scalar_one()


async def _chunks(db: KnowledgeTestDB, generation: uuid.UUID, kind: str, count: int, *, seed: int) -> None:
    async with db.session_factory() as session, session.begin():
        for i in range(count):
            catalog = kind == "catalog"
            ordinal = "record" if (catalog and i == 0) else (f"record-{i + 1}" if catalog else f"p1/{i}")
            body = f"secret-free body {seed}-{i}"
            await session.execute(
                text(
                    "INSERT INTO chunks (generation_id, document_id, ordinal, page, section, clinic_id, audience, "
                    "model, dimension, chunker_version, content_hash, text, token_count, embedding) VALUES "
                    "(:g, :d, :o, :p, 'Intro', NULL, 'public', :m, 384, 'chunker-1', :h, :t, 3, "
                    "CAST(:e AS vector))"
                ),
                {
                    "g": generation,
                    "d": f"entity-{seed}",
                    "o": ordinal,
                    "p": None if catalog else 1,
                    "m": MODEL,
                    "h": hashlib.sha256(body.encode()).hexdigest(),
                    "t": body,
                    "e": _vector(seed * 10 + i),
                },
            )


@pytest.fixture
async def seeded(knowledge_schema: KnowledgeTestDB) -> KnowledgeTestDB:
    db = knowledge_schema
    active = await _generation(db, "catalog", "providers", "active")
    await _chunks(db, active, "catalog", 2, seed=1)
    retired = await _generation(db, "catalog", "providers", "retired")
    await _chunks(db, retired, "catalog", 3, seed=2)
    doc_active = await _generation(db, "document", "doc-a", "active")
    await _chunks(db, doc_active, "document", 2, seed=3)
    doc_retired = await _generation(db, "document", "doc-a", "retired")
    await _chunks(db, doc_retired, "document", 2, seed=4)
    building = await _generation(db, "catalog", "clinics", "building")
    await _chunks(db, building, "catalog", 1, seed=5)
    return db


async def _rows(db: KnowledgeTestDB, sql: str, **params: object) -> list[tuple]:
    async with db.session_factory() as session:
        return [tuple(row) for row in (await session.execute(text(sql), params)).all()]


async def _xmins(db: KnowledgeTestDB, *, retired_catalog: bool) -> list[tuple]:
    """(table, id, xmin) of the rows that must never change (everything except retired catalog)."""
    operator = "" if retired_catalog else "NOT "
    return await _rows(
        db,
        "SELECT 'g', g.id::text, g.xmin::text FROM generations g "
        f"WHERE {operator}(g.source_kind = 'catalog' AND g.status = 'retired') "
        "UNION ALL SELECT 'c', c.id::text, c.xmin::text FROM chunks c JOIN generations g ON g.id = c.generation_id "
        f"WHERE {operator}(g.source_kind = 'catalog' AND g.status = 'retired') ORDER BY 1, 2",
    )


async def _dump(db: KnowledgeTestDB, *, retired_catalog: bool) -> list[tuple]:
    operator = "" if retired_catalog else "NOT "
    return await _rows(
        db,
        "SELECT 'g', g.id::text, to_jsonb(g)::text FROM generations g "
        f"WHERE {operator}(g.source_kind = 'catalog' AND g.status = 'retired') "
        "UNION ALL SELECT 'c', c.id::text, to_jsonb(c)::text FROM chunks c JOIN generations g ON g.id = c.generation_id "
        f"WHERE {operator}(g.source_kind = 'catalog' AND g.status = 'retired') ORDER BY 1, 2",
    )


async def _counts(db: KnowledgeTestDB) -> tuple[int, int]:
    return (
        (await _rows(db, "SELECT count(*) FROM generations"))[0][0],
        (await _rows(db, "SELECT count(*) FROM chunks"))[0][0],
    )


def _url(db: KnowledgeTestDB) -> str:
    return db.engine.url.render_as_string(hide_password=False)


def _cli(db: KnowledgeTestDB, *argv: str) -> int:
    return main(list(argv), database_url=_url(db), search_path=f"{db.schema},public")


# ------------------------------------------------------------------------- dry run


async def test_dry_run_deletes_nothing(seeded: KnowledgeTestDB) -> None:
    before = await _dump(seeded, retired_catalog=True), await _dump(seeded, retired_catalog=False)
    summary = await retired_catalog_summary(seeded.session_factory)
    assert (summary.generations, summary.chunks) == (1, 3)
    assert summary.by_source == {"providers": {"generations": 1, "chunks": 3}}
    assert (await _dump(seeded, retired_catalog=True), await _dump(seeded, retired_catalog=False)) == before


async def test_cli_dry_run_prints_counts_and_deletes_nothing(
    seeded: KnowledgeTestDB, capsys: pytest.CaptureFixture[str]
) -> None:
    before = await _counts(seeded)
    code = await asyncio.to_thread(_cli, seeded, "purge-retired-catalog")
    assert code == 0
    last = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert last == {"mode": "dry-run", "generations": 1, "chunks": 3, "by_source": {"providers": {"generations": 1, "chunks": 3}}}
    assert await _counts(seeded) == before


# -------------------------------------------------------------------------- apply


async def test_apply_deletes_only_retired_catalog_generations(seeded: KnowledgeTestDB, tmp_path: Path) -> None:
    kept = await _xmins(seeded, retired_catalog=False)
    result = await purge_retired_catalog(seeded.session_factory, archive_path=str(tmp_path / "a.jsonl.gz"))
    assert len(result.generation_ids) == 1 and result.chunks_deleted == 3
    assert result.by_source == {"providers": 3}
    assert await _rows(seeded, "SELECT count(*) FROM generations WHERE source_kind = 'catalog' AND status = 'retired'") == [(0,)]
    assert await _xmins(seeded, retired_catalog=False) == kept
    assert (await _counts(seeded)) == (4, 7)  # 4 generations left; 2 + 2 + 2 + 1 chunks
    assert await _rows(seeded, "SELECT status, count(*) FROM generations GROUP BY 1 ORDER BY 1") == [
        ("active", 2),
        ("building", 1),
        ("retired", 1),
    ]


async def test_second_apply_deletes_nothing(seeded: KnowledgeTestDB, tmp_path: Path) -> None:
    await purge_retired_catalog(seeded.session_factory, archive_path=str(tmp_path / "a.jsonl.gz"))
    before = await _counts(seeded)
    again = await purge_retired_catalog(seeded.session_factory, archive_path=str(tmp_path / "b.jsonl.gz"))
    assert again.generation_ids == [] and again.chunks_deleted == 0
    assert await _counts(seeded) == before


async def test_apply_archive_is_private_and_closed_by_a_digest(seeded: KnowledgeTestDB, tmp_path: Path) -> None:
    path = tmp_path / "a.jsonl.gz"
    result = await purge_retired_catalog(seeded.session_factory, archive_path=str(path))
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    lines = gzip.open(path, "rb").read().splitlines(keepends=True)
    header = json.loads(lines[0])
    assert (header["generations"], header["chunks"]) == (1, 3)
    assert json.loads(lines[-1]) == {"sha256": result.archive.sha256}
    assert hashlib.sha256(b"".join(lines[:-1])).hexdigest() == result.archive.sha256
    assert len(lines) == 1 + 1 + 3 + 1
    assert not list(tmp_path.glob(".*tmp*"))


# ------------------------------------------------------------------- usage errors


async def test_manifest_inside_the_repository_is_refused(seeded: KnowledgeTestDB, tmp_path: Path) -> None:
    before = await _counts(seeded)
    manifest = REPO / "x-manifest-must-not-exist.json"
    code = await asyncio.to_thread(
        _cli, seeded, "purge-retired-catalog", "--apply", "--manifest", str(manifest), "--archive", str(tmp_path / "a.jsonl.gz")
    )
    assert code == 2
    assert not manifest.exists() and not (tmp_path / "a.jsonl.gz").exists()
    assert await _counts(seeded) == before


async def test_apply_without_an_archive_is_refused(seeded: KnowledgeTestDB) -> None:
    before = await _counts(seeded)
    assert await asyncio.to_thread(_cli, seeded, "purge-retired-catalog", "--apply") == 2
    assert await _counts(seeded) == before


async def test_archive_inside_the_repository_is_refused(seeded: KnowledgeTestDB, tmp_path: Path) -> None:
    before = await _counts(seeded)
    inside = REPO / "a-archive-must-not-exist.jsonl.gz"
    assert await asyncio.to_thread(_cli, seeded, "purge-retired-catalog", "--apply", "--archive", str(inside)) == 2
    assert await asyncio.to_thread(_cli, seeded, "archive-retired-catalog", "--archive", str(inside)) == 2
    assert await asyncio.to_thread(_cli, seeded, "restore-purged-catalog", "--archive", str(inside)) == 2
    assert not inside.exists()
    assert await _counts(seeded) == before


async def test_manifest_holds_ids_and_counts_only(seeded: KnowledgeTestDB, tmp_path: Path) -> None:
    manifest = tmp_path / "m.json"
    code = await asyncio.to_thread(
        _cli,
        seeded,
        "purge-retired-catalog",
        "--apply",
        "--manifest",
        str(manifest),
        "--archive",
        str(tmp_path / "a.jsonl.gz"),
    )
    assert code == 0
    body = json.loads(manifest.read_text())
    assert list(body) == ["generations"]
    assert all(set(entry) == {"id", "chunks"} for entry in body["generations"])
    assert [entry["chunks"] for entry in body["generations"]] == [3]
    assert stat.S_IMODE(manifest.stat().st_mode) == 0o600
    assert "secret-free" not in manifest.read_text()


# --------------------------------------------------------------------------- restore


async def test_restore_returns_the_purged_rows_exactly(seeded: KnowledgeTestDB, tmp_path: Path) -> None:
    pre_purge = await _dump(seeded, retired_catalog=True)
    assert len(pre_purge) == 4  # one generation and three chunks
    kept = await _xmins(seeded, retired_catalog=False)
    archive = tmp_path / "a.jsonl.gz"
    await purge_retired_catalog(seeded.session_factory, archive_path=str(archive))
    assert await _dump(seeded, retired_catalog=True) == []

    restored = await restore_purged_catalog(seeded.session_factory, str(archive), apply=True)
    assert (restored.archive_ok, restored.generations_restored, restored.chunks_restored) == (True, 1, 3)
    assert await _dump(seeded, retired_catalog=True) == pre_purge
    assert await _rows(
        seeded,
        "SELECT source_kind, status FROM generations WHERE id::text = :i",
        i=next(row[1] for row in pre_purge if row[0] == "g"),
    ) == [("catalog", "retired")]
    assert await _xmins(seeded, retired_catalog=False) == kept


async def test_restore_dry_run_writes_nothing(seeded: KnowledgeTestDB, tmp_path: Path) -> None:
    archive = tmp_path / "a.jsonl.gz"
    await purge_retired_catalog(seeded.session_factory, archive_path=str(archive))
    before = await _counts(seeded)
    report = await restore_purged_catalog(seeded.session_factory, str(archive), apply=False)
    assert (report.archive_ok, report.generations, report.chunks) == (True, 1, 3)
    assert (report.already_present, report.restorable) == (0, 1)
    assert (report.generations_restored, report.chunks_restored) == (0, 0)
    assert await _counts(seeded) == before


async def test_second_restore_inserts_nothing(seeded: KnowledgeTestDB, tmp_path: Path) -> None:
    archive = tmp_path / "a.jsonl.gz"
    await purge_retired_catalog(seeded.session_factory, archive_path=str(archive))
    await restore_purged_catalog(seeded.session_factory, str(archive), apply=True)
    before = await _dump(seeded, retired_catalog=True)
    again = await restore_purged_catalog(seeded.session_factory, str(archive), apply=True)
    assert (again.already_present, again.restorable) == (1, 0)
    assert (again.generations_restored, again.chunks_restored) == (0, 0)
    assert await _dump(seeded, retired_catalog=True) == before


def _rewrite(source: Path, target: Path, change) -> None:  # type: ignore[no-untyped-def]
    lines = gzip.open(source, "rb").read().splitlines(keepends=True)
    target.write_bytes(gzip.compress(b"".join(change(lines))))


async def test_tampered_archive_is_refused(seeded: KnowledgeTestDB, tmp_path: Path) -> None:
    archive = tmp_path / "a.jsonl.gz"
    await purge_retired_catalog(seeded.session_factory, archive_path=str(archive))
    before = await _counts(seeded)

    def alter_row(lines: list[bytes]) -> list[bytes]:
        lines[2] = lines[2].replace(b"secret-free", b"tampered-bod")
        return lines

    def alter_count(lines: list[bytes]) -> list[bytes]:
        header = json.loads(lines[0])
        header["chunks"] += 1
        lines[0] = (json.dumps(header, sort_keys=True) + "\n").encode()
        lines[-1] = (json.dumps({"sha256": hashlib.sha256(b"".join(lines[:-1])).hexdigest()}) + "\n").encode()
        return lines

    def drop_chunk(lines: list[bytes]) -> list[bytes]:
        del lines[-2]
        lines[-1] = (json.dumps({"sha256": hashlib.sha256(b"".join(lines[:-1])).hexdigest()}) + "\n").encode()
        return lines

    for name, change in (("row", alter_row), ("count", alter_count), ("drop", drop_chunk)):
        bad = tmp_path / f"bad-{name}.jsonl.gz"
        _rewrite(archive, bad, change)
        report = await restore_purged_catalog(seeded.session_factory, str(bad), apply=True)
        assert report.archive_ok is False and report.chunks_restored == 0 and report.generations_restored == 0
        assert await asyncio.to_thread(_cli, seeded, "restore-purged-catalog", "--archive", str(bad), "--apply") == 1
    notgzip = tmp_path / "junk.jsonl.gz"
    notgzip.write_bytes(b"not an archive")
    assert (await restore_purged_catalog(seeded.session_factory, str(notgzip), apply=True)).archive_ok is False
    assert await _counts(seeded) == before


async def test_archive_with_a_foreign_row_is_refused(seeded: KnowledgeTestDB, tmp_path: Path) -> None:
    archive = tmp_path / "a.jsonl.gz"
    await purge_retired_catalog(seeded.session_factory, archive_path=str(archive))

    def make_active(lines: list[bytes]) -> list[bytes]:
        lines[1] = lines[1].replace(b'"status": "retired"', b'"status": "active"')
        lines[-1] = (json.dumps({"sha256": hashlib.sha256(b"".join(lines[:-1])).hexdigest()}) + "\n").encode()
        return lines

    bad = tmp_path / "bad.jsonl.gz"
    _rewrite(archive, bad, make_active)  # digest recomputed: only the scope check can refuse it
    assert (await restore_purged_catalog(seeded.session_factory, str(bad), apply=True)).archive_ok is False
    assert await _rows(seeded, "SELECT count(*) FROM generations WHERE source_kind = 'catalog' AND status = 'active'") == [(1,)]


# --------------------------------------------------------------------------- archive


async def test_archive_command_deletes_nothing(seeded: KnowledgeTestDB, tmp_path: Path) -> None:
    summary = await retired_catalog_summary(seeded.session_factory)
    before_xmin = await _xmins(seeded, retired_catalog=True), await _xmins(seeded, retired_catalog=False)
    path = tmp_path / "pre-roll.jsonl.gz"
    info = await archive_retired_catalog(seeded.session_factory, archive_path=str(path))
    assert (info.generations, info.chunks) == (summary.generations, summary.chunks)
    header = json.loads(gzip.open(path, "rb").readline())
    assert (header["generations"], header["chunks"]) == (summary.generations, summary.chunks)
    assert (await _xmins(seeded, retired_catalog=True), await _xmins(seeded, retired_catalog=False)) == before_xmin
    report = await restore_purged_catalog(seeded.session_factory, str(path), apply=False)
    assert (report.archive_ok, report.already_present, report.restorable) == (True, info.generations, 0)


async def test_existing_archive_path_is_never_overwritten(seeded: KnowledgeTestDB, tmp_path: Path) -> None:
    path = tmp_path / "keep.jsonl.gz"
    path.write_bytes(b"precious")
    assert await asyncio.to_thread(_cli, seeded, "archive-retired-catalog", "--archive", str(path)) == 2
    assert path.read_bytes() == b"precious"


# ---------------------------------------------------------------------------- vacuum


async def test_vacuum_and_reindex_run_on_an_autocommit_connection(seeded: KnowledgeTestDB) -> None:
    await vacuum_chunks(_url(seeded), reindex=True, search_path=f"{seeded.schema},public")
    valid = await _rows(
        seeded,
        "SELECT i.indisvalid FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE c.relname = 'ix_chunks_embedding_hnsw' AND n.nspname = :s",
        s=seeded.schema,
    )
    assert valid == [(True,)]
