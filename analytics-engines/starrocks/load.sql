-- Load the snapshot directly from MinIO/S3 with the FILES() table function (no intermediate copy).
USE pdd;
TRUNCATE TABLE facts;
INSERT INTO facts
SELECT commodity_id, market_id, arrival_date, state_id, district_id, variety_id, grade_id,
       min_price, max_price, modal_price, dataset_version_id
FROM FILES("path" = "s3://pdd-lake/bench/real/facts/*/part.parquet", "format" = "parquet",
           "aws.s3.endpoint" = "http://minio:9000", "aws.s3.enable_path_style_access" = "true",
           "aws.s3.access_key" = "minioadmin", "aws.s3.secret_key" = "minioadmin");
TRUNCATE TABLE dim_markets;
INSERT INTO dim_markets
SELECT market_id, name, district_id, district, state_id
FROM FILES("path" = "s3://pdd-lake/bench/real/dim_markets.parquet", "format" = "parquet",
           "aws.s3.endpoint" = "http://minio:9000", "aws.s3.enable_path_style_access" = "true",
           "aws.s3.access_key" = "minioadmin", "aws.s3.secret_key" = "minioadmin");
REFRESH MATERIALIZED VIEW mv_state_month WITH SYNC MODE;
