FROM python:3.13-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 GROCERY_DATA_DIR=/data
WORKDIR /app

COPY hosts/vm-docker/services/grocery/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt \
    && mkdir /data \
    && chown 10001:10001 /data

COPY hosts/vm-docker/services/grocery/app.py /app/app.py
COPY hosts/vm-docker/services/grocery/ai_requests.py /app/ai_requests.py
COPY hosts/vm-docker/services/grocery/tracker_requests.py /app/tracker_requests.py
COPY hosts/vm-docker/services/grocery/accounts.py /app/accounts.py
COPY hosts/vm-docker/services/grocery/receipt_ai.py /app/receipt_ai.py
COPY hosts/vm-docker/services/grocery/store.py /app/store.py
COPY hosts/vm-docker/services/grocery/schema.py /app/schema.py
COPY hosts/vm-docker/services/grocery/item_rules.py /app/item_rules.py
COPY hosts/vm-docker/services/grocery/receipt_suggestions.py /app/receipt_suggestions.py
COPY hosts/vm-docker/services/grocery/catalog.py /app/catalog.py
COPY hosts/vm-docker/services/grocery/receipt_workflow.py /app/receipt_workflow.py
COPY hosts/vm-docker/services/grocery/receipt_parser.py /app/receipt_parser.py
COPY hosts/vm-docker/services/grocery/static/ /app/static/

USER 10001:10001

FROM python:3.13-slim AS worker-deps

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 GROCERY_DATA_DIR=/data
WORKDIR /app
COPY hosts/vm-docker/services/grocery/requirements.txt /app/requirements.txt
COPY hosts/vm-docker/services/grocery/requirements-ocr.txt /app/requirements-ocr.txt
RUN pip install --no-cache-dir -r /app/requirements.txt -r /app/requirements-ocr.txt \
    && rapidocr download_models
RUN mkdir /data && chown 10001:10001 /data

FROM worker-deps AS worker
COPY hosts/vm-docker/services/grocery/worker.py /app/worker.py
COPY hosts/vm-docker/services/grocery/store.py /app/store.py
COPY hosts/vm-docker/services/grocery/schema.py /app/schema.py
COPY hosts/vm-docker/services/grocery/item_rules.py /app/item_rules.py
COPY hosts/vm-docker/services/grocery/receipt_suggestions.py /app/receipt_suggestions.py
COPY hosts/vm-docker/services/grocery/catalog.py /app/catalog.py
COPY hosts/vm-docker/services/grocery/receipt_workflow.py /app/receipt_workflow.py
COPY hosts/vm-docker/services/grocery/receipt_parser.py /app/receipt_parser.py
COPY hosts/vm-docker/services/grocery/ocr.py /app/ocr.py
USER 10001:10001
CMD ["python", "/app/worker.py"]

FROM base AS app

EXPOSE 8765
CMD ["python", "/app/app.py", "--host", "0.0.0.0"]
