# syntax=docker/dockerfile:1
FROM ghcr.io/astral-sh/uv:0.9.26 AS uv
FROM python:3.13-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 GROCERY_DATA_DIR=/data \
    PATH="/app/.venv/bin:$PATH"
WORKDIR /app
RUN mkdir /data && chown 10001:10001 /data
COPY pyproject.toml uv.lock README.md ./

FROM base AS worker
RUN --mount=from=uv,source=/uv,target=/bin/uv \
    uv sync --locked --no-dev --group ocr --no-cache --no-python-downloads \
    && rapidocr download_models
COPY grocery_tracker/ /app/grocery_tracker/
USER 10001:10001
CMD ["python", "-m", "grocery_tracker.worker"]

FROM base AS app
RUN --mount=from=uv,source=/uv,target=/bin/uv \
    uv sync --locked --no-dev --no-cache --no-python-downloads
COPY grocery_tracker/ /app/grocery_tracker/
COPY static/ /app/static/
USER 10001:10001
EXPOSE 8765
CMD ["python", "-m", "grocery_tracker.app", "--host", "0.0.0.0"]
