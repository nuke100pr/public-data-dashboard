# Technology Stack and Justification

Rule for this project: **every technology either serves the product or is a self-contained, reproducible experiment that answers a stated question.** Nothing sits on the public request path unless the product needs it.

## 1. Core product (Stages 1–2, always running)

| Layer | Choice | Why this | Alternatives considered |
|---|---|---|---|
| Language | Python 3.12 | Same language for API, ingestion, PySpark and statistics; shared validation code | Java/Scala (better Spark fit, worse for API + stats), Node (weak data stack) |
| API framework | FastAPI + Pydantic v2 | Typed validation at the boundary, automatic OpenAPI, async I/O | Django REST (heavier), Flask (more glue) |
| ORM | SQLAlchemy 2.0 (ORM for CRUD) + numbered SQL migrations | ORM for users, dashboards, exports; explicit SQL for analytics; SQL-first migrations because the schema uses partitions, PL/pgSQL and MVs (ADR-007) | Django ORM, SQLModel |
| Primary DB | PostgreSQL 16 | Constraints, transactions, declarative partitioning, materialised views, window functions, `pg_trgm`, `EXPLAIN (ANALYZE, BUFFERS)` | MySQL (compared in Stage 3) |
| Object storage | MinIO locally, S3/R2 in cloud | S3 API everywhere; raw immutability; Spark/Hive/Trino/ClickHouse all read it | Local disk (no parity with cloud) |
| File format | Parquet (Snappy); JSON.gz for raw API pages | Columnar, typed, splittable; raw kept byte-identical | CSV for clean layer (untyped, slow) |
| Batch transforms | pandas (Stage 1) → PySpark 3.5 (Stage 2+) | pandas is enough for daily increments; Spark is justified for multi-year backfill and full reprocessing (tens of millions of rows) — sizes measured, not assumed | Polars (excellent, but brief asks for Spark), dbt (good ELT option, deferred) |
| Scheduling | APScheduler in a worker process + PostgreSQL advisory lock + `ingestion_jobs` table | One small process; schedule state in the DB; no extra platform to operate | Airflow / Dagster (powerful but a second platform; revisit if DAG count grows past ~10) |
| HTTP client | httpx + tenacity | Timeouts, retries with back-off and jitter | requests |
| Search | PostgreSQL `pg_trgm` (MVP) → OpenSearch 2.x (Stage 2) | Trigram search is enough for a few hundred commodities and a few thousand markets; OpenSearch adds fuzzy matching, synonyms and ranking and is measured against it | Elasticsearch (comparison module; licence differs) |
| Frontend | React 18 + TypeScript + Vite, TanStack Query, Apache ECharts, React Router | Straightforward SPA; ECharts handles large time series and has accessible data views | Next.js (SSR not needed), Recharts (weaker on large series) |
| Auth | Argon2id (`argon2-cffi`), JWT access + httpOnly refresh cookie | Standard and explainable | Managed auth provider (adds a dependency) |
| Containers | Docker + docker compose (profiles) | One command for core; experiments opt-in | Kubernetes (unnecessary) |
| CI | GitHub Actions: lint (ruff), types (mypy), tests, build | Free for public repos | — |

## 2. Experiment and comparison modules (Stage 3, opt-in)

| Skill group | Tool | Question the module answers | Data used |
|---|---|---|---|
| Analytical engine | **ClickHouse** | How much faster are historical aggregations on a column store vs partitioned PostgreSQL + MVs, at what storage cost? | Full clean layer |
| Analytical engine | **StarRocks** | How does an MPP engine with a cost-based optimiser compare with ClickHouse on joins + aggregations? | Same as ClickHouse |
| Federated SQL | **Trino** | Can one SQL query join PostgreSQL metadata with Parquet history in object storage (Hive/Iceberg catalog) without copying? | PostgreSQL + lake |
| Batch / Hadoop | **Hadoop (HDFS) + Hive** | How do HDFS blocks, Hive partitioned external tables and batch SQL organise the same history? | Clean Parquet copied to HDFS |
| Managed Spark | **Databricks** (Free Edition) | Same PySpark job as a managed job with Delta Lake (MERGE, time travel, OPTIMIZE / Z-ORDER) | Sample + full history if within limits |
| Streaming | **Spark Structured Streaming** | Micro-batches, checkpoints, watermarks, late data, idempotent sinks — on *replayed, labelled-simulated* events | Recorded clean records |
| Relational comparison | **MySQL 8** | Same subset, same queries: plans, indexes, window functions, partitioning differences | Representative subset |
| Cloud Postgres | **Aurora PostgreSQL** | Connection behaviour, failover, scaling and cost vs single-instance PostgreSQL; short-lived and torn down | Representative subset |
| Document | **MongoDB** | Storing heterogeneous raw source records and dataset metadata as documents; aggregation pipelines | Raw records + metadata |
| Key-value | **DynamoDB** (DynamoDB Local + optional on-demand table) | Access-pattern modelling for "latest price for commodity in market" and "price history by market"; GSIs; capacity math | Subset |
| Wide-column | **Cassandra** | Partition / clustering design for time-series by (commodity, market, year); tombstones, consistency levels | Full or scaled history |
| Search | **Elasticsearch** vs **OpenSearch** | Same mappings, analysers and queries; latency and relevance compared with `pg_trgm` | Commodities, markets, aliases |
| Statistics | SciPy, statsmodels, scikit-learn | Hypothesis tests, regression, evaluation on real data | Clean data |
| Optimisation | SciPy `linprog` (HiGHS) — ADR-013 | Hypothetical sourcing allocation under user-stated costs and constraints | User inputs + reported prices |
| BI | **Tableau** (Public/Desktop) | Reporting workbook on a prepared extract; documented connection | Aggregated Parquet/CSV or read-only PostgreSQL |

## 3. Deliberately not used

| Technology | Reason |
|---|---|
| Microservices / service mesh | One team, one domain; a modular monolith is easier to reason about |
| Kubernetes | Not needed at this scale; docker compose + one VM |
| Airflow (for now) | Scheduler needs are small; will be re-evaluated, not added for coverage |
| Kafka in the core app | Source publishes daily; there is no real-time feed to stream |
| A forecasting product | Simple models are not reliable market predictions; regression stays exploratory |
