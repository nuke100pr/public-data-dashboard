"""Spark batch job end-to-end on raw files written by the ingestion layer. SYNTHETIC data."""
from datetime import date

import pytest

from conftest import FakeOGD, synthetic_records

pytest.importorskip("pyspark")
pytestmark = [pytest.mark.db, pytest.mark.spark]


def test_spark_job_loads_run(database_url, tmp_path):
    from pdd_core.db import connect
    from pdd_ingestion.connectors.ogd_api import OGDClient
    from pdd_ingestion.metadata import runs
    from pdd_ingestion.service import run_ingestion
    from pdd_pipeline.spark.cleaning import spark_session
    from pdd_pipeline.spark.job import run_job

    conn = connect(autocommit=True)
    ds = runs.get_dataset(conn)
    runs.mark_resource_verified(conn, ds["dataset_id"], "res",
                                {"date_filter_field": "arrival_date", "date_filter_format": "%d/%m/%Y"})
    data = {"10/03/2025": synthetic_records("10/03/2025", n_markets=4) + [
        {**synthetic_records("10/03/2025")[0], "market": "TEST MARKET Q", "modal_price": "0"}]}
    client = OGDClient("https://fake.local", "k", "res", throttle_seconds=0, transport=FakeOGD(data).transport())
    res = run_ingestion("ogd_daily_prices_backfill", date(2025, 3, 10), date(2025, 3, 10), client=client,
                        process=False, trigger="backfill")
    spark = spark_session("pdd-job-test", master="local[2]")
    try:
        out = run_job(res.run_id, spark=spark, ingest_date=date(2025, 3, 11))
    finally:
        spark.stop()
    assert out["inserted"] == 4 and out["rejected"] == 1
    assert out["rule_counts"]["price_non_positive"] == 1
    n = conn.execute("""SELECT count(*) AS n FROM market_prices mp JOIN markets m USING (market_id)
                        WHERE arrival_date = '2025-03-10'""").fetchone()["n"]
    assert n == 4
    eng = conn.execute("SELECT engine FROM data_transformations WHERE run_id = %s", (res.run_id,)).fetchone()
    assert eng["engine"] == "pyspark"
    conn.close()
