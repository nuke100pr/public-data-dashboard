# Architecture Decision Records

Short records of the decisions taken while building the project: context, decision, consequences.
Status: all **accepted** unless noted. Newer records can supersede older ones.

| # | Decision |
|---|---|
| [001](#adr-001-modular-monolith) | Modular monolith, Python end to end |
| [002](#adr-002-postgresql-as-system-of-record-and-serving-database) | PostgreSQL as system of record and serving database |
| [003](#adr-003-immutable-raw-layer-in-object-storage) | Immutable raw layer in object storage |
| [004](#adr-004-pandas-for-daily-increments-pyspark-for-reprocessing-with-a-parity-test) | pandas for daily increments, PySpark for reprocessing, with a parity test |
| [005](#adr-005-apscheduler-worker--postgresql-advisory-locks-instead-of-airflow) | APScheduler worker + PostgreSQL advisory locks instead of Airflow |
| [006](#adr-006-natural-key--source-hash-for-idempotency-and-revision-history) | Natural key + source hash for idempotency and revision history |
| [007](#adr-007-sql-file-migrations-instead-of-alembic-autogenerate) | SQL-file migrations instead of Alembic autogenerate |
| [008](#adr-008-orm-for-crud-explicit-sql-for-analytics) | ORM for CRUD, explicit SQL for analytics |
| [009](#adr-009-yearly-range-partitioning-of-market_prices) | Yearly range partitioning of `market_prices` |
| [010](#adr-010-summary-tables-for-incremental-aggregates-materialised-views-for-the-rest) | Summary tables for incremental aggregates, MVs for the rest |
| [011](#adr-011-in-process-rate-limiting) | In-process rate limiting |
| [012](#adr-012-search-pg_trgm-first-opensearch-optional-with-automatic-fallback) | Search: pg_trgm first, OpenSearch optional with fallback |
| [013](#adr-013-scipy-linprog-instead-of-pulp-for-optimisation) | SciPy `linprog` instead of PuLP for optimisation |
| [014](#adr-014-exports-as-zip-with-data-dictionary-and-source) | Exports as ZIP with data dictionary and source |
| [015](#adr-015-unknown-names-become-provisional-entities) | Unknown names become provisional entities |
| [016](#adr-016-datagovin-resource-id-is-configuration-verified-by-a-probe) | data.gov.in resource ID is configuration, verified by a probe |
| [017](#adr-017-auth-argon2id--short-jwt--rotating-refresh-cookie) | Auth: Argon2id + short JWT + rotating refresh cookie |
| [018](#adr-018-selection-state-lives-in-the-url) | Frontend selection state lives in the URL |
| [019](#adr-019-simulated-data-isolated-in-its-own-schema) | Simulated data isolated in its own schema |
| [020](#adr-020-experiment-modules-are-opt-in-docker-compose-profiles) | Experiment modules are opt-in Docker Compose profiles |
| [021](#adr-021-regional-averages-are-means-across-market-means) | Regional averages are means across market means |
| [022](#adr-022-missing-values-handled-as-missing-everywhere-including-pandas-3) | Missing values handled as missing everywhere (incl. pandas 3) |
| [023](#adr-023-one-test-database-per-test-module) | One test database per test module |

---

### ADR-001: Modular monolith, Python end to end
**Context.** One developer, one domain, interview-explainable. **Decision.** One FastAPI app, one worker, one
pipeline package, sharing a core package (`pdd_core`); Python for API, ingestion, pandas/PySpark and statistics.
**Consequences.** Shared validation and normalisation code; one deployable image; no network hops between
"services". If one area needs independent scaling (e.g. exports), it can be split out later along package lines.

### ADR-002: PostgreSQL as system of record and serving database
**Context.** Data size (tens of millions of rows over years) fits one well-indexed relational database.
**Decision.** PostgreSQL 16 holds entities, facts, lineage, users, and serves all public queries.
**Consequences.** Constraints and transactions protect integrity; analytical engines are experiments, promoted
only by measured need (see analytical architecture, promotion criteria).

### ADR-003: Immutable raw layer in object storage
**Decision.** API pages / CSVs are stored byte-for-byte (gzip, `mtime=0`) under
`source=/dataset=/ingest_date=/run_id=/…` with SHA-256, write-once (`If-None-Match: *` on S3; `O_EXCL` locally;
object lock on the MinIO bucket). **Consequences.** Any rule change can be replayed from raw (`pdd reprocess`,
Spark `--all-runs`); identical payloads are detected by hash and stored once.

### ADR-004: pandas for daily increments, PySpark for reprocessing, with a parity test
**Context.** Daily data is small; full-history reprocessing is not. **Decision.** Same rules in two engines;
`test_spark_parity.py` asserts identical accepted rows, reject reasons, flags, hashes and counts on a fixture
covering every rule. **Consequences.** Two implementations to maintain, but divergence is caught by CI.
The parity test found two real bugs during development (ADR-022, and a lazily-evaluated Spark column reference).

### ADR-005: APScheduler worker + PostgreSQL advisory locks instead of Airflow
**Decision.** Cron triggers come from `ingestion_jobs.schedule_cron`; `pg_try_advisory_lock(job)` prevents
concurrent runs; a partial unique index blocks duplicate active runs per window; automatic retry runs are chained
through `parent_run_id`. **Consequences.** One small process instead of a scheduler platform. Revisit if the
number of pipelines/DAG dependencies grows.

### ADR-006: Natural key + source hash for idempotency and revision history
**Decision.** Grain `(arrival_date, market, commodity, variety, grade)`; `record_hash` = SHA-256 of the *source*
strings. Merge inserts new keys, updates only changed hashes and first copies old values to
`market_price_revisions`. **Consequences.** Re-runs are no-ops (tested: 0 inserted / 0 updated); source
corrections are visible and auditable. A cosmetic change in our own normalisation does not look like a revision.
(Implementation note: the `xmax = 0` insert-detection trick does not work on partitioned tables, so inserts are
counted as returned rows minus revisions.)

### ADR-007: SQL-file migrations instead of Alembic autogenerate
**Context.** The schema is SQL-first: partitions, PL/pgSQL functions, materialised views, roles.
**Decision.** Numbered SQL files applied by a ~40-line runner with checksums (`pdd migrate`); 003 and 010+ are
idempotent and re-applied when changed; an applied structural file may not change (add a new one).
**Consequences.** What you read is what runs; ORM models map onto existing tables.

### ADR-008: ORM for CRUD, explicit SQL for analytics
**Decision.** SQLAlchemy ORM for users, sessions, dashboards, filters, exports, analyses, experiments, limits;
named `.sql` files with bound parameters for analytical queries. **Consequences.** Analytical SQL is readable and
`EXPLAIN`-able; no string-built SQL from user input (identifiers come only from code constants).

### ADR-009: Yearly range partitioning of `market_prices`
**Decision.** `PARTITION BY RANGE (arrival_date)`, yearly partitions created on demand, monitored DEFAULT
partition. **Consequences.** Date filters prune partitions (verified in `EXPLAIN`); keys include `arrival_date`;
the API always applies a date range. Measured on real data by `pdd_bench.pg_explain` E2.

### ADR-010: Summary tables for incremental aggregates, MVs for the rest
**Decision.** Daily/monthly summaries are tables updated only for keys touched by a new version; weekly, latest,
state-monthly and coverage are MVs refreshed `CONCURRENTLY`. **Consequences.** Cheap daily refresh; readers
never blocked.

### ADR-011: In-process rate limiting
**Decision.** Sliding-window limiter in the API process; limits per policy from `api_limit_policies`
(admin-editable, cached 60 s); per user when authenticated, per IP otherwise; anonymous exports also limited per
hashed IP in the database. **Consequences.** Exact for a single API process (the deployment model). Multiple
replicas would need a shared store behind the same interface.

### ADR-012: Search: pg_trgm first, OpenSearch optional with automatic fallback
**Decision.** Commodity search uses PostgreSQL exact/prefix/substring/trigram ranking. If `OPENSEARCH_URL` is
set, the API uses OpenSearch (edge n-grams, fuzziness, aliases) and falls back to PostgreSQL for 60 s on any
error. **Consequences.** Search never depends on an optional service; the comparison script measures whether the
engine is worth it.

### ADR-013: SciPy `linprog` instead of PuLP for optimisation
**Context.** PuLP 4 changed its API incompatibly (variables created through the problem; solver command names
removed). **Decision.** Use `scipy.optimize.linprog` (HiGHS), already a dependency, stable API.
**Consequences.** One fewer dependency; the LP formulation is unchanged and documented in the module.

### ADR-014: Exports as ZIP with data dictionary and source
**Decision.** Async export jobs produce a ZIP: data file (CSV with BOM / JSON / Parquet), `DATA_DICTIONARY.md`,
`SOURCE.txt` (licence, dataset version, filters, extraction time, limitations). CSV cells beginning with
`= + - @ TAB CR` are prefixed with `'`. Anonymous exports are row-capped; files expire after 24 h.
**Consequences.** Every downloaded file carries attribution; spreadsheet formula injection is neutralised.

### ADR-015: Unknown names become provisional entities
**Decision.** Unmapped states/districts/markets/commodities are created as `provisional` with an `auto` alias
and flagged `new_entity`; admins confirm or merge (aliases and facts move; colliding facts stay on the merged
entity and are counted). **Consequences.** Ingestion never stops for a new market; quality stays reviewable.

### ADR-016: data.gov.in resource ID is configuration, verified by a probe
**Context.** A resource page for daily prices states that its own API is unavailable and points to another feed.
**Decision.** `pdd probe` checks fields, paging and the server-side date-filter format, then stores
`api_params` and `resource_verified_at`; ingestion refuses an unverified dataset.
**Consequences.** Contract drift fails loudly as a permanent error instead of loading wrong data.

### ADR-017: Auth: Argon2id + short JWT + rotating refresh cookie
**Decision.** Passwords hashed with Argon2id; 15-minute access JWT held in memory by the SPA; refresh token in an
httpOnly, SameSite=Strict cookie scoped to `/api/v1/auth`, stored hashed, single-use (rotation).
**Consequences.** XSS cannot read the refresh token; a replayed refresh token is rejected (tested).

### ADR-018: Selection state lives in the URL
**Decision.** Commodity, location, markets, dates and grain are URL query parameters. **Consequences.** Every view
is shareable/bookmarkable; a saved dashboard is a stored selection that reopens the same URL.

### ADR-019: Simulated data isolated in its own schema
**Decision.** Streaming replay and synthetic scale-ups write only to `pdd_sim` / separate snapshot folders, with
`is_simulated` / `is_synthetic` markers. **Consequences.** Simulated numbers cannot reach public tables or exports.

### ADR-020: Experiment modules are opt-in Docker Compose profiles
**Decision.** Core = postgres, minio, api, worker, web. Each engine is a profile (`clickhouse`, `trino`,
`starrocks`, `hadoop`, `search`, `mysql`, `mongodb`, `dynamodb`, `cassandra`, `spark`). **Consequences.** The
public app runs on a small machine; nothing in the product imports an experiment module.

### ADR-021: Regional averages are means across market means
**Decision.** For a region: each market's mean daily modal price over its reporting days, then mean/median/
quartiles across markets. **Consequences.** A market that reports daily does not outweigh one that reports weekly;
the method is shown in the UI, API `meta` and exports.

### ADR-022: Missing values handled as missing everywhere (including pandas 3)
**Context.** pandas 3 infers a string dtype where missing values are `NaN`, not `None`; `normalise_name(NaN)`
produced the string `"NAN"` (found by the parity test). **Decision.** One `is_missing()` helper (None, NaN, NA,
NaT) used by normalisation, dates, units and hashing. **Consequences.** Missing never becomes text or zero.

### ADR-023: One test database per test module
**Decision.** The `database_url` fixture creates a fresh database per test module and drops it afterwards.
**Consequences.** Suites cannot see each other's rows; each module's assertions are exact.
