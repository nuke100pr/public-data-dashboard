# Hadoop (HDFS) + Hive — batch processing experiment

**Question:** how do distributed file storage and a SQL-on-files warehouse organise and query the same multi-year
history, and what does that cost compared with PostgreSQL and the lakehouse (Parquet on S3) approach?

## Concepts shown
| Concept | Where |
|---|---|
| HDFS blocks (128 MB), replication factor, NameNode metadata vs DataNode storage | `load_hdfs.sh` (`hdfs fsck -files -blocks`) |
| Schema-on-read, EXTERNAL tables (data survives `DROP TABLE`) | `ddl.hql` |
| Partitioned tables (`year=YYYY` directories), `MSCK REPAIR`, partition pruning in `EXPLAIN` | `ddl.hql`, `batch_queries.hql` B1 |
| Bucketing + ORC, sampling | `facts_bucketed`, B3 |
| Batch SQL with windows (HiveQL) | B2 |

## Run (local, single DataNode — replication 1)
```bash
docker compose --profile hadoop up -d          # namenode (UI :9870), datanode, metastore, hiveserver2
python -m pdd_bench.snapshot --out /tmp/pdd-snap/real
big-data/hadoop/load_hdfs.sh /tmp/pdd-snap/real
docker compose exec -T hiveserver2 beeline -u jdbc:hive2://localhost:10000 -f /dev/stdin < big-data/hive/ddl.hql
docker compose exec -T hiveserver2 beeline -u jdbc:hive2://localhost:10000 -f /dev/stdin < big-data/hive/batch_queries.hql
```
Spark can query the same tables through the shared metastore (`spark.sql.catalogImplementation=hive`).

## When this is (not) the right tool
Hadoop/Hive is built for very large, append-mostly batch data on clusters of commodity machines. This dataset's
history (tens of millions of rows, a few GB as Parquet) fits on one machine; the module exists to show the model,
and the README of the benchmark results should state that plainly rather than claim a production need.

**Verification status:** not yet run against live Hadoop/Hive containers.
