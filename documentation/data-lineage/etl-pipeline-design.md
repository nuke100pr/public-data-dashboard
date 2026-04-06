# ETL / ELT Pipeline Design

The pipeline is **ETL into the lake, ELT inside PostgreSQL**:
Python/PySpark does parsing, validation, cleaning and deduplication into Parquet layers (ETL); the final merge and the summaries run as SQL inside PostgreSQL (ELT), where they are transactional and close to the data.

## 1. Layers

```mermaid
flowchart LR
    L1[L1 Raw<br/>JSON.gz / CSV.gz<br/>immutable] --> P[Parse<br/>flatten, keep source strings]
    P --> V{Validate<br/>rules R01–R12}
    V -->|reject| RJ[L2 Rejected<br/>Parquet + reason codes]
    V -->|accept / flag| L2[L2 Validated<br/>Parquet, source values + typed columns]
    L2 --> C[Clean<br/>normalise names, map aliases,<br/>units, dedupe]
    C --> L3[L3 Clean<br/>Parquet partitioned by year/month]
    L3 --> A[Aggregate]
    A --> L4[L4 Aggregated<br/>daily / monthly Parquet]
    L3 --> S[(L5 Serving<br/>PostgreSQL market_prices<br/>via COPY + merge)]
    S --> SUM[(summaries + MVs)]
    L3 -.-> EXP[ClickHouse · Trino · Hive · Databricks · Tableau]
```

| Layer | Location | Format / partitioning | Contents |
|---|---|---|---|
| L1 Raw | `s3://pdd-raw/…` | JSON.gz / CSV.gz by ingest date + run | Exactly what the source sent |
| L2 Validated | `s3://pdd-lake/validated/run_id=…/` | Parquet | Source strings + parsed typed columns + `quality_flags`, `raw_file_id`, `source_row_number` |
| L2 Rejected | `s3://pdd-lake/rejected/run_id=…/` | Parquet | Rejected rows with `reject_reasons[]` |
| L3 Clean | `s3://pdd-lake/clean/dataset=…/year=YYYY/month=MM/` | Parquet, one file set per month, rewritten for touched months | Canonical IDs, typed prices, `record_hash` |
| L4 Aggregated | `s3://pdd-lake/aggregated/{daily,monthly}/…` | Parquet | Same definitions as PostgreSQL summaries (used by Tableau / engines) |
| L5 Serving | PostgreSQL | Partitioned table + summaries + MVs | Public queries |

## 2. Validation rules

Every rule has an ID, an action and a counter in `data_quality_reports.rule_counts`. Rules live in one module (`ingestion/validation/rules.py`) used by both the pandas and the PySpark implementations.

| ID | Rule | Action |
|---|---|---|
| R01 | Required: state, district, market, commodity, arrival_date | reject `missing_required` |
| R02 | arrival_date parses (`DD/MM/YYYY`, `YYYY-MM-DD`) | reject `bad_date` |
| R03 | arrival_date ≤ ingestion date + 1 day and ≥ 2000-01-01 | reject `date_out_of_range` |
| R04 | At least one of min / max / modal present and numeric | reject `no_price` |
| R05 | Any price ≤ 0 | reject `price_non_positive` (never stored as 0) |
| R06 | Non-numeric price text (e.g. "NR", "-") | that price → NULL, flag `price_unparseable`; reject if R04 then fails |
| R07 | min ≤ modal ≤ max | keep, flag `price_order` |
| R08 | Unit known (₹/quintal for this dataset) | reject `unknown_unit` |
| R09 | Exact duplicate (all source fields equal) within run | drop extra copies, count `duplicate_exact` |
| R10 | Conflicting duplicate (same natural key, different prices) within run | quarantine all copies to rejected, count `duplicate_conflict` — a human decides |
| R11 | Unmapped name after normalisation | create provisional entity + auto alias, flag `new_entity`, list in report |
| R12 | (Stage 2) Modal price outside `[median/5, median×5]` of the trailing 90-day market-commodity median | keep, flag `outlier_modal` |

**Corrections are limited to formatting** (whitespace, case, punctuation, date format, numeric text like `"1,200"`). Value-changing corrections are not made; values that look wrong are flagged, not edited.

## 3. Cleaning and standardisation

1. **Normalise names**: `normalise_name()` — Unicode NFKC, strip punctuation except `( ) / & -`, collapse whitespace, upper-case. Identical implementation in SQL and Python, with a shared test-case table.
2. **Map to canonical entities** (hierarchically, so district names are only matched within their state):
   `state_aliases → district_aliases(state) → market_aliases(district) → commodity_aliases → varieties(commodity) → grades`.
3. **Blank variety / grade** → `Unspecified`.
4. **Unit**: attach `INR_PER_QUINTAL`. If a future dataset reports per-kg, conversion is a separate, recorded transformation into a new column — never an overwrite.
5. **Hash**: `record_hash = sha256(join('|', source state, district, market, commodity, variety, grade, arrival_date, min, max, modal))` over source strings, so a cosmetic change in our normalisation does not look like a source revision.

## 4. Load (ELT in PostgreSQL)

```text
BEGIN;
  COPY stg_market_prices FROM STDIN (FORMAT binary)     -- from L3 rows of this run
  SELECT * FROM merge_staged_prices(:run_id, :version)   -- inserts / revisions / updates
  SELECT refresh_summaries_for_version(:version)
  UPDATE dataset_versions SET status='published' …; previous → 'superseded'
  INSERT data_quality_reports …; INSERT data_transformations …
  UPDATE ingestion_runs SET status='succeeded' …
COMMIT;
SELECT refresh_public_views();                           -- CONCURRENTLY
```

## 5. pandas → PySpark (Stage 1 → Stage 2)

| | Stage 1 (pandas) | Stage 2+ (PySpark) |
|---|---|---|
| Used for | Daily increments (small) | Backfill of multi-year history, full reprocessing after a rule change, benchmarks |
| Reads | L1 pages of one run | L1 for many runs / bulk CSVs |
| Writes | L2, L3 for touched months | Same paths, same schema |
| Parity | Reference implementation | Must produce identical L3 output on the committed fixture set (CI test) |

**Why Spark is justified here (and where it isn't):** a single day is small enough for pandas; reprocessing the full history after a cleaning-rule change, deduplicating across years, and building monthly aggregates over all markets is where distributed, partitioned processing pays off. Stage 2 records the actual row counts, runtimes and memory for both engines on the same input, so the justification rests on measurements.

PySpark job outline (DataFrames + Spark SQL):

```python
raw = spark.read.json("s3a://pdd-raw/.../run_id=*/arrival_date=*/page-*.json.gz")   # transformation (lazy)
records = raw.select(F.explode("records").alias("r")).select("r.*", F.input_file_name().alias("src"))
validated = apply_rules(records)                         # column expressions, no Python UDFs
aliases = spark.read.jdbc(PG_URL, "pdd.commodity_aliases", properties=ro)  # small → broadcast
clean = (validated.join(F.broadcast(aliases), "normalised_commodity", "left")
                  .dropDuplicates(SOURCE_COLUMNS))       # exact dupes (R09)
conflicts = clean.groupBy(NATURAL_KEY).agg(F.countDistinct("record_hash").alias("n")).filter("n > 1")  # shuffle
(clean.join(conflicts, NATURAL_KEY, "left_anti")
      .repartition("year", "month")                      # one output file set per month
      .write.mode("overwrite").option("partitionOverwriteMode", "dynamic")
      .partitionBy("year", "month").parquet("s3a://pdd-lake/clean/..."))   # action → job runs
```

Interview points this code makes concrete: lazy transformations vs the `write` action; broadcast join for small dimension tables (no shuffle); `groupBy` causing a shuffle; dynamic partition overwrite making re-runs idempotent; `explain("formatted")` output saved per run.

## 6. Lineage

Every serving row can be traced backwards:

```text
market_prices.raw_file_id → raw_files(object_uri, sha256, request_params, retrieved_at)
market_prices.dataset_version_id → dataset_versions(transform_code_version)
ingestion_runs.run_id → data_transformations(step, engine, input_uris → output_uris, rows_in/out, code_version)
                     → data_quality_reports(rule_counts, rejected_uri)
```

`GET /datasets/{id}/metadata` exposes the public part (version, code version, coverage, last ingestion); the admin UI shows the full chain for a run.

## 7. Data-quality report (per run)

```text
{
  "run_id": <int>,
  "records_received": <int>,          // = accepted + rejected (+ exact duplicates dropped)
  "records_accepted": <int>,
  "records_corrected": <int>,         // formatting-only corrections
  "records_flagged": <int>,           // kept with quality_flags
  "records_rejected": <int>,
  "duplicates_exact": <int>,
  "duplicates_conflicting": <int>,
  "rule_counts": {"<rule_reason>": <int>, ...},
  "new_provisional_entities": {"markets": [<name>, ...], "commodities": [...]}
}
```

Real reports are generated per run and viewable in the admin UI; none are shown here until real runs exist.
