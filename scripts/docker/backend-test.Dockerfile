FROM python:3.13-slim-trixie
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg fontconfig fonts-noto-core libharfbuzz-subset0 libharfbuzz0b libpango-1.0-0 libpangoft2-1.0-0 libpq5 poppler-utils && rm -rf /var/lib/apt/lists/* && fc-cache -f
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/venv UV_LINK_MODE=copy
WORKDIR /src/backend
