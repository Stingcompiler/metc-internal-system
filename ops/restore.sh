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

# The target is emptied and filled from the dump alone.
pg_restore --clean --if-exists --no-owner --no-privileges --exit-on-error \
  --single-transaction --dbname="$RESTORE_DATABASE_URL" "$dump_dir/database.dump"

if [[ -f "$dump_dir/media_root" ]]; then
  : "${RESTORE_MEDIA_ROOT:?the snapshot holds attachments: set RESTORE_MEDIA_ROOT}"
  mkdir -p "$RESTORE_MEDIA_ROOT"
  cp -R "$work$(cat "$dump_dir/media_root")/." "$RESTORE_MEDIA_ROOT/"
fi

if [[ -n "${RESTORE_MANIFEST_OUT:-}" ]]; then
  cp "$dump_dir/manifest.json" "$RESTORE_MANIFEST_OUT"
fi

(cd "$backend" && DATABASE_URL="$RESTORE_DATABASE_URL" uv run --frozen python manage.py \
  ledger_manifest --compare "$dump_dir/manifest.json")
