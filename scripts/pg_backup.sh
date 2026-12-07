#!/usr/bin/env bash
# Backup tooling for the Postgres server before the Phase 4 image swap (D-01).
#
# Usage:
#   scripts/pg_backup.sh --check --dest DIR   read-only preflight: volume size,
#                                             free space, planned layout; writes nothing
#   scripts/pg_backup.sh --logical DIR        pg_dump -Fc of every database except
#                                             template0/template1/postgres, plus
#                                             pg_dumpall --globals-only, verified and
#                                             checksummed (postgres must be running)
#   scripts/pg_backup.sh --cold DIR           read-only tar of the data volume while
#                                             postgres is STOPPED (keeps slots, roles,
#                                             pg_control; a logical dump does not)
#
# Environment overrides: PG_CONTAINER (default smarthealth-postgres-1),
# PG_VOLUME (default smarthealth_postgres_data).
#
# DIR must lie OUTSIDE this repository: the files hold the full dataset and role
# password hashes (globals.sql), so they must never be committable. Files are
# created mode 0600 in a mode 0700 directory and their contents are never
# printed. Exit codes: 0 ok, 1 failure or insufficient space, 2 usage or a
# destination inside the repository, 3 --cold while postgres is running.
set -euo pipefail
umask 077

PG_CONTAINER="${PG_CONTAINER:-smarthealth-postgres-1}"
PG_VOLUME="${PG_VOLUME:-smarthealth_postgres_data}"
PG_IMAGE="postgres:15-trixie"

usage() {
  sed -n '2,20p' "$0"
}

die() {
  echo "ERROR: $2" >&2
  exit "$1"
}

resolve_abs() {
  # Absolute path of a possibly non-existent directory (nearest parent is resolved).
  local p="$1" tail=""
  case "$p" in
    /*) ;;
    *) p="$PWD/$p" ;;
  esac
  while [ ! -d "$p" ]; do
    tail="/$(basename "$p")$tail"
    p="$(dirname "$p")"
  done
  echo "$(cd "$p" && pwd -P)$tail"
}

refuse_inside_repo() {
  local dest="$1" script_dir repo
  script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
  repo="$(git -C "$script_dir" rev-parse --show-toplevel 2>/dev/null || true)"
  [ -n "$repo" ] || repo="$(cd "$script_dir/.." && pwd -P)"
  case "$dest/" in
    "$repo"/*) die 2 "destination $dest is inside the repository $repo; backups must be outside the repository" ;;
  esac
}

MODE=""
DEST=""
while [ $# -gt 0 ]; do
  case "$1" in
    --check)
      MODE="check"
      shift
      ;;
    --logical)
      MODE="logical"
      [ $# -ge 2 ] || die 2 "--logical needs a directory"
      DEST="$2"
      shift 2
      ;;
    --cold)
      MODE="cold"
      [ $# -ge 2 ] || die 2 "--cold needs a directory"
      DEST="$2"
      shift 2
      ;;
    --dest)
      [ $# -ge 2 ] || die 2 "--dest needs a directory"
      DEST="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      usage >&2
      die 2 "unknown argument: $1"
      ;;
  esac
done
[ -n "$MODE" ] || { usage >&2; die 2 "choose --check, --logical or --cold"; }
[ -n "$DEST" ] || die 2 "no destination directory given"

DEST_ABS="$(resolve_abs "$DEST")"
refuse_inside_repo "$DEST_ABS"

case "$MODE" in
  check)
    docker volume inspect "$PG_VOLUME" > /dev/null 2>&1 || die 1 "volume $PG_VOLUME not found"
    VOL_BYTES="$(docker run --rm --entrypoint du -v "$PG_VOLUME":/v:ro "$PG_IMAGE" -sb /v | awk '{print $1}')"
    [[ "$VOL_BYTES" =~ ^[0-9]+$ ]] || die 1 "could not measure volume size"
    EXISTING="$DEST_ABS"
    while [ ! -d "$EXISTING" ]; do
      EXISTING="$(dirname "$EXISTING")"
    done
    FREE_KB="$(df -Pk "$EXISTING" | awk 'NR==2 {print $4}')"
    FREE_BYTES=$((FREE_KB * 1024))
    echo "volume $PG_VOLUME size: $VOL_BYTES bytes"
    echo "free space at $DEST_ABS: $FREE_BYTES bytes"
    echo "planned layout under $DEST_ABS:"
    echo "  logical/<db>.dump, logical/globals.sql, logical/SHA256SUMS   (--logical)"
    echo "  cold/pgdata.tgz, cold/SHA256SUMS                             (--cold, postgres stopped)"
    if [ "$FREE_BYTES" -lt $((VOL_BYTES * 3)) ]; then
      die 1 "insufficient space: need at least three times the volume size"
    fi
    echo "preflight ok"
    ;;
  logical)
    mkdir -p "$DEST_ABS"
    chmod 700 "$DEST_ABS"
    DBS="$(docker exec -i "$PG_CONTAINER" sh -c \
      'psql -U "$POSTGRES_USER" -d postgres -At -c "SELECT datname FROM pg_database WHERE datname NOT IN ('"'"'template0'"'"','"'"'template1'"'"','"'"'postgres'"'"') ORDER BY datname"')"
    [ -n "$DBS" ] || die 1 "no databases listed from $PG_CONTAINER"
    : > "$DEST_ABS/SHA256SUMS"
    chmod 600 "$DEST_ABS/SHA256SUMS"
    for db in $DBS; do
      docker exec -i "$PG_CONTAINER" sh -c 'pg_dump -U "$POSTGRES_USER" -Fc "$1"' _ "$db" > "$DEST_ABS/$db.dump"
      chmod 600 "$DEST_ABS/$db.dump"
      # A readable archive lists a ';' header even when the database has no objects
      # (the legacy `smarthealth` database holds no tables), so verify the archive by
      # its header, not by a non-zero object count.
      LISTING="$(docker exec -i "$PG_CONTAINER" pg_restore --list < "$DEST_ABS/$db.dump")" \
        || die 1 "dump of $db is unreadable"
      printf '%s\n' "$LISTING" | grep -q '^; Archive created at' \
        || die 1 "dump of $db is empty or unreadable"
      ENTRIES="$(printf '%s\n' "$LISTING" | grep -vc '^;' || true)"
      echo "dumped $db ($(wc -c < "$DEST_ABS/$db.dump" | tr -d ' ') bytes, ${ENTRIES:-0} entries)"
    done
    docker exec -i "$PG_CONTAINER" sh -c 'pg_dumpall -U "$POSTGRES_USER" --globals-only' > "$DEST_ABS/globals.sql"
    chmod 600 "$DEST_ABS/globals.sql"
    [ -s "$DEST_ABS/globals.sql" ] || die 1 "globals dump is empty"
    echo "dumped globals ($(wc -c < "$DEST_ABS/globals.sql" | tr -d ' ') bytes)"
    (cd "$DEST_ABS" && shasum -a 256 ./*.dump ./globals.sql > SHA256SUMS)
    echo "wrote $DEST_ABS/SHA256SUMS"
    ;;
  cold)
    RUNNING="$(docker inspect -f '{{.State.Running}}' "$PG_CONTAINER" 2>/dev/null || echo missing)"
    if [ "$RUNNING" = "true" ]; then
      die 3 "postgres must be stopped (container $PG_CONTAINER is running)"
    fi
    mkdir -p "$DEST_ABS"
    chmod 700 "$DEST_ABS"
    docker run --rm --entrypoint tar -v "$PG_VOLUME":/v:ro -v "$DEST_ABS":/b "$PG_IMAGE" \
      --numeric-owner -czpf /b/pgdata.tgz -C /v .
    chmod 600 "$DEST_ABS/pgdata.tgz"
    (cd "$DEST_ABS" && shasum -a 256 ./pgdata.tgz >> SHA256SUMS)
    chmod 600 "$DEST_ABS/SHA256SUMS"
    echo "wrote $DEST_ABS/pgdata.tgz ($(wc -c < "$DEST_ABS/pgdata.tgz" | tr -d ' ') bytes)"
    ;;
esac
