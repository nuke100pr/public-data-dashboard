"""Cassandra experiment: partition-key design, clustering order, denormalised tables per query.

    docker compose --profile cassandra up -d cassandra     # wait ~60 s for it to start
    pip install cassandra-driver
    python databases/cassandra/run_lab.py
"""
from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path

from cassandra import ConsistencyLevel
from cassandra.cluster import Cluster
from cassandra.concurrent import execute_concurrent_with_args
from cassandra.query import SimpleStatement
from pdd_bench.lab import report, subset, timed, timed_write

HERE = Path(__file__).parent


def dec(v):
    return None if v is None else Decimal(str(v))


def main() -> None:
    cluster = Cluster([os.environ.get("CASSANDRA_HOST", "127.0.0.1")])
    s = cluster.connect()
    for stmt in (HERE / "schema.cql").read_text().split(";"):
        body = "\n".join(line for line in stmt.splitlines() if not line.strip().startswith("--")).strip()
        if body:
            s.execute(body)
    for t in ("prices_by_market", "prices_by_state_day", "latest_by_commodity"):
        s.execute(f"TRUNCATE pdd.{t}")
    rows, desc = subset()
    ins1 = s.prepare("INSERT INTO pdd.prices_by_market (commodity_id, market_id, year, arrival_date, variety, grade, "
                     "min_price, max_price, modal_price) VALUES (?,?,?,?,?,?,?,?,?)")
    ins2 = s.prepare("INSERT INTO pdd.prices_by_state_day (commodity_id, state_id, arrival_date, market_id, market, variety, "
                     "grade, modal_price) VALUES (?,?,?,?,?,?,?,?)")
    ins3 = s.prepare("INSERT INTO pdd.latest_by_commodity (commodity_id, market_id, market, state_id, last_reported_date, "
                     "modal_price) VALUES (?,?,?,?,?,?) USING TIMESTAMP ?")
    # Unset (not null) for missing values: writing null creates a tombstone; leaving it unset writes nothing.
    from cassandra.query import UNSET_VALUE as U

    def load() -> int:
        a = [(r["commodity_id"], r["market_id"], r["arrival_date"].year, r["arrival_date"], r["variety"], r["grade"],
              dec(r["min_price"]) or U, dec(r["max_price"]) or U, dec(r["modal_price"]) or U) for r in rows]
        b = [(r["commodity_id"], r["state_id"], r["arrival_date"], r["market_id"], r["market"], r["variety"], r["grade"],
              dec(r["modal_price"]) or U) for r in rows]
        # write timestamp = arrival date in microseconds, so an older report can never overwrite a newer one
        c = [(r["commodity_id"], r["market_id"], r["market"], r["state_id"], r["arrival_date"], dec(r["modal_price"]) or U,
              int(r["arrival_date"].toordinal()) * 86_400_000_000) for r in rows]
        for stmt, args in ((ins1, a), (ins2, b), (ins3, c)):
            execute_concurrent_with_args(s, stmt, args, concurrency=64, raise_on_first_error=True)
        return len(a) + len(b) + len(c)

    results = {"load_three_denormalised_tables": timed_write(load)}
    top = max({(r["commodity_id"], r["market_id"]) for r in rows},
              key=lambda k: sum(1 for r in rows if (r["commodity_id"], r["market_id"]) == k))
    c, m = top
    sample = next(r for r in rows if (r["commodity_id"], r["market_id"]) == top)
    years = sorted({r["arrival_date"].year for r in rows})
    q1 = s.prepare("SELECT arrival_date, modal_price FROM pdd.prices_by_market WHERE commodity_id=? AND market_id=? AND year=? "
                   "AND arrival_date >= ? AND arrival_date <= ?")
    q2 = s.prepare("SELECT market, modal_price FROM pdd.prices_by_state_day WHERE commodity_id=? AND state_id=? AND arrival_date=?")
    q3 = s.prepare("SELECT market, last_reported_date, modal_price FROM pdd.latest_by_commodity WHERE commodity_id=?")
    from datetime import date
    lo, hi = date.fromisoformat(desc["date_range"][0]), date.fromisoformat(desc["date_range"][1])
    # Q1 across years = one query per partition (year), issued in parallel by the client.
    results["Q1_history_one_market"] = timed(lambda: [x for y in years for x in s.execute(q1, (c, m, y, lo, hi))])
    results["Q2_state_markets_on_date"] = timed(lambda: list(s.execute(q2, (c, sample["state_id"], sample["arrival_date"]))))
    results["Q3_latest_per_market"] = timed(lambda: list(s.execute(q3, (c,))))
    for cl in (ConsistencyLevel.ONE, ConsistencyLevel.QUORUM):
        st = SimpleStatement("SELECT count(*) FROM pdd.latest_by_commodity WHERE commodity_id=%s", consistency_level=cl)
        results[f"consistency_{ConsistencyLevel.value_to_name[cl]}"] = timed(lambda st=st: list(s.execute(st, (c,))), reps=10)
    try:
        s.execute("SELECT avg(modal_price) FROM pdd.prices_by_market WHERE year = 2024")
        results["unsupported_query"] = "unexpectedly allowed"
    except Exception as exc:  # noqa: BLE001
        results["unsupported_query"] = f"rejected as expected (needs partition key / ALLOW FILTERING): {type(exc).__name__}"
    version = list(s.execute("SELECT release_version FROM system.local"))[0][0]
    report("cassandra", version, desc, results, [
        "One table per query: data is written three times (denormalised) so every read hits one partition.",
        "Partition key includes year to bound partition size; clustering order DESC makes 'latest first' cheap.",
        "Missing prices are left unset (no tombstones, not zero).",
        "Single-node run: consistency levels show the API; real trade-offs need RF=3 and multiple nodes.",
    ], Path("benchmarks/results"))
    cluster.shutdown()


if __name__ == "__main__":
    main()
