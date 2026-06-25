-- Hive schema over the snapshot in HDFS. EXTERNAL: dropping the table never deletes the data.
CREATE DATABASE IF NOT EXISTS pdd;
USE pdd;

CREATE EXTERNAL TABLE IF NOT EXISTS facts (
  arrival_date DATE, state_id INT, district_id INT, market_id INT, commodity_id INT, variety_id INT, grade_id INT,
  min_price DOUBLE, max_price DOUBLE, modal_price DOUBLE, dataset_version_id BIGINT
)
PARTITIONED BY (`year` INT)                -- one HDFS directory per year: year=2024/ ...
STORED AS PARQUET
LOCATION 'hdfs://namenode:8020/warehouse/pdd/facts';

-- Discover year=YYYY directories already in HDFS (written outside Hive).
MSCK REPAIR TABLE facts;
SHOW PARTITIONS facts;

CREATE EXTERNAL TABLE IF NOT EXISTS dim_markets (market_id INT, name STRING, district_id INT, district STRING, state_id INT)
STORED AS PARQUET LOCATION 'hdfs://namenode:8020/warehouse/pdd/dim_markets_dir';

-- Bucketing experiment: managed ORC table bucketed by commodity for sampling and bucketed joins.
CREATE TABLE IF NOT EXISTS facts_bucketed (
  arrival_date DATE, state_id INT, market_id INT, commodity_id INT, modal_price DOUBLE
)
PARTITIONED BY (`year` INT)
CLUSTERED BY (commodity_id) INTO 16 BUCKETS
STORED AS ORC TBLPROPERTIES ('orc.compress' = 'ZLIB');

SET hive.exec.dynamic.partition.mode = nonstrict;
INSERT OVERWRITE TABLE facts_bucketed PARTITION (`year`)
SELECT arrival_date, state_id, market_id, commodity_id, modal_price, `year` FROM facts;
