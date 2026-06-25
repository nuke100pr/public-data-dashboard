-- ClickHouse analytical copy of the clean price data (experiment; PostgreSQL stays the system of record).
CREATE DATABASE IF NOT EXISTS pdd;

-- Denormalised fact table. ORDER BY = sparse primary index: commodity first because nearly every query
-- filters on it; then market and date, so "one commodity, some markets, a date range" skips most granules.
-- ReplacingMergeTree(dataset_version_id): re-loading the same key keeps the highest version after merges
-- (use FINAL or argMax when an exact, de-duplicated answer is required before merges finish).
CREATE TABLE IF NOT EXISTS pdd.facts
(
    arrival_date        Date,
    state_id            UInt16,
    district_id         UInt32,
    market_id           UInt32,
    commodity_id        UInt32,
    variety_id          UInt32,
    grade_id            UInt16,
    min_price           Nullable(Float64),
    max_price           Nullable(Float64),
    modal_price         Nullable(Float64),
    dataset_version_id  UInt64
)
ENGINE = ReplacingMergeTree(dataset_version_id)
PARTITION BY toYear(arrival_date)
ORDER BY (commodity_id, market_id, arrival_date, variety_id, grade_id);

CREATE TABLE IF NOT EXISTS pdd.dim_markets (market_id UInt32, name String, district_id UInt32, district String, state_id UInt16)
ENGINE = MergeTree ORDER BY market_id;
CREATE TABLE IF NOT EXISTS pdd.dim_commodities (commodity_id UInt32, name String, category Nullable(String))
ENGINE = MergeTree ORDER BY commodity_id;
CREATE TABLE IF NOT EXISTS pdd.dim_states (state_id UInt16, name String) ENGINE = MergeTree ORDER BY state_id;

-- Projection experiment for W1 (state x month): pre-aggregated inside the same table, chosen automatically.
ALTER TABLE pdd.facts ADD PROJECTION IF NOT EXISTS p_state_month
(
    SELECT commodity_id, state_id, toStartOfMonth(arrival_date), avg(modal_price), count()
    GROUP BY commodity_id, state_id, toStartOfMonth(arrival_date)
);
