# Interview questions and answers (grounded in this codebase)

Each answer points at the code that backs it. Replace "[measured]" placeholders with your own benchmark numbers
before using them — never quote numbers you have not measured.

## Pipeline and data quality
**How does the pipeline work end to end?**
Scheduler (`ingestion/pdd_ingestion/scheduling/worker.py`) plans a window → connector pages the data.gov.in API
with throttling and retries → raw pages are stored unmodified with SHA-256 (`raw_storage/writer.py`) → the pipeline
parses source strings, applies rules R01–R12, normalises names and maps them to canonical entities, writes
validated/rejected/clean Parquet, then in **one PostgreSQL transaction** COPYs to staging, merges, updates
summaries and publishes a dataset version (`pipelines/pdd_pipeline/process.py`, `load.py`).

**ETL or ELT?** Both: ETL into the lake (Python/PySpark clean the data), ELT inside PostgreSQL (merge + summaries
in SQL, close to the data, transactional).

**How are public datasets ingested safely?** Resource id is configuration, verified by `pdd probe` (field contract,
paging, date-filter format). Unverified datasets are refused. API key is redacted from every stored URL.

**Missing and invalid data?** Missing stays `NULL` (DB check constraints forbid 0 and negative prices); zero/negative
→ rejected with reason; unparseable price text → that price NULL + flag; min > modal → flagged, not changed;
corrections are formatting only and counted. pandas 3's NaN-for-missing is handled by one `is_missing()` helper
(found by the parity test — ADR-022).

**How are duplicates prevented?** Four levels: one active run per job/window (partial unique index + advisory lock);
identical raw payloads stored once (`UNIQUE(dataset_id, sha256)`); exact duplicate rows dropped, conflicting
duplicates quarantined; serving upsert on the natural key that only updates when the source hash changed.
Re-running a day gives 0 inserted / 0 updated (tested).

**Source metadata and lineage?** `raw_files` (URI, hash, request, time) → `ingestion_runs` → `data_transformations`
(step, engine, inputs → outputs, rows, code version) → `dataset_versions`; every fact row has `raw_file_id` and
`dataset_version_id`.

**Dataset versioning?** Each load that changes data publishes a new version and supersedes the previous one;
revised values go to `market_price_revisions` with old and new version ids.

**How is data quality measured?** A per-run report: received, accepted, corrected, flagged, rejected, exact and
conflicting duplicates, counts per rule, rejected-rows file — shown in Admin and on the Data page.

## Databases and SQL
**Schema design?** 3NF reference data (state → district → market; commodity → variety), fact grain = market ×
commodity × variety × grade × date, alias tables for name mapping, lineage tables, user tables
(`databases/postgresql/schema/001_core_schema.sql`, ER diagram in `documentation/database`).

**Why PostgreSQL?** Constraints + transactions for integrity, partitioning with FKs, MVs with concurrent refresh,
window functions, `pg_trgm` search, arrays/JSONB, `EXPLAIN (ANALYZE, BUFFERS)`. Data size fits one instance.

**Joins and window functions in the app?** Compare query uses `row_number() OVER (PARTITION BY market ORDER BY
date DESC)` + `FILTER` to get each market's latest report; month-over-month uses `lag()`; moving averages use a
`RANGE` frame over dates (calendar days, so gaps shrink the window instead of reaching back).

**How were queries optimised / how do indexes help?** Covering index `(commodity_id, market_id, arrival_date)
INCLUDE (prices)` for history (index-only scans); `(commodity_id, arrival_date)` for cross-market views;
summaries/MVs for aggregates. `pdd_bench.pg_explain` runs each change in a rolled-back transaction and records
plans and times ([measured]).

**Execution plans?** Read bottom-up: scan type (Seq/Index/Index Only/Bitmap), join type (Hash/Merge/Nested Loop),
estimated vs actual rows (bad estimates → bad plans → `ANALYZE`), buffers hit vs read.

**Partitioning?** Yearly range partitions; date filters prune partitions (seen in `EXPLAIN`); old years can be
detached; cost: keys must include the partition key and undated queries touch all partitions.

**Materialised views?** Stored query results; `REFRESH … CONCURRENTLY` needs a unique index and lets readers
continue. Used for latest prices, weekly series, state-monthly and coverage; incremental *tables* for daily/monthly
because only touched keys need recomputation.

**ORM?** SQLAlchemy ORM for CRUD (users, dashboards, exports); explicit SQL files for analytics (ADR-008).

**PostgreSQL vs MySQL?** InnoDB clusters by primary key (so the PK was designed as the history access path);
no FKs on partitioned tables; no MVs; FULLTEXT instead of trigram similarity (`databases/mysql`).

**MongoDB vs PostgreSQL?** Documents for raw source records whose shape varies and for nested metadata read
as one unit; relational for facts that need joins and constraints (`databases/mongodb`).

**DynamoDB modelling?** Access patterns first, then keys: `PK=MKT#m#COM#c`, `SK=D#date…` for ranges, a `LATEST`
item for the latest read, GSI1 for "all markets on a date", sparse GSI2 for "markets in a state". Anything not
designed for needs a Scan.

**How does Cassandra distribute data?** Partition key hashed to a token ring; replicas on the next RF nodes;
writes to commit log + memtable → SSTables + compaction; tunable consistency. One table per query; partition
`(commodity, market, year)` bounds partition size; unset instead of null avoids tombstones.

**Elasticsearch/OpenSearch?** Inverted index with analysers: edge n-grams for autocomplete, fuzziness for typos,
alias field for alternative names; alias swap for zero-downtime rebuilds; API falls back to `pg_trgm`.

## Big data
**How does Spark distribute work?** Driver builds a DAG from DataFrame operations; stages split at shuffles; tasks
run per partition on executors. **Transformations vs actions:** `withColumn/join/where` are lazy; `count`,
`collect`, `write` trigger jobs. **Shuffles:** R10's `groupBy` on the natural key moves rows across the network;
small dimension tables are broadcast instead. **Caching:** the validated frame is cached because four branches
reuse it. Parity with pandas is tested.

**Hadoop and Hive?** HDFS splits files into replicated blocks (NameNode = metadata, DataNodes = data); Hive maps
tables onto directories (schema-on-read), partitions = subdirectories, `MSCK REPAIR` discovers them.

**Databricks?** Managed Spark: Auto Loader for incremental file ingestion, Delta Lake for ACID `MERGE`, history and
time travel, `OPTIMIZE`; same rule code imported from the repo.

**Streaming vs batch?** Streaming processes unbounded input in micro-batches with state; here events are
**simulated** by replaying stored records. Watermark (14 days) bounds state and drops very late events;
`dropDuplicates` within the watermark; checkpoint makes restarts resume; `foreachBatch` sink records batch ids so
a replayed batch is skipped (all tested).

**Trino federation?** Coordinator plans one query over catalogs (PostgreSQL via JDBC with pushdown, Parquet via
Hive metastore with partition pruning), joins in Trino.

**ClickHouse columnar storage?** Reads only needed columns, compresses well, sparse primary index skips granules,
vectorised execution; trade-offs: eventual dedup (`ReplacingMergeTree`), no FKs/transactions.

**StarRocks?** MPP with cost-based optimiser, hash-distributed buckets, async MVs with automatic query rewrite.

**How were databases benchmarked?** Same snapshot for every engine, workloads W1–W5 written idiomatically,
cold + warm runs, p50/p95, checksums to confirm identical answers, hardware and data size recorded ([measured]).

## Statistics and data science
**Summary statistics?** Over reported days only (no filling): mean, median, std, CV, first-vs-last-week change,
log-change volatility, calendar-based 7/30-day moving averages, plain-language explanation.

**Hypothesis testing?** Welch's t-test (unequal variances) + Mann–Whitney + Hedges' g; daily prices are
autocorrelated, so a weekly block-bootstrap CI is reported as the honest interval.

**Regression evaluation?** Time-ordered train/test split (no leakage), test RMSE/MAE/MAPE against a naive
"same as last value" baseline, residual plot, Durbin–Watson. It is labelled exploratory — on test data a simple
model can fail to beat the naive baseline, and the tool says so.

**A/B experiment design?** Hypothesis, primary metric, MDE, α, power fixed before launch → required sample per
variant; deterministic hash assignment; analysis refuses conclusions before the sample size is reached.

**Mathematical optimisation?** LP: minimise Σ q·(price + transport) subject to demand, capacities, budget,
optional share limit; solved with HiGHS; output labelled hypothetical with assumptions and binding constraints.

## Product and architecture
**Tableau connection?** Read-only role → `pdd_reporting` views (live) or CSV extracts with a source file.

**Analytical API design?** Every data response carries `meta` (source, licence, version, freshness); keyset
pagination; validated parameters; problem-details errors; rate limits.

**Large datasets in the dashboard?** Pre-aggregated grains (day/week/month), max 5 series, date-bounded queries,
partition pruning, async exports streamed by keyset pages.

**Data freshness?** `v_dataset_freshness`: last reported date vs expected lag → badge, admin view, alert.

**Scaling?** Read replicas or a cache for the API, larger instance, partitions per year; Spark for reprocessing;
promote ClickHouse for analytics only if measured need. Ingestion scales with run windows.

**Trade-offs made?** Monolith over services; in-process rate limiting (single API process); pandas + Spark with
parity tests instead of Spark-only; SQL migrations over autogenerate; experiments isolated (ADRs 001–023).
