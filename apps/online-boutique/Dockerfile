FROM python:3.12-slim

ARG SERVICE_DIR=frontend
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY ${SERVICE_DIR}/ .

ENV PYTHONUNBUFFERED=1
CMD ["python", "app.py"]
