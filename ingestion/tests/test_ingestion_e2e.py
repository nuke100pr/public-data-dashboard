"""End-to-end: fake OGD API -> raw layer -> pipeline -> PostgreSQL. SYNTHETIC data only."""
from datetime import date

import pytest

from conftest import FakeOGD, synthetic_records

pytestmark = pytest.mark.db


@pytest.fixture
def verified_dataset(database_url):
    from pdd_core.db import connect
    from pdd_ingestion.metadata import runs

    conn = connect(autocommit=True)
    ds = runs.get_dataset(conn)
    runs.mark_resource_verified(conn, ds["dataset_id"], "00000000-test-resource",
                                {"date_filter_field": "arrival_date", "date_filter_format": "%d/%m/%Y"})
    conn.close()
    return database_url


def client_for(fake: FakeOGD):
    from pdd_ingestion.connectors.ogd_api import OGDClient

    return OGDClient("https://fake.local", "test-key", "res", throttle_seconds=0, max_retries=3,
                     transport=fake.transport())


def counts(conn):
    return conn.execute("SELECT count(*) AS n FROM market_prices").fetchone()["n"]


def test_probe_detects_fields_and_date_format(database_url):
    fake = FakeOGD({"01/01/2025": synthetic_records("01/01/2025")})
    report = client_for(fake).probe()
    assert report["date_filter_format"] == "%d/%m/%Y"
    assert report["field_map"]["modal_price"] == "modal_price"


def test_contract_drift_is_permanent_error(database_url):
    from pdd_ingestion.connectors.ogd_api import PermanentSourceError

    rows = [{k: v for k, v in r.items() if k != "modal_price"} for r in synthetic_records("01/01/2025")]
    with pytest.raises(PermanentSourceError, match="contract drift"):
        client_for(FakeOGD({"01/01/2025": rows})).probe()


def test_ingest_is_idempotent_and_tracks_revisions(verified_dataset):
    from pdd_core.db import connect
    from pdd_ingestion.service import run_ingestion

    data = {"01/01/2025": synthetic_records("01/01/2025"), "02/01/2025": synthetic_records("02/01/2025")}
    r1 = run_ingestion("ogd_daily_prices_incremental", date(2025, 1, 1), date(2025, 1, 2),
                       client=client_for(FakeOGD(data)), today=date(2025, 1, 3))
    assert r1.status == "succeeded" and r1.pipeline["inserted"] == 6 and r1.pipeline["rejected"] == 0

    # Same window again: raw pages are byte-identical -> nothing new.
    r2 = run_ingestion("ogd_daily_prices_incremental", date(2025, 1, 1), date(2025, 1, 2),
                       client=client_for(FakeOGD(data)), today=date(2025, 1, 3))
    assert r2.pipeline["inserted"] == 0 and r2.pipeline["updated"] == 0
    conn = connect(autocommit=True)
    assert counts(conn) == 6

    # Source revises day 2 -> 3 updated rows, revision history kept.
    data["02/01/2025"] = synthetic_records("02/01/2025", price_shift=50)
    r3 = run_ingestion("ogd_daily_prices_incremental", date(2025, 1, 2), date(2025, 1, 2),
                       client=client_for(FakeOGD(data)), today=date(2025, 1, 3))
    assert r3.pipeline["updated"] == 3 and r3.pipeline["inserted"] == 0
    assert counts(conn) == 6
    assert conn.execute("SELECT count(*) AS n FROM market_price_revisions").fetchone()["n"] == 3

    # Lineage: every price row points to a raw file and a version; quality report + steps exist.
    orphan = conn.execute("""SELECT count(*) AS n FROM market_prices mp
                             LEFT JOIN raw_files rf USING (raw_file_id) WHERE rf.raw_file_id IS NULL""").fetchone()
    assert orphan["n"] == 0
    steps = {r["step"] for r in conn.execute("SELECT step FROM data_transformations WHERE run_id = %s",
                                             (r3.run_id,))}
    assert steps == {"parse", "validate", "clean", "load"}
    fresh = conn.execute("SELECT last_reported_date, last_ingested_at FROM v_dataset_freshness").fetchone()
    assert fresh["last_reported_date"] == date(2025, 1, 2) and fresh["last_ingested_at"] is not None
    latest = conn.execute("SELECT count(*) AS n FROM mv_latest_prices").fetchone()["n"]
    assert latest == 3
    conn.close()


def test_transient_errors_are_retried(verified_dataset):
    from pdd_ingestion.service import run_ingestion

    fake = FakeOGD({"05/01/2025": synthetic_records("05/01/2025")}, fail_first=2)
    res = run_ingestion("ogd_daily_prices_incremental", date(2025, 1, 5), date(2025, 1, 5),
                        client=client_for(fake), today=date(2025, 1, 6))
    assert res.status == "succeeded" and fake.calls >= 3


def test_permanent_error_fails_run(verified_dataset):
    from pdd_core.db import connect
    from pdd_ingestion.service import run_ingestion

    res = run_ingestion("ogd_daily_prices_incremental", date(2025, 1, 7), date(2025, 1, 7),
                        client=client_for(FakeOGD({}, status=403)), today=date(2025, 1, 8))
    assert res.status == "failed"
    conn = connect(autocommit=True)
    row = conn.execute("SELECT status, error_class FROM ingestion_runs WHERE run_id = %s", (res.run_id,)).fetchone()
    assert row["status"] == "failed" and row["error_class"] == "permanent"
    conn.close()


def test_unverified_resource_refused(database_url):
    from pdd_core.db import connect
    from pdd_ingestion.connectors.ogd_api import PermanentSourceError
    from pdd_ingestion.service import run_ingestion

    conn = connect(autocommit=True)
    conn.execute("UPDATE datasets SET resource_verified_at = NULL")
    conn.close()
    with pytest.raises(PermanentSourceError, match="not verified"):
        run_ingestion("ogd_daily_prices_incremental", date(2025, 1, 1), date(2025, 1, 1))


def test_bulk_csv_backfill(verified_dataset, tmp_path):
    from pdd_core.db import connect
    from pdd_ingestion.connectors.bulk_csv import register_csv

    csv_text = ("State,District,Market,Commodity,Variety,Grade,Arrival_Date,Min_x0020_Price,Max_x0020_Price,"
                "Modal_x0020_Price\n"
                "Test State,Test District,TEST MARKET Z,Onion,Red,FAQ,10/02/2024,800,1000,900\n"
                "Test State,Test District,TEST MARKET Z,Onion,Red,FAQ,11/02/2024,0,1000,900\n")
    p = tmp_path / "synthetic_onion.csv"
    p.write_text(csv_text)
    res = register_csv(p, "https://example.org/synthetic.csv")
    assert res["pipeline"]["inserted"] == 1 and res["pipeline"]["rejected"] == 1
    conn = connect(autocommit=True)
    rc = conn.execute("SELECT rule_counts FROM data_quality_reports WHERE run_id = %s", (res["run_id"],)).fetchone()
    assert rc["rule_counts"]["price_non_positive"] == 1
    # Registering the same file again is detected as a duplicate payload.
    again = register_csv(p, "https://example.org/synthetic.csv")
    assert again["duplicate"] is True and again["pipeline"]["inserted"] == 0
    conn.close()


def test_sql_and_python_normalisation_match(database_url):
    from pdd_core.db import connect
    from pdd_core.normalise import normalise_name

    cases = ["  tomato,   hybrid. ", "Bengal Gram(Gram)(Whole)", "Ladies Finger/Bhindi", "N.T.R.",
             "Amaranthus & Spinach", "ｔｏｍａｔｏ", "Green  Chilli-", "", "Kheri_Market"]
    conn = connect(autocommit=True)
    for c in cases:
        sql = conn.execute("SELECT normalise_name(%s) AS n", (c,)).fetchone()["n"]
        assert sql == normalise_name(c), c
    conn.close()
