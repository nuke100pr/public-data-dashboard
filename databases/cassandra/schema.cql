-- Cassandra: query-first wide-column design for price time series.
CREATE KEYSPACE IF NOT EXISTS pdd
  WITH replication = {'class': 'SimpleStrategy', 'replication_factor': 1};   -- 1 node locally; RF=3 in a real cluster

-- Q1: history of one commodity at one market, by date range, newest first.
-- Partition = (commodity, market, year): bounded partition size (~365 days × varieties) — avoids unbounded
-- "wide partitions" that a (commodity, market) key alone would grow into over the years.
CREATE TABLE IF NOT EXISTS pdd.prices_by_market (
  commodity_id int, market_id int, year int,
  arrival_date date, variety text, grade text,
  min_price decimal, max_price decimal, modal_price decimal,
  PRIMARY KEY ((commodity_id, market_id, year), arrival_date, variety, grade)
) WITH CLUSTERING ORDER BY (arrival_date DESC, variety ASC, grade ASC);

-- Q2: all markets of a state for a commodity on one date (same data, different partition key: denormalised).
CREATE TABLE IF NOT EXISTS pdd.prices_by_state_day (
  commodity_id int, state_id int, arrival_date date,
  market_id int, market text, variety text, grade text, modal_price decimal,
  PRIMARY KEY ((commodity_id, state_id, arrival_date), market_id, variety, grade)
);

-- Q3: latest reported price per market (upsert = overwrite: last write wins by timestamp).
CREATE TABLE IF NOT EXISTS pdd.latest_by_commodity (
  commodity_id int, market_id int, market text, state_id int, last_reported_date date, modal_price decimal,
  PRIMARY KEY ((commodity_id), market_id)
);
