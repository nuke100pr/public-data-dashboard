# REST API guide

Base URL `/api/v1`. Interactive docs: `/api/v1/docs`. Machine-readable spec: [`openapi.json`](openapi.json)
(regenerate with `python -c "import json; from pdd_api.main import app; print(json.dumps(app.openapi()))"`).

## Conventions
| Topic | Rule |
|---|---|
| Format | JSON. Data endpoints return `{"data": …, "meta": {…}}` |
| `meta` | `source`, `dataset`, `dataset_url`, `licence`, `licence_url`, `dataset_version_id`, `last_reported_date`, `last_ingested_at`, `is_stale`, `price_unit`, `limitations`, `notice` (+ endpoint-specific keys such as `grain`, `aggregation_method`, `next_cursor`) |
| Prices | ₹ per quintal; `null` = not reported (never 0) |
| Dates | ISO `YYYY-MM-DD`; ranges via `from` / `to` (default: last 365 days; max ~15 years) |
| Multiple ids | comma-separated: `market_ids=12,15,40` (max 5 for history/compare) |
| Pagination | keyset: `GET /prices?limit=500` → `meta.next_cursor`; pass `cursor=` for the next page |
| Errors | RFC 9457 problem details, `application/problem+json`: `{type, title, status, detail, instance, errors?}` |
| Auth | `Authorization: Bearer <access_token>` (15 min); refresh via httpOnly cookie `POST /auth/refresh` |
| Rate limits | per policy (`anonymous` 60/min per IP, `registered` 300/min per user, `admin` 1000/min) → `429` + `Retry-After` |
| Request id | every response has `X-Request-ID` (send your own to correlate logs) |

## Endpoints
| Method & path | Purpose | Auth |
|---|---|---|
| `GET /health` | liveness + DB check | — |
| `GET /commodities` · `/commodities/search?q=` · `/commodities/{id}` | list (with coverage), ranked search (exact > prefix > substring > trigram; aliases), detail with varieties & alternative names | — |
| `GET /states?commodity_id=` · `/districts?state_id=&commodity_id=` · `/markets?state_id=&district_id=&commodity_id=&q=` · `/markets/{id}` | cascading location filters (counts of reporting markets) | — |
| `GET /prices?commodity_id=&from=&to=&state_id=&district_id=&market_ids=&variety_id=&limit=&cursor=` | record-level rows (variety, grade, flags, version) | — |
| `GET /prices/latest?commodity_id=&state_id=&district_id=` | last reported day per market (each row has its own date) | — |
| `GET /prices/history?commodity_id=&market_ids=&from=&to=&grain=day\|week\|month` | series per market; gaps = no report | — |
| `GET /prices/compare?commodity_id=&market_ids=&from=&to=&grain=` | side-by-side summary + series + `difference_basis` | — |
| `GET /prices/regions?commodity_id=&level=state\|district&state_id=` · `/prices/regions/trend?state_ids=` | regional comparison (method in `meta.aggregation_method`), month-over-month | — |
| `GET /prices/statistics?commodity_id=&market_id= \| state_id= \| district_id=` | descriptives, moving averages, CV, plain-language explanation | — |
| `GET /datasets` · `/datasets/{id}` · `/datasets/{id}/metadata` | source, licence, coverage, versions, last quality report, data dictionary, methods | — |
| `POST /exports` · `GET /exports/{id}` · `GET /exports/{id}/download` | async ZIP export (csv/json/parquet + dictionary + source) | optional |
| `POST /analytics/statistics` | `describe` / `two_sample` / `correlation` on market series | optional |
| `POST /analytics/regression` | exploratory OLS with time split and naive baseline | optional |
| `POST /analytics/optimisation` | hypothetical LP sourcing allocation | optional |
| `POST /auth/register` · `/auth/login` · `/auth/refresh` · `/auth/logout` · `GET /auth/me` · `PUT /auth/me/preferences` · `DELETE /auth/me` | accounts | varies |
| `GET/POST /dashboards` · `GET/PUT/DELETE /dashboards/{id}` | saved dashboards (owner only; others get 404) | user |
| `POST /experiments/{key}/assign` · `/experiments/{key}/events` | anonymous A/B assignment + events | — |
| `POST /experiments` · `POST /experiments/{key}/start\|stop` · `GET /experiments/{key}/analysis` | experiment design & analysis | admin |
| `POST /admin/ingestion/run` · `GET /admin/ingestion/history` · `GET /admin/ingestion/runs/{id}` · `GET/PATCH /admin/ingestion/jobs` | runs, lineage, jobs | admin |
| `GET /admin/data-quality` · `GET /admin/freshness` | quality reports, freshness, default-partition check | admin |
| `GET /admin/entities/provisional` · `POST /admin/entities/confirm\|merge` | name review queue | admin |
| `GET/PUT /admin/api-limits` · `GET/PATCH /admin/users` | limits and users | admin |

## Examples
```bash
curl "http://localhost:8000/api/v1/commodities/search?q=tomat"
curl "http://localhost:8000/api/v1/prices/compare?commodity_id=1&market_ids=12,15&from=2025-01-01&to=2025-06-30&grain=week"
curl -X POST http://localhost:8000/api/v1/exports -H 'Content-Type: application/json' \
     -d '{"format":"csv","commodity_id":1,"date_from":"2025-01-01","date_to":"2025-03-31","state_id":2}'
```
