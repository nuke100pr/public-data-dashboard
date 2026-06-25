-- =====================================================================
-- Views and materialised views for the public API.
-- Every MV has a unique index so it can be refreshed CONCURRENTLY
-- (readers are never blocked during refresh).
-- Refreshed by the pipeline after each published dataset version.
-- =====================================================================
SET search_path = pdd, public;

-- Latest reported day per market × commodity ("what was the last reported price here?").
CREATE MATERIALIZED VIEW mv_latest_prices AS
SELECT DISTINCT ON (d.commodity_id, d.market_id)
       d.commodity_id, d.market_id, m.district_id, di.state_id,
       d.arrival_date AS last_reported_date,
       d.min_price, d.max_price, d.avg_modal_price, d.variety_count, d.price_unit_id
FROM daily_price_summaries d
JOIN markets   m  ON m.market_id = d.market_id
JOIN districts di ON di.district_id = m.district_id
ORDER BY d.commodity_id, d.market_id, d.arrival_date DESC
WITH NO DATA;
CREATE UNIQUE INDEX ux_mv_latest_prices ON mv_latest_prices (commodity_id, market_id);
CREATE INDEX ix_mv_latest_prices_state ON mv_latest_prices (commodity_id, state_id, district_id);

-- Weekly market series (ISO weeks, Monday start) for charts.
CREATE MATERIALIZED VIEW mv_weekly_market_prices AS
SELECT date_trunc('week', arrival_date)::date AS week_start,
       commodity_id, market_id,
       min(min_price)                    AS min_price,
       max(max_price)                    AS max_price,
       round(avg(avg_modal_price), 2)    AS avg_modal_price,
       count(*)::smallint                AS reporting_days
FROM daily_price_summaries
GROUP BY 1, 2, 3
WITH NO DATA;
CREATE UNIQUE INDEX ux_mv_weekly_market_prices ON mv_weekly_market_prices (commodity_id, market_id, week_start);

-- State × month view for region comparison. Aggregation method (documented in UI):
-- each market's monthly mean of daily modal prices, then mean and median ACROSS markets,
-- so a market that reports every day does not outweigh one that reports weekly.
CREATE MATERIALIZED VIEW mv_state_monthly_prices AS
SELECT ms.month_start, ms.commodity_id, di.state_id,
       round(avg(ms.avg_modal_price), 2)                                           AS mean_of_market_means,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY ms.avg_modal_price)::numeric, 2) AS median_of_market_means,
       round(percentile_cont(0.25) WITHIN GROUP (ORDER BY ms.avg_modal_price)::numeric, 2) AS p25,
       round(percentile_cont(0.75) WITHIN GROUP (ORDER BY ms.avg_modal_price)::numeric, 2) AS p75,
       min(ms.min_price) AS min_price,
       max(ms.max_price) AS max_price,
       count(*)::integer AS market_count,
       sum(ms.reporting_days)::integer AS market_reporting_days
FROM monthly_price_summaries ms
JOIN markets   m  ON m.market_id = ms.market_id
JOIN districts di ON di.district_id = m.district_id
GROUP BY 1, 2, 3
WITH NO DATA;
CREATE UNIQUE INDEX ux_mv_state_monthly_prices ON mv_state_monthly_prices (commodity_id, state_id, month_start);

-- Coverage per commodity for the source-transparency panel.
CREATE MATERIALIZED VIEW mv_commodity_coverage AS
SELECT commodity_id,
       min(arrival_date) AS first_reported_date,
       max(arrival_date) AS last_reported_date,
       count(DISTINCT market_id)::integer AS market_count,
       count(*)::bigint AS market_days
FROM daily_price_summaries
GROUP BY commodity_id
WITH NO DATA;
CREATE UNIQUE INDEX ux_mv_commodity_coverage ON mv_commodity_coverage (commodity_id);

-- Freshness: plain view (cheap, always current). Drives the freshness badge and admin alerts.
CREATE VIEW v_dataset_freshness AS
SELECT ds.dataset_id, ds.code, ds.title, src.organisation, ds.original_url,
       src.licence_name, src.licence_url,
       dv.dataset_version_id AS current_version_id,
       dv.max_arrival_date   AS last_reported_date,
       dv.published_at       AS last_data_change_at,
       (SELECT max(r.finished_at) FROM ingestion_runs r JOIN ingestion_jobs j USING (job_id)
        WHERE j.dataset_id = ds.dataset_id AND r.status = 'succeeded') AS last_ingested_at,
       (current_date - dv.max_arrival_date) AS lag_days,
       (current_date - dv.max_arrival_date) > ds.expected_lag_days AS is_stale
FROM datasets ds
JOIN data_sources src USING (source_id)
LEFT JOIN LATERAL (
    SELECT v.dataset_version_id, v.published_at,
           (SELECT max(max_arrival_date) FROM dataset_versions
            WHERE dataset_id = ds.dataset_id AND status IN ('published', 'superseded')) AS max_arrival_date
    FROM dataset_versions v
    WHERE v.dataset_id = ds.dataset_id AND v.status = 'published'
    ORDER BY v.published_at DESC
    LIMIT 1
) dv ON true;

CREATE FUNCTION refresh_public_views() RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    -- First refresh cannot be CONCURRENTLY (MV is unpopulated).
    IF (SELECT relispopulated FROM pg_class WHERE oid = 'pdd.mv_latest_prices'::regclass) THEN
        REFRESH MATERIALIZED VIEW CONCURRENTLY mv_latest_prices;
        REFRESH MATERIALIZED VIEW CONCURRENTLY mv_weekly_market_prices;
        REFRESH MATERIALIZED VIEW CONCURRENTLY mv_state_monthly_prices;
        REFRESH MATERIALIZED VIEW CONCURRENTLY mv_commodity_coverage;
    ELSE
        REFRESH MATERIALIZED VIEW mv_latest_prices;
        REFRESH MATERIALIZED VIEW mv_weekly_market_prices;
        REFRESH MATERIALIZED VIEW mv_state_monthly_prices;
        REFRESH MATERIALIZED VIEW mv_commodity_coverage;
    END IF;
END;
$$;
