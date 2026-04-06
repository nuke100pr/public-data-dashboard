# Repository Structure

Monorepo. Folders are created **when their module is built**, not up front (an empty `databases/cassandra/` proves nothing). Items marked *(S1)* exist after Stage 1; later stages are marked.

```text
public-data-dashboard/
├── README.md
├── docker-compose.yml               # core services; optional profiles for experiments
├── .env.example                     # every variable documented, no secrets
├── Makefile                         # make up / test / ingest / backfill / bench
├── pyproject.toml                   # uv workspace: backend, pdd_pipeline, statistics
│
├── frontend/                        # (S1) React + TS + Vite
│   ├── src/
│   │   ├── components/              # SourcePanel, FreshnessBadge, NotReported, DataTable
│   │   ├── pages/                   # Home, Commodity, Compare, Regions, Downloads, Admin
│   │   ├── charts/                  # PriceHistoryChart, CompareChart, DistributionChart
│   │   ├── filters/                 # LocationCascade, CommoditySearch, DateRange
│   │   ├── dashboards/              # (S2) saved dashboards
│   │   └── services/                # typed API client generated from OpenAPI
│   └── tests/                       # Playwright smoke tests
│
├── backend/                         # (S1) FastAPI app  — package `pdd_api`
│   ├── pdd_api/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── api/                     # routers: commodities, locations, prices, datasets, exports, admin
│   │   ├── auth/                    # (S2)
│   │   ├── commodities/  markets/  prices/   # service + query modules (explicit SQL for analytics)
│   │   ├── analytics/               # (S2/S3) statistics, regression, optimisation endpoints
│   │   ├── exports/                 # async export jobs, CSV injection escaping
│   │   └── database/                # SQLAlchemy models, session, repositories
│   ├── migrations/                  # Alembic; first revision applies databases/postgresql/schema
│   └── tests/
│
├── ingestion/                       # (S1) package `pdd_ingestion`
│   ├── connectors/                  # ogd_api.py (data.gov.in), bulk_csv.py
│   ├── scheduling/                  # (S2) APScheduler worker, locks
│   ├── validation/                  # rule definitions shared with pipelines
│   ├── raw_storage/                 # object-store writer, manifests, sha256
│   └── metadata/                    # source/dataset/run bookkeeping
│
├── pipelines/                       # package `pdd_pipeline`
│   ├── etl/                         # (S1) orchestration of layers, load/merge to PostgreSQL
│   ├── cleaning/                    # (S1) normalisation + alias mapping (pandas)
│   ├── pyspark/                     # (S2) same steps in PySpark; parity tests
│   ├── aggregation/                 # (S1) daily/weekly/monthly summaries
│   ├── data_quality/                # (S1) reports
│   └── streaming/                   # (S3) Structured Streaming replay (simulated)
│
├── databases/
│   ├── postgresql/                  # (S1) schema/*.sql, queries/*.sql, explain/ before-after plans
│   ├── aurora/  mysql/  mongodb/  dynamodb/  cassandra/  search/     # (S2–S3) one README + compose profile + scripts each
│
├── analytics-engines/               # (S3) clickhouse/  trino/  starrocks/
├── big-data/                        # (S3) hadoop/  hive/  spark/  databricks/
├── statistics/                      # (S2–S3) descriptive/ hypothesis_testing/ regression/ experiments/ optimisation/
├── visualisation/tableau/           # (S3) workbook + connection guide
├── benchmarks/                      # (S3) ingestion/ databases/ spark/ analytical_queries/ + results/*.md with hardware
├── data/                            # git-ignored local MinIO volume; fixtures/ is committed (small, real samples)
└── documentation/
    ├── requirements/                # SRS
    ├── architecture/                # architecture, stack, this file, analytical DB architecture
    ├── database/                    # design + ER diagram
    ├── data-lineage/                # ingestion + ETL design, lineage
    ├── api/                         # (S1) generated OpenAPI + guide
    ├── deployment/                  # (S4)
    └── roadmap.md
```

Python package names use underscores (importable); folder names in the brief that use hyphens (`raw-storage`, `data-quality`) are mapped to underscores for that reason.

## Dependency direction

```text
frontend ──HTTP──▶ backend ──▶ database (SQLAlchemy models)
ingestion ──▶ raw storage, metadata tables
pipelines ──▶ ingestion.validation (rules), raw storage, PostgreSQL
experiments (databases/*, analytics-engines/*, big-data/*) ──read──▶ lake files / PostgreSQL read-only role
```

Nothing in `backend/`, `ingestion/` or `pipelines/` imports from an experiment module.
