# Database Design (PostgreSQL 16)

Executable DDL: [`databases/postgresql/schema/`](../../databases/postgresql/schema/) — applied in file order, tested by [`run_schema_tests.sh`](../../databases/postgresql/tests/run_schema_tests.sh) (fresh cluster → apply → idempotent merge, revision capture, constraint and view checks).

| File | Contents |
|---|---|
| `001_core_schema.sql` | Tables, constraints, indexes, partitioning, merge / summary / retention functions |
| `002_views.sql` | Materialised views for the API, freshness view, refresh function |
| `003_roles.sql` | Least-privilege roles `pdd_app`, `pdd_etl`, `pdd_readonly` |
| `004_experiments_and_simulation.sql` | A/B assignments + events; isolated `pdd_sim` schema for simulated streaming output |
| `005_entity_merge.sql` | `merge_market()` / `merge_commodity()` for the name-review queue + summary rebuild |
| `010_reference_seed.sql` | Source, dataset, units, jobs, API limit policies |

Applied by `pdd migrate` (checksummed runner, ADR-007).

## 1. Entity–relationship diagram

```mermaid
erDiagram
    data_sources ||--o{ datasets : publishes
    datasets ||--o{ dataset_versions : "versioned as"
    datasets ||--o{ ingestion_jobs : "fetched by"
    ingestion_jobs ||--o{ ingestion_runs : executes
    ingestion_runs ||--o{ raw_files : stores
    ingestion_runs ||--o{ data_transformations : "lineage steps"
    ingestion_runs ||--o| data_quality_reports : reports
    ingestion_runs }o--o| dataset_versions : produces

    states ||--o{ districts : contains
    districts ||--o{ markets : contains
    commodities ||--o{ varieties : has
    states ||--o{ state_aliases : "known as"
    districts ||--o{ district_aliases : "known as"
    markets ||--o{ market_aliases : "known as"
    commodities ||--o{ commodity_aliases : "known as"

    markets ||--o{ market_prices : reports
    commodities ||--o{ market_prices : priced
    varieties ||--o{ market_prices : priced
    grades ||--o{ market_prices : graded
    price_units ||--o{ market_prices : "measured in"
    dataset_versions ||--o{ market_prices : "loaded by"
    raw_files ||--o{ market_prices : "derived from"
    market_prices ||--o{ market_price_revisions : "previous values"

    markets ||--o{ daily_price_summaries : ""
    commodities ||--o{ daily_price_summaries : ""
    markets ||--o{ monthly_price_summaries : ""
    commodities ||--o{ monthly_price_summaries : ""

    users ||--o{ user_sessions : has
    users ||--o{ saved_dashboards : owns
    saved_dashboards ||--o{ dashboard_filters : has
    users ||--o{ export_jobs : requests
    users ||--o{ statistical_analyses : runs
    experiment_configurations ||--o{ experiment_results : yields

    market_prices {
        bigint price_id PK
        date arrival_date PK "partition key"
        int market_id FK
        int commodity_id FK
        int variety_id FK
        smallint grade_id FK
        numeric min_price "NULL if not reported"
        numeric max_price
        numeric modal_price
        text_array quality_flags
        bytea record_hash
        bigint dataset_version_id FK
        bigint raw_file_id FK
    }
    raw_files {
        bigint raw_file_id PK
        text object_uri UK
        bytea sha256 "UK with dataset"
        jsonb request_params
        timestamptz retrieved_at
    }
    dataset_versions {
        bigint dataset_version_id PK
        text status
        date max_arrival_date
        text transform_code_version
    }
```

## 2. Table catalogue

The brief's 21 tables map as follows (snake_case names). Extra tables are marked ➕ with the reason.

| Brief name | Table | Purpose |
|---|---|---|
| Users | `users` (+ ➕ `user_sessions` for revocable refresh tokens) | Accounts, role, preferences |
| DataSources | `data_sources` | Organisation, licence, terms |
| Datasets | `datasets` | Configurable API resource ID, freshness threshold, limitations text |
| DatasetVersions | `dataset_versions` | One per successful load; publish / supersede |
| Commodities | `commodities` (+ ➕ `varieties`, ➕ `grades`) | Source grain is commodity × variety × grade |
| States / Districts / Markets | `states`, `districts`, `markets` | Hierarchy; markets have review status |
| — | ➕ `*_aliases` (4 tables) | Raw name → canonical entity; FK-safe, reviewable |
| — | ➕ `price_units` | Unit stored, not assumed |
| MarketPrices | `market_prices` (partitioned) + ➕ `market_price_revisions` + ➕ `stg_market_prices` | Facts, revision history, bulk-load staging |
| IngestionJobs / IngestionRuns | `ingestion_jobs`, `ingestion_runs` | Configured jobs; executions with retry chain |
| — | ➕ `raw_files` | Raw-layer manifest (URI, SHA-256, request) — the root of lineage |
| DataQualityReports | `data_quality_reports` | Per-run counts by rule |
| DataTransformations | `data_transformations` | Step-level lineage (inputs, outputs, engine, code version) |
| DailyPriceSummaries / MonthlyPriceSummaries | same | Incrementally maintained aggregates |
| SavedDashboards / DashboardFilters | same | User dashboards; typed filter rows with FKs |
| ExportJobs | `export_jobs` | Async exports with expiry |
| StatisticalAnalyses | `statistical_analyses` | Parameters, results, assumptions, limitations |
| ExperimentConfigurations / ExperimentResults | same | Pre-registered hypothesis, MDE, power, sample size |
| — | ➕ `api_limit_policies` | Admin-configurable rate limits |

## 3. Key design decisions

### 3.1 Grain and natural key
One fact row = **(arrival_date, market, commodity, variety, grade)** — the grain the source publishes. Enforced by `ux_market_prices_natural_key`. Variety and grade are `NOT NULL` (blank source values map to an `Unspecified` row) so the unique key works without `NULLS NOT DISTINCT` tricks.

### 3.2 Normalisation level
3NF for reference data (state → district → market; commodity → variety). The fact table holds only foreign keys and measures. Display names are joined at query time; the API caches the small reference tables.

### 3.3 Missing ≠ zero
Price columns are nullable and `CHECK (> 0)`. A zero from the source is **rejected by validation** (logged with reason), not stored. `ck_market_prices_some_price` stops a row with no price at all. Summaries use SQL aggregates, which ignore `NULL`s, so a missing modal price never pulls an average towards zero.

### 3.4 Idempotent loading and revisions
Pipeline `COPY`s a run into `stg_market_prices`, then `merge_staged_prices()` in one transaction:
1. rows whose key exists with a different `record_hash` → previous values copied to `market_price_revisions`;
2. `INSERT … ON CONFLICT (natural key) DO UPDATE … WHERE hash differs` — unchanged rows are not rewritten (no table bloat, no new version stamp);
3. returns inserted / updated / unchanged counts for the quality report.

Re-running the same day therefore produces `0 / 0 / N` — tested. (Finding during testing: the common `xmax = 0` trick to tell inserts from updates is not allowed on partitioned tables, so inserts are counted as `returned rows − revisions`.)

Duplicate-ingestion prevention also exists one level up: `raw_files (dataset_id, sha256)` is unique, and `ux_ingestion_runs_active` allows only one queued/running run per job and window.

### 3.5 Partitioning (justified, then measured)
`market_prices` is `PARTITION BY RANGE (arrival_date)` with yearly partitions created on demand by `ensure_market_prices_partition()`, plus a monitored `DEFAULT` partition.

- **Why:** nearly every query is date-bounded; history will grow to tens of millions of rows; per-year indexes stay small and hot; old years can be detached or moved to cheaper storage without `DELETE`.
- **Cost:** primary and unique keys must include `arrival_date`; queries without a date filter touch all partitions. The API always applies a date range (default: last 365 days).
- **Evidence:** the smoke test's `EXPLAIN` shows only `market_prices_y2025` scanned for a January 2025 query. Stage 2's optimisation module measures latency with and without partitioning on the real backfill.

### 3.6 Indexes (initial set — each one has a query that needs it)

| Index | Serves |
|---|---|
| `(commodity_id, market_id, arrival_date) INCLUDE (min, max, modal)` | History and market comparison; index-only scans |
| `(commodity_id, arrival_date)` | All markets for a commodity on / between dates (region views, latest) |
| `ux_market_prices_natural_key` | Upsert conflict target |
| `(dataset_version_id)` | Summary refresh for a version; lineage queries |
| GIN trigram on `commodities.name`, `commodity_aliases.normalised_name`, `markets.name` | MVP partial-match search and suggestions |

Stage 2 records `EXPLAIN (ANALYZE, BUFFERS)` before/after for each index and drops any that the plans do not use.

### 3.7 Summaries and materialised views

| Object | Type | Refresh |
|---|---|---|
| `daily_price_summaries` | Table | Incremental: only keys touched by the new version |
| `monthly_price_summaries` | Table | Incremental, months touched |
| `mv_latest_prices` | MV | `REFRESH … CONCURRENTLY` after publish |
| `mv_weekly_market_prices` | MV | same |
| `mv_state_monthly_prices` | MV | same; documented aggregation = mean/median **across market means** |
| `mv_commodity_coverage` | MV | same |
| `v_dataset_freshness` | View | live |

Tables (not MVs) are used where incremental refresh matters; MVs are used where a full concurrent refresh is cheap and simpler. That trade-off is an interview talking point.

### 3.8 Transactions
One run = one transaction for: merge, summaries, `dataset_versions.status = 'published'` and previous version `superseded`. The public API never sees a half-loaded day. MVs refresh after commit (`CONCURRENTLY`, so readers are not blocked).

### 3.9 Retention
- Raw files and price facts: kept (lineage). Old partitions can be detached and archived, never silently deleted.
- Export files: expire after 24 h (`purge_expired_data()`); object-store lifecycle rule deletes the file.
- Sessions: deleted 7 days after expiry. Soft-deleted users: purged after 30 days.

### 3.10 ORM boundary
SQLAlchemy ORM models for users, dashboards, exports, jobs, runs, datasets — CRUD with relationships and validation. Analytical endpoints use **explicit SQL** (SQLAlchemy `text()` with bound parameters, kept in `databases/postgresql/queries/*.sql`) because window functions, `percentile_cont` and partition-aware predicates are clearer and easier to `EXPLAIN` as SQL.

## 4. Example analytical queries (Stage 1–2 API)

```sql
-- Q1. Markets with the highest average modal price for a commodity in a period (ranking).
SELECT m.name AS market, di.name AS district, s.name AS state,
       round(avg(d.avg_modal_price), 2) AS avg_modal,
       count(d.avg_modal_price) AS days_with_modal_price,
       dense_rank() OVER (ORDER BY avg(d.avg_modal_price) DESC NULLS LAST) AS price_rank
FROM daily_price_summaries d
JOIN markets m USING (market_id)
JOIN districts di USING (district_id)
JOIN states s USING (state_id)
WHERE d.commodity_id = :commodity_id AND d.arrival_date BETWEEN :from AND :to
GROUP BY m.name, di.name, s.name
-- count(column) ignores NULLs: markets need enough days WITH a modal price to be ranked.
-- (Without this, a market with no modal prices ranks first, because DESC puts NULLs first —
--  caught by running this query against the test schema.)
HAVING count(d.avg_modal_price) >= :min_reporting_days
ORDER BY price_rank
LIMIT 20;

-- Q2. Month-over-month change in a state's average (window function LAG).
WITH monthly AS (
    SELECT month_start, mean_of_market_means
    FROM mv_state_monthly_prices
    WHERE commodity_id = :commodity_id AND state_id = :state_id
)
SELECT month_start, mean_of_market_means,
       round(100.0 * (mean_of_market_means - lag(mean_of_market_means) OVER w)
             / nullif(lag(mean_of_market_means) OVER w, 0), 1) AS pct_change_mom
FROM monthly
WINDOW w AS (ORDER BY month_start)
ORDER BY month_start;

-- Q3. Commodities with the greatest price variability (coefficient of variation).
SELECT c.name,
       round(stddev_samp(d.avg_modal_price) / nullif(avg(d.avg_modal_price), 0), 3) AS cv,
       count(DISTINCT d.market_id) AS markets
FROM daily_price_summaries d JOIN commodities c USING (commodity_id)
WHERE d.arrival_date BETWEEN :from AND :to
GROUP BY c.name
HAVING count(*) >= 100
ORDER BY cv DESC NULLS LAST
LIMIT 20;

-- Q4. 7-day moving average for one market (window frame).
SELECT arrival_date, avg_modal_price,
       round(avg(avg_modal_price) OVER (ORDER BY arrival_date
             RANGE BETWEEN INTERVAL '6 days' PRECEDING AND CURRENT ROW), 2) AS ma_7d
FROM daily_price_summaries
WHERE commodity_id = :commodity_id AND market_id = :market_id
  AND arrival_date BETWEEN :from AND :to
ORDER BY arrival_date;

-- Q5. Market coverage: how many markets reported in each month (data availability).
SELECT month_start, count(*) AS markets_reporting, sum(reporting_days) AS market_days
FROM monthly_price_summaries
WHERE commodity_id = :commodity_id AND month_start BETWEEN :from AND :to
GROUP BY month_start ORDER BY month_start;
```

Q4 uses a `RANGE` frame over dates, so a gap in reporting shrinks the window rather than reaching back to older reports — the moving average is "over the last 7 calendar days", which is what the UI label says.
