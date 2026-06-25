SELECT m.market_id, m.month_start AS period, m.min_price, m.max_price, m.avg_modal_price AS modal_price,
       m.median_modal_price, NULL::int AS variety_count, m.reporting_days
FROM monthly_price_summaries m
WHERE m.commodity_id = :commodity_id AND m.market_id = ANY(:market_ids)
  AND m.month_start BETWEEN date_trunc('month', CAST(:date_from AS date)) AND :date_to
ORDER BY m.market_id, m.month_start
