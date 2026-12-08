FROM python:3.13-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 GROCERY_DATA_DIR=/data
WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt \
    && mkdir /data \
    && chown 10001:10001 /data

COPY app.py /app/app.py
COPY ai_requests.py /app/ai_requests.py
COPY tracker_requests.py /app/tracker_requests.py
COPY accounts.py /app/accounts.py
COPY receipt_ai.py /app/receipt_ai.py
COPY store.py /app/store.py
COPY schema.py /app/schema.py
COPY item_rules.py /app/item_rules.py
COPY receipt_suggestions.py /app/receipt_suggestions.py
COPY catalog.py /app/catalog.py
COPY receipt_workflow.py /app/receipt_workflow.py
COPY receipt_parser.py /app/receipt_parser.py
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
COPY worker.py /app/worker.py
COPY store.py /app/store.py
COPY schema.py /app/schema.py
COPY item_rules.py /app/item_rules.py
COPY receipt_suggestions.py /app/receipt_suggestions.py
COPY catalog.py /app/catalog.py
COPY receipt_workflow.py /app/receipt_workflow.py
COPY receipt_parser.py /app/receipt_parser.py
COPY ocr.py /app/ocr.py
USER 10001:10001
CMD ["python", "/app/worker.py"]

FROM base AS app

EXPOSE 8765
CMD ["python", "/app/app.py", "--host", "0.0.0.0"]
