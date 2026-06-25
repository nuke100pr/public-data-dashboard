# Implementation roadmap and status

Legend: ✅ built and tested here · 🧪 built, needs a live external system to run · ⏳ needs real data / your action.
Numbers in brackets map to the 48 deliverables in the brief.

## Stage 0 — Design ✅
SRS [1], architecture [2, 3], stack [4], repository structure [5], schema + ER diagram [11], ingestion / ETL /
analytical designs, decision log (ADR-001…023).

## Stage 1 — MVP ✅ (code) · ⏳ (real data)
| Module | Status | Evidence |
|---|---|---|
| Skeleton: package, Docker, Makefile, CI | ✅ / 🧪 Docker | `pyproject.toml`, `docker-compose.yml`, `.github/workflows/ci.yml` (compose not run here: no Docker daemon) |
| Source probe + OGD connector [6] | ✅ | probe, paging, retries, permanent vs transient errors — tests with a fake API |
| Raw storage [7] | ✅ | write-once objects, sha256 dedup; tested |
| Validation + cleaning [8, 9] | ✅ | rules R01–R12; 11 unit tests |
| Load + summaries + versions | ✅ | idempotent re-run, revisions, lineage — e2e tests |
| REST API [13, 42] | ✅ | 51 endpoints; 19 API tests; `documentation/api` |
| Frontend [14–17, 20] | ✅ | search, filters, history, compare, regions, statistics, downloads; built and checked in a browser |
| First real ingestion | ⏳ | needs `OGD_API_KEY` + resource id → `pdd probe` → `pdd backfill` |

## Stage 2 — Core data engineering ✅
| Module | Status |
|---|---|
| Scheduler, incremental windows, retries, alerts, queued manual runs [21, 22] | ✅ (worker logic; scheduled run on real source ⏳) |
| PySpark pipeline + parity test [10] | ✅ |
| Dataset versioning + lineage + admin views | ✅ |
| SQL optimisation experiment [12] | ✅ tool (`pdd_bench.pg_explain`); results on real data ⏳ |
| Statistics panel [18] | ✅ |
| Search engine integration [23] | 🧪 OpenSearch path; PostgreSQL fallback ✅ |
| Accounts + saved dashboards [19] | ✅ |
| Regions, JSON/Parquet export, data dictionary | ✅ |
| Data-quality reports [41] | ✅ generated per run (Admin + Data page) |

## Stage 3 — Advanced modules
| Module | Status |
|---|---|
| ClickHouse [24], Trino [25], StarRocks [26] | 🧪 schemas, loaders, federated queries, W1–W5 in the harness |
| Hadoop/Hive [27] | 🧪 HDFS load, partitioned/bucketed tables, batch HiveQL |
| Databricks [28] | 🧪 medallion notebook (Auto Loader, Delta MERGE, time travel), job JSON |
| Streaming [29] | ✅ replay + Structured Streaming tested (watermark, dedupe, checkpoint restart, idempotent sink) |
| MySQL [30], MongoDB [31], DynamoDB [32], Cassandra [33] | 🧪 lab scripts per store |
| Aurora PostgreSQL [34] | 🧪 create/bench/failover/destroy scripts (costs money — run deliberately) |
| Elasticsearch vs OpenSearch | 🧪 shared mappings + comparison script |
| Regression [35], hypothesis tests [36], experiments [37], optimisation [38] | ✅ tested; real-data results ⏳ |
| Tableau [39] | ✅ views/extracts script; ⏳ build the `.twbx` in Tableau |
| Benchmark reports [40] | ✅ tools; ⏳ results from real data |

## Stage 4 — Public release
| Item | Status |
|---|---|
| Deployment instructions [43], technical docs [44], README [45] | ✅ |
| Interview Q&A [46], resume description [47] | ✅ (fill measured numbers) |
| Launch checklist [48] | ✅ document; ⏳ execute |
| Production deployment, onboarding, feedback | ⏳ deploy; feedback link to the issue tracker is in the footer |

## Next actions (in order)
1. Get the data.gov.in API key and resource id; run `pdd probe`, then `pdd backfill` for the first year.
2. `docker compose up -d`; spot-check data against the official source; review provisional names.
3. Run `pdd_bench.pg_explain` and the analytical harness on real data; commit results with context.
4. Bring up each experiment profile one at a time and record its results.
5. Deploy (see `documentation/deployment`) and work through the launch checklist.
