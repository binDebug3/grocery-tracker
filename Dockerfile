# syntax=docker/dockerfile:1
FROM ghcr.io/astral-sh/uv:0.9.26 AS uv
FROM python:3.13-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 GROCERY_DATA_DIR=/data \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"
WORKDIR /app
RUN mkdir /data && chown 10001:10001 /data
COPY pyproject.toml uv.lock ./

FROM base AS worker
RUN --mount=from=uv,source=/uv,target=/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --group ocr --no-install-project --no-python-downloads \
    && rapidocr download_models
COPY grocery_tracker/ /app/grocery_tracker/
USER 10001:10001
CMD ["python", "-m", "grocery_tracker.worker"]

FROM base AS app
RUN --mount=from=uv,source=/uv,target=/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project --no-python-downloads
COPY grocery_tracker/ /app/grocery_tracker/
COPY static/ /app/static/
USER 10001:10001
EXPOSE 8765
CMD ["python", "-m", "grocery_tracker.app", "--host", "0.0.0.0"]
