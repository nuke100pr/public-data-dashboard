# Analytical Database Architecture

## 1. Position in the system

PostgreSQL serves the public product. Analytical engines are **experiments that read the same clean data** and are compared on measured workloads. An engine is promoted onto the public path only if a measured product need appears (e.g. a p95 target in NFR-01 that tuned PostgreSQL cannot meet), and then behind a feature flag with PostgreSQL as fallback (AD-6).

```mermaid
flowchart LR
    L3[(Lake L3 clean Parquet<br/>partitioned year/month)] --> CH[(ClickHouse<br/>MergeTree)]
    L3 --> SR[(StarRocks<br/>DUPLICATE/AGGREGATE tables)]
    L3 --> HIVE[(Hive external tables / HDFS)]
    L3 --> DBX[(Databricks Delta)]
    PG[(PostgreSQL)] --> TR[Trino]
    L3 --> TR
    HIVE -.metastore.-> TR
    TR --> Q[Federated SQL]
    CH --> BM[Benchmark harness]
    SR --> BM
    PG --> BM
    TR --> BM
```

## 2. Workload definition (shared by all engines)

The same five business questions, written idiomatically per engine (not forced into identical SQL), run on the same data snapshot:

| ID | Query | Shape |
|---|---|---|
| W1 | Monthly average modal price per state for one commodity over all years | Scan + group by (low cardinality) |
| W2 | Top 20 markets by average modal price for a commodity in a period | Filter + group + sort |
| W3 | 7-day moving average for one market–commodity over 5 years | Narrow range + window |
| W4 | Coefficient of variation for every commodity over a year | Full-year scan, group by commodity |
| W5 | Market price vs state average for every market (join to dimensions) | Join + two-level aggregation |

Data sizes: (a) the real clean history, (b) a **synthetic scale-up** (e.g. ×10 by shifting years and markets), stored in a separate schema/table named `*_synthetic` and labelled as simulated in every result table.

Recorded per run: engine + version, hardware, dataset size and row count, table layout / indexes, cold vs warm cache, p50/p95 latency over N runs, peak memory, CPU time, storage size, load time, and concurrency (1, 8, 32 clients) for W2/W3. No result is published without its configuration.

## 3. ClickHouse (primary analytical experiment)

```sql
CREATE TABLE pdd.market_prices
(
    arrival_date  Date,
    state_id      UInt16,
    district_id   UInt32,
    market_id     UInt32,
    commodity_id  UInt32,
    variety_id    UInt32,
    grade_id      UInt16,
    min_price     Nullable(Decimal(12, 2)),
    max_price     Nullable(Decimal(12, 2)),
    modal_price   Nullable(Decimal(12, 2)),
    dataset_version_id UInt64
)
ENGINE = ReplacingMergeTree(dataset_version_id)          -- latest version wins on merge → idempotent reloads
PARTITION BY toYear(arrival_date)
ORDER BY (commodity_id, market_id, arrival_date, variety_id, grade_id);
```

- **Why the ORDER BY:** the sparse primary index then skips granules for "one commodity, some markets, a date range" (W2/W3); `commodity_id` first because nearly every query filters on it.
- **Column storage + compression:** W1/W4 read 3–4 columns out of 11; low-cardinality IDs compress very well. Measured storage vs PostgreSQL is part of the report.
- **Denormalised `state_id` / `district_id`:** avoids joins for W1/W5 — a deliberate trade-off against the normalised PostgreSQL model.
- **Projections / materialised views** for the monthly state aggregate are tested against querying the base table.
- **`ReplacingMergeTree` caveat:** deduplication happens at merge time, so queries that must be exact use `FINAL` or `argMax`; the cost of `FINAL` is measured.
- **Loading:** `INSERT INTO … SELECT * FROM s3('…/clean/**/*.parquet', 'Parquet')`.

## 4. StarRocks (comparison)

Same Parquet input loaded into a DUPLICATE KEY table (and an AGGREGATE table for W1), plus a run directly on the files through an external catalog. Question: how does an MPP engine with a cost-based optimiser and colocated joins compare with ClickHouse on W5 (join-heavy) vs W1/W4 (scan-heavy)? No winner is assumed.

## 5. Trino (federation)

Catalogs: `postgresql` (reference tables, users excluded via the `pdd_readonly` role) and `hive` (Hive metastore over L3 Parquet in MinIO/S3). Demonstration query: join PostgreSQL `markets`/`districts`/`states` with multi-year Parquet facts, without copying either. The report shows the plan (`EXPLAIN ANALYZE`), predicate pushdown into PostgreSQL, and partition pruning on `year`/`month` in the lake — and when federation is slower than loading data into one engine.

## 6. Hadoop / Hive and Databricks

| | Hadoop + Hive | Databricks |
|---|---|---|
| Storage | HDFS (single-node / pseudo-distributed in Docker) | Delta Lake tables in the workspace |
| Tables | External, partitioned by `year`, `month`, `commodity_id` bucketing experiment | Bronze (raw) / Silver (clean) / Gold (aggregates) |
| Shows | Block storage, replication factor, partition directories, `MSCK REPAIR`, Hive on Tez/MR batch SQL | Managed jobs, Delta `MERGE` for idempotent upserts, time travel to a previous version, `OPTIMIZE` + `ZORDER BY (commodity_id, market_id)` |
| Cost control | Local only | Free Edition; sample sized to its limits; no paid clusters |

## 7. Promotion criteria (if ever)

Move a query family off PostgreSQL only if all hold:
1. PostgreSQL with justified indexes / summaries misses its NFR target on reference hardware, with plans attached.
2. The engine meets it on the same hardware budget.
3. Data freshness and correctness (dedup semantics) stay equal.
4. The fallback path is tested.
