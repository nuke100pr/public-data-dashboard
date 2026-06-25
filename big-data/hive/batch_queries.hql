USE pdd;
-- B1: yearly summary per commodity (partition pruning: only the listed years are read).
EXPLAIN SELECT commodity_id, `year`, avg(modal_price), count(*) FROM facts WHERE `year` IN (2023, 2024) GROUP BY commodity_id, `year`;
SELECT commodity_id, `year`, round(avg(modal_price), 2) AS avg_modal, count(*) AS rows_n
FROM facts WHERE `year` IN (2023, 2024) GROUP BY commodity_id, `year` ORDER BY rows_n DESC LIMIT 20;

-- B2: month-over-month change per state for the most reported commodity (window functions in HiveQL).
WITH top_c AS (SELECT commodity_id FROM facts GROUP BY commodity_id ORDER BY count(*) DESC LIMIT 1),
monthly AS (
  SELECT f.state_id, trunc(f.arrival_date, 'MM') AS m, avg(f.modal_price) AS a
  FROM facts f JOIN top_c t ON f.commodity_id = t.commodity_id GROUP BY f.state_id, trunc(f.arrival_date, 'MM'))
SELECT state_id, m, round(a, 2) AS avg_modal,
       round(100 * (a - lag(a) OVER (PARTITION BY state_id ORDER BY m)) / lag(a) OVER (PARTITION BY state_id ORDER BY m), 1) AS pct_mom
FROM monthly ORDER BY state_id, m;

-- B3: bucket sampling (reads ~1/16 of the data).
SELECT count(*) FROM facts_bucketed TABLESAMPLE (BUCKET 1 OUT OF 16 ON commodity_id);
