#!/usr/bin/env bash
# One encrypted backup of the database, and of the attachments once there are any, to the
# external restic repository. Run daily from the server's timer, and by ops/deploy before
# every change.
#
# Needs, from the server's environment file (never from the repository):
#   DATABASE_URL            the database to back up
#   RESTIC_REPOSITORY       the external store, at a provider other than the server's
#   RESTIC_PASSWORD_FILE    the repository key, kept apart from the server as well
# Optional:
#   MEDIA_ROOT              the attachments folder, backed up with the database if it exists
#   BACKUP_KEEP_DAILY       daily snapshots kept (default 30)
#   BACKUP_KEEP_MONTHLY     monthly snapshots kept (default 12)
#   BACKUP_PRUNE            0 leaves old snapshots alone. For a store whose credentials on
#                           this server may add and not delete: the pruning is then done
#                           from another machine, with other credentials (ops/README.md).
#
# Alongside the dump goes the ledger manifest: what every table holds, row count and digest,
# and the figures a person checks by eye. ops/restore.sh compares the restored database with it.
set -euo pipefail

: "${DATABASE_URL:?DATABASE_URL is not set}"
: "${RESTIC_REPOSITORY:?RESTIC_REPOSITORY is not set}"
if [[ -z "${RESTIC_PASSWORD_FILE:-}" && -z "${RESTIC_PASSWORD:-}" ]]; then
  echo "RESTIC_PASSWORD_FILE is not set" >&2
  exit 2
fi

here="$(cd "$(dirname "$0")" && pwd)"
backend="$here/../backend"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/metc"

# The dump and its manifest are read from one snapshot of the database, so they say the
# same moment however many collections are posted meanwhile.
(cd "$backend" && uv run --frozen python manage.py backup_dump "$work/metc")

paths=("$work/metc")
if [[ -n "${MEDIA_ROOT:-}" && -d "$MEDIA_ROOT" ]]; then
  media="$(cd "$MEDIA_ROOT" && pwd)"
  paths+=("$media")
  # The restore finds the attachments where the snapshot keeps them, under this path.
  echo "$media" > "$work/metc/media_root"
fi

restic snapshots >/dev/null 2>&1 || restic init
restic backup --tag metc --host metc "${paths[@]}"
if [[ "${BACKUP_PRUNE:-1}" != "0" ]]; then
  # Grouped by host and tag, not by the default host and paths: every backup sits under its
  # own temporary folder, so by path each snapshot was alone in its group and none was ever
  # removed (found 2026-12-10 in the restore test from R2).
  restic forget --tag metc --host metc --group-by host,tags --prune \
    --keep-daily "${BACKUP_KEEP_DAILY:-30}" --keep-monthly "${BACKUP_KEEP_MONTHLY:-12}"
fi
restic check
echo "backup done: $(restic snapshots --tag metc --host metc --latest 1 --json | python3 -c 'import json,sys; print(json.load(sys.stdin)[-1]["short_id"])')"
