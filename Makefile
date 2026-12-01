# One set of commands for the developer, the agent and CI.
# Local runs default to debug mode; CI and production set the variables themselves.

export DJANGO_DEBUG ?= 1
DEV_DATABASE ?= metc_dev

.PHONY: setup dev dev-backend dev-frontend check check-backend check-frontend \
	test test-backend test-frontend build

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

check-frontend:
	cd frontend && pnpm lint
	cd frontend && pnpm typecheck

test: test-backend test-frontend

test-backend:
	cd backend && uv run pytest

test-frontend:
	cd frontend && pnpm test

build:
	cd frontend && pnpm build
