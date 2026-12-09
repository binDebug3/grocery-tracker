FROM python:3.13-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 GROCERY_DATA_DIR=/data
WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt \
    && mkdir /data \
    && chown 10001:10001 /data

COPY grocery_tracker/ /app/grocery_tracker/
COPY static/ /app/static/

USER 10001:10001

FROM python:3.13-slim AS worker-deps

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 GROCERY_DATA_DIR=/data
WORKDIR /app
COPY requirements.txt /app/requirements.txt
COPY requirements-ocr.txt /app/requirements-ocr.txt
RUN pip install --no-cache-dir -r /app/requirements.txt -r /app/requirements-ocr.txt \
    && rapidocr download_models
RUN mkdir /data && chown 10001:10001 /data

FROM worker-deps AS worker
COPY grocery_tracker/ /app/grocery_tracker/
USER 10001:10001
CMD ["python", "-m", "grocery_tracker.worker"]

FROM base AS app

EXPOSE 8765
CMD ["python", "-m", "grocery_tracker.app", "--host", "0.0.0.0"]
