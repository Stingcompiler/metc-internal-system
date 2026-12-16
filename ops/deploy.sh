#!/usr/bin/env bash
# Changes what runs on the college's server to the commit checked out here.
#
#   ops/deploy.sh
#
# In order, stopping at the first failure:
#   1. build the images, tagged with the commit
#   2. back up the database as it stands, whenever it holds the system's tables
#   3. apply the migrations, which keep the previous version working (CLAUDE.md §5), and
#      refresh the grants of metc_app, the role the running system connects as
#   4. start the new version
#   5. wait until the API answers its health check through Caddy
#
# Going back is starting the previous commit's images, with METC_VERSION in .env set to that
# commit (ops/DEPLOY.md): set on the command line alone, the nightly backup and the next
# `docker compose up -d` would take the newer version again.
# The migrations stay, since they were written for the previous version to run on.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
[[ -f .env ]] || { echo "no .env: copy .env.example and fill it in" >&2; exit 2; }
# The images are tagged with the commit and built from the tree: a change not committed
# would ship under a commit that does not hold it, and going back to that tag would not
# find it. Files git does not track, .env among them, are not looked at.
if [[ -n "$(git status --porcelain --untracked-files=no)" ]]; then
  echo "changes not committed in $root: commit or discard them first" >&2
  git status --short --untracked-files=no >&2
  exit 2
fi
domain="$(sed -n 's/^METC_DOMAIN=//p' .env)"
: "${domain:?METC_DOMAIN is not set in .env}"

METC_VERSION="$(git rev-parse --short HEAD)"
export METC_VERSION
echo "deploying $METC_VERSION to $domain"

docker compose build

docker compose up -d --wait --wait-timeout 120 db
# Backed up whenever the database holds the system's tables, whether or not the backend is
# running: a backend that stopped or keeps restarting is when a fix is deployed. Only an
# answer that the tables are not there skips it; a question that fails backs up all the same.
empty="$(docker compose exec -T db psql -U metc -d metc -tAc \
  "SELECT to_regclass('public.audit_auditevent') IS NULL" 2>/dev/null || echo unknown)"
if [[ "$empty" == "t" ]]; then
  echo "an empty database: no backup before the first start"
else
  docker compose run --rm backup
fi

# As the owner of the tables: the migrations, then the grants of the role the system runs as.
docker compose run --rm migrate
docker compose up -d --remove-orphans --wait --wait-timeout 180

for _ in $(seq 1 30); do
  if curl -fsS --max-time 5 "https://$domain/api/v1/health/" >/dev/null; then
    # What runs now, for everything started without this script: the nightly backup's
    # `docker compose run` would otherwise ask for the image tagged `local`, which no deploy builds.
    if grep -q '^METC_VERSION=' .env; then
      sed -i "s/^METC_VERSION=.*/METC_VERSION=$METC_VERSION/" .env
    else
      echo "METC_VERSION=$METC_VERSION" >> .env
    fi
    echo "$METC_VERSION answers at https://$domain"
    exit 0
  fi
  sleep 2
done
echo "the new version does not answer at https://$domain/api/v1/health/" >&2
exit 1
