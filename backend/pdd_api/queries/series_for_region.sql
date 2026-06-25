-- Daily regional series: mean across reporting markets on each day.
SELECT d.arrival_date, round(avg(d.avg_modal_price), 2) AS modal_price, count(*) AS markets
FROM daily_price_summaries d
JOIN markets m ON m.market_id = d.market_id
JOIN districts di ON di.district_id = m.district_id
WHERE d.commodity_id = :commodity_id AND d.arrival_date BETWEEN :date_from AND :date_to
  AND (CAST(:state_id AS int) IS NULL OR di.state_id = :state_id)
  AND (CAST(:district_id AS int) IS NULL OR m.district_id = :district_id)
GROUP BY d.arrival_date
ORDER BY d.arrival_date
