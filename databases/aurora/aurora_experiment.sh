#!/usr/bin/env bash
# Amazon Aurora PostgreSQL experiment: create a SMALL, SHORT-LIVED cluster, migrate, benchmark, DELETE.
# Costs money while it exists. Requires: aws CLI v2 configured, a VPC subnet group + security group that
# allows your IP on 5432 (set below). Run each step deliberately:
#   ./aurora_experiment.sh create | wait | migrate | bench | failover | destroy
set -euo pipefail
ID="${AURORA_ID:-pdd-aurora-exp}"
REGION="${AWS_REGION:-ap-south-1}"
SUBNET_GROUP="${AURORA_SUBNET_GROUP:?set AURORA_SUBNET_GROUP}"
SG="${AURORA_SECURITY_GROUP:?set AURORA_SECURITY_GROUP}"
PASS="${AURORA_PASSWORD:?set AURORA_PASSWORD}"

case "${1:-}" in
  create)
    aws rds create-db-cluster --region "$REGION" --db-cluster-identifier "$ID" --engine aurora-postgresql \
      --engine-version 16.4 --master-username pdd --master-user-password "$PASS" --database-name pdd \
      --db-subnet-group-name "$SUBNET_GROUP" --vpc-security-group-ids "$SG" --storage-encrypted \
      --serverless-v2-scaling-configuration MinCapacity=0.5,MaxCapacity=2 --backup-retention-period 1 \
      --tags Key=project,Value=public-data-dashboard Key=purpose,Value=experiment
    for i in 1 2; do   # writer + one reader, to observe replica lag and failover
      aws rds create-db-instance --region "$REGION" --db-instance-identifier "$ID-$i" --db-cluster-identifier "$ID" \
        --engine aurora-postgresql --db-instance-class db.serverless --publicly-accessible
    done ;;
  wait)
    aws rds wait db-instance-available --region "$REGION" --db-instance-identifier "$ID-1"
    aws rds wait db-instance-available --region "$REGION" --db-instance-identifier "$ID-2"
    aws rds describe-db-clusters --region "$REGION" --db-cluster-identifier "$ID" \
      --query 'DBClusters[0].{writer:Endpoint,reader:ReaderEndpoint,status:Status}' ;;
  migrate)
    W=$(aws rds describe-db-clusters --region "$REGION" --db-cluster-identifier "$ID" --query 'DBClusters[0].Endpoint' --output text)
    DATABASE_URL="postgresql://pdd:$PASS@$W:5432/pdd?sslmode=require" pdd migrate
    # copy data: dump from the local/primary database, restore into Aurora (same schema, same versions)
    pg_dump --data-only --schema=pdd "${SOURCE_DATABASE_URL:?set SOURCE_DATABASE_URL}" | \
      psql "postgresql://pdd:$PASS@$W:5432/pdd?sslmode=require" -q ;;
  bench)
    W=$(aws rds describe-db-clusters --region "$REGION" --db-cluster-identifier "$ID" --query 'DBClusters[0].Endpoint' --output text)
    R=$(aws rds describe-db-clusters --region "$REGION" --db-cluster-identifier "$ID" --query 'DBClusters[0].ReaderEndpoint' --output text)
    DATABASE_URL="postgresql://pdd:$PASS@$W:5432/pdd?sslmode=require" python -m pdd_bench.run --engines postgresql --runs 9 --out benchmarks/results
    DATABASE_URL="postgresql://pdd:$PASS@$R:5432/pdd?sslmode=require" python databases/aurora/connection_probe.py ;;
  failover)
    aws rds failover-db-cluster --region "$REGION" --db-cluster-identifier "$ID"
    echo "Run connection_probe.py in another terminal during failover to measure the reconnect gap." ;;
  destroy)
    for i in 1 2; do aws rds delete-db-instance --region "$REGION" --db-instance-identifier "$ID-$i" --skip-final-snapshot || true; done
    aws rds wait db-instance-deleted --region "$REGION" --db-instance-identifier "$ID-1" || true
    aws rds delete-db-cluster --region "$REGION" --db-cluster-identifier "$ID" --skip-final-snapshot
    echo "Deleted. Check the console for leftover snapshots." ;;
  *) echo "usage: $0 create|wait|migrate|bench|failover|destroy"; exit 1 ;;
esac
