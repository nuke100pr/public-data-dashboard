# System Architecture

Decisions taken during implementation are recorded in [decisions/README.md](../decisions/README.md).

## 1. Guiding decisions

| # | Decision | Why |
|---|---|---|
| AD-1 | **Modular monolith** for the product: one FastAPI backend, one ingestion/pipeline package, one React frontend | Easy to run, deploy and explain; avoids microservices the problem does not need |
| AD-2 | **PostgreSQL is the system of record** for application data and the serving database for public queries | The workload fits a well-indexed, partitioned relational DB; it gives transactions, constraints and rich SQL |
| AD-3 | **Lakehouse-style file layers** (raw → validated → clean → aggregated) on S3-compatible object storage, Parquet format | Raw immutability, cheap reprocessing, and the same files feed Spark, Hive, Databricks, ClickHouse, Trino and Tableau |
| AD-4 | **Python everywhere on the back end** (API, ingestion, pandas/PySpark, statistics) | One language, shared validation rules, simpler hiring story |
| AD-5 | **Experiments are side-cars**, never on the public request path | The public app stays up when a cluster or engine is off (NFR-04) |
| AD-6 | **Graceful degradation**: search engine → PostgreSQL `pg_trgm`; ClickHouse → PostgreSQL summaries | Optional components can fail safely |

## 2. Context diagram

```mermaid
flowchart LR
    U[Public users] -->|HTTPS| FE[Web dashboard]
    A[Administrator] -->|HTTPS| FE
    FE --> API[Backend REST API]
    API --> PG[(PostgreSQL)]
    API -.optional.-> SE[(OpenSearch)]
    API -.optional.-> CH[(ClickHouse)]
    SCH[Scheduler] --> ING[Ingestion connector]
    ING -->|HTTPS + API key| OGD[(data.gov.in OGD API)]
    ING --> RAW[(Object storage: raw)]
    RAW --> ETL[Validation + cleaning<br/>pandas → PySpark]
    ETL --> LAKE[(Object storage: validated / clean / aggregated Parquet)]
    ETL --> PG
    LAKE -.-> EXP[Experiment modules<br/>Hive · Databricks · Trino · StarRocks · NoSQL · Tableau]
```

## 3. Components

| # | Component | Responsibility | Tech | Stage |
|---|---|---|---|---|
| 1 | Public web dashboard | Search, filters, charts, comparison, export, saved dashboards, source panel | React + TypeScript + Vite, Apache ECharts, TanStack Query | 1 |
| 2 | Backend REST API | Public and admin endpoints, auth, rate limits, validation | FastAPI, Pydantic v2, SQLAlchemy 2.0 | 1 |
| 3 | Data source connector | Calls OGD API, paging, throttling, retry, raw write | Python `httpx`, `tenacity` | 1 |
| 4 | Ingestion scheduler | Cron-like triggers, single-run locks, manual triggers | APScheduler worker + PostgreSQL advisory locks | 2 |
| 5 | Raw data storage | Immutable responses with manifests | MinIO (local) / S3 (cloud) | 1 |
| 6 | Data validation service | Rule engine producing accepted / flagged / rejected sets and reports | Python rules module, shared by pandas and PySpark | 1–2 |
| 7 | ETL pipeline | Normalise, map, deduplicate, aggregate, load | pandas (Stage 1) → PySpark (Stage 2+) | 1–2 |
| 8 | PostgreSQL | System of record + serving | PostgreSQL 16, partitioned facts, materialised views | 1 |
| 9 | Analytical database | Column-store analytics experiment | ClickHouse | 3 |
| 10 | Search index | Commodity / market full-text, autocomplete | OpenSearch (Elasticsearch comparison module) | 2 |
| 11 | Statistical analysis module | Descriptives, tests, regression | SciPy, statsmodels | 2–3 |
| 12 | Export service | Async export jobs, CSV/JSON/Parquet, injection-safe | FastAPI background worker + object storage | 1 |
| 13 | Dataset metadata service | Sources, datasets, versions, freshness, coverage | Part of backend (`datasets` module) | 1 |
| 14 | Streaming processor | Replay of recorded records as events (labelled simulated) | Spark Structured Streaming with a file source (a replayer drops micro-batch files); a Kafka-compatible broker only if a later requirement justifies it | 3 |
| 15 | Databricks environment | Managed notebooks, jobs, Delta Lake | Databricks Free Edition | 3 |
| 16 | Tableau integration | Reporting workbook on prepared extracts | Tableau Public / Desktop | 3 |
| 17 | Benchmarking module | Reproducible DB / engine / pipeline benchmarks | Python harness + per-engine scripts | 3 |

## 4. Runtime views

### 4.1 Daily ingestion (Workflows A + B)

```mermaid
sequenceDiagram
    participant S as Scheduler
    participant C as Connector
    participant O as OGD API
    participant R as Raw store
    participant P as Pipeline
    participant DB as PostgreSQL
    S->>DB: acquire advisory lock, insert ingestion_run(status=running)
    S->>C: run(source, window=arrival_date D)
    loop pages
        C->>O: GET /resource/{id}?filters[arrival_date]=D&offset&limit
        O-->>C: JSON page
        C->>R: put raw/…/page-00042.json.gz (+sha256)
        C->>DB: insert raw_files row (idempotent on sha256)
    end
    C->>P: process run
    P->>R: read raw pages
    P->>P: parse → validate → normalise → map → dedupe
    P->>R: write validated/, rejected/, clean/ Parquet
    P->>DB: COPY into staging, MERGE into market_prices (one transaction)
    P->>DB: refresh summaries + MVs, write data_quality_report
    P->>DB: ingestion_run status=succeeded, dataset_version published
```

### 4.2 Public query (Workflows C + D)

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as API
    participant S as OpenSearch (optional)
    participant DB as PostgreSQL
    B->>A: GET /api/v1/commodities/search?q=tom
    A->>S: completion query
    alt search engine unavailable
        A->>DB: pg_trgm similarity on commodities + aliases
    end
    A-->>B: suggestions
    B->>A: GET /api/v1/prices/compare?commodity_id=…&market_ids=…&from&to&grain=week
    A->>DB: query weekly summary (partition-pruned)
    A-->>B: series + source/freshness metadata
```

## 5. Deployment views

**Local development (one command):** `docker compose up` starts PostgreSQL, MinIO, backend, worker, frontend. Optional profiles add `search`, `clickhouse`, `spark`, `trino`, `starrocks`, `nosql`, `hadoop`. Profiles are off by default.

**Public deployment (Stage 4, low cost):**

| Piece | Choice | Notes |
|---|---|---|
| Frontend | Static build on a CDN (e.g. Cloudflare Pages / Netlify) | Free tier |
| API + worker | One container host (small VM or a container platform) | Two processes from one image |
| PostgreSQL | Managed PostgreSQL (RDS / Neon / Supabase) | Aurora PostgreSQL only in the comparison experiment |
| Object storage | S3 or Cloudflare R2 | Lifecycle rules on derived layers, never on raw |
| TLS | Platform-managed certificates | HTTPS only, HSTS |

## 6. Cross-cutting concerns

| Concern | Approach |
|---|---|
| Configuration | 12-factor env vars via `pydantic-settings`; secrets (OGD API key, DB passwords) never in git |
| Observability | Structured JSON logs with `run_id` / `request_id`; Prometheus metrics endpoint; freshness and run-failure alerts (email/webhook) |
| Security | Argon2id passwords, short-lived JWT access + rotating refresh cookies, CORS allow-list, per-IP and per-user rate limits, parameterised SQL, Pydantic validation, export formula-injection escaping, DB roles `pdd_app` (DML on app tables, SELECT on facts), `pdd_etl` (load), `pdd_readonly` (Tableau / Trino) |
| Testing | pytest unit tests for rules; fixture-based pipeline tests (pandas vs PySpark parity); API tests against a real PostgreSQL container; Playwright smoke tests for the UI |
| Lineage | `raw_files` → `ingestion_runs` → `dataset_versions` → `market_prices.dataset_version_id` / `raw_file_id`; transformation code version (git SHA) stored per run |

## 7. REST API overview

Base path `/api/v1`. JSON responses. Full OpenAPI is generated by FastAPI; this is the contract summary.

| Group | Endpoints | Notes |
|---|---|---|
| Commodities | `GET /commodities`, `GET /commodities/search?q=`, `GET /commodities/{id}` | Search returns canonical commodity + matched alias |
| Locations | `GET /states`, `GET /districts?state_id=`, `GET /markets?district_id=&commodity_id=`, `GET /markets/{id}` | Markets can be filtered to those reporting a commodity |
| Prices | `GET /prices`, `GET /prices/latest`, `GET /prices/history`, `GET /prices/compare`, `GET /prices/statistics` | `grain=day|week|month`; max 5 markets per compare; every response has a `meta` block with source, licence, dataset version, last reported date, last ingested at |
| Datasets | `GET /datasets`, `GET /datasets/{id}`, `GET /datasets/{id}/metadata` | Coverage, limitations, data dictionary |
| Dashboards | `POST/GET /dashboards`, `GET/PUT/DELETE /dashboards/{id}` | Auth required; owner-only access |
| Analytics | `POST /analytics/statistics`, `POST /analytics/regression`, `POST /analytics/optimisation` | Bounded input sizes; results stored in `statistical_analyses` |
| Exports | `POST /exports`, `GET /exports/{id}`, `GET /exports/{id}/download` | Async; row cap for anonymous users |
| Admin | `POST /admin/ingestion/run`, `GET /admin/ingestion/history`, `GET /admin/data-quality` | Admin role |
| Auth | `POST /auth/register`, `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout` | Stage 2 |

**Pagination:** keyset (cursor) on `(arrival_date, id)` for price lists: `?limit=500&cursor=…`; response `next_cursor`.

**Errors:** RFC 9457 problem details: `{"type","title","status","detail","instance","errors":[…]}`.

**Rate limits:** anonymous 60 req/min/IP, authenticated 300 req/min/user, exports 10/hour anonymous; `429` with `Retry-After`.
