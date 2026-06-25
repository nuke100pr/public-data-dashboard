#!/usr/bin/env bash
# Load a benchmark snapshot (python -m pdd_bench.snapshot --out DIR) into ClickHouse.
# Usage: analytics-engines/clickhouse/load.sh /path/to/snapshot
set -euo pipefail
SNAP="${1:?snapshot directory}"
CH="docker compose exec -T clickhouse clickhouse-client -u pdd --password ${CLICKHOUSE_PASSWORD:-pdd} --multiquery"
$CH < "$(dirname "$0")/schema.sql"
$CH -q "TRUNCATE TABLE pdd.facts; TRUNCATE TABLE pdd.dim_markets; TRUNCATE TABLE pdd.dim_commodities; TRUNCATE TABLE pdd.dim_states"
start=$(date +%s.%N)
for f in "$SNAP"/facts/year=*/part.parquet; do
  # Column list makes the optional synthetic_copy column irrelevant.
  python3 - "$f" <<'PY' | $CH -q "INSERT INTO pdd.facts (arrival_date,state_id,district_id,market_id,commodity_id,variety_id,grade_id,min_price,max_price,modal_price,dataset_version_id) FORMAT Parquet"
import sys, pyarrow.parquet as pq, pyarrow as pa
cols = ["arrival_date","state_id","district_id","market_id","commodity_id","variety_id","grade_id","min_price","max_price","modal_price","dataset_version_id"]
t = pq.read_table(sys.argv[1], columns=cols); s = pa.BufferOutputStream(); pq.write_table(t, s); sys.stdout.buffer.write(s.getvalue().to_pybytes())
PY
done
for d in dim_markets dim_commodities dim_states; do $CH -q "INSERT INTO pdd.$d FORMAT Parquet" < "$SNAP/$d.parquet"; done
$CH -q "OPTIMIZE TABLE pdd.facts FINAL"
end=$(date +%s.%N)
echo "load_seconds=$(echo "$end - $start" | bc)"
$CH -q "SELECT table, sum(rows) rows, formatReadableSize(sum(data_compressed_bytes)) compressed,
               formatReadableSize(sum(data_uncompressed_bytes)) uncompressed
        FROM system.parts WHERE database = 'pdd' AND active GROUP BY table FORMAT PrettyCompact"
