"""PySpark batch job: reprocess one run or a whole history from the raw layer.

    spark-submit pipelines/pdd_pipeline/spark/job.py --run-id 815            # one run (e.g. a big bulk CSV)
    spark-submit pipelines/pdd_pipeline/spark/job.py --all-runs --rebuild    # full reprocessing after a rule change

Flow (lazy until an action):
  read raw (JSON pages / CSV)        -> transformations
  validate_and_clean_spark           -> transformations + one shuffle (R10)
  entity resolution                  -> distinct names collected (small) -> resolved in PostgreSQL ->
                                        broadcast join back (no shuffle of the facts)
  write L3 Parquet partitioned by year/month   -> ACTION (dynamic partition overwrite = idempotent)
  load PostgreSQL in month chunks via COPY + merge_staged_prices (one transaction)
"""
from __future__ import annotations

import argparse
import json
import logging
from datetime import UTC, date, datetime
from typing import Any

import pandas as pd
from pdd_core.config import get_settings
from pdd_core.db import connect
from pdd_ingestion.connectors.ogd_api import resolve_field_map
from pdd_ingestion.metadata import runs
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.window import Window

from ..entities import resolve_entities
from ..load import load_run
from .cleaning import spark_session, validate_and_clean_spark

log = logging.getLogger(__name__)
_TARGET = {"arrival_date": "arrival_date_raw", "min_price": "min_price_raw", "max_price": "max_price_raw",
           "modal_price": "modal_price_raw"}
ENTITY_COLS = ["state_n", "district_n", "market_n", "commodity_n", "variety_n", "grade_n", "price_unit"]


def to_spark_path(uri: str) -> str:
    return uri.replace("s3://", "s3a://", 1)


def _canonical(df: DataFrame, raw_file_col: str, row_col: str) -> DataFrame:
    fmap = resolve_field_map(df.columns)
    cols = [F.col(f"`{src}`").cast("string").alias(_TARGET.get(c, c)) for c, src in fmap.items()]
    for c in ("variety", "grade", "commodity_code"):
        if c not in fmap:
            cols.append(F.lit(None).cast("string").alias(c))
    unit_col = next((c for c in df.columns if c.lower() in {"unit", "price_unit", "unit_of_price"}), None)
    cols.append((F.col(f"`{unit_col}`").cast("string") if unit_col else F.lit(None).cast("string")).alias("unit"))
    out = df.select(*cols, F.col(raw_file_col).alias("raw_file_id"), F.col(row_col).alias("source_row_number"))
    for c in ("state", "district", "market", "commodity", "variety", "grade", "arrival_date_raw",
              "min_price_raw", "max_price_raw", "modal_price_raw", "unit"):
        out = out.withColumn(c, F.when(F.trim(F.col(c)) == "", None).otherwise(F.col(c)))
    return out


def read_raw(spark: SparkSession, files: list[dict[str, Any]]) -> DataFrame:
    """files: [{raw_file_id, object_uri, file_format}] -> parsed source strings (same columns as pandas)."""
    ids = spark.createDataFrame([(to_spark_path(f["object_uri"]), int(f["raw_file_id"])) for f in files],
                                "path string, raw_file_id long")
    frames = []
    json_paths = [to_spark_path(f["object_uri"]) for f in files if f["file_format"] == "json"]
    if json_paths:
        pages = (spark.read.option("multiLine", True).json(json_paths)
                 .withColumn("path", F.input_file_name()))
        recs = pages.select("path", F.posexplode("records").alias("pos", "r")).select("path", "pos", "r.*")
        recs = recs.join(F.broadcast(ids), "path").withColumn("row", F.col("pos") + 1)
        frames.append(_canonical(recs, "raw_file_id", "row"))
    csv_paths = [to_spark_path(f["object_uri"]) for f in files if f["file_format"] == "csv"]
    if csv_paths:
        rows = (spark.read.option("header", True).csv(csv_paths)
                .withColumn("path", F.input_file_name()).withColumn("_mid", F.monotonically_increasing_id()))
        rows = rows.join(F.broadcast(ids), "path").withColumn(
            "row", F.row_number().over(Window.partitionBy("path").orderBy("_mid")))
        frames.append(_canonical(rows, "raw_file_id", "row"))
    out = frames[0]
    for f in frames[1:]:
        out = out.unionByName(f, allowMissingColumns=True)
    return out


def run_job(run_id: int | None = None, all_runs: bool = False, spark: SparkSession | None = None,
            ingest_date: date | None = None, lake_uri: str | None = None) -> dict[str, Any]:
    settings = get_settings()
    spark = spark or spark_session()
    lake_uri = to_spark_path(lake_uri or settings.lake_store_uri)
    conn = connect(autocommit=True)
    started = datetime.now(UTC)
    try:
        if all_runs:
            files = conn.execute("""SELECT raw_file_id, object_uri, file_format FROM raw_files
                                    WHERE processing_status <> 'duplicate' ORDER BY raw_file_id""").fetchall()
            job = runs.get_job(conn, "ogd_daily_prices_backfill")
            today = date.today()
            run_id = runs.create_run(conn, job["job_id"], "backfill", today, today,
                                     code_version=settings.code_version)
        else:
            files = conn.execute("SELECT raw_file_id, object_uri, file_format FROM raw_files WHERE run_id = %s",
                                 (run_id,)).fetchall()
        run = conn.execute("""SELECT r.*, j.dataset_id, d.code AS dataset_code FROM ingestion_runs r
                              JOIN ingestion_jobs j USING (job_id) JOIN datasets d USING (dataset_id)
                              WHERE run_id = %s""", (run_id,)).fetchone()
        runs.start_run(conn, run_id)
        parsed = read_raw(spark, files)
        accepted, rejected, stats = validate_and_clean_spark(spark, parsed, ingest_date or date.today())

        # Entity resolution on DISTINCT name tuples only, then broadcast join back.
        names = accepted.select(*ENTITY_COLS).distinct().toPandas()
        names["quality_flags"] = [[] for _ in range(len(names))]
        with conn.transaction():
            resolved, ent = resolve_entities(conn, names)
        id_cols = ["state_id", "district_id", "market_id", "commodity_id", "variety_id", "grade_id", "price_unit_id"]
        mapping = spark.createDataFrame(resolved[ENTITY_COLS + id_cols + ["quality_flags"]]
                                        .rename(columns={"quality_flags": "_entity_flags"}))
        clean = (accepted.join(F.broadcast(mapping), on=ENTITY_COLS, how="inner")
                 .withColumn("quality_flags", F.array_union("quality_flags", "_entity_flags"))
                 .withColumn("year", F.year("arrival_date")).withColumn("month", F.month("arrival_date")))
        clean_path = f"{lake_uri}/clean_spark/dataset={run['dataset_code']}"
        (clean.select("arrival_date", *id_cols, "min_price", "max_price", "modal_price", "quality_flags",
                      "record_hash", "raw_file_id", "source_row_number", "year", "month")
              .repartition("year", "month")
              .write.mode("overwrite").partitionBy("year", "month").parquet(clean_path))   # ACTION
        rejected_path = f"{lake_uri}/rejected/dataset={run['dataset_code']}/run_id={run_id}"
        rejected.drop("record_hash").write.mode("overwrite").parquet(rejected_path)

        stored = spark.read.parquet(clean_path)
        months = sorted((r["year"], r["month"]) for r in stored.select("year", "month").distinct().collect())

        def chunks():
            for y, m in months:
                pdf = stored.where((F.col("year") == y) & (F.col("month") == m)).toPandas()
                pdf["quality_flags"] = pdf["quality_flags"].map(list)
                pdf["record_hash"] = pdf["record_hash"].map(bytes)
                pdf["arrival_date"] = pd.to_datetime(pdf["arrival_date"]).dt.date
                yield pdf

        accepted_n = stored.count()
        quality = {"received": stats["received"], "accepted": accepted_n, "corrected": stats["corrected"],
                   "flagged": stored.where(F.size("quality_flags") > 0).count(),
                   "rejected": rejected.count(), "duplicates_exact": stats["duplicates_exact"],
                   "duplicates_conflicting": stats["duplicates_conflicting"], "rule_counts": stats["rule_counts"],
                   "rejected_uri": rejected_path, "new_entities": ent["new_provisional_entities"]}
        transformations = [{"step": "clean", "engine": "pyspark", "input_uris": [f["object_uri"] for f in files][:1000],
                            "output_uris": [clean_path, rejected_path], "rows_in": stats["received"],
                            "rows_out": accepted_n, "started_at": started, "finished_at": datetime.now(UTC),
                            "params": {"spark_version": spark.version,
                                       "shuffle_partitions": spark.conf.get("spark.sql.shuffle.partitions")}}]
        with conn.transaction():
            result = load_run(conn, run_id=run_id, dataset_id=run["dataset_id"], clean=None,
                              clean_chunks=chunks(), code_version=settings.code_version,
                              quality=quality, transformations=transformations)
            runs.finish_run(conn, run_id, "succeeded", dataset_version_id=result.dataset_version_id)
        conn.execute("SELECT refresh_public_views()")
        return {"run_id": run_id, "inserted": result.inserted, "updated": result.updated,
                "unchanged": result.unchanged, **{k: v for k, v in quality.items() if k != "new_entities"}}
    except Exception as exc:
        if run_id:
            runs.finish_run(conn, run_id, "failed", error_class="permanent", error_message=f"spark: {exc}")
        raise
    finally:
        conn.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", type=int)
    ap.add_argument("--all-runs", action="store_true")
    ap.add_argument("--explain", action="store_true", help="print the physical plan of the cleaning stage")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO)
    print(json.dumps(run_job(args.run_id, args.all_runs), default=str, indent=2))


if __name__ == "__main__":
    main()
