# Databricks — managed Spark with Delta Lake

**Question:** what does the same pipeline look like as a managed job with Delta Lake — and what do Delta's ACID
MERGE, table history/time travel and OPTIMIZE add over plain Parquet + PostgreSQL?

| Layer | Table | Notes |
|---|---|---|
| Bronze | `bronze_prices` | Auto Loader (`cloudFiles`) with checkpoint: each raw file is ingested once |
| Silver | `silver_prices`, `silver_rejected` | Shared rule code (`validate_and_clean_spark`); `MERGE` on the natural key, update only when the source hash changed → idempotent |
| Gold | `gold_daily`, `gold_state_monthly` | Same aggregation method as the public site (mean across market means) |

## Run (Databricks Free Edition, serverless — no cluster cost)
1. Add this repository as a Git folder in the workspace.
2. Create a volume `workspace.pdd.raw` and upload raw API pages (`raw/api/*.json`) from the raw layer
   (`s3://pdd-raw/...`, decompressed) — start with a sample if the free tier limits are reached.
3. Open `pdd_medallion_pipeline` and run it, or create the job from `job.json`
   (`databricks jobs create --json @big-data/databricks/job.json`; schedule is paused by default).

## Cost control
Free Edition only; no all-purpose clusters; the job is paused by default; sample data first.

**Verification status:** notebook not yet run in a Databricks workspace. The cleaning function it imports is
tested locally (pandas/PySpark parity test).
