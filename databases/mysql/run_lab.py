"""MySQL comparison: same subset, same questions as PostgreSQL; plans with EXPLAIN ANALYZE.

    docker compose --profile mysql up -d mysql
    pip install pymysql
    python databases/mysql/run_lab.py
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pymysql
from pdd_bench.lab import report, subset, timed, timed_write
from pdd_core.db import connect

HERE = Path(__file__).parent

QUERIES = {
    "history_one_market": ("SELECT arrival_date, modal_price FROM market_prices WHERE commodity_id=%(c)s AND market_id=%(m)s "
                           "AND arrival_date BETWEEN %(lo)s AND %(hi)s ORDER BY arrival_date",
                           "SELECT arrival_date, modal_price FROM market_prices WHERE commodity_id=%(c)s AND market_id=%(m)s "
                           "AND arrival_date BETWEEN %(lo)s AND %(hi)s ORDER BY arrival_date"),
    "top_markets_window_rank": (
        "SELECT market_id, a, DENSE_RANK() OVER (ORDER BY a DESC) r FROM (SELECT market_id, AVG(modal_price) a "
        "FROM market_prices WHERE commodity_id=%(c)s GROUP BY market_id) t ORDER BY r LIMIT 20",
        "SELECT market_id, a, dense_rank() OVER (ORDER BY a DESC) r FROM (SELECT market_id, avg(modal_price) a "
        "FROM market_prices WHERE commodity_id=%(c)s GROUP BY market_id) t ORDER BY r LIMIT 20"),
    "state_join_aggregate": (
        "SELECT d.state_id, AVG(p.modal_price) FROM market_prices p JOIN markets m ON m.market_id=p.market_id "
        "JOIN districts d ON d.district_id=m.district_id WHERE p.commodity_id=%(c)s GROUP BY d.state_id",
        "SELECT di.state_id, avg(p.modal_price) FROM market_prices p JOIN markets m USING (market_id) "
        "JOIN districts di USING (district_id) WHERE p.commodity_id=%(c)s GROUP BY di.state_id"),
    "commodity_text_search": (
        "SELECT commodity_id, name FROM commodities WHERE MATCH(name) AGAINST (%(q)s IN BOOLEAN MODE)",
        "SELECT commodity_id, name FROM commodities WHERE upper(name) LIKE '%%' || upper(%(q_plain)s) || '%%' OR upper(name) %% upper(%(q_plain)s)"),
}


def main() -> None:
    rows, desc = subset()
    if not rows:
        raise SystemExit("no data in PostgreSQL — ingest first")
    my = pymysql.connect(host=os.environ.get("MYSQL_HOST", "127.0.0.1"), user="pdd", password=os.environ.get("MYSQL_PASSWORD", "pdd"),
                         autocommit=True, client_flag=pymysql.constants.CLIENT.MULTI_STATEMENTS)
    cur = my.cursor()
    cur.execute((HERE / "schema.sql").read_text())
    while cur.nextset():
        pass
    cur.execute("USE pdd")
    for t in ("market_prices", "markets", "districts", "states", "commodities"):
        cur.execute(f"DELETE FROM {t}")

    def load() -> int:
        dims = {"states": {(r["state_id"], r["state"]) for r in rows},
                "districts": {(r["district_id"], r["state_id"], r["district"]) for r in rows},
                "markets": {(r["market_id"], r["district_id"], r["market"]) for r in rows},
                "commodities": {(r["commodity_id"], r["commodity"]) for r in rows}}
        cur.executemany("INSERT INTO states VALUES (%s,%s)", list(dims["states"]))
        cur.executemany("INSERT INTO districts VALUES (%s,%s,%s)", list(dims["districts"]))
        cur.executemany("INSERT INTO markets VALUES (%s,%s,%s)", list(dims["markets"]))
        cur.executemany("INSERT INTO commodities VALUES (%s,%s)", list(dims["commodities"]))
        batch = [(r["price_id"], r["arrival_date"], r["market_id"], r["commodity_id"], r["variety"], r["grade"],
                  r["min_price"], r["max_price"], r["modal_price"], json.dumps(r["quality_flags"]), r["dataset_version_id"])
                 for r in rows]
        for i in range(0, len(batch), 5000):
            cur.executemany("INSERT INTO market_prices VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", batch[i:i + 5000])
        return len(batch)

    results = {"load": timed_write(load)}
    cur.execute("ANALYZE TABLE market_prices, markets, districts")
    cur.fetchall()
    top = max(({r["commodity_id"] for r in rows}), key=lambda c: sum(1 for r in rows if r["commodity_id"] == c))
    market = max(({r["market_id"] for r in rows if r["commodity_id"] == top}),
                 key=lambda m: sum(1 for r in rows if r["market_id"] == m))
    name = next(r["commodity"] for r in rows if r["commodity_id"] == top)
    params = {"c": top, "m": market, "lo": desc["date_range"][0], "hi": desc["date_range"][1],
              "q": name.split()[0] + "*", "q_plain": name.split()[0]}
    pg = connect(autocommit=True)
    for qname, (my_sql, pg_sql) in QUERIES.items():
        def run_my(sql=my_sql):
            cur.execute(sql, params)
            return cur.fetchall()
        def run_pg(sql=pg_sql):
            return pg.execute(sql, params).fetchall()
        cur.execute("EXPLAIN ANALYZE " + my_sql, params)
        my_plan = "\n".join(r[0] for r in cur.fetchall())
        pg_plan = "\n".join(list(r.values())[0] for r in pg.execute("EXPLAIN ANALYZE " + pg_sql, params).fetchall())
        results[qname] = {"mysql": timed(run_my), "postgresql_full_table": timed(run_pg),
                          "mysql_plan": my_plan, "postgresql_plan": pg_plan}
    cur.execute("SELECT VERSION()")
    version = cur.fetchone()[0]
    cur.execute("SELECT data_length, index_length FROM information_schema.tables WHERE table_schema='pdd' AND table_name='market_prices'")
    results["storage_bytes"] = dict(zip(("data", "index"), cur.fetchone(), strict=True))
    report("mysql", version, desc, results, [
        "PostgreSQL timings run on the full production tables (partitioned, with summaries); MySQL holds only the subset.",
        "Compare plans, not just milliseconds: clustered primary key (InnoDB) vs heap + covering index (PostgreSQL).",
    ], Path("benchmarks/results"))


if __name__ == "__main__":
    main()
