"""PostgreSQL query-optimisation experiment (Feature 15): before/after plans and timings.

    python -m pdd_bench.pg_explain --out benchmarks/results

Each experiment changes ONE thing inside a transaction that is rolled back, so the database is untouched:

  E1 index      history query with vs without ix_market_prices_commodity_market_date (index-only scan)
  E2 pruning    date-bounded query with partition pruning on vs off
  E3 mv         monthly state averages: materialised view vs live aggregation over the fact table
  E4 summary    weekly market series: summary MV vs aggregating raw facts
  E5 join       region comparison join with hash vs nested-loop join (planner choice explained)

Output: EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) for each variant + execution time (median of N) + the
hardware and table sizes, written to <out>/pg-explain-<timestamp>.json/.md.
"""
from __future__ import annotations

import argparse
import json
import statistics
from datetime import UTC, datetime
from pathlib import Path

from pdd_core.db import connect

from .run import hardware
from .workloads import pick_params


def _explain(conn, sql: str, setup: list[str], reps: int) -> dict:
    times, plan = [], None
    for i in range(reps + 1):
        with conn.transaction():
            for s in setup:
                conn.execute(s)
            row = conn.execute(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {sql}").fetchone()
            p = list(row.values())[0][0]
            if i == 0:
                plan = p          # first run: plan kept; timing discarded as cache warm-up
            else:
                times.append(p["Execution Time"])
            raise_rollback(conn)
    top = plan["Plan"]
    return {"median_execution_ms": round(statistics.median(times), 3), "runs": reps,
            "top_node": top["Node Type"], "plan_rows": top.get("Plan Rows"), "actual_rows": top.get("Actual Rows"),
            "shared_hit_blocks": top.get("Shared Hit Blocks"), "shared_read_blocks": top.get("Shared Read Blocks"),
            "nodes": _nodes(top), "plan": plan}


def raise_rollback(conn) -> None:
    """Roll back the current transaction block (psycopg: raising psycopg.Rollback exits the block cleanly)."""
    import psycopg
    raise psycopg.Rollback()


def _nodes(node: dict, depth: int = 0) -> list[str]:
    label = node["Node Type"] + (f" on {node['Relation Name']}" if "Relation Name" in node else "") + \
        (f" using {node['Index Name']}" if "Index Name" in node else "")
    out = ["  " * depth + label]
    for child in node.get("Plans", []):
        out += _nodes(child, depth + 1)
    return out


def experiments(p: dict) -> list[dict]:
    hist = (f"SELECT arrival_date, modal_price FROM market_prices WHERE commodity_id = {p['commodity_id']} "
            f"AND market_id = {p['market_id']} AND arrival_date BETWEEN '{p['date_from']}' AND '{p['date_to']}'")
    bounded = (f"SELECT count(*), avg(modal_price) FROM market_prices WHERE arrival_date BETWEEN "
               f"'{p['date_to']}'::date - 30 AND '{p['date_to']}'")
    live_state = (f"SELECT di.state_id, date_trunc('month', mp.arrival_date), avg(mp.modal_price) FROM market_prices mp "
                  f"JOIN markets m USING (market_id) JOIN districts di USING (district_id) "
                  f"WHERE mp.commodity_id = {p['commodity_id']} GROUP BY 1, 2")
    mv_state = f"SELECT state_id, month_start, mean_of_market_means FROM mv_state_monthly_prices WHERE commodity_id = {p['commodity_id']}"
    weekly_raw = (f"SELECT date_trunc('week', arrival_date), avg(modal_price) FROM market_prices "
                  f"WHERE commodity_id = {p['commodity_id']} AND market_id = {p['market_id']} GROUP BY 1")
    weekly_mv = (f"SELECT week_start, avg_modal_price FROM mv_weekly_market_prices "
                 f"WHERE commodity_id = {p['commodity_id']} AND market_id = {p['market_id']}")
    join = (f"SELECT s.name, avg(d.avg_modal_price) FROM daily_price_summaries d JOIN markets m USING (market_id) "
            f"JOIN districts di USING (district_id) JOIN states s USING (state_id) "
            f"WHERE d.commodity_id = {p['commodity_id']} GROUP BY s.name")
    return [
        {"id": "E1_index", "question": "Does the covering index serve the history query?",
         "variants": {"with_index": (hist, []),
                      "without_index": (hist, ["DROP INDEX pdd.ix_market_prices_commodity_market_date"])}},
        {"id": "E2_partition_pruning", "question": "How much does partition pruning save on a 30-day query?",
         "variants": {"pruning_on": (bounded, []), "pruning_off": (bounded, ["SET LOCAL enable_partition_pruning = off"])}},
        {"id": "E3_materialised_view", "question": "MV vs live aggregation for state monthly averages",
         "variants": {"materialised_view": (mv_state, []), "live_aggregation": (live_state, [])}},
        {"id": "E4_summary_table", "question": "Weekly series: summary MV vs raw facts",
         "variants": {"weekly_mv": (weekly_mv, []), "raw_facts": (weekly_raw, [])}},
        {"id": "E5_join_strategy", "question": "Planner's join choice vs forced nested loop",
         "variants": {"planner_choice": (join, []),
                      "forced_nested_loop": (join, ["SET LOCAL enable_hashjoin = off", "SET LOCAL enable_mergejoin = off"])}},
    ]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--out", type=Path, default=Path("benchmarks/results"))
    a = ap.parse_args()
    conn = connect(autocommit=True)
    p = pick_params(conn)
    sizes = conn.execute("""SELECT relname, n_live_tup, pg_total_relation_size(relid) AS bytes FROM pg_stat_user_tables
                            WHERE schemaname = 'pdd' ORDER BY bytes DESC LIMIT 12""").fetchall()
    report = {"started_at": datetime.now(UTC).isoformat(), "hardware": hardware(),
              "server_version": conn.execute("SHOW server_version").fetchone()["server_version"],
              "params": p, "table_sizes": sizes, "experiments": []}
    for e in experiments(p):
        res = {"id": e["id"], "question": e["question"], "variants": {}}
        for name, (sql, setup) in e["variants"].items():
            res["variants"][name] = {"sql": sql, "setup": setup, **_explain(conn, sql, setup, a.reps)}
        report["experiments"].append(res)
    conn.close()
    a.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    (a.out / f"pg-explain-{stamp}.json").write_text(json.dumps(report, indent=2, default=str))
    md = [f"# PostgreSQL optimisation experiment {report['started_at']}", "",
          f"PostgreSQL {report['server_version']} · {report['hardware'].get('cpu_model', '?')} · "
          f"{report['hardware'].get('cpu_count')} cores · params {p}", "",
          "| Experiment | Variant | Median ms | Plan (top nodes) |", "|---|---|---|---|"]
    for e in report["experiments"]:
        for v, r in e["variants"].items():
            md.append(f"| {e['id']} | {v} | {r['median_execution_ms']} | {' → '.join(n.strip() for n in r['nodes'][:4])} |")
    md += ["", "Table sizes:", ""] + [f"- {s['relname']}: {s['n_live_tup']} rows, {s['bytes']} bytes" for s in sizes]
    (a.out / f"pg-explain-{stamp}.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
