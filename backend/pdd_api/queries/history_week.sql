SELECT w.market_id, w.week_start AS period, w.min_price, w.max_price, w.avg_modal_price AS modal_price,
       NULL::numeric AS median_modal_price, NULL::int AS variety_count, w.reporting_days
FROM mv_weekly_market_prices w
WHERE w.commodity_id = :commodity_id AND w.market_id = ANY(:market_ids)
  AND w.week_start BETWEEN date_trunc('week', CAST(:date_from AS date)) AND :date_to
ORDER BY w.market_id, w.week_start
