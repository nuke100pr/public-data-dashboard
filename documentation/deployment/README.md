# Deployment

## 1. Local development (no Docker)
Requirements: Python 3.11+, Node 22, PostgreSQL 16, Java 17+ (only for Spark).
```bash
make install                         # pip install -e ".[dev,spark]" + npm ci
cp .env.example .env                 # set DATABASE_URL; file:// stores are fine locally
pdd migrate
pdd probe                            # needs OGD_API_KEY + OGD_RESOURCE_ID (see §4)
pdd ingest --from 2025-01-01 --to 2025-01-07
make api                             # :8000
make web                             # :5173 (proxies /api to :8000)
```

## 2. Docker (core stack)
```bash
cp .env.example .env                 # set OGD_API_KEY, OGD_RESOURCE_ID, JWT_SECRET, ADMIN_EMAILS
docker compose up -d --build         # postgres, minio (+buckets), migrate, api, worker, web
docker compose exec api pdd probe
docker compose exec api pdd backfill --from 2024-01-01 --to 2024-12-31     # resumable, month by month
open http://localhost:8080
```
The worker runs the daily incremental job (03:00 IST by default, editable in Admin → Ingestion) and picks up
manual runs queued from the admin page.

## 3. Public deployment (low cost)
| Piece | Recommended | Notes |
|---|---|---|
| Frontend | Static hosting/CDN (`frontend/` → `npm run build` → `dist/`) | Serve with the `nginx.conf` headers (CSP, nosniff) or equivalent; route `/api/*` to the API |
| API + worker | One small VM or container host running the image twice (`uvicorn …` and `pdd worker`) | **One API process** (rate limiter is in-process — ADR-011) |
| PostgreSQL | Managed PostgreSQL 16 (backups + PITR on) | Create login users that are members of `pdd_app` (API), `pdd_etl` (worker), `pdd_readonly` (BI) |
| Object storage | S3 or R2; `pdd-raw` with versioning/object lock; lifecycle rule deleting `pdd-exports` after 2 days | Pipeline credentials must not be able to delete raw objects |
| TLS | Platform-managed certificates; set `COOKIE_SECURE=true` (adds HSTS, secure cookies) | HTTPS only |
| Secrets | Environment from the platform's secret store | `JWT_SECRET` ≥ 32 random bytes; never commit `.env` |

Checklist before going public: `documentation/guides/launch-checklist.md`.

## 4. Getting the source credentials
1. Register at data.gov.in → My Account → generate an API key → `OGD_API_KEY`.
2. Open the daily mandi price dataset page, copy the resource id from its API tab → `OGD_RESOURCE_ID`.
3. `pdd probe` confirms fields, paging and the date filter; ingestion is refused until it passes.

## 5. Operations
| Task | Command / place |
|---|---|
| Backups | managed PostgreSQL snapshots + PITR; raw bucket is the ultimate replay source |
| Re-run a day | Admin → Ingestion → Queue run (idempotent) |
| Reprocess after a rule change | `pdd reprocess <run_id>` or `python -m pdd_pipeline.spark.job --all-runs` |
| Retention | worker runs `pdd maintenance` daily (expired exports, sessions, deleted accounts) |
| Search index | `python databases/search/sync_index.py --url $OPENSEARCH_URL` after each publish (optional) |
| Alerts | set `ALERT_WEBHOOK_URL` (failed/partial runs, stale data) |
| Logs | JSON-ish access log lines with `rid=` request ids; `ingestion_runs` / `data_transformations` for pipeline history |
