#!/usr/bin/env bash
# Rollback helper for the Phase 4 Postgres image swap (D-05, rollback step 2).
#
# Usage:
#   scripts/pg_restore_volume.sh                     DRY RUN: print the rollback
#                                                    sequence, run nothing
#   scripts/pg_restore_volume.sh --apply --from TARBALL --confirm-volume NAME [--volume NAME]
#
# --apply restores the cold tarball written by `scripts/pg_backup.sh --cold` into
# the EXISTING named volume (default smarthealth_postgres_data). It requires
# --confirm-volume to equal the target volume and the postgres container to be
# stopped. Before changing anything it saves the volume's current contents to
# pre-restore-<UTC timestamp>.tgz next to the tarball. It empties the volume
# contents but never deletes or recreates the named volume, so Compose keeps
# using the same volume name.
#
# Environment override: PG_CONTAINER (default smarthealth-postgres-1).
# Exit codes: 0 ok (or dry run), 1 failure, 2 usage or confirmation mismatch,
# 3 postgres is running.
set -euo pipefail
umask 077

PG_CONTAINER="${PG_CONTAINER:-smarthealth-postgres-1}"
PG_IMAGE="postgres:15-trixie"
DEFAULT_VOLUME="smarthealth_postgres_data"

usage() {
  sed -n '2,17p' "$0"
}

die() {
  echo "ERROR: $2" >&2
  exit "$1"
}

print_sequence() {
  echo "Rollback sequence (D-05):"
  echo "  step 1: set the postgres image back to $PG_IMAGE in infra/docker-compose.yml, then"
  echo "          docker compose -f infra/docker-compose.yml up -d --no-deps postgres"
  echo "          (same major and base, so the existing volume opens as it is)"
  echo "  step 2: only if data is damaged:"
  echo "          docker compose -f infra/docker-compose.yml stop -t 120 postgres"
  echo "          scripts/pg_restore_volume.sh --apply --from <pgdata.tgz> --confirm-volume $DEFAULT_VOLUME"
  echo "          then repeat step 1"
}

APPLY=0
FROM=""
CONFIRM=""
VOLUME="$DEFAULT_VOLUME"
while [ $# -gt 0 ]; do
  case "$1" in
    --apply)
      APPLY=1
      shift
      ;;
    --from)
      [ $# -ge 2 ] || die 2 "--from needs a tarball path"
      FROM="$2"
      shift 2
      ;;
    --confirm-volume)
      [ $# -ge 2 ] || die 2 "--confirm-volume needs a volume name"
      CONFIRM="$2"
      shift 2
      ;;
    --volume)
      [ $# -ge 2 ] || die 2 "--volume needs a volume name"
      VOLUME="$2"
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

if [ "$APPLY" -ne 1 ]; then
  echo "DRY RUN: nothing was run"
  print_sequence
  exit 0
fi

[ -n "$FROM" ] || die 2 "--apply needs --from TARBALL"
[ -n "$CONFIRM" ] || die 2 "--apply needs --confirm-volume $VOLUME"
[ "$CONFIRM" = "$VOLUME" ] || die 2 "--confirm-volume '$CONFIRM' does not equal the target volume '$VOLUME'"
[ -f "$FROM" ] || die 1 "tarball not found: $FROM"

RUNNING="$(docker inspect -f '{{.State.Running}}' "$PG_CONTAINER" 2>/dev/null || echo missing)"
if [ "$RUNNING" = "true" ]; then
  die 3 "postgres must be stopped (container $PG_CONTAINER is running)"
fi

FROM_ABS="$(cd "$(dirname "$FROM")" && pwd -P)/$(basename "$FROM")"
FROM_DIR="$(dirname "$FROM_ABS")"
FROM_NAME="$(basename "$FROM_ABS")"
SAVE_NAME="pre-restore-$(date -u +%Y%m%dT%H%M%SZ).tgz"

docker run --rm --entrypoint tar -v "$VOLUME":/v:ro -v "$FROM_DIR":/b "$PG_IMAGE" \
  --numeric-owner -czpf "/b/$SAVE_NAME" -C /v .
chmod 600 "$FROM_DIR/$SAVE_NAME"
echo "saved current volume contents to $FROM_DIR/$SAVE_NAME"

docker run --rm --entrypoint sh -v "$VOLUME":/v -v "$FROM_DIR":/b:ro "$PG_IMAGE" \
  -c 'find /v -mindepth 1 -delete && tar --numeric-owner -xzpf "/b/$1" -C /v' _ "$FROM_NAME"
echo "restored $FROM_NAME into volume $VOLUME"
print_sequence
