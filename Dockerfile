FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 GROCERY_DATA_DIR=/data
WORKDIR /app

COPY hosts/vm-docker/services/grocery/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt \
    && mkdir /data \
    && chown 10001:10001 /data

COPY hosts/vm-docker/services/grocery/app.py /app/app.py
COPY hosts/vm-docker/services/grocery/store.py /app/store.py
COPY hosts/vm-docker/services/grocery/worker.py /app/worker.py
COPY hosts/vm-docker/services/grocery/static/ /app/static/

USER 10001:10001
EXPOSE 8765
CMD ["python", "/app/app.py", "--host", "0.0.0.0"]
