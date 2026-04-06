# Data Ingestion Architecture

## 1. Sources

| Source | Use | Access |
|---|---|---|
| data.gov.in OGD API — AGMARKNET-derived daily price resource(s) | Daily incremental loads; also history by date paging if bulk files are unavailable | `GET https://api.data.gov.in/resource/{resource_id}?api-key=…&format=json&offset=…&limit=…&filters[…]=…` |
| Official bulk downloads (CSV) of the same datasets from data.gov.in | One-time historical backfill | Downloaded by an operator or by the connector from the official link, then registered as raw files |

**Not used:** scraping agmarknet.gov.in report pages. If a future need cannot be met through the OGD API or official downloads, the gap is documented rather than scraped.

**Resource IDs are configuration.** `datasets.api_resource_id` starts `NULL` and is set from the dataset page. Before the first run, `pdd-ingest probe --dataset agmarknet_daily_prices` must pass: it fetches one page, checks the field list against the expected contract, checks that paging and the date filter work, and records `resource_verified_at`. (Observed while designing: one data.gov.in "current daily price" resource page states that its own API is unavailable and refers to the variety-wise feed — a good reason not to hard-code IDs.)

## 2. Source contract (validated by the probe)

Expected fields (names compared case-insensitively; the probe fails loudly on drift):

| Source field | Type expected | Maps to |
|---|---|---|
| `state` / `State` | text | `states` via `state_aliases` |
| `district` / `District` | text | `districts` via `district_aliases` |
| `market` / `Market` | text | `markets` via `market_aliases` |
| `commodity` / `Commodity` | text | `commodities` via `commodity_aliases` |
| `variety` / `Variety` | text | `varieties` |
| `grade` / `Grade` | text | `grades` |
| `arrival_date` / `Arrival_Date` | `DD/MM/YYYY` text | `arrival_date` |
| `min_price`, `max_price`, `modal_price` | numeric text | prices (₹/quintal) |
| `commodity_code` (if present) | text | `commodities.source_code` |

## 3. Components

```mermaid
flowchart TB
    subgraph worker [Worker process]
      SCH[Scheduler<br/>APScheduler cron per ingestion_jobs.schedule_cron] --> PLAN[Run planner]
      CLI[pdd-ingest CLI / admin API] --> PLAN
      PLAN --> LOCK{pg_try_advisory_lock<br/>job_id}
      LOCK -->|acquired| CONN[OGD connector]
      CONN --> RW[Raw writer]
    end
    CONN -->|httpx, 1 req/s, retries| API[(data.gov.in)]
    RW --> OBJ[(s3://pdd-raw)]
    RW --> META[(raw_files, ingestion_runs)]
    META --> PIPE[Pipeline trigger]
```

| Component | Behaviour |
|---|---|
| **Run planner** | Incremental job: window = `[last_published_max_arrival_date − lookback_days, today]` (default lookback 7) so late or revised reports are picked up. Backfill job: one run per month window. Inserts `ingestion_runs(status='queued')`; the partial unique index blocks a second active run for the same window |
| **Lock** | `pg_try_advisory_lock(job_id)` so two workers (or a manual + scheduled trigger) never run the same job concurrently |
| **Connector** | For each date in the window: page with `offset/limit` until a short page; `filters[arrival_date]` server-side. Throttle `throttle_seconds`. Timeouts: connect 10 s, read 60 s |
| **Raw writer** | Gzip the response body **byte-for-byte**, compute SHA-256, write to object storage, insert `raw_files`. If `(dataset_id, sha256)` already exists, mark the new row `duplicate` and skip downstream processing for that page |
| **Pipeline trigger** | After the last page: in Stage 1 the same process calls the pipeline; from Stage 2 the pipeline runs as its own step (pandas or `spark-submit`) |

## 4. Raw layer layout (immutable)

```text
s3://pdd-raw/
  source=ogd_india/dataset=agmarknet_daily_prices/
    ingest_date=2026-12-17/run_id=812/
      arrival_date=2026-12-16/page-00001.json.gz
      arrival_date=2026-12-16/page-00002.json.gz
      _manifest.json          # run id, request params (key redacted), sha256 + bytes per page, counts, code version
  source=ogd_india/dataset=agmarknet_daily_prices/bulk/
    ingest_date=2026-12-20/run_id=815/<original-file-name>.csv.gz
```

- Bucket has **object lock / versioning** enabled in cloud deployments; the pipeline's credentials have no delete permission on `pdd-raw`.
- Partitioned by *ingestion* date (when we got it), not arrival date, so a re-fetch never overwrites an earlier capture; arrival date is a sub-folder for convenient reprocessing.

## 5. Change detection and idempotency

| Level | Mechanism |
|---|---|
| Run | Partial unique index on active `(job_id, window)`; advisory lock per job |
| Raw page | `UNIQUE (dataset_id, sha256)` — identical payloads stored once |
| Record | Natural key + `record_hash` = SHA-256 of the *source* values (not the cleaned ones) → new / changed / unchanged |
| Serving | `merge_staged_prices()` upsert only when hash differs; previous values saved in `market_price_revisions` |

So "re-run yesterday" is always safe: unchanged pages are detected at the raw level, changed records produce revisions, and nothing is duplicated.

## 6. Failure handling

| Failure | Class | Action |
|---|---|---|
| Timeout, connection reset, HTTP 429, 5xx | transient | Retry with exponential back-off + jitter (1, 2, 4, 8, 16 s; honours `Retry-After`), up to `max_retries` per page |
| Still failing after retries | transient-exhausted | Run → `partial` (if some pages done) or `failed`; scheduler queues a `retry` run (new `ingestion_runs` row, `parent_run_id` set) at the next slot |
| HTTP 401/403 (bad key), 404 (resource gone), field contract drift | permanent | Run → `failed`, no automatic retry, admin alert |
| Empty result for a date | not an error | Recorded with `records_received = 0`; freshness monitor decides if it is unusual |
| Validation rejects | data issue | Not a run failure; counted in quality report |

**Notifications:** failed / partial runs and stale data (`v_dataset_freshness.is_stale`) send an email or webhook to admins (configurable), at most once per job per day.

## 7. Scheduling

`ogd_daily_prices_incremental` runs at **03:00 IST** (`30 21 * * *` UTC) by default with a 7-day lookback. The time is a starting assumption; Stage 1 measures when new arrival dates actually appear in the API and Stage 2 tunes the schedule. Manual runs: `pdd-ingest run --job … --from … --to …` or `POST /admin/ingestion/run`.

## 8. Security and secrets

- API key from env / secret manager; **redacted** from `request_url`, logs and manifests.
- Outbound requests only to the configured source host.
- Ingestion credentials can write `pdd-raw` but not delete; pipeline credentials read `pdd-raw`, write the derived buckets.
