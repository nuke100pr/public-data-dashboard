# Public Data Dashboard

A public, open-source dashboard for exploring **government-reported wholesale prices of agricultural commodities in Indian markets (mandis)** — search a commodity, filter by state, district and market, chart history, compare markets and download clean data with full source attribution.

Underneath the simple interface is a complete data-engineering stack: immutable raw ingestion from the official Open Government Data API, rule-based validation and cleaning (pandas → PySpark), a partitioned PostgreSQL serving model with lineage and idempotent loads, and isolated, benchmarked experiments with ClickHouse, StarRocks, Trino, Hadoop/Hive, Databricks, streaming, NoSQL stores, statistics, optimisation and Tableau.

> **Status: design stage.** The design package and a tested PostgreSQL schema are in place. Application modules are built next, in the order set out in the [roadmap](documentation/roadmap.md).

## Data source and licence

Prices come from datasets generated through the **AGMARKNET** portal (Ministry of Agriculture & Farmers Welfare) and published on the **Open Government Data (OGD) Platform India** ([data.gov.in](https://data.gov.in)) under the [Government Open Data License – India](https://data.gov.in/government-open-data-license-india).

These are **reported prices for a reporting date, not live or guaranteed trading prices.** Missing reports are shown as missing, never as zero.

## Design documents

| Document | What it covers |
|---|---|
| [Software requirements specification](documentation/requirements/software-requirements-specification.md) | Scope, users, functional and non-functional requirements, integrity rules, acceptance criteria |
| [System architecture](documentation/architecture/system-architecture.md) | Components, runtime flows, deployment, security, REST API overview |
| [Technology stack](documentation/architecture/technology-stack.md) | Every technology and the question it answers; what is deliberately not used |
| [Repository structure](documentation/architecture/repository-structure.md) | Monorepo layout and dependency rules |
| [Database design](documentation/database/database-design.md) | ER diagram, table catalogue, partitioning, indexes, MVs, idempotent merge, example SQL |
| [Ingestion architecture](documentation/data-lineage/ingestion-architecture.md) | OGD connector, raw layer, change detection, retries, scheduling |
| [ETL / ELT pipeline design](documentation/data-lineage/etl-pipeline-design.md) | Layers, validation rules, cleaning, PySpark plan, lineage |
| [Analytical database architecture](documentation/architecture/analytical-database-architecture.md) | ClickHouse, StarRocks, Trino, Hive, Databricks and the benchmark workload |
| [Roadmap](documentation/roadmap.md) | Ordered modules with exit criteria |

## Try the schema

Requires PostgreSQL 16 server binaries (`initdb`, `pg_ctl`). Run as a non-root user:

```bash
databases/postgresql/tests/run_schema_tests.sh
# → ALL SCHEMA SMOKE TESTS PASSED
```

It creates a throw-away cluster, applies `databases/postgresql/schema/*.sql`, and checks idempotent re-loads, revision capture, rejection of zero prices, partition pruning, summaries and materialised views (using a few clearly synthetic test rows).

## Principles

- Real, permitted public data only; no scraping of prohibited sources.
- Raw data is immutable; every served row traces back to a raw file and dataset version.
- No fabricated values, statistics or benchmark results; every benchmark records its hardware and configuration.
- PostgreSQL serves the product; other engines live in isolated comparison modules until a measured need says otherwise.
