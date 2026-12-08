#!/usr/bin/env bash
# Restores a snapshot of the external restic repository into a database that is not the one
# it came from, then checks the restored database against the manifest saved with it: every
# table's rows and digest, the receipts and their totals, and the last moment recorded.
# It exits non-zero on any difference.
#
#   ops/restore.sh [snapshot]          the latest when none is named
#
# Needs:
#   RESTORE_DATABASE_URL    where to restore; emptied first. Never the production database.
#   RESTIC_REPOSITORY, RESTIC_PASSWORD_FILE
# Optional:
#   DATABASE_URL            if set, the restore refuses to write into it
#   RESTORE_MEDIA_ROOT      where the attachments go, if the snapshot holds any
#   RESTORE_MANIFEST_OUT    where to keep a copy of the snapshot's manifest
#   PG_BIN                  the folder of PostgreSQL's tools of the server's major version,
#                           where PATH holds another
set -euo pipefail

: "${RESTORE_DATABASE_URL:?RESTORE_DATABASE_URL is not set}"
: "${RESTIC_REPOSITORY:?RESTIC_REPOSITORY is not set}"
if [[ -n "${DATABASE_URL:-}" && "$DATABASE_URL" == "$RESTORE_DATABASE_URL" ]]; then
  echo "refusing to restore over DATABASE_URL: restore into another database" >&2
  exit 2
fi
snapshot="${1:-latest}"

here="$(cd "$(dirname "$0")" && pwd)"
backend="$here/../backend"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

restic restore "$snapshot" --tag metc --host metc --target "$work"
found="$(find "$work" -type f -name database.dump -path '*/metc/*' | head -n 1)"
if [[ -z "$found" ]]; then
  echo "the snapshot holds no database dump" >&2
  exit 1
fi
dump_dir="$(dirname "$found")"

# A pg_restore of another major version than the target's writes what it cannot run.
pg="${PG_BIN:+$PG_BIN/}"
client_major="$("${pg}pg_restore" --version | sed -E 's/.*\(PostgreSQL\) ([0-9]+).*/\1/')"
server_major="$(( $("${pg}psql" "$RESTORE_DATABASE_URL" -Atc 'show server_version_num') / 10000 ))"
if [[ "$client_major" != "$server_major" ]]; then
  echo "pg_restore is PostgreSQL $client_major and the server $server_major: set PG_BIN" >&2
  exit 2
fi

# The target is emptied and filled from the dump alone.
"${pg}pg_restore" --clean --if-exists --no-owner --no-privileges --exit-on-error \
  --single-transaction --dbname="$RESTORE_DATABASE_URL" "$dump_dir/database.dump"

# The attachments folder is in every snapshot of the server, empty until attachments are
# built: a place to put them is asked for only when it holds something.
media="$work$(cat "$dump_dir/media_root" 2>/dev/null || true)"
if [[ -f "$dump_dir/media_root" && -n "$(find "$media" -type f -print -quit 2>/dev/null)" ]]; then
  # An explicit exit, not ${…:?}: after an expansion error bash 3.2 runs the trap above and
  # leaves its status, 0, so a caller would take the restore for done.
  if [[ -z "${RESTORE_MEDIA_ROOT:-}" ]]; then
    echo "the snapshot holds attachments: set RESTORE_MEDIA_ROOT" >&2
    exit 1
  fi
  mkdir -p "$RESTORE_MEDIA_ROOT"
  cp -R "$media/." "$RESTORE_MEDIA_ROOT/"
fi

if [[ -n "${RESTORE_MANIFEST_OUT:-}" ]]; then
  cp "$dump_dir/manifest.json" "$RESTORE_MANIFEST_OUT"
fi

(cd "$backend" && DATABASE_URL="$RESTORE_DATABASE_URL" uv run --frozen python manage.py \
  ledger_manifest --compare "$dump_dir/manifest.json")
