#!/bin/sh
# Every end-to-end file on its own over a fresh seed, last name first.
#
# `make e2e` runs the files in one order over one database, so a file that leans on what an
# earlier one left behind passes there and fails here (review finding F-064).
# Run through `make e2e-alone`, which migrates and builds first.
set -u
cd "$(dirname "$0")/.." || exit 9

failed=""
# Named files alone, when given: `sh e2e/alone.sh e2e/spending.e2e.ts`.
files="$*"
if [ -z "$files" ]; then
  files=$(ls e2e/*.e2e.ts | sort -r)
fi

for file in $files; do
  echo "== $file"
  if ! (cd ../backend && DATABASE_URL="$E2E_DATABASE_URL" uv run python manage.py seed_demo --reset --e2e > /dev/null); then
    echo "The seed failed before $file."
    exit 2
  fi
  if ! pnpm exec playwright test "$file" --reporter=line; then
    failed="$failed $file"
  fi
done

if [ -n "$failed" ]; then
  echo "Failed alone:$failed"
  exit 1
fi
echo "Every file passes alone."
