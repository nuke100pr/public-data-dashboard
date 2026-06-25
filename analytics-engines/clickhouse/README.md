# ClickHouse — primary analytical-database experiment

**Question:** for historical aggregations over all markets and years, how much faster is a column store than
partitioned PostgreSQL with summary tables and materialised views — and at what storage and operational cost?

## Why it can be faster (what to look for in results)
- **Columnar storage:** W1/W4 read 3–4 of 11 columns; PostgreSQL reads whole rows (heap pages).
- **Compression:** low-cardinality integer ids and sorted dates compress well; compare `compressed` vs PostgreSQL table size.
- **Sparse primary index (`ORDER BY commodity_id, market_id, arrival_date`):** skips 8,192-row granules that cannot match.
- **Vectorised execution** over column blocks.
- **Projection `p_state_month`:** a pre-aggregation that the optimiser uses transparently for W1.

## Trade-offs (why it is NOT the system of record)
- No foreign keys or multi-row transactions; updates are eventual (`ReplacingMergeTree` dedupes at merge time —
  exact answers need `FINAL`, whose cost should be measured).
- Denormalised `state_id`/`district_id`: entity merges must be re-applied by reloading.
- Another service to operate. PostgreSQL with summaries may already meet the product's latency target (NFR-01).

## Run
```bash
docker compose --profile clickhouse up -d clickhouse
python -m pdd_bench.snapshot --out /tmp/pdd-snap/real
analytics-engines/clickhouse/load.sh /tmp/pdd-snap/real
pip install clickhouse-connect
python -m pdd_bench.run --engines postgresql,clickhouse --runs 7 --snapshot /tmp/pdd-snap/real
```
Queries are the shared workloads in `benchmarks/pdd_bench/workloads.py` (W1–W5, ClickHouse dialect).
For engine behaviour at larger sizes, use `--scale 10` snapshots and label every number "synthetic ×10".

**Verification status:** not yet run against a live ClickHouse instance; record results in `benchmarks/results/`.
