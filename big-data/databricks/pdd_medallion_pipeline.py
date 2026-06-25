# Databricks notebook source
# MAGIC %md
# MAGIC # Public Data Dashboard — medallion pipeline on Databricks (Delta Lake)
# MAGIC
# MAGIC **Bronze** = raw API pages / CSVs as received · **Silver** = validated, cleaned, de-duplicated ·
# MAGIC **Gold** = daily and monthly aggregates for reporting (Tableau, SQL warehouse).
# MAGIC
# MAGIC Same rules as the open-source pipeline (`pdd_pipeline.spark.cleaning`), imported from the repo
# MAGIC (Databricks Repos / Git folder). Runs on Databricks Free Edition; use a sample if the full history
# MAGIC exceeds its limits. Upload raw files to the volume path below first.

# COMMAND ----------

dbutils.widgets.text("catalog", "workspace")
dbutils.widgets.text("schema", "pdd")
dbutils.widgets.text("raw_path", "/Volumes/workspace/pdd/raw")
dbutils.widgets.text("ingest_date", "")
CATALOG, SCHEMA, RAW = (dbutils.widgets.get(k) for k in ("catalog", "schema", "raw_path"))
spark.sql(f"CREATE SCHEMA IF NOT EXISTS {CATALOG}.{SCHEMA}")
spark.sql(f"USE {CATALOG}.{SCHEMA}")

# COMMAND ----------
# MAGIC %md ## Bronze — keep the source exactly; add load metadata. Auto Loader tracks which files were seen.

# COMMAND ----------

from pyspark.sql import functions as F

bronze_stream = (spark.readStream.format("cloudFiles")
                 .option("cloudFiles.format", "json")
                 .option("multiLine", "true")
                 .option("cloudFiles.schemaLocation", f"{RAW}/_schemas/bronze")
                 .load(f"{RAW}/api/")
                 .select(F.explode("records").alias("r"), F.col("_metadata.file_path").alias("source_file"),
                         F.current_timestamp().alias("ingested_at"))
                 .select("r.*", "source_file", "ingested_at"))
(bronze_stream.writeStream.option("checkpointLocation", f"{RAW}/_checkpoints/bronze")
 .trigger(availableNow=True).toTable("bronze_prices")).awaitTermination()

# COMMAND ----------
# MAGIC %md ## Silver — validation + cleaning with the shared rule implementation

# COMMAND ----------

import datetime as dt

from pdd_pipeline.spark.cleaning import validate_and_clean_spark  # from the repo checkout

bronze = spark.table("bronze_prices")
parsed = (bronze.select(
    F.col("state"), F.col("district"), F.col("market"), F.col("commodity"), F.col("variety"), F.col("grade"),
    F.col("arrival_date").alias("arrival_date_raw"), F.col("min_price").cast("string").alias("min_price_raw"),
    F.col("max_price").cast("string").alias("max_price_raw"), F.col("modal_price").cast("string").alias("modal_price_raw"),
    F.lit(None).cast("string").alias("commodity_code"), F.lit(None).cast("string").alias("unit"),
    F.abs(F.hash("source_file")).cast("long").alias("raw_file_id"),
    F.monotonically_increasing_id().alias("source_row_number")))
ingest = dbutils.widgets.get("ingest_date") or str(dt.date.today())
accepted, rejected, stats = validate_and_clean_spark(spark, parsed, dt.date.fromisoformat(ingest))
print(stats)

accepted.createOrReplaceTempView("silver_updates")
spark.sql("""CREATE TABLE IF NOT EXISTS silver_prices (
  arrival_date DATE, state_n STRING, district_n STRING, market_n STRING, commodity_n STRING, variety_n STRING,
  grade_n STRING, min_price DOUBLE, max_price DOUBLE, modal_price DOUBLE, quality_flags ARRAY<STRING>,
  record_hash BINARY, updated_at TIMESTAMP) USING DELTA
  CLUSTER BY (commodity_n, market_n)""")

# Idempotent upsert: same natural key + same hash -> no-op; changed hash -> update (Delta keeps history).
spark.sql("""
MERGE INTO silver_prices t
USING (SELECT arrival_date, state_n, district_n, market_n, commodity_n, variety_n, grade_n,
              min_price, max_price, modal_price, quality_flags, record_hash FROM silver_updates) s
ON  t.arrival_date = s.arrival_date AND t.state_n = s.state_n AND t.district_n = s.district_n
AND t.market_n = s.market_n AND t.commodity_n = s.commodity_n AND t.variety_n = s.variety_n AND t.grade_n = s.grade_n
WHEN MATCHED AND t.record_hash <> s.record_hash THEN UPDATE SET
  min_price = s.min_price, max_price = s.max_price, modal_price = s.modal_price,
  quality_flags = s.quality_flags, record_hash = s.record_hash, updated_at = current_timestamp()
WHEN NOT MATCHED THEN INSERT (arrival_date, state_n, district_n, market_n, commodity_n, variety_n, grade_n,
  min_price, max_price, modal_price, quality_flags, record_hash, updated_at)
  VALUES (s.arrival_date, s.state_n, s.district_n, s.market_n, s.commodity_n, s.variety_n, s.grade_n,
  s.min_price, s.max_price, s.modal_price, s.quality_flags, s.record_hash, current_timestamp())
""")
rejected.write.mode("append").format("delta").saveAsTable("silver_rejected")

# COMMAND ----------
# MAGIC %md ## Gold — reporting aggregates (missing values stay NULL; averages ignore them)

# COMMAND ----------

spark.sql("""CREATE OR REPLACE TABLE gold_daily AS
SELECT arrival_date, state_n AS state, district_n AS district, market_n AS market, commodity_n AS commodity,
       min(min_price) AS min_price, max(max_price) AS max_price, avg(modal_price) AS avg_modal_price,
       count(*) AS records
FROM silver_prices GROUP BY ALL""")
spark.sql("""CREATE OR REPLACE TABLE gold_state_monthly AS
WITH market_month AS (
  SELECT date_trunc('month', arrival_date) AS month, state, market, commodity, avg(avg_modal_price) AS market_mean
  FROM gold_daily GROUP BY ALL)
SELECT month, state, commodity, avg(market_mean) AS mean_of_market_means,
       percentile_approx(market_mean, 0.5) AS median_market_mean, count(*) AS market_count
FROM market_month GROUP BY ALL""")

# COMMAND ----------
# MAGIC %md ## Delta features: history, time travel, maintenance

# COMMAND ----------

display(spark.sql("DESCRIBE HISTORY silver_prices"))
first_version = spark.sql("DESCRIBE HISTORY silver_prices").agg(F.min("version")).first()[0]
print("rows at first version:", spark.read.option("versionAsOf", first_version).table("silver_prices").count())
print("rows now:", spark.table("silver_prices").count())
spark.sql("OPTIMIZE silver_prices")          # compacts small files (liquid clustering keeps commodity/market together)
spark.table("silver_prices").explain("formatted")
