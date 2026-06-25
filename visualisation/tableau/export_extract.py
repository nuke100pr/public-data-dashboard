"""Prepare Tableau inputs from the processed data (two options).

Option A (recommended, live): connect Tableau to PostgreSQL with a member of the read-only role and use the
views created here (pdd_reporting schema) — no copies, always current.

Option B (file extract, Tableau Public): write CSV extracts of the same views to a folder, with a SOURCE.txt.

    python visualisation/tableau/export_extract.py --create-views            # option A
    python visualisation/tableau/export_extract.py --csv out/tableau          # option B
"""
from __future__ import annotations

import argparse
import csv
from datetime import UTC, datetime
from pathlib import Path

from pdd_core.db import connect

VIEWS = {
    "daily_market_prices": """
        SELECT d.arrival_date, s.name AS state, di.name AS district, m.name AS market, c.name AS commodity,
               c.category, d.min_price, d.max_price, d.avg_modal_price AS modal_price, d.variety_count
        FROM pdd.daily_price_summaries d JOIN pdd.markets m USING (market_id) JOIN pdd.districts di USING (district_id)
        JOIN pdd.states s USING (state_id) JOIN pdd.commodities c USING (commodity_id) WHERE m.status <> 'merged'""",
    "monthly_market_prices": """
        SELECT ms.month_start, s.name AS state, di.name AS district, m.name AS market, c.name AS commodity,
               ms.avg_modal_price, ms.median_modal_price, ms.stddev_modal_price, ms.min_price, ms.max_price, ms.reporting_days
        FROM pdd.monthly_price_summaries ms JOIN pdd.markets m USING (market_id) JOIN pdd.districts di USING (district_id)
        JOIN pdd.states s USING (state_id) JOIN pdd.commodities c USING (commodity_id) WHERE m.status <> 'merged'""",
    "state_monthly_prices": """
        SELECT v.month_start, s.name AS state, c.name AS commodity, v.mean_of_market_means, v.median_of_market_means,
               v.p25, v.p75, v.market_count, v.market_reporting_days
        FROM pdd.mv_state_monthly_prices v JOIN pdd.states s USING (state_id) JOIN pdd.commodities c USING (commodity_id)""",
    "dataset_source": """SELECT organisation, title, original_url, licence_name, licence_url, last_reported_date, last_ingested_at
                         FROM pdd.v_dataset_freshness""",
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--create-views", action="store_true")
    ap.add_argument("--csv", type=Path)
    a = ap.parse_args()
    conn = connect(autocommit=True)
    if a.create_views:
        conn.execute("CREATE SCHEMA IF NOT EXISTS pdd_reporting")
        for name, sql in VIEWS.items():
            conn.execute(f"CREATE OR REPLACE VIEW pdd_reporting.{name} AS {sql}")
        conn.execute("GRANT USAGE ON SCHEMA pdd_reporting TO pdd_readonly")
        conn.execute("GRANT SELECT ON ALL TABLES IN SCHEMA pdd_reporting TO pdd_readonly")
        print("created views in schema pdd_reporting:", ", ".join(VIEWS))
    if a.csv:
        a.csv.mkdir(parents=True, exist_ok=True)
        for name, sql in VIEWS.items():
            cur = conn.execute(sql)
            with open(a.csv / f"{name}.csv", "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow([d.name for d in cur.description])
                for row in cur:
                    w.writerow(["" if v is None else v for v in row.values()])   # empty = not reported
        src = conn.execute(VIEWS["dataset_source"]).fetchone()
        (a.csv / "SOURCE.txt").write_text(
            f"Source: {src['organisation']}\nDataset: {src['title']} — {src['original_url']}\n"
            f"Licence: {src['licence_name']} — {src['licence_url']}\nLast reported date: {src['last_reported_date']}\n"
            f"Extracted: {datetime.now(UTC).isoformat(timespec='seconds')}\n"
            "Reported wholesale prices (₹/quintal), not live prices. Empty cells = not reported.\n")
        print("wrote CSV extracts to", a.csv)
    conn.close()


if __name__ == "__main__":
    main()
