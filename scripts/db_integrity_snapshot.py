"""Before/after data-intact check for the Postgres server (plan 04-01, D-02).

Phase 4 swaps the Postgres image under a live data volume. This script records
what the server holds (database list, exact table row counts, extensions, roles,
replication slots, Kafka Connect connector states) and compares two such
recordings, so "no data was lost" is a checked fact, not a belief.

Two subcommands:

    python scripts/db_integrity_snapshot.py capture \\
        --container smarthealth-postgres-1 \\
        [--connect-container smarthealth-connect-1] --out PATH

    python scripts/db_integrity_snapshot.py diff BEFORE AFTER \\
        [--expect-new-db DB]... [--expect-new-role ROLE]... [--cdc-only]

Design rules:

* Standard library only. Every SQL statement runs through `docker exec -i
  <container> sh -c 'psql -U "$POSTGRES_USER" ...'`, so authentication is the
  container's local socket and the user name comes from the container's own
  environment. No password is read, printed or written by this script.
* Only names, counts, versions and states are recorded. No row content and no
  role password column is ever selected (T-04-01).
* Row counts are exact (`SELECT count(*)` per table); `n_live_tup` is an
  estimate and is never used.
* Slot and connector states are compared for EQUALITY with the recorded
  baseline, never against an assumed "healthy" state. The stack was already
  degraded when Phase 4 started (every `dbz_*` slot is `lost`), so a `lost`
  slot in the baseline must still read `lost` afterwards (research Pitfall 2,
  owner-acknowledged criterion).
* Row counts of tables a running application writes to change on their own.
  Take the authoritative before/after snapshots with the writers stopped, or
  use `--cdc-only` to compare just slots and connectors.

Exit codes: capture 0 on success and 1 on failure; diff 0 when intact, 1 when
any difference is found, 2 on unreadable input.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PSQL_SHELL = 'psql -U "$POSTGRES_USER" -At -F "|" -v ON_ERROR_STOP=1 -d "$1"'
FIELD_SEP = "|"

# Fixed reason tokens, so two captures taken under the same Connect condition
# compare equal (no free-text error message ever enters the record).
UNREACHABLE_NOT_GIVEN = "not-given"
UNREACHABLE_NOT_RUNNING = "not-running"
UNREACHABLE_CURL_MISSING = "curl-missing"
UNREACHABLE_REQUEST_FAILED = "request-failed"

CONNECT_URL = "http://localhost:8083/connectors?expand=status"

SQL_DATABASES = (
    "SELECT datname FROM pg_database "
    "WHERE datname NOT IN ('template0', 'template1') ORDER BY datname"
)
SQL_TABLES = (
    "SELECT schemaname, tablename FROM pg_tables "
    "WHERE schemaname NOT IN ('pg_catalog', 'information_schema') "
    "ORDER BY schemaname, tablename"
)
SQL_EXTENSIONS = "SELECT extname, extversion FROM pg_extension ORDER BY extname"
SQL_ROLES = "SELECT rolname FROM pg_roles ORDER BY rolname"
SQL_SLOTS = (
    "SELECT slot_name, active, coalesce(wal_status, '') "
    "FROM pg_replication_slots ORDER BY slot_name"
)


class SnapshotError(RuntimeError):
    """A docker or psql call failed; the message carries no credentials."""


def run_sql(container: str, database: str, sql: str) -> list[list[str]]:
    """Run one SQL statement in `container` and return its rows as string lists.

    The statement goes in on stdin; the database name is a positional argument
    of the inner shell, never interpolated into the command line.
    """
    proc = subprocess.run(
        ["docker", "exec", "-i", container, "sh", "-c", PSQL_SHELL, "_", database],
        input=sql,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise SnapshotError(
            f"psql failed in {container}/{database} (exit {proc.returncode}): "
            f"{proc.stderr.strip().splitlines()[-1] if proc.stderr.strip() else 'no output'}"
        )
    return [line.split(FIELD_SEP) for line in proc.stdout.splitlines() if line != ""]


def _quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _connectors(connect_container: str | None) -> dict[str, Any]:
    if not connect_container:
        return {"unreachable": UNREACHABLE_NOT_GIVEN}
    state = subprocess.run(
        ["docker", "inspect", "-f", "{{.State.Running}}", connect_container],
        capture_output=True,
        text=True,
        check=False,
    )
    if state.returncode != 0 or state.stdout.strip() != "true":
        return {"unreachable": UNREACHABLE_NOT_RUNNING}
    proc = subprocess.run(
        ["docker", "exec", connect_container, "curl", "-s", "-f", CONNECT_URL],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode in (126, 127):
        return {"unreachable": UNREACHABLE_CURL_MISSING}
    if proc.returncode != 0:
        return {"unreachable": UNREACHABLE_REQUEST_FAILED}
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"unreachable": UNREACHABLE_REQUEST_FAILED}
    if not isinstance(payload, dict):
        return {"unreachable": UNREACHABLE_REQUEST_FAILED}
    result: dict[str, Any] = {}
    for name, body in sorted(payload.items()):
        status = body.get("status", {}) if isinstance(body, dict) else {}
        tasks = status.get("tasks", []) if isinstance(status, dict) else []
        result[name] = {
            "connector": (status.get("connector") or {}).get("state", "UNKNOWN"),
            "tasks": [str(t.get("state", "UNKNOWN")) for t in tasks],
        }
    return result


def capture(container: str, connect_container: str | None) -> dict[str, Any]:
    """Record the server state as a JSON-serialisable dict (no row content)."""
    version = run_sql(container, "postgres", "SHOW server_version")[0][0]
    databases: dict[str, Any] = {}
    for (dbname,) in run_sql(container, "postgres", SQL_DATABASES):
        tables: dict[str, int] = {}
        for schema, table in run_sql(container, dbname, SQL_TABLES):
            count_sql = f"SELECT count(*) FROM {_quote_ident(schema)}.{_quote_ident(table)}"
            tables[f"{schema}.{table}"] = int(run_sql(container, dbname, count_sql)[0][0])
        extensions = {name: ver for name, ver in run_sql(container, dbname, SQL_EXTENSIONS)}
        databases[dbname] = {"tables": tables, "extensions": extensions}
    roles = [row[0] for row in run_sql(container, "postgres", SQL_ROLES)]
    slots = [
        {"slot_name": name, "active": active, "wal_status": wal_status}
        for name, active, wal_status in run_sql(container, "postgres", SQL_SLOTS)
    ]
    return {
        "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "server_version": version,
        "databases": databases,
        "roles": sorted(roles),
        "replication_slots": slots,
        "connectors": _connectors(connect_container),
    }


def _major(version: str) -> str:
    return version.split(".", 1)[0]


def compare(
    before: dict[str, Any],
    after: dict[str, Any],
    *,
    expect_new_dbs: list[str] | None = None,
    expect_new_roles: list[str] | None = None,
    cdc_only: bool = False,
) -> list[str]:
    """Return every difference between two captures; an empty list means intact."""
    expect_new_dbs = expect_new_dbs or []
    expect_new_roles = expect_new_roles or []
    diffs: list[str] = []

    if not cdc_only:
        bv, av = str(before.get("server_version", "")), str(after.get("server_version", ""))
        if _major(bv) != _major(av):
            diffs.append(f"server major version changed: {bv} -> {av}")
        elif bv != av:
            print(f"info: server minor version changed: {bv} -> {av}")

        bdbs: dict[str, Any] = before.get("databases", {})
        adbs: dict[str, Any] = after.get("databases", {})
        for name in sorted(set(bdbs) - set(adbs)):
            diffs.append(f"database missing after: {name}")
        for name in sorted(set(adbs) - set(bdbs)):
            if name not in expect_new_dbs:
                diffs.append(f"unexpected new database: {name}")
        for name in expect_new_dbs:
            if name in bdbs:
                diffs.append(f"declared new database already existed before: {name}")
            elif name not in adbs:
                diffs.append(f"declared new database missing after: {name}")
        for name in sorted(set(bdbs) & set(adbs)):
            btables = bdbs[name].get("tables", {})
            atables = adbs[name].get("tables", {})
            for table in sorted(set(btables) - set(atables)):
                diffs.append(f"table missing after: {name}.{table}")
            for table in sorted(set(atables) - set(btables)):
                diffs.append(f"unexpected new table: {name}.{table}")
            for table in sorted(set(btables) & set(atables)):
                if btables[table] != atables[table]:
                    diffs.append(
                        f"row count changed: {name}.{table} {btables[table]} -> {atables[table]}"
                    )
            bext = bdbs[name].get("extensions", {})
            aext = adbs[name].get("extensions", {})
            if bext != aext:
                diffs.append(f"extensions changed in {name}: {bext} -> {aext}")

        broles = set(before.get("roles", []))
        aroles = set(after.get("roles", []))
        for role in sorted(broles - aroles):
            diffs.append(f"role missing after: {role}")
        for role in sorted(aroles - broles):
            if role not in expect_new_roles:
                diffs.append(f"unexpected new role: {role}")
        for role in expect_new_roles:
            if role in broles:
                diffs.append(f"declared new role already existed before: {role}")
            elif role not in aroles:
                diffs.append(f"declared new role missing after: {role}")

    if before.get("replication_slots") != after.get("replication_slots"):
        diffs.append(
            "replication slots differ: "
            f"{json.dumps(before.get('replication_slots'), sort_keys=True)} -> "
            f"{json.dumps(after.get('replication_slots'), sort_keys=True)}"
        )
    if before.get("connectors") != after.get("connectors"):
        diffs.append(
            "connector states differ: "
            f"{json.dumps(before.get('connectors'), sort_keys=True)} -> "
            f"{json.dumps(after.get('connectors'), sort_keys=True)}"
        )
    return diffs


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    cap = sub.add_parser("capture", help="record the server state as JSON")
    cap.add_argument("--container", required=True, help="postgres container name")
    cap.add_argument("--connect-container", default=None, help="Kafka Connect container name")
    cap.add_argument("--out", required=True, help="output JSON path")
    dif = sub.add_parser("diff", help="compare two captures")
    dif.add_argument("before")
    dif.add_argument("after")
    dif.add_argument("--expect-new-db", action="append", default=[], metavar="DB")
    dif.add_argument("--expect-new-role", action="append", default=[], metavar="ROLE")
    dif.add_argument("--cdc-only", action="store_true", help="compare only slots and connectors")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.command == "capture":
        try:
            snapshot = capture(args.container, args.connect_container)
        except (SnapshotError, OSError) as exc:
            print(f"capture failed: {exc}", file=sys.stderr)
            return 1
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(snapshot, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        total = sum(len(d["tables"]) for d in snapshot["databases"].values())
        print(f"captured {len(snapshot['databases'])} databases, {total} tables -> {out}")
        return 0
    try:
        before = json.loads(Path(args.before).read_text(encoding="utf-8"))
        after = json.loads(Path(args.after).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"cannot read snapshot: {exc}", file=sys.stderr)
        return 2
    diffs = compare(
        before,
        after,
        expect_new_dbs=args.expect_new_db,
        expect_new_roles=args.expect_new_role,
        cdc_only=args.cdc_only,
    )
    if diffs:
        for line in diffs:
            print(f"DIFF: {line}")
        return 1
    print("intact")
    return 0


if __name__ == "__main__":
    sys.exit(main())
