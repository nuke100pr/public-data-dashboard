# Implementation Roadmap

Each module is delivered as: code + dependencies + config example + run instructions + tests, and leaves the product in a usable state. Numbers in brackets map to the 48 deliverables in the brief.

Legend: ✅ done · ⏭ next · ☐ planned

## Stage 0 — Design (this commit) ✅

| # | Module | Exit criteria |
|---|---|---|
| 0.1 | ✅ SRS [1], architecture [2, 3], stack [4], repo structure [5] | Docs in `documentation/` |
| 0.2 | ✅ PostgreSQL schema DDL + ER diagram [11] | `run_schema_tests.sh` passes: idempotent merge, revisions, zero-price rejection, partition pruning, MVs |
| 0.3 | ✅ Ingestion, ETL and analytical DB designs | Docs in `documentation/data-lineage/` and `architecture/` |

## Stage 1 — Minimum Viable Product

Goal: a stranger can explore **real** reported prices on a working website.

| # | Module | Delivers | Exit criteria |
|---|---|---|---|
| 1.1 | ⏭ Project skeleton | `pyproject.toml` (uv workspace), `docker-compose.yml` (postgres, minio, api, worker, frontend), `.env.example`, Makefile, CI (ruff, mypy, pytest, schema test) | `make up` starts the stack; CI green |
| 1.2 | ☐ Source probe + OGD connector [6] | `pdd-ingest probe`, paged fetch, throttle, retries, API-key redaction | Probe passes against the live resource; resource ID recorded with `resource_verified_at`; field contract committed as a fixture |
| 1.3 | ☐ Raw storage [7] | Raw writer, manifests, `raw_files` rows | Re-running a date stores no duplicate payloads |
| 1.4 | ☐ Validation + cleaning (pandas) [8, 9] | Rules R01–R11, normalisation, alias mapping, L2/L3 Parquet, quality report [41] | Unit tests per rule; fixture of real sample pages → expected clean output |
| 1.5 | ☐ Load + summaries | COPY → `merge_staged_prices` → summaries → MVs, all in one transaction | Same-day re-run reports `0 inserted / 0 updated`; summaries match a hand-checked sample |
| 1.6 | ☐ Initial history | Backfill of an agreed starting window (e.g. last 12 months) via API paging or official CSV | Row counts, date coverage and run times recorded in `benchmarks/ingestion/` |
| 1.7 | ☐ REST API (public subset) [13, 42] | Commodities, locations, prices (`latest`, `history`, `compare`), datasets, exports (CSV) with `meta` block | OpenAPI published; API tests on real PostgreSQL; SQL-injection and validation tests |
| 1.8 | ☐ Frontend MVP [14–17, 20] | Search (pg_trgm), cascading filters, history chart, compare up to 5 markets, CSV download, source panel, freshness badge, "reported, not live" notices | Playwright smoke test: Tomato → state → 3 markets → chart → CSV |
| 1.9 | ☐ Deploy MVP (preview) | Single VM / container host + managed PostgreSQL + static frontend | Public URL working; HTTPS; source attribution on every page |

## Stage 2 — Core Data Engineering

| # | Module | Delivers | Exit criteria |
|---|---|---|---|
| 2.1 | ☐ Scheduler + incremental ingestion [21, 22] | APScheduler worker, advisory locks, lookback window, retry runs, notifications, admin endpoints | Kill-and-restart test: no duplicate runs; failure alert received |
| 2.2 | ☐ PySpark pipeline [10] | Same steps in PySpark; parity test vs pandas on fixtures; full-history reprocessing job | Parity test green; runtime / memory / shuffle metrics for pandas vs Spark on the real history recorded |
| 2.3 | ☐ Dataset versioning + lineage UI | Publish / supersede, version in every API `meta`, admin lineage view | Any price row traceable to its raw file in the UI |
| 2.4 | ☐ SQL optimisation module [12] | `databases/postgresql/explain/`: before/after plans and timings for each index, partitioning on vs off, MV vs live aggregate | Every kept index justified by a plan; results with hardware + data size |
| 2.5 | ☐ Statistics panel [18] | Descriptives, % change, moving averages, CV, plain-language text | Numbers cross-checked against SciPy in tests |
| 2.6 | ☐ Search engine [23] | OpenSearch index, sync job, autocomplete, synonyms, fallback to pg_trgm | Latency + relevance comparison vs pg_trgm documented |
| 2.7 | ☐ Accounts + saved dashboards [19] | Auth, dashboards CRUD, ownership checks | Authorisation tests (cannot read others' dashboards) |
| 2.8 | ☐ Region comparison + JSON/Parquet export | State/district views from MVs, documented aggregation; export formats + data dictionary | Aggregation method visible in UI and export |

## Stage 3 — Advanced Data Engineering and Analytics

Each is an independent module with its own README, compose profile, scripts and results. Order chosen so each builds on the previous one's data.

| # | Module | Exit criteria |
|---|---|---|
| 3.1 | ☐ ClickHouse analytics [24] | W1–W5 on real data; benchmark table vs PostgreSQL |
| 3.2 | ☐ Trino federation [25] | PostgreSQL + lake join with plans; pushdown shown |
| 3.3 | ☐ StarRocks comparison [26] | W1–W5 vs ClickHouse; same hardware |
| 3.4 | ☐ Hadoop / Hive [27] | HDFS + partitioned external tables + batch queries |
| 3.5 | ☐ Databricks [28] | Bronze/Silver/Gold job, Delta MERGE, time travel, OPTIMIZE |
| 3.6 | ☐ Streaming (simulated replay) [29] | Structured Streaming with checkpoints, watermark, late data, idempotent sink; "SIMULATED" labels everywhere |
| 3.7 | ☐ MySQL comparison [30] | Same subset + queries; plans and timings |
| 3.8 | ☐ MongoDB [31] | Raw records + metadata as documents; aggregation pipelines; when-to-use write-up |
| 3.9 | ☐ DynamoDB [32] | Access-pattern table design, GSIs, capacity maths; DynamoDB Local |
| 3.10 | ☐ Cassandra [33] | Partition/clustering design for time series; consistency demo |
| 3.11 | ☐ Aurora PostgreSQL [34] | Short-lived cluster; connection/failover/cost notes; teardown script |
| 3.12 | ☐ Elasticsearch vs OpenSearch | Same mappings and queries; differences documented |
| 3.13 | ☐ Hypothesis testing [36] | Real-data tests with assumptions, effect sizes, CIs |
| 3.14 | ☐ Regression [35] | Model, residuals, out-of-sample metrics; "exploratory, not a forecast" |
| 3.15 | ☐ Optimisation [38] | LP sourcing tool; assumptions shown; "hypothetical" label |
| 3.16 | ☐ Experimental design [37] | A/B framework, power analysis; results only after a real run |
| 3.17 | ☐ Tableau [39] | Workbook + connection guide |
| 3.18 | ☐ Benchmark reports [40] | Consolidated results with configuration for every number |

## Stage 4 — Public Release

| # | Module | Exit criteria |
|---|---|---|
| 4.1 | ☐ Production deployment [43] | IaC or scripted deploy, backups, monitoring, alerts |
| 4.2 | ☐ Security hardening | Rate limits, quotas, headers, dependency scanning, export injection tests |
| 4.3 | ☐ Docs [42, 44, 45] | User guide, API docs, technical docs, README |
| 4.4 | ☐ Onboarding + feedback | First-visit guide, feedback form, accessibility check (WCAG 2.1 AA) |
| 4.5 | ☐ Career material [46, 47] | Interview Q&A and resume description **based on what was actually built and measured** |
| 4.6 | ☐ Launch checklist [48] | Checklist complete |

## Risks

| Risk | Mitigation |
|---|---|
| OGD resource ID changes or API is down | IDs are config; probe in CI weekly; history kept in raw layer; UI shows freshness honestly |
| Name inconsistencies across markets | Alias tables + review queue; LGD codes (Stage 2) |
| Scope creep from Stage 3 | Stage 3 modules are isolated and optional; product does not depend on them |
| Cloud cost | Local-first; free tiers; teardown scripts; budget alarms |
