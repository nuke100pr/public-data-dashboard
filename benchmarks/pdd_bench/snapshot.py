"""Export a benchmark snapshot from PostgreSQL to Parquet — the SAME input for every engine.

    python -m pdd_bench.snapshot --out /data/bench/real                        # real clean data
    python -m pdd_bench.snapshot --out /data/bench/synthetic_x10 --scale 10    # SYNTHETIC scale-up

Files written: facts/year=YYYY/part.parquet (denormalised with state_id/district_id), dim_markets.parquet,
dim_commodities.parquet, dim_states.parquet, MANIFEST.json (row counts, source dataset version, whether synthetic).

Synthetic scale-up (for engine behaviour at larger sizes only): copies of the real rows with market ids
offset per copy (market_id + k * 1_000_000) and a `synthetic_copy` column. Prices are unchanged copies;
nothing here is shown to users or mixed with real data, and every result produced from it must say
"synthetic ×N" next to the number.
"""
from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from pdd_core.db import connect

FACT_SQL = """
SELECT mp.arrival_date, di.state_id, m.district_id, mp.market_id, mp.commodity_id, mp.variety_id, mp.grade_id,
       mp.min_price::float8 AS min_price, mp.max_price::float8 AS max_price, mp.modal_price::float8 AS modal_price,
       mp.dataset_version_id
FROM market_prices mp JOIN markets m USING (market_id) JOIN districts di USING (district_id)
WHERE extract(year FROM mp.arrival_date) = %s
"""


def export(out: Path, scale: int = 1) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    conn = connect(autocommit=True)
    manifest: dict = {"created_at": datetime.now(UTC).isoformat(), "synthetic_scale": scale,
                      "is_synthetic": scale > 1, "years": {}}
    try:
        years = [r["y"] for r in conn.execute(
            "SELECT DISTINCT extract(year FROM arrival_date)::int AS y FROM market_prices ORDER BY 1")]
        manifest["dataset_version_id"] = conn.execute(
            "SELECT current_version_id FROM v_dataset_freshness LIMIT 1").fetchone()["current_version_id"]
        total = 0
        for y in years:
            rows = conn.execute(FACT_SQL, (y,)).fetchall()
            table = pa.Table.from_pylist(rows)
            if scale > 1:
                parts = []
                for k in range(scale):
                    t = table.append_column("synthetic_copy", pa.array([k] * len(table), pa.int16()))
                    t = t.set_column(t.schema.get_field_index("market_id"), "market_id",
                                     pa.compute.add(t["market_id"], k * 1_000_000))
                    parts.append(t)
                table = pa.concat_tables(parts)
            (out / "facts" / f"year={y}").mkdir(parents=True, exist_ok=True)
            pq.write_table(table, out / "facts" / f"year={y}" / "part.parquet", compression="snappy")
            manifest["years"][y] = table.num_rows
            total += table.num_rows
        manifest["fact_rows"] = total
        for name, sql in {
            "dim_markets": """SELECT m.market_id, m.name, m.district_id, di.name AS district, di.state_id
                              FROM markets m JOIN districts di USING (district_id)""",
            "dim_commodities": "SELECT commodity_id, name, category FROM commodities",
            "dim_states": "SELECT state_id, name FROM states",
        }.items():
            pq.write_table(pa.Table.from_pylist(conn.execute(sql).fetchall()), out / f"{name}.parquet")
    finally:
        conn.close()
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=2, default=str))
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--scale", type=int, default=1, help=">1 creates a clearly labelled SYNTHETIC scale-up")
    a = ap.parse_args()
    print(json.dumps(export(a.out, a.scale), indent=2, default=str))


if __name__ == "__main__":
    main()
