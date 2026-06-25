-- F1: join live reference data in PostgreSQL with multi-year history in the lake, without moving either.
-- Watch in EXPLAIN ANALYZE: the commodity filter is pushed into the Parquet scan; the small PostgreSQL
-- tables are scanned through JDBC (with predicate pushdown) and broadcast to the join.
EXPLAIN ANALYZE
SELECT s.name AS state, c.name AS commodity, year(f.arrival_date) AS yr, round(avg(f.modal_price), 2) AS avg_modal,
       count(DISTINCT f.market_id) AS markets
FROM hive.pdd.facts f
JOIN postgresql.pdd.commodities c ON c.commodity_id = f.commodity_id
JOIN postgresql.pdd.states s ON s.state_id = f.state_id
WHERE c.name = 'Tomato' AND f.year >= 2023
GROUP BY 1, 2, 3
ORDER BY 1, 3;

-- F2: compare the lake copy with the serving database (consistency check across systems).
SELECT 'lake' AS src, count(*) FROM hive.pdd.facts WHERE year = 2024
UNION ALL
SELECT 'postgresql', count(*) FROM postgresql.pdd.market_prices WHERE arrival_date BETWEEN DATE '2024-01-01' AND DATE '2024-12-31';

-- F3: data-quality flags (PostgreSQL) joined to lake history — markets with many flagged rows in the last run.
SELECT m.name, count(*) AS flagged
FROM postgresql.pdd.market_prices mp
JOIN postgresql.pdd.markets m ON m.market_id = mp.market_id
WHERE cardinality(mp.quality_flags) > 0
GROUP BY m.name ORDER BY flagged DESC LIMIT 20;
