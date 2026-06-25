-- Per market: latest report inside the window + period statistics (window functions + FILTER).
WITH base AS (
    SELECT d.*, row_number() OVER (PARTITION BY d.market_id ORDER BY d.arrival_date DESC) AS rn
    FROM daily_price_summaries d
    WHERE d.commodity_id = :commodity_id AND d.market_id = ANY(:market_ids)
      AND d.arrival_date BETWEEN :date_from AND :date_to
)
SELECT b.market_id, m.name AS market, di.name AS district, s.name AS state,
       max(b.arrival_date) FILTER (WHERE b.rn = 1)      AS last_reported_date,
       max(b.min_price) FILTER (WHERE b.rn = 1)         AS last_min_price,
       max(b.max_price) FILTER (WHERE b.rn = 1)         AS last_max_price,
       max(b.avg_modal_price) FILTER (WHERE b.rn = 1)   AS last_modal_price,
       round(avg(b.avg_modal_price), 2)                 AS period_avg_modal,
       min(b.min_price)                                 AS period_min,
       max(b.max_price)                                 AS period_max,
       round(stddev_samp(b.avg_modal_price), 2)         AS period_std_modal,
       count(*)                                         AS reporting_days,
       count(b.avg_modal_price)                         AS days_with_modal
FROM base b
JOIN markets m ON m.market_id = b.market_id
JOIN districts di ON di.district_id = m.district_id
JOIN states s ON s.state_id = di.state_id
GROUP BY b.market_id, m.name, di.name, s.name
ORDER BY period_avg_modal DESC NULLS LAST
