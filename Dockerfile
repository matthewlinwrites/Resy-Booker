# Production image: the built web app, the API that serves it, and the background worker.
# Runs on any Docker host (Render, Fly.io, Railway, Cloudflare Containers). Needs DATABASE_URL and
# the secrets listed in README "Hosting"; listens on $PORT (default 8000).

# 1. Build the web app.
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --legacy-peer-deps
COPY web/ ./
RUN npm run build

# 2. The API, with the built page next to it.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.10 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH" PYTHONUNBUFFERED=1 \
    WEB_DIST=/app/web-dist API_DOCS=false LOG_JSON=true PORT=8000
COPY api/pyproject.toml api/uv.lock ./
RUN uv sync --frozen --no-dev
COPY api/ ./
COPY --from=web /web/dist /app/web-dist
RUN useradd --create-home app && chmod +x scripts/start.sh
USER app
EXPOSE 8000
CMD ["scripts/start.sh"]
