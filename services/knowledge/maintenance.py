"""Retired-catalog maintenance CLI (Phase 7, plan 07-03, owner decision OD-7-1 b-and-c).

    python -m services.knowledge.maintenance purge-retired-catalog [--apply] [--reindex]
                                                    [--manifest PATH] [--archive PATH]
    python -m services.knowledge.maintenance archive-retired-catalog --archive PATH
    python -m services.knowledge.maintenance restore-purged-catalog --archive PATH [--apply]

Why: HNSW keeps traversing retired chunk rows although search never returns them, and the
retired catalog twins roughly halved recall on the live store. Catalog sources now keep zero
retired generations (`RETIRED_KEEP`), and `purge-retired-catalog` removes the ones that
exist today. Only 07-08 applies it, after a fresh backup and a second go/no-go.

Safety rules (every one is tested):

* A dry run is the default and deletes nothing; it prints counts.
* `--apply` needs `--archive` (exit 2 before any connection is opened). The archive is a
  gzip JSON-lines file, mode 0600, outside the repository, holding every column of each
  deleted generation and chunk row (embeddings included) and closed by a SHA-256 digest of
  the body. It is written to a temporary name, fsynced and renamed BEFORE the delete runs.
* The delete takes the fixed predicate `source_kind = 'catalog' AND status = 'retired'`,
  restricted to the ids it just locked and archived; one transaction compares the counts of
  every active, building and document generation and chunk before and after, and rolls back
  when any of them changed.
* `--manifest` holds generation ids and per-generation chunk counts only. A `--manifest` or
  `--archive` path inside the repository is refused (exit 2), as scripts/pg_backup.sh does.
* No chunk text, vector or name is printed or logged: stdout carries counts, paths and the
  digest only, as ONE JSON object on the last line; logs go to stderr.

Rollback for the purge (the Atlas rule: no destructive database change without one):

1. Primary, tested here: `restore-purged-catalog --archive PATH --apply` re-inserts, in one
   transaction, every archived generation whose id is absent, together with its chunks
   (`jsonb_populate_record` over the archive rows), so the rows equal the pre-purge rows
   column for column. A dry run (the default) verifies the archive and reports what would
   be restored. An archive whose digest or counts do not match is refused (exit 1), nothing
   is written.
2. Secondary: the pre-purge logical backup taken in 07-08 (scripts/pg_backup.sh).

`archive-retired-catalog` writes the same archive for every current retired catalog
generation and deletes nothing; 07-07 takes it before the keep-0 rule goes live, so the
pre-rollout retired generations stay restorable after the rule prunes them. Restored
retired rows are pruned again at their source's next change-bearing activation unless
`RETIRED_KEEP["catalog"]` is set back to 1 in code (see repository/generations.py).

Exit codes: 0 ok, 1 failure (an archive failing its digest or count check, a changed
invariant count, a database error), 2 usage (including a path inside the repository, an
existing archive path, or `--apply` without `--archive`).
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import gzip
import hashlib
import json
import logging
import os
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from services.knowledge.config import settings

logger = logging.getLogger("services.knowledge.maintenance")

SessionFactory = async_sessionmaker[AsyncSession]

ARCHIVE_FORMAT = "smarthealth-knowledge-retired-catalog-archive"
ARCHIVE_VERSION = 1
BATCH = 500

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2

_IDS = bindparam("ids", type_=ARRAY(PG_UUID(as_uuid=True)))

_SUMMARY_SQL = text(
    "SELECT g.source_id AS source_id, count(DISTINCT g.id) AS generations, count(c.id) AS chunks "
    "FROM generations g LEFT JOIN chunks c ON c.generation_id = g.id "
    "WHERE g.source_kind = 'catalog' AND g.status = 'retired' "
    "GROUP BY g.source_id ORDER BY g.source_id"
)
_LOCK_SQL = text(
    "SELECT id, source_id FROM generations "
    "WHERE source_kind = 'catalog' AND status = 'retired' ORDER BY id FOR UPDATE"
)
_PEEK_SQL = text(
    "SELECT id, source_id FROM generations "
    "WHERE source_kind = 'catalog' AND status = 'retired' ORDER BY id"
)
_GENERATION_ROWS_SQL = text("SELECT id, to_jsonb(g)::text AS doc FROM generations g WHERE g.id = ANY(:ids) ORDER BY g.id").bindparams(_IDS)
_CHUNK_ROWS_SQL = text(
    "SELECT c.generation_id AS generation_id, to_jsonb(c)::text AS doc FROM chunks c "
    "WHERE c.generation_id = ANY(:ids) ORDER BY c.id"
).bindparams(_IDS)
_CHUNK_COUNT_SQL = text("SELECT count(*) FROM chunks WHERE generation_id = ANY(:ids)").bindparams(_IDS)
_DELETE_SQL = text(
    "DELETE FROM generations WHERE source_kind = 'catalog' AND status = 'retired' "
    "AND id = ANY(:ids) RETURNING id"
).bindparams(_IDS)
_INVARIANT_SQL = text(
    "SELECT "
    "(SELECT count(*) FROM generations WHERE NOT (source_kind = 'catalog' AND status = 'retired')) AS generations, "
    "(SELECT count(*) FROM chunks WHERE generation_id IN "
    "(SELECT id FROM generations WHERE NOT (source_kind = 'catalog' AND status = 'retired'))) AS chunks"
)
_PRESENT_SQL = text("SELECT id FROM generations WHERE id = ANY(:ids)").bindparams(_IDS)
_RESTORE_GENERATION_SQL = text(
    "INSERT INTO generations SELECT * FROM jsonb_populate_record(NULL::generations, "
    "CAST(CAST(:row AS text) AS jsonb)) ON CONFLICT (id) DO NOTHING"
)
_RESTORE_CHUNK_SQL = text(
    "INSERT INTO chunks SELECT * FROM jsonb_populate_record(NULL::chunks, CAST(CAST(:row AS text) AS jsonb))"
)


class MaintenanceError(Exception):
    """A failure with a fixed reason. The message never carries row data."""


class ArchiveError(MaintenanceError):
    """The archive failed its format, count, scope or digest check."""


class InvariantError(MaintenanceError):
    """An active, building or document row count changed during the purge (rolled back)."""


@dataclass(frozen=True, slots=True)
class PurgeSummary:
    generations: int
    chunks: int
    by_source: dict[str, dict[str, int]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ArchiveInfo:
    path: str
    sha256: str
    generations: int
    chunks: int


@dataclass(frozen=True, slots=True)
class PurgeResult:
    generation_ids: list[str]
    chunks_deleted: int
    by_source: dict[str, int]
    archive: ArchiveInfo
    chunk_counts: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RestoreResult:
    archive_ok: bool
    generations: int = 0
    chunks: int = 0
    already_present: int = 0
    restorable: int = 0
    generations_restored: int = 0
    chunks_restored: int = 0


# ------------------------------------------------------------------------ path rules


def _repo_root() -> Path:
    here = Path(__file__).resolve().parent
    try:
        top = subprocess.run(  # noqa: S603
            ["git", "-C", str(here), "rev-parse", "--show-toplevel"],  # noqa: S607
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        ).stdout.strip()
        if top:
            return Path(top).resolve()
    except (OSError, subprocess.SubprocessError):
        pass
    return here.parents[1]


def _resolve_planned(path: str) -> Path:
    """Absolute path of a possibly non-existent file: the nearest existing parent is resolved."""
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        candidate = Path.cwd() / candidate
    tail: list[str] = []
    while not candidate.exists() and candidate != candidate.parent:
        tail.append(candidate.name)
        candidate = candidate.parent
    return candidate.resolve().joinpath(*reversed(tail))


def _check_outside_repo(path: str, label: str) -> Path:
    resolved = _resolve_planned(path)
    root = _repo_root()
    if resolved == root or root in resolved.parents:
        raise _Usage(f"{label} path is inside the repository; write it outside the repository")
    return resolved


class _Usage(Exception):
    """A usage error: exit 2 before any connection is opened."""


# --------------------------------------------------------------------- archive writer


def _line(payload: dict[str, Any]) -> bytes:
    return (json.dumps(payload, sort_keys=True, separators=(", ", ": ")) + "\n").encode()


def _row_line(table: str, doc: str) -> bytes:
    """One archive line; `doc` is the row exactly as `to_jsonb(...)::text` produced it."""
    return ('{"table": "' + table + '", "row": ' + doc + "}\n").encode()


async def _locked_or_peeked(session: AsyncSession, *, lock: bool) -> list[tuple[uuid.UUID, str]]:
    result = await session.execute(_LOCK_SQL if lock else _PEEK_SQL)
    return [(row.id, row.source_id) for row in result]


async def _stream(session: AsyncSession, statement: Any, ids: list[uuid.UUID]) -> AsyncIterator[Any]:
    result = await session.stream(statement, {"ids": ids}, execution_options={"yield_per": BATCH})
    async for row in result:
        yield row


async def _write_archive(
    session: AsyncSession, path: str, *, lock: bool
) -> tuple[ArchiveInfo, list[tuple[uuid.UUID, str]], dict[str, int]]:
    """Write the archive of every retired catalog generation and its chunks.

    Returns the info, the (id, source_id) list of the archived generations and the chunk
    count per generation id. The file is created with mode 0600 under a temporary name in
    the destination directory, fsynced and renamed into place.
    """
    destination = Path(path)
    generations = await _locked_or_peeked(session, lock=lock)
    ids = [generation_id for generation_id, _ in generations]
    chunk_total = (await session.execute(_CHUNK_COUNT_SQL, {"ids": ids})).scalar_one() if ids else 0

    temporary = destination.with_name(f".{destination.name}.tmp-{os.getpid()}")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    digest = hashlib.sha256()
    per_generation: dict[str, int] = {}
    try:
        with os.fdopen(descriptor, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as out:

            def emit(line: bytes) -> None:
                digest.update(line)
                out.write(line)

            emit(
                _line(
                    {
                        "format": ARCHIVE_FORMAT,
                        "version": ARCHIVE_VERSION,
                        "created_at": datetime.now(UTC).isoformat(),
                        "generations": len(ids),
                        "chunks": chunk_total,
                    }
                )
            )
            if ids:
                async for row in _stream(session, _GENERATION_ROWS_SQL, ids):
                    emit(_row_line("generations", row.doc))
                written = 0
                async for row in _stream(session, _CHUNK_ROWS_SQL, ids):
                    emit(_row_line("chunks", row.doc))
                    key = str(row.generation_id)
                    per_generation[key] = per_generation.get(key, 0) + 1
                    written += 1
                if written != chunk_total:
                    raise MaintenanceError("the chunk count changed while the archive was written")
            out.write(_line({"sha256": digest.hexdigest()}))
        with open(temporary, "rb") as written_file:
            os.fsync(written_file.fileno())
        os.replace(temporary, destination)
        directory = os.open(destination.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise
    return (
        ArchiveInfo(path=str(destination), sha256=digest.hexdigest(), generations=len(ids), chunks=chunk_total),
        generations,
        per_generation,
    )


async def write_archive(session: AsyncSession, path: str) -> ArchiveInfo:
    """Archive every retired catalog generation and its chunks (read only; no delete path)."""
    info, _, _ = await _write_archive(session, path, lock=False)
    return info


# ------------------------------------------------------------------- summary and purge


async def retired_catalog_summary(session_factory: SessionFactory) -> PurgeSummary:
    """Counts of the retired catalog generations and chunks, per source. Reads only."""
    async with session_factory() as session:
        rows = (await session.execute(_SUMMARY_SQL)).all()
    by_source = {
        row.source_id: {"generations": int(row.generations), "chunks": int(row.chunks)} for row in rows
    }
    return PurgeSummary(
        generations=sum(value["generations"] for value in by_source.values()),
        chunks=sum(value["chunks"] for value in by_source.values()),
        by_source=by_source,
    )


async def _invariant(session: AsyncSession) -> tuple[int, int]:
    row = (await session.execute(_INVARIANT_SQL)).one()
    return int(row.generations), int(row.chunks)


async def purge_retired_catalog(session_factory: SessionFactory, *, archive_path: str) -> PurgeResult:
    """Archive, then delete, every retired catalog generation (chunks cascade), in one transaction."""
    async with session_factory() as session, session.begin():
        before = await _invariant(session)
        info, generations, per_generation = await _write_archive(session, archive_path, lock=True)
        ids = [generation_id for generation_id, _ in generations]
        deleted = [row.id for row in (await session.execute(_DELETE_SQL, {"ids": ids}))] if ids else []
        if len(deleted) != len(ids):
            raise InvariantError("the purge removed a different number of generations than it archived")
        if await _invariant(session) != before:
            raise InvariantError("an active, building or document row count changed; the purge was rolled back")
        by_source: dict[str, int] = {}
        for generation_id, source_id in generations:
            by_source[source_id] = by_source.get(source_id, 0) + per_generation.get(str(generation_id), 0)
        return PurgeResult(
            generation_ids=[str(generation_id) for generation_id in ids],
            chunks_deleted=info.chunks,
            by_source=by_source,
            archive=info,
            chunk_counts={str(generation_id): per_generation.get(str(generation_id), 0) for generation_id in ids},
        )


async def archive_retired_catalog(session_factory: SessionFactory, *, archive_path: str) -> ArchiveInfo:
    """Write the archive in a read-only snapshot transaction; nothing is deleted."""
    async with session_factory() as session, session.begin():
        await session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
        return await write_archive(session, archive_path)


async def vacuum_chunks(database_url: str, *, reindex: bool, search_path: str | None = None) -> None:
    """VACUUM (ANALYZE) chunks, then optionally REINDEX CONCURRENTLY the HNSW index (autocommit)."""
    connect_args: dict[str, Any] = {}
    if search_path is not None:
        connect_args["server_settings"] = {"search_path": search_path}
    engine = create_async_engine(
        database_url,
        poolclass=NullPool,
        hide_parameters=True,
        isolation_level="AUTOCOMMIT",
        connect_args=connect_args,
    )
    try:
        async with engine.connect() as connection:
            await connection.execute(text("VACUUM (ANALYZE) chunks"))
            if reindex:
                await connection.execute(text("REINDEX INDEX CONCURRENTLY ix_chunks_embedding_hnsw"))
    finally:
        await engine.dispose()


# ---------------------------------------------------------------------- archive reader


@dataclass(slots=True)
class _Verified:
    generations: int
    chunks: int
    generation_ids: list[uuid.UUID]
    sha256: str


def _read_lines(path: str) -> Iterator[bytes]:
    try:
        with gzip.open(path, "rb") as source:
            yield from source
    except (OSError, EOFError) as exc:
        raise ArchiveError("the archive is unreadable or not a gzip file") from exc


def _decode(line: bytes) -> dict[str, Any]:
    try:
        value = json.loads(line)
    except ValueError as exc:
        raise ArchiveError("an archive line is not valid JSON") from exc
    if not isinstance(value, dict):
        raise ArchiveError("an archive line is not a JSON object")
    return value


def _walk(path: str) -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield ('header' | 'generations' | 'chunks', object) for the body, then ('digest', object).

    Digest verification happens here on every pass, so a file changed between the check and
    the restore is detected at the end of the apply pass (which then rolls back).
    """
    digest = hashlib.sha256()
    previous: bytes | None = None
    first = True
    for line in _read_lines(path):
        if previous is not None:
            digest.update(previous)
            doc = _decode(previous)
            if first:
                yield "header", doc
                first = False
            else:
                table = doc.get("table")
                if table not in ("generations", "chunks") or not isinstance(doc.get("row"), dict):
                    raise ArchiveError("an archive row line is malformed")
                yield table, doc["row"]
        previous = line
    if previous is None or first:
        raise ArchiveError("the archive has no header")
    tail = _decode(previous)
    if set(tail) != {"sha256"} or not isinstance(tail["sha256"], str):
        raise ArchiveError("the archive has no digest line")
    if tail["sha256"] != digest.hexdigest():
        raise ArchiveError("the archive digest does not match its body")
    yield "digest", tail


def _verify_archive(path: str) -> _Verified:
    header: dict[str, Any] | None = None
    ids: list[uuid.UUID] = []
    known: set[str] = set()
    chunk_count = 0
    seen_chunk = False
    digest = ""
    for kind, doc in _walk(path):
        if kind == "header":
            if doc.get("format") != ARCHIVE_FORMAT or doc.get("version") != ARCHIVE_VERSION:
                raise ArchiveError("the archive format or version is not supported")
            header = doc
        elif kind == "generations":
            if seen_chunk:
                raise ArchiveError("a generation row follows a chunk row")
            if doc.get("source_kind") != "catalog" or doc.get("status") != "retired":
                raise ArchiveError("the archive holds a generation that is not a retired catalog generation")
            try:
                generation_id = uuid.UUID(str(doc.get("id")))
            except ValueError as exc:
                raise ArchiveError("an archived generation has an invalid id") from exc
            if str(generation_id) in known:
                raise ArchiveError("an archived generation id appears twice")
            known.add(str(generation_id))
            ids.append(generation_id)
        elif kind == "chunks":
            seen_chunk = True
            if str(doc.get("generation_id")) not in known:
                raise ArchiveError("an archived chunk belongs to a generation that is not archived")
            chunk_count += 1
        else:
            digest = doc["sha256"]
    assert header is not None
    if header.get("generations") != len(ids) or header.get("chunks") != chunk_count:
        raise ArchiveError("the archive header counts do not match its rows")
    return _Verified(generations=len(ids), chunks=chunk_count, generation_ids=ids, sha256=digest)


async def restore_purged_catalog(
    session_factory: SessionFactory, archive_path: str, *, apply: bool
) -> RestoreResult:
    """Verify the archive, then (with `apply`) re-insert every absent generation and its chunks."""
    try:
        verified = _verify_archive(archive_path)
    except ArchiveError:
        logger.error("restore refused: the archive failed verification")
        return RestoreResult(archive_ok=False)

    async with session_factory() as session, session.begin():
        present = {
            str(row.id)
            for row in (await session.execute(_PRESENT_SQL, {"ids": verified.generation_ids}))
        }
        already = len(present)
        restorable = verified.generations - already
        if not apply:
            return RestoreResult(
                archive_ok=True,
                generations=verified.generations,
                chunks=verified.chunks,
                already_present=already,
                restorable=restorable,
            )
        restored = {"generations": 0, "chunks": 0}
        pending: list[dict[str, str]] = []
        pending_kind = ""

        async def flush() -> None:
            nonlocal pending
            if not pending:
                return
            statement = _RESTORE_GENERATION_SQL if pending_kind == "generations" else _RESTORE_CHUNK_SQL
            result = await session.execute(statement, pending)
            restored[pending_kind] += len(pending) if result.rowcount in (None, -1) else result.rowcount
            pending = []

        for kind, doc in _walk(archive_path):
            if kind not in ("generations", "chunks"):
                continue
            owner = str(doc["id"]) if kind == "generations" else str(doc["generation_id"])
            if owner in present:
                continue
            if kind != pending_kind:
                await flush()
                pending_kind = kind
            pending.append({"row": json.dumps(doc, sort_keys=True)})
            if len(pending) >= BATCH:
                await flush()
        await flush()
        generations_restored, chunks_restored = restored["generations"], restored["chunks"]
        # `_walk` raised ArchiveError above if the file changed since verification; reaching
        # this point means the digest of this pass matched, so the transaction may commit.
        if generations_restored != restorable:
            raise MaintenanceError("the restore inserted a different number of generations than expected")
        return RestoreResult(
            archive_ok=True,
            generations=verified.generations,
            chunks=verified.chunks,
            already_present=already,
            restorable=restorable,
            generations_restored=generations_restored,
            chunks_restored=chunks_restored,
        )


# ------------------------------------------------------------------------------- CLI


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m services.knowledge.maintenance",
        description="Purge, archive and restore the retired catalog generations (OD-7-1).",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    purge = commands.add_parser("purge-retired-catalog", help="delete retired catalog generations (dry run by default)")
    purge.add_argument("--apply", action="store_true", help="delete; requires --archive")
    purge.add_argument("--reindex", action="store_true", help="REINDEX INDEX CONCURRENTLY the HNSW index after the vacuum")
    purge.add_argument("--manifest", metavar="PATH", help="write generation ids and chunk counts (outside the repository)")
    purge.add_argument("--archive", metavar="PATH", help="restorable archive written before the delete")

    archive = commands.add_parser("archive-retired-catalog", help="write the archive; deletes nothing")
    archive.add_argument("--archive", metavar="PATH", required=True)

    restore = commands.add_parser("restore-purged-catalog", help="re-insert archived rows (dry run by default)")
    restore.add_argument("--archive", metavar="PATH", required=True)
    restore.add_argument("--apply", action="store_true")
    return parser


def _factory(database_url: str, search_path: str | None) -> tuple[Any, SessionFactory]:
    connect_args: dict[str, Any] = {}
    if search_path is not None:
        connect_args["server_settings"] = {"search_path": search_path}
    engine = create_async_engine(database_url, poolclass=NullPool, hide_parameters=True, connect_args=connect_args)
    return engine, async_sessionmaker(bind=engine, expire_on_commit=False)


def _write_manifest(path: Path, result: PurgeResult) -> None:
    body = {
        "generations": [
            {"id": generation_id, "chunks": result.chunk_counts.get(generation_id, 0)}
            for generation_id in result.generation_ids
        ]
    }
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        json.dump(body, handle, sort_keys=True)
        handle.write("\n")


async def _run(args: argparse.Namespace, database_url: str, search_path: str | None) -> tuple[int, dict[str, Any]]:
    engine, factory = _factory(database_url, search_path)
    try:
        if args.command == "restore-purged-catalog":
            restore = await restore_purged_catalog(factory, args.archive, apply=args.apply)
            payload = {
                "mode": "apply" if args.apply else "dry-run",
                "archive_ok": restore.archive_ok,
                "generations": restore.generations,
                "chunks": restore.chunks,
                "already_present": restore.already_present,
                "restorable": restore.restorable,
                "generations_restored": restore.generations_restored,
                "chunks_restored": restore.chunks_restored,
            }
            return (EXIT_OK if restore.archive_ok else EXIT_FAILED), payload

        if args.command == "archive-retired-catalog":
            info = await archive_retired_catalog(factory, archive_path=args.archive)
            return EXIT_OK, {
                "mode": "archive",
                "generations": info.generations,
                "chunks": info.chunks,
                "archive_path": info.path,
                "archive_sha256": info.sha256,
            }

        summary = await retired_catalog_summary(factory)
        if not args.apply:
            return EXIT_OK, {
                "mode": "dry-run",
                "generations": summary.generations,
                "chunks": summary.chunks,
                "by_source": summary.by_source,
            }
        result = await purge_retired_catalog(factory, archive_path=args.archive)
        payload = {
            "mode": "apply",
            "generations": summary.generations,
            "chunks": summary.chunks,
            "chunks_deleted": result.chunks_deleted,
            "deleted_generations": len(result.generation_ids),
            "by_source": result.by_source,
            "vacuum": False,
            "reindex": False,
            "manifest_path": None,
            "archive_path": result.archive.path,
            "archive_sha256": result.archive.sha256,
        }
        code = EXIT_OK
        if args.manifest:
            _write_manifest(Path(args.manifest), result)
            payload["manifest_path"] = args.manifest
        try:
            await vacuum_chunks(database_url, reindex=args.reindex, search_path=search_path)
            payload["vacuum"] = True
            payload["reindex"] = bool(args.reindex)
        except Exception as exc:  # the purge is committed; report the failed housekeeping
            logger.error("vacuum or reindex failed after the purge committed: %s", type(exc).__name__)
            payload["vacuum_error"] = type(exc).__name__
            code = EXIT_FAILED
        return code, payload
    finally:
        await engine.dispose()


def main(
    argv: Sequence[str] | None = None,
    *,
    database_url: str | None = None,
    search_path: str | None = None,
) -> int:
    """CLI entry. `database_url` and `search_path` are for tests that target a private schema."""
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    args = _parser().parse_args(argv)
    try:
        if args.command == "purge-retired-catalog":
            if args.apply and not args.archive:
                raise _Usage("--apply requires --archive")
            if args.manifest:
                _check_outside_repo(args.manifest, "--manifest")
                if _resolve_planned(args.manifest).exists():
                    raise _Usage("--manifest path already exists")
        if getattr(args, "archive", None):
            _check_outside_repo(args.archive, "--archive")
            exists = _resolve_planned(args.archive).exists()
            if exists and args.command != "restore-purged-catalog":
                raise _Usage("--archive path already exists; choose a new file")
            if not exists and args.command == "restore-purged-catalog":
                raise _Usage("--archive path does not exist")
    except _Usage as exc:
        print(json.dumps({"status": "error", "error_type": "Usage", "message": str(exc)}, sort_keys=True))
        return EXIT_USAGE

    try:
        code, payload = asyncio.run(_run(args, database_url or settings.database_url, search_path))
    except MaintenanceError as exc:
        logger.error("%s", exc)
        code, payload = EXIT_FAILED, {"status": "error", "error_type": type(exc).__name__}
    except Exception as exc:  # database unreachable and the like; never echo row data
        logger.error("maintenance failed: %s", type(exc).__name__)
        code, payload = EXIT_FAILED, {"status": "error", "error_type": type(exc).__name__}
    print(json.dumps(payload, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
