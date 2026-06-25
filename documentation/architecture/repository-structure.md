# Repository Structure (as built)

```text
public-data-dashboard/
├── README.md · Makefile · pyproject.toml · conftest.py · Dockerfile · docker-compose.yml · .env.example
├── .github/workflows/ci.yml          # lint + all Python tests (with PostgreSQL service) + frontend build
│
├── common/pdd_core/                  # shared: config, db, object storage (file:// | s3://), normalise_name, migrations runner
├── ingestion/pdd_ingestion/
│   ├── connectors/ogd_api.py         # data.gov.in client: probe, paging, throttle, retries, key redaction
│   ├── connectors/bulk_csv.py        # register officially downloaded CSVs (backfill)
│   ├── raw_storage/writer.py         # immutable raw layer + raw_files manifest (sha256 dedup)
│   ├── metadata/runs.py              # datasets, jobs, runs bookkeeping
│   ├── scheduling/worker.py          # APScheduler + advisory locks + retries + queued manual runs
│   ├── service.py · notify.py · cli.py   # orchestration, alerts, `pdd` command
│   └── tests/                        # end-to-end with a fake OGD API (synthetic data)
├── pipelines/pdd_pipeline/
│   ├── rules.py · parse.py · quality.py   # rule catalogue, source-string parsing, pandas validation/cleaning
│   ├── entities.py                   # set-based name → canonical id resolution (provisional entities)
│   ├── lake.py · load.py · process.py     # Parquet layers, transactional ELT load, run orchestration + R12 outliers
│   ├── spark/cleaning.py · spark/job.py   # PySpark rules (parity-tested) and batch reprocessing job
│   ├── streaming/replay.py · streaming/streaming_job.py   # SIMULATED replay + Structured Streaming
│   └── tests/
├── backend/pdd_api/
│   ├── main.py · db.py · models.py · deps.py · security.py · ratelimit.py · meta.py · search.py · exports.py
│   ├── routers/                      # catalog, prices, auth, dashboards, exports, analytics, admin, experiments
│   ├── queries/*.sql                 # explicit analytical SQL (named, parameterised)
│   └── tests/                        # 19 API tests on a real PostgreSQL loaded through the real pipeline
├── statistics/pdd_stats/             # descriptive, hypothesis, regression, optimisation, experiments (+ tests)
├── frontend/                         # React + TypeScript + Vite + ECharts (pages/, components/, charts/, filters/, dashboards/, services/)
│
├── databases/
│   ├── postgresql/schema/*.sql       # 001 core · 002 views · 003 roles · 004 experiments+simulation · 005 entity merge · 010 seed
│   ├── postgresql/tests/             # throw-away-cluster schema smoke test
│   ├── mysql/ · mongodb/ · dynamodb/ · cassandra/   # comparison lab (schema + run_lab.py + README)
│   ├── aurora/                       # create/benchmark/failover/destroy scripts + connection probe
│   └── search/                       # OpenSearch/Elasticsearch mappings, sync (alias swap), comparison
├── analytics-engines/clickhouse/ · trino/ · starrocks/
├── big-data/hadoop/ · hive/ · spark/ · databricks/
├── visualisation/tableau/            # reporting views / CSV extracts + workbook guide
├── benchmarks/pdd_bench/             # snapshot export, W1–W5 workloads, harness, PostgreSQL optimisation, lab helpers
│   └── results/                      # filled only from real runs (with hardware + data context)
└── documentation/
    ├── requirements/ · architecture/ · database/ · data-lineage/ · api/ · deployment/
    ├── decisions/README.md           # ADR-001 … ADR-023
    ├── guides/launch-checklist.md
    ├── career/                       # interview Q&A, resume description
    └── roadmap.md
```

Python packages live one level down (`ingestion/pdd_ingestion`, …) so the folders named in the brief stay
top-level while imports remain clean; one `pyproject.toml` installs them all (`pip install -e .`).

## Dependency direction

```text
frontend ──HTTP──▶ backend (pdd_api) ──▶ pdd_stats, pdd_core
ingestion (pdd_ingestion) ──▶ pdd_core ; triggers pipelines (pdd_pipeline) ──▶ pdd_core, pdd_ingestion.metadata
benchmarks/databases/analytics-engines/big-data ──read──▶ PostgreSQL (read-only role) and lake snapshots
```
Nothing in `backend/`, `ingestion/` or `pipelines/` imports an experiment module.
