"""API tests on a real PostgreSQL loaded through the real pipeline. SYNTHETIC data only."""
import io
import math
import os
import uuid
import zipfile
from datetime import date, timedelta

import pytest

from conftest import FakeOGD

pytestmark = pytest.mark.db
START = date(2025, 1, 1)
DAYS = 90


def synthetic_history():
    data = {}
    for i in range(DAYS):
        d = START + timedelta(days=i)
        key = d.strftime("%d/%m/%Y")
        rows = []
        for m, base in (("TEST MARKET A", 1000), ("TEST MARKET B", 1300), ("TEST MARKET C", 900)):
            if m == "TEST MARKET C" and i % 3:      # market C reports every third day only
                continue
            p = base + 2 * i + 50 * math.sin(i / 7)
            rows.append({"state": "Test State", "district": "Test District", "market": m, "commodity": "Tomato",
                         "variety": "Hybrid", "grade": "FAQ", "arrival_date": key, "min_price": f"{p - 100:.0f}",
                         "max_price": f"{p + 100:.0f}", "modal_price": f"{p:.0f}"})
        rows.append({"state": "Other Test State", "district": "Other District", "market": "TEST MARKET D",
                     "commodity": "Tomato", "variety": "Local", "grade": "FAQ", "arrival_date": key,
                     "min_price": "700", "max_price": "900", "modal_price": "=HYPERLINK(\"x\")" if i == 0 else "800"})
        data[key] = rows
    return data


@pytest.fixture(scope="module")
def client(database_url):
    from fastapi.testclient import TestClient
    from pdd_api import db as api_db
    from pdd_api import meta
    from pdd_core.db import connect
    from pdd_ingestion.connectors.ogd_api import OGDClient
    from pdd_ingestion.metadata import runs
    from pdd_ingestion.service import run_ingestion

    conn = connect(autocommit=True)
    ds = runs.get_dataset(conn)
    runs.mark_resource_verified(conn, ds["dataset_id"], "res",
                                {"date_filter_field": "arrival_date", "date_filter_format": "%d/%m/%Y"})
    conn.close()
    client_ogd = OGDClient("https://fake.local", "k", "res", throttle_seconds=0,
                           transport=FakeOGD(synthetic_history()).transport())
    res = run_ingestion("ogd_daily_prices_backfill", START, START + timedelta(days=DAYS - 1), client=client_ogd,
                        trigger="backfill", today=date(2025, 4, 30))
    assert res.status == "succeeded", res
    os.environ["PDD_SYNC_EXPORTS"] = "1"
    api_db.get_engine.cache_clear()
    api_db._sessionmaker.cache_clear()
    meta._cache["value"] = None
    from pdd_api.main import create_app

    with TestClient(create_app()) as c:
        yield c


@pytest.fixture(scope="module")
def ids(client):
    c = client.get("/api/v1/commodities/search", params={"q": "tomat"}).json()["data"][0]
    markets = client.get("/api/v1/markets", params={"commodity_id": c["commodity_id"], "q": "TEST MARKET"}).json()["data"]
    by_name = {m["name"]: m for m in markets}
    return {"commodity": c["commodity_id"], **{n[-1]: by_name[n]["market_id"] for n in by_name},
            "state": by_name["Test Market A"]["state_id"]}


def test_health(client):
    assert client.get("/api/v1/health").json()["status"] == "ok"


def test_search_partial_and_meta(client):
    body = client.get("/api/v1/commodities/search", params={"q": "toma"}).json()
    assert body["data"][0]["name"] == "Tomato"
    assert body["meta"]["search_engine"] == "postgresql"
    assert body["meta"]["licence"].startswith("Government Open Data License")
    assert body["meta"]["last_reported_date"] == str(START + timedelta(days=DAYS - 1))
    assert "not live" in body["meta"]["notice"]


def test_location_cascade(client, ids):
    states = client.get("/api/v1/states", params={"commodity_id": ids["commodity"]}).json()["data"]
    assert {s["name"] for s in states} == {"Test State", "Other Test State"}
    districts = client.get("/api/v1/districts", params={"state_id": ids["state"]}).json()["data"]
    assert [d["name"] for d in districts] == ["Test District"]


def test_history_has_gaps_not_zeros(client, ids):
    r = client.get("/api/v1/prices/history", params={"commodity_id": ids["commodity"], "market_ids": f"{ids['C']}",
                                                     "from": "2025-01-01", "to": "2025-01-10"}).json()
    pts = r["data"][0]["points"]
    assert [p["period"] for p in pts] == ["2025-01-01", "2025-01-04", "2025-01-07", "2025-01-10"]
    assert all(p["modal_price"] > 0 for p in pts)


def test_weekly_and_monthly_grain(client, ids):
    for grain, n in (("week", 14), ("month", 3)):
        r = client.get("/api/v1/prices/history", params={"commodity_id": ids["commodity"], "market_ids": ids["A"],
                                                         "from": "2025-01-01", "to": "2025-03-31", "grain": grain})
        assert len(r.json()["data"][0]["points"]) == n, grain


def test_compare_markets(client, ids):
    r = client.get("/api/v1/prices/compare", params={"commodity_id": ids["commodity"],
                                                     "market_ids": f"{ids['A']},{ids['B']},{ids['C']}",
                                                     "from": "2025-01-01", "to": "2025-03-31"}).json()
    s = {x["market"]: x for x in r["data"]["summary"]}
    assert s["Test Market B"]["period_avg_modal"] > s["Test Market A"]["period_avg_modal"]
    assert s["Test Market A"]["diff_vs_first_selected"] == 0
    assert s["Test Market C"]["reporting_days"] == 30
    assert "transport" in r["meta"]["note"]


def test_compare_validation(client, ids):
    assert client.get("/api/v1/prices/compare", params={"commodity_id": ids["commodity"],
                                                        "market_ids": "1,2,3,4,5,6"}).status_code == 422
    r = client.get("/api/v1/prices/compare", params={"commodity_id": ids["commodity"], "market_ids": "1;DROP TABLE x"})
    assert r.status_code == 422 and r.headers["content-type"].startswith("application/problem+json")


def test_regions_and_statistics(client, ids):
    reg = client.get("/api/v1/prices/regions", params={"commodity_id": ids["commodity"], "from": "2025-01-01",
                                                       "to": "2025-03-31"}).json()
    assert {r["region"] for r in reg["data"]} == {"Test State", "Other Test State"}
    assert "each market counts once" in reg["meta"]["aggregation_method"]
    st = client.get("/api/v1/prices/statistics", params={"commodity_id": ids["commodity"], "market_id": ids["A"],
                                                          "from": "2025-01-01", "to": "2025-03-31"}).json()["data"]
    assert st["n"] == 90 and st["min"] < st["median"] < st["max"] and st["explanation"]


def test_records_pagination(client, ids):
    first = client.get("/api/v1/prices", params={"commodity_id": ids["commodity"], "from": "2025-01-01",
                                                 "to": "2025-01-31", "limit": 50}).json()
    assert len(first["data"]) == 50 and first["meta"]["next_cursor"]
    second = client.get("/api/v1/prices", params={"commodity_id": ids["commodity"], "from": "2025-01-01",
                                                  "to": "2025-01-31", "limit": 50,
                                                  "cursor": first["meta"]["next_cursor"]}).json()
    assert {r["price_id"] for r in first["data"]}.isdisjoint({r["price_id"] for r in second["data"]})


def test_rejected_source_value_not_present(client, ids):
    """Day 1 of market D had a non-numeric modal price -> stored as NULL (flagged), not 0."""
    r = client.get("/api/v1/prices", params={"commodity_id": ids["commodity"], "from": "2025-01-01",
                                             "to": "2025-01-01", "market_ids": ids["D"]}).json()["data"]
    assert r[0]["modal_price"] is None and "price_unparseable" in r[0]["quality_flags"]


def test_export_csv_zip(client, ids):
    r = client.post("/api/v1/exports", json={"format": "csv", "commodity_id": ids["commodity"],
                                             "date_from": "2025-01-01", "date_to": "2025-01-05"})
    assert r.status_code == 202
    job = client.get(f"/api/v1/exports/{r.json()['data']['export_id']}").json()["data"]
    assert job["status"] == "ready", job
    z = zipfile.ZipFile(io.BytesIO(client.get(job["download_url"]).content))
    assert set(z.namelist()) == {"prices.csv", "DATA_DICTIONARY.md", "SOURCE.txt"}
    csv_text = z.read("prices.csv").decode("utf-8-sig")
    assert "Government Open Data License" in z.read("SOURCE.txt").decode()
    lines = csv_text.splitlines()
    assert lines[0].startswith("arrival_date,state")
    assert len(lines) == 1 + 5 * 3 + 2   # A, B, D daily + C on days 1 and 4


def test_csv_injection_escaped():
    from pdd_api.exports import safe_cell

    assert safe_cell("=SUM(A1)") == "'=SUM(A1)" and safe_cell("@x") == "'@x" and safe_cell("Tomato") == "Tomato"
    assert safe_cell(None) == "" and safe_cell(-5) == "-5"


def test_auth_and_dashboard_ownership(client, ids):
    a = client.post("/api/v1/auth/register", json={"email": "a@example.org", "password": "correct horse battery"})
    assert a.status_code == 201
    ta = a.json()["access_token"]
    b = client.post("/api/v1/auth/register", json={"email": "b@example.org", "password": "another long pass"})
    tb = b.json()["access_token"]
    body = {"name": "Tomato watch", "filters": [{"filter_type": "commodity", "commodity_id": ids["commodity"]},
                                                {"filter_type": "market", "market_id": ids["A"]},
                                                {"filter_type": "grain", "value_text": "week"}]}
    created = client.post("/api/v1/dashboards", json=body, headers={"Authorization": f"Bearer {ta}"})
    assert created.status_code == 201
    did = created.json()["data"]["dashboard_id"]
    assert client.get(f"/api/v1/dashboards/{did}", headers={"Authorization": f"Bearer {tb}"}).status_code == 404
    assert client.delete(f"/api/v1/dashboards/{did}", headers={"Authorization": f"Bearer {tb}"}).status_code == 404
    assert client.get("/api/v1/dashboards").status_code == 401
    bad = client.post("/api/v1/dashboards", json={"name": "x", "filters": [{"filter_type": "market"}]},
                      headers={"Authorization": f"Bearer {ta}"})
    assert bad.status_code == 422
    assert client.delete(f"/api/v1/dashboards/{did}", headers={"Authorization": f"Bearer {ta}"}).status_code == 204
    assert client.post("/api/v1/auth/login", json={"email": "a@example.org", "password": "wrong"}).status_code == 401


def test_refresh_rotation(client):
    r = client.post("/api/v1/auth/register", json={"email": "r@example.org", "password": "rotation test pass"})
    old = client.cookies.get("pdd_refresh")
    assert client.post("/api/v1/auth/refresh").status_code == 200
    client.cookies.set("pdd_refresh", old, path="/api/v1/auth")
    assert client.post("/api/v1/auth/refresh").status_code == 401      # reused token rejected
    assert r.status_code == 201


def test_admin_requires_role_and_works(client):
    user = client.post("/api/v1/auth/login", json={"email": "a@example.org", "password": "correct horse battery"})
    assert client.get("/api/v1/admin/ingestion/history",
                      headers={"Authorization": f"Bearer {user.json()['access_token']}"}).status_code == 403
    adm = client.post("/api/v1/auth/register", json={"email": "admin@example.org", "password": "admin long password"})
    h = {"Authorization": f"Bearer {adm.json()['access_token']}"}
    hist = client.get("/api/v1/admin/ingestion/history", headers=h).json()["data"]
    assert hist[0]["status"] == "succeeded" and hist[0]["records_accepted"] > 0
    detail = client.get(f"/api/v1/admin/ingestion/runs/{hist[0]['run_id']}", headers=h).json()["data"]
    assert detail["quality_report"]["records_received"] == detail["records_received"]
    q = client.post("/api/v1/admin/ingestion/run", headers=h, json={"date_from": "2025-04-01", "date_to": "2025-04-02"})
    assert q.status_code == 202
    dup = client.post("/api/v1/admin/ingestion/run", headers=h, json={"date_from": "2025-04-01", "date_to": "2025-04-02"})
    assert dup.status_code == 409
    prov = client.get("/api/v1/admin/entities/provisional", headers=h).json()["data"]
    assert len(prov["markets"]) == 4
    assert client.get("/api/v1/admin/freshness", headers=h).json()["default_partition_rows"] == 0


def test_admin_merge_market(client, ids):
    adm = client.post("/api/v1/auth/login", json={"email": "admin@example.org", "password": "admin long password"})
    h = {"Authorization": f"Bearer {adm.json()['access_token']}"}
    r = client.post("/api/v1/admin/entities/merge", headers=h,
                    json={"entity": "market", "from_id": ids["C"], "into_id": ids["A"]})
    assert r.status_code == 200
    # Market C reported on days A also reported -> all 30 C rows collide with A rows of the same key.
    assert r.json()["data"]["conflicting_rows_left_on_merged_entity"] == 30
    ms = client.get("/api/v1/markets", params={"commodity_id": ids["commodity"], "q": "TEST"}).json()["data"]
    assert "Test Market C" not in {m["name"] for m in ms}


def test_analytics_endpoints(client, ids):
    t = client.post("/api/v1/analytics/statistics", json={
        "commodity_id": ids["commodity"], "analysis": "two_sample",
        "groups": [{"label": "A", "market_id": ids["A"], "date_from": "2025-01-01", "date_to": "2025-03-31"},
                   {"label": "B", "market_id": ids["B"], "date_from": "2025-01-01", "date_to": "2025-03-31"}]}).json()
    assert t["data"]["ok"] and t["data"]["welch_t"]["p_value"] < 0.05 and t["data"]["analysis_id"]
    reg = client.post("/api/v1/analytics/regression", json={
        "commodity_id": ids["commodity"], "market_id": ids["A"], "date_from": "2025-01-01", "date_to": "2025-03-31",
        "features": ["trend", "lag_1"]}).json()["data"]
    assert reg["ok"] and reg["n_test"] > 0 and "beats_naive_baseline" in reg
    opt = client.post("/api/v1/analytics/optimisation", json={
        "commodity_id": ids["commodity"], "required_quantity_quintals": 100,
        "markets": [{"market_id": ids["A"], "transport_cost_per_quintal": 50, "available_quantity": 30},
                    {"market_id": ids["B"], "transport_cost_per_quintal": 0}]}).json()["data"]
    assert opt["status"] == "optimal" and "HYPOTHETICAL" in opt["label"]
    assert {a["name"]: a["quantity"] for a in opt["allocation"]}["Test Market A"] == 30


def test_experiment_lifecycle(client):
    adm = client.post("/api/v1/auth/login", json={"email": "admin@example.org", "password": "admin long password"})
    h = {"Authorization": f"Bearer {adm.json()['access_token']}"}
    r = client.post("/api/v1/experiments", headers=h, json={
        "key": "compare_layout_v2", "hypothesis": "A side-by-side table helps users find a commodity faster.",
        "primary_metric": "search_completion_rate", "baseline_rate": 0.5, "min_detectable_effect": 0.05})
    assert r.status_code == 201 and r.json()["data"]["required_sample_per_variant"] > 1000
    client.post("/api/v1/experiments/compare_layout_v2/start", headers=h)
    v = str(uuid.uuid4())
    assert client.post("/api/v1/experiments/compare_layout_v2/assign", json={"visitor_id": v}).json()["running"]
    assert client.post("/api/v1/experiments/compare_layout_v2/events",
                       json={"visitor_id": v, "event_type": "commodity_found"}).status_code == 204
    a = client.get("/api/v1/experiments/compare_layout_v2/analysis", headers=h).json()["data"]
    assert a["status"] == "insufficient_sample"


def test_rate_limit(client):
    from pdd_api.ratelimit import SlidingWindowLimiter

    lim = SlidingWindowLimiter()
    assert all(lim.hit("k", 3)[0] for _ in range(3)) and not lim.hit("k", 3)[0]
