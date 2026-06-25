-- State comparison over a period. Method: mean / median ACROSS markets of each market's period mean of
-- daily modal prices (each market counts once, however often it reports).
WITH market_means AS (
    SELECT ms.market_id, di.state_id,
           sum(ms.avg_modal_price * ms.reporting_days) / nullif(sum(ms.reporting_days) FILTER (WHERE ms.avg_modal_price IS NOT NULL), 0) AS market_mean,
           sum(ms.reporting_days) AS reporting_days
    FROM monthly_price_summaries ms
    JOIN markets m ON m.market_id = ms.market_id
    JOIN districts di ON di.district_id = m.district_id
    WHERE ms.commodity_id = :commodity_id
      AND ms.month_start BETWEEN date_trunc('month', CAST(:date_from AS date)) AND :date_to
    GROUP BY ms.market_id, di.state_id
)
SELECT s.state_id AS region_id, s.name AS region,
       round(avg(mm.market_mean), 2) AS mean_of_market_means,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY mm.market_mean)::numeric, 2) AS median,
       round(percentile_cont(0.25) WITHIN GROUP (ORDER BY mm.market_mean)::numeric, 2) AS p25,
       round(percentile_cont(0.75) WITHIN GROUP (ORDER BY mm.market_mean)::numeric, 2) AS p75,
       round(min(mm.market_mean), 2) AS min_market_mean, round(max(mm.market_mean), 2) AS max_market_mean,
       count(*) AS market_count, sum(mm.reporting_days) AS market_reporting_days
FROM market_means mm JOIN states s ON s.state_id = mm.state_id
WHERE mm.market_mean IS NOT NULL
GROUP BY s.state_id, s.name
ORDER BY mean_of_market_means DESC
