# StarRocks — alternative analytical engine

**Question:** how does an MPP engine with a cost-based optimiser, colocated hash distribution and automatic
materialised-view rewrite compare with ClickHouse — especially on the join-heavy W5 vs the scan-heavy W1/W4?
No winner is assumed; the benchmark decides, per workload.

| Concept | Here |
|---|---|
| Table model | DUPLICATE KEY (all rows kept), sort key `(commodity_id, market_id, arrival_date)` → prefix index |
| Distribution | `HASH(commodity_id, market_id)` into 8 buckets → parallel scans, colocated aggregation |
| Partitioning | yearly expression partitions |
| MV | async `mv_state_month`; the optimiser rewrites W1 to use it transparently |

## Run
```bash
docker compose --profile starrocks up -d starrocks            # FE :9030 (MySQL protocol), :8030 (HTTP)
# upload the snapshot to s3://pdd-lake/bench/real/ (see Trino README), then:
mysql -h 127.0.0.1 -P 9030 -u root < analytics-engines/starrocks/schema.sql
mysql -h 127.0.0.1 -P 9030 -u root < analytics-engines/starrocks/load.sql
pip install pymysql && python -m pdd_bench.run --engines clickhouse,starrocks --runs 7
```
Run both engines on the same machine, one at a time, with the same memory limits, and report cold and warm runs.

**Verification status:** not yet run against a live StarRocks instance.
