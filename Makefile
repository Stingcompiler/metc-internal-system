# One set of commands for the developer, the agent and CI.
# Local runs default to debug mode; CI and production set the variables themselves.

export DJANGO_DEBUG ?= 1
DEV_DATABASE ?= metc_dev

.PHONY: e2e-alone setup dev dev-backend dev-frontend check check-backend check-frontend \
	test test-backend test-frontend build openapi matrix seed measure e2e restore-drill audit

# End-to-end tests use their own database, rebuilt from the synthetic seed on every run.
E2E_DATABASE_URL ?= postgres:///metc_e2e

setup:
	cd backend && uv sync --locked
	cd frontend && pnpm install --frozen-lockfile
	psql -d postgres -Atc "select 1 from pg_database where datname='$(DEV_DATABASE)'" | grep -q 1 \
		|| createdb $(DEV_DATABASE)
	cd backend && uv run python manage.py migrate

dev:
	$(MAKE) -j2 dev-backend dev-frontend

dev-backend:
	cd backend && uv run python manage.py runserver 127.0.0.1:8000

dev-frontend:
	cd frontend && pnpm dev

check: check-backend check-frontend

check-backend:
	cd backend && uv run ruff check .
	cd backend && uv run ruff format --check .
	cd backend && uv run mypy .
	cd backend && uv run python manage.py makemigrations --check --dry-run
	cd backend && DJANGO_DEBUG=0 DJANGO_SECRET_KEY=check-only-not-a-real-key-0123456789abcdefghijklmnopqrstuvwxyz \
		DJANGO_ALLOWED_HOSTS=example.org \
		uv run python manage.py check --deploy --fail-level WARNING
	cd backend && uv run python manage.py spectacular --validate --fail-on-warn \
		--file .openapi-check.yaml
	cd backend && diff -u ../docs/openapi.yaml .openapi-check.yaml \
		|| (echo "The API contract changed. Run 'make openapi' and commit docs/openapi.yaml."; exit 1)
	rm -f backend/.openapi-check.yaml
	cd backend && uv run python manage.py access_matrix | diff -u ../docs/04-permission-matrix.md - \
		|| (echo "The access matrix changed. Run 'make matrix' and commit docs/04-permission-matrix.md."; exit 1)

check-frontend:
	cd frontend && pnpm lint
	cd frontend && pnpm typecheck
	cd frontend && pnpm api:check \
		|| (echo "The API types are stale. Run 'make openapi' and commit the result."; exit 1)

test: test-backend test-frontend

test-backend:
	cd backend && uv run pytest

test-frontend:
	cd frontend && pnpm test

build:
	cd frontend && pnpm build

# Regenerate the committed API contract after changing an endpoint.
openapi:
	cd backend && uv run python manage.py spectacular --validate --fail-on-warn \
		--file ../docs/openapi.yaml
	cd frontend && pnpm api:types

# Regenerate the access matrix document after changing who may call an endpoint.
matrix:
	cd backend && uv run python manage.py access_matrix > ../docs/04-permission-matrix.md

# Synthetic accounts and departments for trying things locally. Wipes the dev database.
# The college at size: the demo accounts and directory, then synthetic students admitted,
# registered, given the semester's batch and half collected, through the offices' commands.
SEED_STUDENTS ?= 3000
seed:
	cd backend && uv run python manage.py migrate
	cd backend && uv run python manage.py seed_demo --reset
	cd backend && uv run python manage.py seed_volume --students $(SEED_STUDENTS)

# Times searching students, opening a file and its statement, and the reports, over HTTP.
measure:
	cd backend && uv run python manage.py measure

# Back up a database to a throwaway restic repository, restore it beside itself, and check
# the copy against its manifest. Needs restic, and a database holding at least one receipt.
DRILL_DATABASE_URL ?= postgres:///$(DEV_DATABASE)
# Known vulnerabilities in what the server and the browser run. Needs the network, and
# fails for an advisory nobody here introduced, so it is not part of `make check`: the
# weekly workflow runs it (.github/workflows/audit.yml).
audit:
	cd backend && uv export --frozen --no-dev --no-emit-project --format requirements-txt \
		| uvx pip-audit --strict --disable-pip -r /dev/stdin
	cd frontend && pnpm audit --prod

restore-drill:
	DATABASE_URL=$(DRILL_DATABASE_URL) ops/restore-drill.sh

# Drive the built interface against a real server and database, in a browser.
e2e:
	@if [ "$(E2E_DATABASE_URL)" = "postgres:///metc_e2e" ]; then \
		psql -d postgres -Atc "select 1 from pg_database where datname='metc_e2e'" | grep -q 1 \
			|| createdb metc_e2e; \
	fi
	cd backend && DATABASE_URL=$(E2E_DATABASE_URL) uv run python manage.py migrate
	cd backend && DATABASE_URL=$(E2E_DATABASE_URL) uv run python manage.py seed_demo --reset --e2e
	cd frontend && pnpm build
	cd frontend && E2E_DATABASE_URL=$(E2E_DATABASE_URL) pnpm exec playwright test

# Each end-to-end file alone over a fresh seed, last name first: what `make e2e` cannot
# see, a file that leans on an earlier one. Slow: weekly in the pipeline, and by hand.
e2e-alone:
	@if [ "$(E2E_DATABASE_URL)" = "postgres:///metc_e2e" ]; then \
		psql -d postgres -Atc "select 1 from pg_database where datname='metc_e2e'" | grep -q 1 \
			|| createdb metc_e2e; \
	fi
	cd backend && DATABASE_URL=$(E2E_DATABASE_URL) uv run python manage.py migrate
	cd frontend && pnpm build
	E2E_DATABASE_URL=$(E2E_DATABASE_URL) sh frontend/e2e/alone.sh
