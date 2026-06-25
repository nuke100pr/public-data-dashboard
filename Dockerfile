# Backend image: API, worker and CLI share one image (modular monolith).
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends libpq5 && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home --uid 10001 pdd
WORKDIR /app
COPY pyproject.toml README.md ./
COPY common ./common
COPY ingestion ./ingestion
COPY pipelines ./pipelines
COPY backend ./backend
COPY statistics ./statistics
COPY benchmarks ./benchmarks
COPY databases/postgresql/schema ./databases/postgresql/schema
RUN pip install .
ARG CODE_VERSION=dev
ENV CODE_VERSION=${CODE_VERSION}
USER pdd
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/api/v1/health')"
CMD ["uvicorn", "pdd_api.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--workers", "1"]

# Spark variant for the PySpark batch / streaming jobs.
FROM base AS spark
USER root
RUN apt-get update && apt-get install -y --no-install-recommends openjdk-17-jre-headless && rm -rf /var/lib/apt/lists/*
RUN pip install "pyspark==3.5.*"
USER pdd
