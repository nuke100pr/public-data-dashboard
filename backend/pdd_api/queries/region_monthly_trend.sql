-- Month-over-month change for selected states (LAG window function).
SELECT v.state_id AS region_id, s.name AS region, v.month_start, v.mean_of_market_means, v.market_count,
       round(100.0 * (v.mean_of_market_means - lag(v.mean_of_market_means) OVER w)
             / nullif(lag(v.mean_of_market_means) OVER w, 0), 1) AS pct_change_mom
FROM mv_state_monthly_prices v JOIN states s USING (state_id)
WHERE v.commodity_id = :commodity_id AND v.state_id = ANY(:state_ids)
  AND v.month_start BETWEEN date_trunc('month', CAST(:date_from AS date)) AND :date_to
WINDOW w AS (PARTITION BY v.state_id ORDER BY v.month_start)
ORDER BY v.state_id, v.month_start
