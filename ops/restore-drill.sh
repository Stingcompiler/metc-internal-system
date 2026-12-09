#!/usr/bin/env bash
# The restore test, end to end, on this machine or in CI: back up DATABASE_URL to a
# throwaway restic repository, restore the snapshot into a new database beside it, and
# check it against its manifest. Then check that a posted receipt still cannot be changed
# there, and that one added record makes the comparison fail, so a pass proves something.
# Last, a second backup checks that the old snapshot is forgotten.
#
#   DATABASE_URL=postgres:///metc_e2e ops/restore-drill.sh
#
# The monthly test on the trial environment is ops/restore.sh against the real repository.
set -euo pipefail

: "${DATABASE_URL:?DATABASE_URL is not set}"
here="$(cd "$(dirname "$0")" && pwd)"
backend="$here/../backend"
drill="$(mktemp -d)"
target_name="metc_restore_drill"
# The same server and credentials, another database: postgres:///metc_dev keeps its three slashes.
target="$(python3 -c 'import sys, urllib.parse as u; url, name = sys.argv[1:]; p = u.urlsplit(url); print(url[: len(url) - len(p.path) - len(p.query) - (1 if p.query else 0)] + "/" + name + ("?" + p.query if p.query else ""))' "$DATABASE_URL" "$target_name")"

cleanup() {
  "${PG_BIN:+$PG_BIN/}psql" "$DATABASE_URL" -qc "drop database if exists $target_name" >/dev/null || true
  rm -rf "$drill"
}
trap cleanup EXIT

export RESTIC_REPOSITORY="$drill/repository"
export RESTIC_PASSWORD_FILE="$drill/key"
head -c 32 /dev/urandom | base64 > "$RESTIC_PASSWORD_FILE"
# As on the server: an attachments folder that exists and holds nothing yet. A restore
# once refused such a snapshot, asking where to put attachments it did not have.
export MEDIA_ROOT="$drill/media"
mkdir -p "$MEDIA_ROOT"

"$here/backup.sh"

"${PG_BIN:+$PG_BIN/}psql" "$DATABASE_URL" -qc "drop database if exists $target_name" >/dev/null
"${PG_BIN:+$PG_BIN/}psql" "$DATABASE_URL" -qc "create database $target_name" >/dev/null
RESTORE_DATABASE_URL="$target" RESTORE_MANIFEST_OUT="$drill/manifest.json" "$here/restore.sh"

# The rules the database keeps came back with it: a posted receipt still cannot be changed.
if "${PG_BIN:+$PG_BIN/}psql" "$target" -qc "update payments_receipt set total = total + 1 where id = (select min(id) from payments_receipt)" >/dev/null 2>&1; then
  echo "a posted receipt could be changed in the restored copy: its triggers did not come back" >&2
  exit 1
fi

# The comparison notices a single record the snapshot does not hold.
"${PG_BIN:+$PG_BIN/}psql" "$target" -qc "insert into audit_auditevent (action, object_type, object_id, summary, data, at) values ('drill.extra', '', '', 'restore drill', '{}', now())" >/dev/null
if (cd "$backend" && DATABASE_URL="$target" uv run --frozen python manage.py \
  ledger_manifest --compare "$drill/manifest.json" >/dev/null 2>&1); then
  echo "an added record was not noticed: the restore check proves nothing" >&2
  exit 1
fi
# Old snapshots are forgotten. Each backup sits under its own temporary folder, so grouped by
# path every snapshot was alone in its group and none was ever removed (found 2026-12-10, with
# 13 snapshots in 13 groups). A second backup the same day, kept one a day and one a month,
# leaves one. The policy must be one the snapshots fill: restic keeps the oldest snapshot as well
# while there are fewer days than --keep-daily asks for, so the default 30 would keep both.
BACKUP_KEEP_DAILY=1 BACKUP_KEEP_MONTHLY=1 "$here/backup.sh" >/dev/null
kept="$(restic snapshots --tag metc --host metc --json | python3 -c 'import json, sys; print(len(json.load(sys.stdin)))')"
if [[ "$kept" != "1" ]]; then
  echo "two backups the same day left $kept snapshots: old snapshots are never forgotten" >&2
  exit 1
fi
echo "restore drill passed: the restored copy matched its manifest, kept its rules, an added record did not match, and old snapshots are forgotten"
