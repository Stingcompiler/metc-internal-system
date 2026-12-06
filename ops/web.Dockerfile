# The interface, built once and served by Caddy with the API behind it.
# Built from the repository root: docker compose build.
FROM node:26-slim AS build
RUN npm install -g pnpm@12.4.2
WORKDIR /app/frontend
COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY frontend/ ./
COPY ops/security-headers.json /app/ops/security-headers.json
RUN pnpm build

FROM caddy:2
COPY ops/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /app/frontend/dist /srv
