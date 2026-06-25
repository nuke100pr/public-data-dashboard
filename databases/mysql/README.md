# MySQL comparison

**Question:** what changes when the same relational model and queries run on MySQL 8.4 (InnoDB)?

| Topic | PostgreSQL (this project) | MySQL 8.4 |
|---|---|---|
| Table storage | Heap + secondary indexes; covering index with `INCLUDE` | Clustered by PRIMARY KEY; secondary indexes store the PK |
| History query design | `(commodity_id, market_id, arrival_date) INCLUDE (prices)` | PK `(commodity_id, market_id, arrival_date, price_id)` → range read of the clustered index |
| Partitioning | Declarative, FKs allowed, per-partition indexes | RANGE partitioning, but **no foreign keys** on partitioned InnoDB tables |
| Materialised views | Native, `REFRESH … CONCURRENTLY` | None; summary tables maintained by jobs/triggers |
| Text search | `pg_trgm` (similarity, typo-tolerant) | `FULLTEXT` (word-based; no fuzzy matching) |
| Window functions / CTEs | Yes | Yes (8.0+) |
| `CHECK` constraints | Yes | Enforced since 8.0.16 |
| Arrays | `text[]` for flags | `JSON` column |
| Plans | `EXPLAIN (ANALYZE, BUFFERS)` | `EXPLAIN ANALYZE` (tree format) |

Run: `docker compose --profile mysql up -d mysql && pip install pymysql && python databases/mysql/run_lab.py`
(after real data is ingested). Output: `benchmarks/results/lab-mysql-*.json` with timings, both plans and storage.

**Why PostgreSQL stays primary:** materialised views with concurrent refresh, partitioning with foreign keys,
`pg_trgm`, arrays and richer SQL used directly by the product.

**Verification status:** not yet run against a live MySQL server.
