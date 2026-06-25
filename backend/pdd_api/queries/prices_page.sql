-- Fact-level records with keyset pagination on (arrival_date, price_id).
SELECT mp.price_id, mp.arrival_date, s.name AS state, di.name AS district, m.name AS market,
       c.name AS commodity, v.name AS variety, g.name AS grade,
       mp.min_price, mp.max_price, mp.modal_price, pu.code AS price_unit, mp.quality_flags,
       mp.dataset_version_id
FROM market_prices mp
JOIN markets m ON m.market_id = mp.market_id
JOIN districts di ON di.district_id = m.district_id
JOIN states s ON s.state_id = di.state_id
JOIN commodities c ON c.commodity_id = mp.commodity_id
JOIN varieties v ON v.variety_id = mp.variety_id
JOIN grades g ON g.grade_id = mp.grade_id
JOIN price_units pu ON pu.price_unit_id = mp.price_unit_id
WHERE mp.commodity_id = :commodity_id
  AND mp.arrival_date BETWEEN :date_from AND :date_to
  AND (CAST(:state_id AS int) IS NULL OR di.state_id = :state_id)
  AND (CAST(:district_id AS int) IS NULL OR m.district_id = :district_id)
  AND (CAST(:market_ids AS int[]) IS NULL OR mp.market_id = ANY(:market_ids))
  AND (CAST(:variety_id AS int) IS NULL OR mp.variety_id = :variety_id)
  AND (CAST(:cursor_date AS date) IS NULL OR (mp.arrival_date, mp.price_id) > (:cursor_date, :cursor_id))
ORDER BY mp.arrival_date, mp.price_id
LIMIT :limit
