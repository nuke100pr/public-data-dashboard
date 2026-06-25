# Trino — federated SQL

**Question:** can one SQL query combine PostgreSQL (reference data, quality flags) and Parquet history in the lake
without copying data into one system — and when is that slower than loading into a single engine?

## How federation works here
- `postgresql` catalog: JDBC connector; filters and simple aggregates are **pushed down** into PostgreSQL.
- `hive` catalog: Hive Metastore (schema only) + Parquet files in MinIO/S3; Trino reads only needed columns and
  **prunes partitions** (`year`). The coordinator plans; workers scan splits in parallel.
- Joins between catalogs happen in Trino (small PostgreSQL side is broadcast).

## Run
```bash
python -m pdd_bench.snapshot --out /tmp/pdd-snap/real
mc cp --recursive /tmp/pdd-snap/real/ local/pdd-lake/bench/real/     # or aws s3 cp
docker compose --profile trino up -d
docker compose exec trino trino -f /dev/stdin < analytics-engines/trino/setup.sql
docker compose exec -T trino trino < analytics-engines/trino/federated_queries.sql
pip install trino && python -m pdd_bench.run --engines trino,postgresql --runs 7
```
Note: snapshot folders are named `year=YYYY`, matching the `year` partition column.

**Verification status:** not yet run against a live Trino/Hive Metastore.
