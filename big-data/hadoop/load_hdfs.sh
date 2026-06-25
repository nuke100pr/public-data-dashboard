#!/usr/bin/env bash
# Copy a benchmark snapshot into HDFS and show how HDFS stores it (blocks, replication).
# Usage: big-data/hadoop/load_hdfs.sh /path/to/snapshot
set -euo pipefail
SNAP="${1:?snapshot directory}"
docker compose cp "$SNAP" namenode:/tmp/snapshot
docker compose exec -T namenode bash -c '
  hdfs dfs -mkdir -p /warehouse/pdd/facts &&
  for d in /tmp/snapshot/facts/year=*; do hdfs dfs -put -f "$d" /warehouse/pdd/facts/; done &&
  hdfs dfs -mkdir -p /warehouse/pdd/dim_markets_dir && hdfs dfs -put -f /tmp/snapshot/dim_markets.parquet /warehouse/pdd/dim_markets_dir/ &&
  hdfs dfs -ls -R /warehouse/pdd | head -20 &&
  echo "--- block report (files, blocks, replication):" &&
  hdfs fsck /warehouse/pdd -files -blocks | tail -25'
