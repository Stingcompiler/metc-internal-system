# The backend as it runs on the college's server: gunicorn behind Caddy, with what the
# backups need beside it: pg_dump and pg_restore of the server's PostgreSQL 16, and restic.
# Built from the repository root: docker compose build.
FROM python:3.14-slim-trixie

COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /usr/local/bin/uv
ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_NO_SYNC=1 \
    PG_BIN=/usr/lib/postgresql/16/bin \
    DJANGO_DEBUG=0

# Debian's own client is a newer PostgreSQL than the server's, and a newer dump does not
# restore into 16: the client comes from PostgreSQL's own repository, at 16.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl restic \
    && install -d /usr/share/postgresql-common/pgdg \
    && curl -fsSL -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
        https://www.postgresql.org/media/keys/ACCC4CF8.asc \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt trixie-pgdg main" \
        > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client-16 \
    && apt-get purge -y curl \
    && apt-get autoremove -y \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/ ./
COPY ops/ /app/ops/

RUN useradd --system --uid 10001 --home-dir /app metc && mkdir -p /app/media && chown -R metc /app
USER metc
ENV PATH=/app/backend/.venv/bin:$PATH

EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --retries=6 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/v1/health/', timeout=4)"
# Its settings, the request time among them, are in backend/gunicorn.conf.py.
CMD ["gunicorn", "config.wsgi"]
