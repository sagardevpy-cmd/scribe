# syntax=docker/dockerfile:1.7
# TradeScribe application image: API + SPA (app), worker and migrate all run from this image.

ARG NODE_IMAGE=node:22.23.5-alpine3.24
ARG PYTHON_IMAGE=python:3.13.18-slim-trixie
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.10

FROM ${UV_IMAGE} AS uv

# ---- Frontend build ---------------------------------------------------------
FROM ${NODE_IMAGE} AS frontend
WORKDIR /src/frontend
ENV CI=1 NPM_CONFIG_UPDATE_NOTIFIER=false
COPY frontend/package.json frontend/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build && test -f dist/index.html

# ---- Backend dependencies (locked) -----------------------------------------
FROM ${PYTHON_IMAGE} AS backend
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project
COPY backend/ ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

# ---- Runtime ----------------------------------------------------------------
FROM ${PYTHON_IMAGE} AS runtime

# ffmpeg: bounded audio normalisation (slice 2). Noto core fonts cover Devanagari,
# Telugu, Tamil, Bengali and Gurmukhi for native-script PDFs (slice 3).
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ffmpeg \
      fontconfig \
      fonts-noto-core \
      libharfbuzz-subset0 \
      libharfbuzz0b \
      libpango-1.0-0 \
      libpangoft2-1.0-0 \
      libpq5 \
      tini \
 && rm -rf /var/lib/apt/lists/* \
 && fc-cache -f

RUN groupadd --system --gid 10001 scribe \
 && useradd --system --uid 10001 --gid scribe --home-dir /app --no-create-home --shell /usr/sbin/nologin scribe \
 && mkdir -p /data/artifacts \
 && chown scribe:scribe /data/artifacts \
 && chmod 0750 /data/artifacts

COPY --from=backend /app/.venv /app/.venv
COPY --from=backend /app/backend /app/backend
COPY --from=frontend /src/frontend/dist /app/frontend_dist

ENV PATH=/app/.venv/bin:$PATH \
    PYTHONPATH=/app/backend \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    FRONTEND_DIST=/app/frontend_dist \
    ARTIFACT_BACKEND=local \
    ARTIFACT_ROOT=/data/artifacts \
    XDG_CACHE_HOME=/tmp/.cache

WORKDIR /app/backend
USER scribe:scribe
EXPOSE 8000

# Liveness only (no DB). Compose overrides this with /api/ready for app and disables it for worker/migrate.
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/api/health' % (os.environ.get('PORT') or '8000'), timeout=4)"]

ENTRYPOINT ["/usr/bin/tini", "--"]
# Listens on $PORT when set (Render), else 8000. RUN_MIGRATIONS_ON_START=true runs app.migrate first.
CMD ["python", "-m", "app.release.serve"]
