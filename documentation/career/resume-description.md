# Resume-ready project description

Fill the bracketed values from your own runs (`ingestion_runs`, `benchmarks/results/`) before using these lines.
Do not use a line whose number you have not measured.

**Public Data Dashboard — Indian mandi price explorer** · Python, PostgreSQL, PySpark, FastAPI, React · [link]

- Built a public dashboard over government-reported agricultural prices (data.gov.in / AGMARKNET) with search,
  cascading location filters, history charts, market and regional comparison, statistics and attributed exports.
- Designed an idempotent ingestion pipeline: immutable raw layer with SHA-256 dedup, 12 validation rules,
  natural-key + source-hash upserts with revision history, and step-level lineage from every price row to its raw
  file; re-running a day produces no duplicates (tested).
- Modelled a partitioned PostgreSQL schema with summary tables, concurrently refreshed materialised views and
  least-privilege roles; optimised history queries with covering indexes and partition pruning
  ([before → after ms on N rows, measured]).
- Implemented the cleaning rules in both pandas and PySpark with a parity test in CI; used Spark for full-history
  reprocessing ([rows, runtime, cluster size]) and Spark Structured Streaming (watermarks, checkpoints,
  idempotent sink) on clearly labelled replayed events.
- Benchmarked PostgreSQL against ClickHouse, StarRocks and Trino on five shared workloads with result checksums
  ([headline result with data size and hardware]); compared MySQL, MongoDB, DynamoDB, Cassandra and
  OpenSearch on access-pattern-specific designs.
- Added statistical tools on real data: Welch/Mann–Whitney tests with block-bootstrap intervals, exploratory
  regression evaluated against a naive baseline, an LP sourcing calculator, and a pre-registered A/B testing
  framework with power analysis.
- Shipped a FastAPI REST API (51 endpoints, OpenAPI) with Argon2id/JWT auth, rotating refresh tokens, rate
  limits and CSV-injection-safe exports; 51 automated tests against a real PostgreSQL.

**Short version (2 lines):** Public dashboard for Indian agricultural market prices: idempotent, lineage-tracked
pipeline (Python/PySpark → partitioned PostgreSQL), FastAPI + React app, and benchmarked comparisons of analytical
and NoSQL databases. [link]
