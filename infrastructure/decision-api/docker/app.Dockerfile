# syntax=docker/dockerfile:1
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --no-create-home apiuser

WORKDIR /app

COPY pyproject.toml ./
COPY app ./app

RUN pip install --no-cache-dir . \
    && mkdir -p /app/logs \
    && chown -R apiuser:apiuser /app/logs

USER apiuser
EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=10s --start-period=5s --retries=10 \
    CMD ["curl", "-fsS", "--max-time", "8", "http://127.0.0.1:8000/ready"]

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
