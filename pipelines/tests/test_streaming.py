"""Structured Streaming demo: dedupe, late data, checkpoint restart, idempotent sink. SIMULATED events."""
import json

import pytest

pytest.importorskip("pyspark")
pytestmark = [pytest.mark.db, pytest.mark.spark]


def ev(key, day, modal, state=1, commodity=1):
    return {"record_key": key, "event_time": f"{day}T00:00:00Z", "commodity_id": commodity, "state_id": state,
            "market_id": 1, "modal_price": modal, "is_simulated": True}


def test_streaming_windows_dedupe_and_restart(database_url, tmp_path):
    from pdd_core.db import connect
    from pdd_pipeline.spark.cleaning import spark_session
    from pdd_pipeline.streaming.streaming_job import run

    landing, ckpt = tmp_path / "landing", tmp_path / "ckpt"
    landing.mkdir()
    # Week of Mon 2025-01-06: two events + one duplicate.
    (landing / "b0.json").write_text("\n".join(json.dumps(e) for e in [
        ev("a", "2025-01-06", 100.0), ev("b", "2025-01-07", 200.0), ev("a", "2025-01-06", 100.0)]))
    spark = spark_session("pdd-stream-test", master="local[2]")
    try:
        run(spark, str(landing), str(ckpt), available_now=True).awaitTermination()
        conn = connect(autocommit=True)
        row = conn.execute("SELECT * FROM pdd_sim.stream_weekly_prices WHERE window_start = '2025-01-06'").fetchone()
        assert row["record_count"] == 2 and float(row["avg_modal_price"]) == 150.0   # duplicate removed
        assert str(row["window_end"]) == "2025-01-12"

        # Restart from checkpoint with a new file: old file is not reprocessed; the week updates.
        (landing / "b1.json").write_text("\n".join(json.dumps(e) for e in [
            ev("c", "2025-01-08", 300.0), ev("d", "2025-02-20", 400.0)]))
        run(spark, str(landing), str(ckpt), available_now=True).awaitTermination()
        row = conn.execute("SELECT * FROM pdd_sim.stream_weekly_prices WHERE window_start = '2025-01-06'").fetchone()
        assert row["record_count"] == 3 and float(row["avg_modal_price"]) == 200.0

        # Watermark (14 days) has moved past early January: a very late event for that week is dropped.
        (landing / "b2.json").write_text(json.dumps(ev("late", "2025-01-09", 999.0)))
        run(spark, str(landing), str(ckpt), available_now=True).awaitTermination()
        row = conn.execute("SELECT * FROM pdd_sim.stream_weekly_prices WHERE window_start = '2025-01-06'").fetchone()
        assert row["record_count"] == 3
        batches = conn.execute("SELECT count(*) AS n FROM pdd_sim.stream_batches").fetchone()["n"]
        assert batches >= 3
        conn.close()
    finally:
        spark.stop()
