SELECT arrival_date, avg_modal_price AS modal_price
FROM daily_price_summaries
WHERE commodity_id = :commodity_id AND market_id = :market_id AND arrival_date BETWEEN :date_from AND :date_to
ORDER BY arrival_date
