# Benchmarks

All benchmarks are reproducible scripts. **No result is published without its context** (hardware, dataset size,
real vs synthetic, engine version, configuration), and none are committed until they come from real data.

| Area | Tool | Measures |
|---|---|---|
| Ingestion | `ingestion_runs`, `data_transformations` (recorded on every run) | records/s, download duration, validation time, failure rate, duplicate pages |
| Spark vs pandas | `pdd_pipeline.spark.job` + Spark UI; `data_transformations.params` | transformation time, rows, shuffle read/write, partitions, peak memory |
| PostgreSQL optimisation | `python -m pdd_bench.pg_explain` | E1 index, E2 partition pruning, E3 MV vs live, E4 summary vs raw, E5 join strategy — plans + median times |
| Analytical engines | `python -m pdd_bench.run --engines postgresql,clickhouse,starrocks,trino` | W1–W5 cold/warm p50/p95, result checksums (same answer check), optional concurrency |
| Database lab | `databases/{mysql,mongodb,dynamodb,cassandra}/run_lab.py` | load throughput, access-pattern latency, plans, storage |
| Search | `databases/search/compare_search.py` | pg_trgm vs OpenSearch vs Elasticsearch latency + top-1 accuracy |
| Aurora | `databases/aurora/connection_probe.py` + `pdd_bench.run` | connect time, RTT, failover gap, W1–W5 |
| Dashboard/API | `wrk`/`hey` against `/api/v1/prices/history` etc., or browser performance panel | API p50/p95, search latency, chart load, export time |
| Statistics | `statistical_analyses.duration_ms`, `sample_size` (stored per analysis) | analysis duration vs data size; numerical checks in `statistics/tests` |

## Workflow
```bash
python -m pdd_bench.snapshot --out /data/bench/real                 # same input for every engine
python -m pdd_bench.snapshot --out /data/bench/synth10 --scale 10   # optional, SYNTHETIC ×10
python -m pdd_bench.pg_explain --out benchmarks/results
python -m pdd_bench.run --engines postgresql,clickhouse --runs 7 --snapshot /data/bench/real --out benchmarks/results
```
Rules: run engines one at a time on the same machine; report cold and warm; compare checksums before
comparing times; never conclude "X is faster" in general — only for the workload, data and hardware measured.
