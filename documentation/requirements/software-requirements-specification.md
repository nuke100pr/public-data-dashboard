# Software Requirements Specification — Public Data Dashboard

Version 0.1 (design baseline) · Status: draft for review

## 1. Purpose

The Public Data Dashboard ("PDD") collects permitted public datasets, cleans and stores them with full lineage, and lets anyone search, filter, compare, chart and download them. The first dataset is **wholesale agricultural commodity prices reported by Indian markets (mandis)**, originally generated through the AGMARKNET portal and published on India's Open Government Data (OGD) platform, data.gov.in.

The product has two audiences that shape every decision:

1. **Public users** (farmers, traders, students, researchers, businesses, journalists) who need a simple, honest, fast dashboard.
2. **Engineering reviewers** (interviewers) who need to see substantial, explainable data engineering underneath.

The public interface stays simple; the engineering depth lives in the pipeline, the data model and separate, clearly labelled experiment modules.

## 2. Scope

### 2.1 In scope (product)

| Area | Included |
|---|---|
| Dataset | Daily market prices: state, district, market, commodity, variety, grade, arrival date, min / max / modal price (₹ per quintal as published) |
| Ingestion | Scheduled and manual pulls from the official OGD API; bulk CSV backfills downloaded from official pages |
| Storage | Immutable raw layer, validated / cleaned / aggregated layers, PostgreSQL serving database |
| Dashboard | Search, location filters, history charts, market and region comparison, statistics, CSV/JSON export, saved dashboards, source transparency |
| Admin | Ingestion runs, failures, data-quality reports, dataset versions, freshness |

### 2.2 In scope (engineering modules, isolated from the public app)

Spark/PySpark at scale, Hadoop/Hive, Databricks, Spark Structured Streaming (simulated replay), ClickHouse, StarRocks, Trino, MySQL, MongoDB, DynamoDB, Cassandra, Elasticsearch/OpenSearch comparison, Aurora PostgreSQL experiment, regression, hypothesis testing, experimental design, optimisation, Tableau, benchmarks.

### 2.3 Out of scope

- Live or guaranteed trading prices. Every number is a **government-reported historical price** for a reporting date.
- Price forecasting presented as advice. Optional models are labelled exploratory.
- Scraping any source whose terms prohibit it. AGMARKNET pages are not scraped; data comes through the OGD API or official downloads.
- Payments, trading, or matching buyers and sellers.

## 3. Data source and licence constraints

| Item | Requirement |
|---|---|
| Primary source | data.gov.in (OGD Platform India) resources derived from AGMARKNET daily market prices |
| Access | Official API with a registered API key (`api.data.gov.in/resource/{resource_id}`), plus official bulk downloads for history |
| Licence | Government Open Data License – India (GODL). Attribution must name provider, source and licence and link to the dataset |
| Resource IDs | Stored as configuration in `data_sources` / `datasets`, never hard-coded. Each ID is verified on data.gov.in before first use (resource pages change; one "current daily price" page currently says its own API is unavailable and points to the variety-wise feed) |
| Units | Prices as published in ₹/quintal. The unit is stored per record, not assumed |
| Rate limits | Respect published limits; default client throttle 1 request/second, exponential back-off, max 5 retries |

## 4. Users and goals

| Persona | Primary goals | Key screens |
|---|---|---|
| Farmer / trader | Latest reported prices for a crop in nearby markets; recent trend | Commodity page, market comparison |
| Student / researcher | Clean history, downloads, statistics, methodology | Explorer, statistics, downloads, data dictionary |
| Business | Multi-market trends, sourcing scenarios | Comparison, optimisation tool |
| Journalist / public | Understand changes across states, cite sources | Region comparison, shareable charts, source panel |
| Administrator | Pipeline health and data quality | Admin: runs, failures, quality, versions, freshness |

## 5. Functional requirements

IDs are referenced by the roadmap and tests. Priority: **M** = MVP (Stage 1), **C** = core (Stage 2), **A** = advanced (Stage 3), **R** = release (Stage 4).

### 5.1 Ingestion (FR-ING)

| ID | Requirement | Pri |
|---|---|---|
| FR-ING-01 | Fetch records from a configured OGD resource with paging (`offset`, `limit`) and server-side filters (e.g. arrival date) | M |
| FR-ING-02 | Store every response unmodified in the raw layer with source URL (API key redacted), retrieval timestamp, request parameters, HTTP status, byte size and SHA-256 | M |
| FR-ING-03 | Record each run in `ingestion_runs` with status, counts and error details | M |
| FR-ING-04 | Re-running the same window must not duplicate data (idempotent at raw, clean and serving layers) | M |
| FR-ING-05 | Detect new, changed and unchanged records by natural key and content hash | C |
| FR-ING-06 | Scheduled runs aligned to the source's daily publication; manual runs from CLI and admin API | C |
| FR-ING-07 | Retry transient failures (timeouts, 429, 5xx) with back-off; mark permanent failures; notify admin | C |
| FR-ING-08 | Bulk backfill from official CSV downloads through the same raw → clean path | C |
| FR-ING-09 | Each successful load creates a `dataset_versions` row; serving data can be traced to it | C |

### 5.2 Validation and cleaning (FR-DQ)

| ID | Requirement | Pri |
|---|---|---|
| FR-DQ-01 | Required fields present: state, district, market, commodity, arrival date, at least one price | M |
| FR-DQ-02 | Dates parsed from supported formats (`DD/MM/YYYY`, ISO); unparseable dates are rejected with reason | M |
| FR-DQ-03 | Prices numeric and `> 0`. Zero or negative prices are rejected, never stored as zero | M |
| FR-DQ-04 | `min_price ≤ modal_price ≤ max_price`; violations are kept but flagged | M |
| FR-DQ-05 | Missing prices stay `NULL`; nothing is imputed in stored data | M |
| FR-DQ-06 | Names normalised (whitespace, case, punctuation) and mapped through alias tables to canonical entities; unmapped names are created as provisional and listed for review | M |
| FR-DQ-07 | Exact duplicates removed; conflicting duplicates (same key, different prices) quarantined | M |
| FR-DQ-08 | Price unit recorded; unknown units rejected | M |
| FR-DQ-09 | Per-run quality report: received, accepted, corrected, flagged, rejected, by rule | C |
| FR-DQ-10 | Statistical outlier flag (e.g. modal price outside a robust band around the market-commodity rolling median); flagged, not removed | C |

### 5.3 Public dashboard and API (FR-UI / FR-API)

| ID | Requirement | Pri |
|---|---|---|
| FR-UI-01 | Commodity search with exact, prefix and partial matches and suggestions (PostgreSQL `pg_trgm` in MVP; search engine in Stage 2) | M |
| FR-UI-02 | Cascading filters: state → district → market, plus commodity, variety and date range, combinable | M |
| FR-UI-03 | Historical chart of min / modal / max for selected market(s), daily, weekly or monthly | M |
| FR-UI-04 | Compare up to 5 markets for one commodity: latest reporting date and prices, history, differences | M |
| FR-UI-05 | Region comparison (state / district): average, median, distribution, market count, coverage, with the aggregation method shown | C |
| FR-UI-06 | Statistics panel: mean, median, min, max, standard deviation, % change, moving averages, volatility (coefficient of variation), in plain language | C |
| FR-UI-07 | Export filtered data to CSV and JSON (Parquet optional) with a data dictionary and attribution; size limits | M |
| FR-UI-08 | Every view shows source organisation, dataset link, licence, last reported date, last ingestion time, coverage, limitations | M |
| FR-UI-09 | Missing data shown as gaps / "not reported", never as zero | M |
| FR-UI-10 | Registered users can save, reopen, edit and delete dashboards (filters, commodities, markets) | C |
| FR-UI-11 | "Reported price, not a live quote" notice on price views; comparison views note that transport, fees and quality also matter | M |
| FR-API-01 | Versioned REST API (`/api/v1`) per [API overview](../architecture/system-architecture.md#7-rest-api-overview), cursor pagination, validated parameters, consistent error format | M |

### 5.4 Analytics (FR-AN)

| ID | Requirement | Pri |
|---|---|---|
| FR-AN-01 | Hypothesis tests on real data (e.g. difference in modal price between two markets or periods) with assumptions, effect size and confidence intervals | A |
| FR-AN-02 | Regression module: variable selection, coefficients, fitted vs observed, residuals, R², RMSE, MAE, out-of-sample evaluation; labelled exploratory | A |
| FR-AN-03 | Sourcing optimisation (linear programming): user-supplied quantity, transport costs, capacities, budget; output labelled hypothetical with assumptions | A |
| FR-AN-04 | A/B experiment framework for dashboard layouts; pre-registered metrics, power analysis, no claimed result without a run | A |

### 5.5 Administration (FR-ADM)

| ID | Requirement | Pri |
|---|---|---|
| FR-ADM-01 | View ingestion history, failed runs and error details | M |
| FR-ADM-02 | Trigger manual ingestion for a source and date window | C |
| FR-ADM-03 | View data-quality reports and the provisional-name review queue; merge aliases | C |
| FR-ADM-04 | Freshness monitor: alert when last reported date lags the expected publication date by more than a threshold | C |
| FR-ADM-05 | Manage datasets, versions, API limits and user accounts | R |

## 6. Non-functional requirements

| ID | Category | Requirement (target, to be measured — not claimed) |
|---|---|---|
| NFR-01 | Performance | p95 API latency < 300 ms for filtered history queries over one commodity and ≤ 5 markets over 5 years, on the documented reference hardware |
| NFR-02 | Performance | Commodity search suggestions p95 < 100 ms |
| NFR-03 | Scale | Design for ≥ 100 M price rows and ≥ 10 years without schema change (partitioning, summaries) |
| NFR-04 | Availability | Public app keeps working when experiment environments (Spark cluster, ClickHouse, search) are down; search falls back to PostgreSQL |
| NFR-05 | Integrity | No fabricated values; raw data immutable; every serving row traceable to a raw file and dataset version |
| NFR-06 | Security | HTTPS, hashed passwords (Argon2id), parameterised SQL only, input validation, rate limits, CSV formula-injection protection, least-privilege DB roles |
| NFR-07 | Reproducibility | Every benchmark records hardware, dataset size, configuration and workload; scripts in `benchmarks/` re-run it |
| NFR-08 | Maintainability | One backend language (Python) for API, ingestion and pipelines; typed code; tests per module; one `docker compose` for the core app |
| NFR-09 | Cost | Core app runs on a single small VM plus managed PostgreSQL; cloud experiments use free tiers or short-lived resources with teardown scripts |
| NFR-10 | Accessibility | WCAG 2.1 AA for the dashboard; charts have tabular alternatives |

## 7. Data integrity rules (non-negotiable)

1. The raw layer is write-once. Transformations never edit raw files.
2. Missing ≠ zero. Missing values are `NULL` in storage, blank in CSV, `null` in JSON and gaps in charts.
3. No imputation in stored or exported data. Any interpolation is a labelled, display-only option.
4. Corrections are rule-based, recorded per record (`quality_flags`) and counted in the quality report.
5. Every exported file carries attribution, licence, dataset version and extraction timestamp.
6. Simulated data (streaming replay, synthetic benchmark scale-ups) is labelled as simulated in storage and in the UI and never mixed into public tables.

## 8. Acceptance criteria by stage

| Stage | A reviewer can… |
|---|---|
| 1 — MVP | Open the public site, search "Tomato", filter to a state and three markets, see real reported history, compare them, download CSV with attribution, see last reported date and ingestion time |
| 2 — Core DE | See scheduled runs in admin, re-run a day with no duplicates, read a quality report, see query plans before/after indexes and materialised views, use search suggestions, save a dashboard |
| 3 — Advanced | Run each experiment module from its README and reproduce its benchmark table; open the Tableau workbook; run regression, hypothesis test and optimisation on real data |
| 4 — Release | Use the deployed site with accounts, rate limits, onboarding and documentation |

## 9. Assumptions and open questions

- **A1.** The OGD API stays available with an API key; if a resource ID is withdrawn, the connector is reconfigured, not rewritten.
- **A2.** Daily increments are small (thousands to tens of thousands of rows); multi-year history is large (tens of millions). This difference is the stated justification for Spark (backfill and reprocessing), not the daily increment. Actual sizes are measured in Stage 1 and recorded.
- **Q1.** Is the official bulk history download available for the full period needed, or must history be built from API paging by date? Decided after the Stage 1 source probe.
- **Q2.** Should state / district names be mapped to Local Government Directory (LGD) codes? Recommended for joins with other datasets; scheduled for Stage 2 if a permitted LGD extract is available.
