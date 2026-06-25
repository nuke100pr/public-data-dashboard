SELECT l.market_id, m.name AS market, di.name AS district, s.name AS state, l.state_id, l.district_id,
       l.last_reported_date, l.min_price, l.max_price, l.avg_modal_price AS modal_price, l.variety_count
FROM mv_latest_prices l
JOIN markets m ON m.market_id = l.market_id
JOIN districts di ON di.district_id = l.district_id
JOIN states s ON s.state_id = l.state_id
WHERE l.commodity_id = :commodity_id
  AND (CAST(:state_id AS int) IS NULL OR l.state_id = :state_id)
  AND (CAST(:district_id AS int) IS NULL OR l.district_id = :district_id)
  AND m.status <> 'merged'
ORDER BY l.last_reported_date DESC, m.name
LIMIT :limit
