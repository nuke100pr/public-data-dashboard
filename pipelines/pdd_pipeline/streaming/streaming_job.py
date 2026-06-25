"""Spark Structured Streaming over SIMULATED replayed events (see replay.py).

Concepts shown:
* micro-batches from a file source (maxFilesPerTrigger)
* event time + watermark: state for a week is kept until the watermark passes it; later events are dropped
* streaming dedupe: dropDuplicates(record_key, event_time) within the watermark
* tumbling weekly windows aligned to Monday (1970-01-01 was a Thursday -> startTime 4 days)
* checkpointing: restart resumes from the last committed offsets
* idempotent sink: foreachBatch upserts by key and records batch_id; a replayed batch is skipped
"""
from __future__ import annotations

import argparse
import json

from pdd_core.db import connect
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

QUERY_NAME = "weekly_state_prices"
SCHEMA = ("record_key string, event_time timestamp, commodity_id int, state_id int, market_id int, "
          "modal_price double, is_simulated boolean, replayed_at string")


def build_stream(spark: SparkSession, landing: str, watermark: str = "14 days", files_per_trigger: int = 1) -> DataFrame:
    events = (spark.readStream.schema(SCHEMA).option("maxFilesPerTrigger", files_per_trigger).json(landing)
              .where("is_simulated = true"))
    deduped = (events.withWatermark("event_time", watermark)
                     .dropDuplicates(["record_key", "event_time"]))
    return (deduped.groupBy(F.window("event_time", "7 days", "7 days", "4 days").alias("w"),
                            "commodity_id", "state_id")
                   .agg(F.avg("modal_price").alias("avg_modal_price"), F.count("*").alias("record_count"))
                   .select(F.to_date(F.col("w.start")).alias("window_start"),
                           F.date_sub(F.to_date(F.col("w.end")), 1).alias("window_end"),
                           "commodity_id", "state_id", "avg_modal_price", "record_count"))


def upsert_batch(batch_df: DataFrame, batch_id: int) -> None:
    rows = [r.asDict() for r in batch_df.collect()]   # weekly aggregates: small
    conn = connect()
    try:
        with conn.transaction():
            done = conn.execute("SELECT 1 FROM pdd_sim.stream_batches WHERE query_name = %s AND batch_id = %s",
                                (QUERY_NAME, batch_id)).fetchone()
            if done:
                return   # batch replayed after a failure between sink commit and checkpoint commit
            for r in rows:
                conn.execute(
                    """INSERT INTO pdd_sim.stream_weekly_prices (window_start, window_end, commodity_id, state_id,
                                                                 avg_modal_price, record_count)
                       VALUES (%(window_start)s, %(window_end)s, %(commodity_id)s, %(state_id)s,
                               round(%(avg_modal_price)s::numeric, 2), %(record_count)s)
                       ON CONFLICT (commodity_id, state_id, window_start) DO UPDATE
                       SET avg_modal_price = EXCLUDED.avg_modal_price, record_count = EXCLUDED.record_count,
                           updated_at = now()""", r)
            conn.execute("INSERT INTO pdd_sim.stream_batches (query_name, batch_id, rows_written) VALUES (%s, %s, %s)",
                         (QUERY_NAME, batch_id, len(rows)))
    finally:
        conn.close()


def run(spark: SparkSession, landing: str, checkpoint: str, available_now: bool = False,
        watermark: str = "14 days"):
    writer = (build_stream(spark, landing, watermark).writeStream.queryName(QUERY_NAME)
              .outputMode("update").option("checkpointLocation", checkpoint).foreachBatch(upsert_batch))
    writer = writer.trigger(availableNow=True) if available_now else writer.trigger(processingTime="10 seconds")
    return writer.start()


def main() -> None:
    from ..spark.cleaning import spark_session

    ap = argparse.ArgumentParser(description="Structured Streaming over SIMULATED replayed events")
    ap.add_argument("--landing", default="/tmp/pdd/stream/landing")
    ap.add_argument("--checkpoint", default="/tmp/pdd/stream/checkpoint")
    ap.add_argument("--available-now", action="store_true", help="process what is there, then stop")
    a = ap.parse_args()
    spark = spark_session("pdd-streaming-simulated")
    q = run(spark, a.landing, a.checkpoint, a.available_now)
    q.awaitTermination()
    print(json.dumps(q.lastProgress, indent=2, default=str))


if __name__ == "__main__":
    main()
