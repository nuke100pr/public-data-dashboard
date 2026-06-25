# Public Data Dashboard — Mandi Price Explorer

A public dashboard for **government-reported wholesale prices of agricultural commodities in Indian markets
(mandis)**: search a commodity, filter by state, district and market, chart its history, compare markets and
regions, run statistical tools, and download clean data — with the source, licence and reporting date on everything.

Underneath: an idempotent, lineage-tracked data pipeline (Python + PySpark → partitioned PostgreSQL), a FastAPI
REST API, a React frontend, and isolated, reproducible experiments with ClickHouse, StarRocks, Trino,
Hadoop/Hive, Databricks, Spark Structured Streaming, MySQL, MongoDB, DynamoDB, Cassandra, Aurora,
OpenSearch/Elasticsearch and Tableau.

> Prices come from datasets generated through **AGMARKNET** (Ministry of Agriculture & Farmers Welfare) and
> published on the **Open Government Data Platform India** ([data.gov.in](https://data.gov.in)) under the
> [Government Open Data License – India](https://data.gov.in/government-open-data-license-india).
> They are **reported prices for a reporting date — not live or guaranteed trading prices.** Missing reports are
> shown as missing, never as zero.

## What is in the box
| Area | Highlights |
|---|---|
| Ingestion | data.gov.in client with a verification probe, paging, throttling, retries; bulk CSV backfill; scheduler worker with advisory locks, retry chains, alerts |
| Raw layer | write-once objects (local disk or S3/MinIO), SHA-256 dedup, manifests |
| Pipeline | 12 validation rules, name normalisation + provisional entities, Parquet layers, one-transaction ELT load, dataset versions, revision history, step-level lineage; pandas ↔ PySpark parity-tested |
| Database | PostgreSQL 16: yearly partitions, covering indexes, summary tables, concurrently refreshed MVs, least-privilege roles |
| API | 51 endpoints: catalogue, prices (records/latest/history/compare/regions/statistics), exports (ZIP + data dictionary + source), analytics, auth, dashboards, admin, experiments |
| Frontend | search with suggestions, cascading filters, charts with gaps for missing data, comparison, regions, analysis tools, saved dashboards, admin |
| Statistics | descriptives, Welch/Mann–Whitney + block bootstrap, exploratory regression vs naive baseline, LP sourcing calculator, A/B framework with power analysis |
| Experiments | engine and database modules under `analytics-engines/`, `big-data/`, `databases/`, with a shared benchmark harness |

## Quick start
```bash
cp .env.example .env            # add OGD_API_KEY and OGD_RESOURCE_ID from data.gov.in
docker compose up -d --build    # postgres, minio, api, worker, web  →  http://localhost:8080
docker compose exec api pdd probe
docker compose exec api pdd backfill --from 2024-01-01 --to 2024-12-31
```
Without Docker: see [deployment](documentation/deployment/README.md). Commands: `make help`.

## Tests
```bash
make test-unit                                                   # no external services
TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/postgres make test-db test-spark
databases/postgresql/tests/run_schema_tests.sh                   # throw-away cluster schema test
```
51 Python tests (rules, ingestion end to end, Spark parity, Spark job, streaming, statistics, API) plus the schema
smoke test. All test data is synthetic and clearly named (`TEST MARKET …`).

## Documentation
| | |
|---|---|
| [Requirements (SRS)](documentation/requirements/software-requirements-specification.md) | [System architecture](documentation/architecture/system-architecture.md) |
| [Technology stack](documentation/architecture/technology-stack.md) | [Repository structure](documentation/architecture/repository-structure.md) |
| [Database design + ER diagram](documentation/database/database-design.md) | [Ingestion architecture](documentation/data-lineage/ingestion-architecture.md) |
| [ETL/ELT pipeline](documentation/data-lineage/etl-pipeline-design.md) | [Analytical databases](documentation/architecture/analytical-database-architecture.md) |
| [Decision log (ADRs)](documentation/decisions/README.md) | [REST API](documentation/api/README.md) |
| [Deployment](documentation/deployment/README.md) | [Benchmarks](benchmarks/README.md) |
| [Launch checklist](documentation/guides/launch-checklist.md) | [Roadmap & status](documentation/roadmap.md) |
| [Interview Q&A](documentation/career/interview-questions.md) | [Resume description](documentation/career/resume-description.md) |

## Principles
- Real, permitted public data only; no scraping of prohibited sources.
- Raw data is immutable; every served row traces back to a raw file and a dataset version.
- No fabricated values, statistics or benchmark results; simulated and synthetic data are labelled and isolated.
- PostgreSQL serves the product; other engines stay in comparison modules unless a measured need says otherwise.

## Licence
Code: MIT. Data: Government Open Data License – India — attribute the original source when reusing.
