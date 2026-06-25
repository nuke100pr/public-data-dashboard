"""Shared helpers for the database comparison lab (databases/*/run_lab.py).

* `subset()` pulls a REPRESENTATIVE subset of real clean data from PostgreSQL (the same for every store):
  the N most-reported commodities, all their markets, the last D days.
* `timed()` measures an operation (p50/p95 over repetitions, after one warm-up).
* `report()` writes the result with hardware + subset description to benchmarks/results/.
"""
from __future__ import annotations

import json
import statistics
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pdd_core.db import connect

from .run import hardware


def subset(commodities: int = 5, days: int = 365) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    conn = connect(autocommit=True)
    try:
        rows = conn.execute("""
            WITH top_c AS (SELECT commodity_id FROM mv_commodity_coverage ORDER BY market_days DESC LIMIT %s),
                 span AS (SELECT max(arrival_date) AS hi FROM daily_price_summaries)
            SELECT mp.price_id, mp.arrival_date, s.state_id, s.name AS state, di.district_id, di.name AS district,
                   m.market_id, m.name AS market, c.commodity_id, c.name AS commodity, v.name AS variety,
                   g.name AS grade, mp.min_price::float8 AS min_price, mp.max_price::float8 AS max_price,
                   mp.modal_price::float8 AS modal_price, mp.quality_flags, mp.dataset_version_id
            FROM market_prices mp JOIN top_c USING (commodity_id) CROSS JOIN span
            JOIN markets m USING (market_id) JOIN districts di USING (district_id) JOIN states s USING (state_id)
            JOIN commodities c USING (commodity_id) JOIN varieties v USING (variety_id) JOIN grades g USING (grade_id)
            WHERE mp.arrival_date > span.hi - %s
            ORDER BY mp.arrival_date, mp.price_id""", (commodities, days)).fetchall()
    finally:
        conn.close()
    desc = {"rows": len(rows), "commodities": commodities, "days": days,
            "date_range": [str(rows[0]["arrival_date"]), str(rows[-1]["arrival_date"])] if rows else None,
            "source": "real clean data from PostgreSQL (subset)"}
    return rows, desc


def timed(fn: Callable[[], Any], reps: int = 20) -> dict[str, Any]:
    result = fn()   # warm-up; also returns the result for sanity checks
    lat = []
    for _ in range(reps):
        t = time.perf_counter()
        fn()
        lat.append((time.perf_counter() - t) * 1000)
    lat.sort()
    n = len(result) if hasattr(result, "__len__") else result
    return {"p50_ms": round(statistics.median(lat), 3), "p95_ms": round(lat[max(0, int(reps * 0.95) - 1)], 3),
            "reps": reps, "result_size": n}


def timed_write(fn: Callable[[], int]) -> dict[str, Any]:
    t = time.perf_counter()
    n = fn()
    s = time.perf_counter() - t
    return {"rows": n, "seconds": round(s, 3), "rows_per_second": round(n / s, 1) if s else None}


def report(store: str, version: str, subset_desc: dict, results: dict, notes: list[str], out: Path) -> Path:
    doc = {"store": store, "version": version, "at": datetime.now(UTC).isoformat(), "hardware": hardware(),
           "subset": subset_desc, "results": results, "notes": notes}
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"lab-{store}-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
    path.write_text(json.dumps(doc, indent=2, default=str))
    print(json.dumps(doc, indent=2, default=str))
    return path
