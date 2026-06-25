-- StarRocks comparison engine (MySQL protocol on :9030). Same snapshot as ClickHouse.
CREATE DATABASE IF NOT EXISTS pdd;
USE pdd;

-- DUPLICATE KEY table: keeps every row (like the ClickHouse MergeTree), sort key = prefix index.
CREATE TABLE IF NOT EXISTS facts (
    commodity_id INT, market_id INT, arrival_date DATE, state_id SMALLINT, district_id INT,
    variety_id INT, grade_id SMALLINT, min_price DOUBLE, max_price DOUBLE, modal_price DOUBLE, dataset_version_id BIGINT
) DUPLICATE KEY (commodity_id, market_id, arrival_date)
PARTITION BY date_trunc('year', arrival_date)
DISTRIBUTED BY HASH (commodity_id, market_id) BUCKETS 8
PROPERTIES ("replication_num" = "1");

CREATE TABLE IF NOT EXISTS dim_markets (market_id INT, name VARCHAR(200), district_id INT, district VARCHAR(200), state_id SMALLINT)
DUPLICATE KEY (market_id) DISTRIBUTED BY HASH (market_id) BUCKETS 1 PROPERTIES ("replication_num" = "1");

-- Asynchronous materialised view for W1 (StarRocks rewrites matching queries to use it automatically).
CREATE MATERIALIZED VIEW IF NOT EXISTS mv_state_month
REFRESH ASYNC
AS SELECT commodity_id, state_id, date_trunc('month', arrival_date) AS m, avg(modal_price) AS a, count(*) AS n
   FROM facts GROUP BY commodity_id, state_id, date_trunc('month', arrival_date);
