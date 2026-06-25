-- Register the benchmark snapshot (uploaded to s3://pdd-lake/bench/<name>/) as a Hive external table.
-- Nothing is copied: Trino reads the Parquet files where they are.
CREATE SCHEMA IF NOT EXISTS hive.pdd WITH (location = 's3://pdd-lake/bench/');

CREATE TABLE IF NOT EXISTS hive.pdd.facts (
    arrival_date date, state_id integer, district_id integer, market_id integer, commodity_id integer,
    variety_id integer, grade_id integer, min_price double, max_price double, modal_price double,
    dataset_version_id bigint, year integer
) WITH (external_location = 's3://pdd-lake/bench/real/facts/', format = 'PARQUET', partitioned_by = ARRAY['year']);

CALL hive.system.sync_partition_metadata('pdd', 'facts', 'FULL');
