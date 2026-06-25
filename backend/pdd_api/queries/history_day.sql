SELECT d.market_id, d.arrival_date AS period, d.min_price, d.max_price, d.avg_modal_price AS modal_price,
       d.median_modal_price, d.variety_count, 1 AS reporting_days
FROM daily_price_summaries d
WHERE d.commodity_id = :commodity_id AND d.market_id = ANY(:market_ids)
  AND d.arrival_date BETWEEN :date_from AND :date_to
ORDER BY d.market_id, d.arrival_date
