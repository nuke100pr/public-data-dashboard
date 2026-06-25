"""Benchmark harness: runs W1–W5 on each available engine and records results WITH their context.

    python -m pdd_bench.run --engines postgresql,clickhouse,starrocks,trino --runs 7 --out benchmarks/results

Per (engine, workload): 1 cold run (first execution, reported separately) + N warm runs -> p50/p95/min,
row count, and a result checksum (row count + rounded sum of numeric columns) so engines can be checked
for returning the same answer. Concurrency (optional): the same query from C threads, queries/second.

Every output file records: hardware (CPU model, cores, RAM), OS, engine versions, snapshot MANIFEST
(row counts, synthetic or real), parameters, and timestamps. Results without that context are not valid.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from .workloads import WORKLOADS, pick_params


def hardware() -> dict:
    info = {"platform": platform.platform(), "python": platform.python_version(), "cpu_count": os.cpu_count()}
    try:
        cpuinfo = Path("/proc/cpuinfo").read_text()
        info["cpu_model"] = next(line.split(":", 1)[1].strip() for line in cpuinfo.splitlines() if "model name" in line)
        mem = Path("/proc/meminfo").read_text().splitlines()[0]
        info["memory_kb"] = int(mem.split()[1])
    except (OSError, StopIteration):
        pass
    return info


# --------------------------------------------------------------------------- engine connectors
def connector(engine: str) -> tuple[Callable[[str], list], str]:
    """Returns (execute(sql) -> rows, version string)."""
    if engine == "postgresql":
        from pdd_core.db import connect
        c = connect(autocommit=True)
        return (lambda sql: [tuple(r.values()) for r in c.execute(sql).fetchall()],
                c.execute("SHOW server_version").fetchone()["server_version"])
    if engine == "clickhouse":
        import clickhouse_connect
        c = clickhouse_connect.get_client(host=os.environ.get("CLICKHOUSE_HOST", "localhost"), username="pdd",
                                          password=os.environ.get("CLICKHOUSE_PASSWORD", "pdd"), database="pdd")
        return (lambda sql: c.query(sql).result_rows, c.server_version)
    if engine in {"starrocks", "mysql"}:
        import pymysql
        port = 9030 if engine == "starrocks" else 3306
        c = pymysql.connect(host="localhost", port=int(os.environ.get(f"{engine.upper()}_PORT", port)),
                            user=os.environ.get(f"{engine.upper()}_USER", "root" if engine == "starrocks" else "pdd"),
                            password=os.environ.get(f"{engine.upper()}_PASSWORD", "" if engine == "starrocks" else "pdd"),
                            database="pdd", autocommit=True)
        def run(sql: str) -> list:
            with c.cursor() as cur:
                cur.execute(sql)
                return list(cur.fetchall())
        return run, run("SELECT VERSION()")[0][0]
    if engine == "trino":
        import trino
        c = trino.dbapi.connect(host="localhost", port=int(os.environ.get("TRINO_PORT", 8088)), user="bench")
        def run(sql: str) -> list:
            cur = c.cursor()
            cur.execute(sql)
            return cur.fetchall()
        return run, run("SELECT version()")[0][0]
    raise ValueError(engine)


def checksum(rows: list) -> dict:
    total = 0.0
    for r in rows:
        for v in r:
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                total += float(v)
            elif v is not None and hasattr(v, "__float__"):
                total += float(v)
    return {"rows": len(rows), "numeric_sum": round(total, 1)}


def bench_one(execute: Callable[[str], list], sql: str, runs: int, concurrency: int) -> dict:
    t = time.perf_counter()
    rows = execute(sql)
    cold = (time.perf_counter() - t) * 1000
    warm = []
    for _ in range(runs):
        t = time.perf_counter()
        execute(sql)
        warm.append((time.perf_counter() - t) * 1000)
    warm.sort()
    out = {"cold_ms": round(cold, 2), "warm_p50_ms": round(statistics.median(warm), 2),
           "warm_p95_ms": round(warm[max(0, int(len(warm) * 0.95) - 1)], 2), "warm_min_ms": round(warm[0], 2),
           "runs": runs, "result": checksum(rows)}
    if concurrency > 1:
        done = []
        def worker():
            t0 = time.perf_counter()
            execute(sql)
            done.append(time.perf_counter() - t0)
        threads = [threading.Thread(target=worker) for _ in range(concurrency)]
        t = time.perf_counter()
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        wall = time.perf_counter() - t
        out["concurrency"] = {"threads": concurrency, "queries_per_second": round(concurrency / wall, 2),
                              "note": "single shared connection per engine; driver may serialise requests"}
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engines", default="postgresql")
    ap.add_argument("--runs", type=int, default=7)
    ap.add_argument("--concurrency", type=int, default=0)
    ap.add_argument("--snapshot", type=Path, help="snapshot dir (for MANIFEST.json context)")
    ap.add_argument("--out", type=Path, default=Path("benchmarks/results"))
    a = ap.parse_args()
    from pdd_core.db import connect
    pg = connect(autocommit=True)
    params = pick_params(pg)
    pg.close()
    report = {"started_at": datetime.now(UTC).isoformat(), "hardware": hardware(), "params": params,
              "snapshot": json.loads((a.snapshot / "MANIFEST.json").read_text()) if a.snapshot else None,
              "engines": {}}
    for engine in a.engines.split(","):
        try:
            execute, version = connector(engine)
        except Exception as exc:  # noqa: BLE001 — an unavailable engine is reported, not fatal
            report["engines"][engine] = {"error": f"unavailable: {exc}"}
            continue
        report["engines"][engine] = {"version": version, "workloads": {}}
        for name, per_engine in WORKLOADS.items():
            if engine not in per_engine:
                continue
            sql = per_engine[engine].format(**params)
            try:
                report["engines"][engine]["workloads"][name] = bench_one(execute, sql, a.runs, a.concurrency)
            except Exception as exc:  # noqa: BLE001
                report["engines"][engine]["workloads"][name] = {"error": str(exc)[:300]}
    report["finished_at"] = datetime.now(UTC).isoformat()
    a.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    (a.out / f"analytical-{stamp}.json").write_text(json.dumps(report, indent=2, default=str))
    (a.out / f"analytical-{stamp}.md").write_text(to_markdown(report))
    print(to_markdown(report))


def to_markdown(r: dict) -> str:
    snap = r.get("snapshot") or {}
    lines = [f"# Analytical benchmark {r['started_at']}", "",
             f"- Hardware: {r['hardware'].get('cpu_model', '?')}, {r['hardware'].get('cpu_count')} cores, "
             f"{round(r['hardware'].get('memory_kb', 0) / 1048576, 1)} GiB RAM, {r['hardware']['platform']}",
             f"- Data: {snap.get('fact_rows', '?')} fact rows; "
             f"{'SYNTHETIC scale-up x' + str(snap.get('synthetic_scale')) if snap.get('is_synthetic') else 'real clean data'}",
             f"- Parameters: {r['params']}", "",
             "| Engine | Workload | Cold ms | Warm p50 ms | Warm p95 ms | Rows | Checksum |", "|---|---|---|---|---|---|---|"]
    for e, d in r["engines"].items():
        if "error" in d:
            lines.append(f"| {e} | — | {d['error']} | | | | |")
            continue
        for w, x in d["workloads"].items():
            if "error" in x:
                lines.append(f"| {e} {d['version']} | {w} | error: {x['error'][:80]} | | | | |")
            else:
                lines.append(f"| {e} {d['version']} | {w} | {x['cold_ms']} | {x['warm_p50_ms']} | {x['warm_p95_ms']} | "
                             f"{x['result']['rows']} | {x['result']['numeric_sum']} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
