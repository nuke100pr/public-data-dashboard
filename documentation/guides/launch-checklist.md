# Public MVP launch checklist

### Data and source
- [ ] `pdd probe` passes against the live resource; `resource_verified_at` set
- [ ] Backfill completed for the advertised period; coverage shown on Data & sources matches it
- [ ] Spot-check 20 random rows against the official source page (date, market, prices)
- [ ] No rows in `market_prices_default` (Admin → Ingestion → Freshness)
- [ ] Provisional names reviewed (Admin → Name review); obvious duplicates merged
- [ ] Freshness badge and "last ingestion" show correct values; stale alert tested
- [ ] Attribution + GODL licence link visible on every page, in API `meta` and in every export

### Product
- [ ] Search, filters, history, compare, regions, statistics, analysis, downloads, dashboards work on real data
- [ ] Missing data shows as gaps / "not reported" (never 0) in charts, tables and CSV
- [ ] "Reported, not live" and "price alone ≠ best place to sell" notices present
- [ ] Mobile layout checked; keyboard navigation of search and filters; charts have table alternatives

### Security
- [ ] HTTPS only, `COOKIE_SECURE=true`, HSTS; CSP and security headers present
- [ ] Strong `JWT_SECRET`; database users are least-privilege role members (not the owner)
- [ ] Rate limits set for production in Admin → API limits; anonymous export cap set
- [ ] CSV formula-injection test (export a value starting with `=`)
- [ ] `ADMIN_EMAILS` contains only real administrators; admin pages refuse normal users
- [ ] Dependencies updated; `pip-audit` / `npm audit` reviewed

### Operations
- [ ] Database backups + PITR verified with a test restore
- [ ] Raw bucket versioning/object lock on; export lifecycle rule on
- [ ] Worker running; scheduled run observed succeeding; failure alert received in a test
- [ ] Health check monitored; disk/CPU alerts configured
- [ ] Benchmarks on the production-like machine recorded in `benchmarks/results/` (API p95 vs NFR-01)

### Communication
- [ ] Data & sources page reviewed: methodology, limitations, aggregation methods, contact
- [ ] Feedback channel (issue tracker link or form) on the site
- [ ] README and API docs up to date
