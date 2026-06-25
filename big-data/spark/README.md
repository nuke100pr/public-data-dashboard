# Apache Spark / PySpark in this project

Spark code lives in `pipelines/pdd_pipeline/spark/` and `pipelines/pdd_pipeline/streaming/`; this page explains it.

| Job | Command | Tested |
|---|---|---|
| Cleaning (rules R01–R10), parity with pandas | `pytest pipelines/tests/test_spark_parity.py` | yes (local[2]) |
| Batch reprocessing of a run / full history → lake + PostgreSQL | `python -m pdd_pipeline.spark.job --run-id N` or `--all-runs` | yes, end-to-end |
| Structured Streaming over **simulated** replayed events | `python -m pdd_pipeline.streaming.replay …` then `python -m pdd_pipeline.streaming.streaming_job` | yes |

## Concepts, mapped to code
- **DataFrames & Spark SQL:** column expressions in `cleaning.py`; window functions for R09; `groupBy` for R10.
- **RDDs:** DataFrames compile to RDDs of rows; `df.rdd.getNumPartitions()` shows the partitioning. The code
  avoids RDD-level Python lambdas because they bypass the Catalyst optimiser and serialise rows to Python.
- **Transformations vs actions / lazy evaluation:** `read`, `join`, `withColumn`, `where` only build a plan;
  `count()`, `collect()` and `write` are actions that run jobs. `job.py` documents where each action happens.
- **Shuffles:** R10's `groupBy(natural key)` and R09's window repartition rows by key across the cluster —
  the expensive part (disk + network). Small dimension tables are **broadcast** instead (no shuffle).
- **Partitioning:** `repartition("year","month")` before `partitionBy` writes one file set per month;
  `spark.sql.shuffle.partitions` is set explicitly; AQE (`spark.sql.adaptive.enabled`) coalesces small partitions.
- **Caching:** `df.cache()` once in `cleaning.py`, because the validated frame feeds four branches
  (accepted, rejected, counts, duplicates). Without it the whole lineage would be recomputed per branch.
- **Execution plans:** `df.explain("formatted")` — look for `BroadcastHashJoin` (good for dimensions),
  `Exchange hashpartitioning` (a shuffle) and `InMemoryTableScan` (cache hit).
- **Idempotent writes:** dynamic partition overwrite replaces only the months a run touched.

## When Spark is justified here
Daily increments are small and run in pandas. Spark is used for reprocessing the full history after a rule
change, deduplicating across years and building aggregates over everything. Measure both engines on the
same input (`benchmarks/`) and record row counts, runtime, peak memory and shuffle read/write from the Spark UI.
