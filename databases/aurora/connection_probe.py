"""Connection behaviour probe (works against any PostgreSQL URL: local, RDS, Aurora writer or reader).

Measures: TCP+TLS+auth connect time (new connection per attempt), simple query round-trip on a held
connection, and — run during a failover — the length of the unavailability window (seconds between the
first failed and the next successful query).

    DATABASE_URL=postgresql://... python databases/aurora/connection_probe.py --seconds 120
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import time

import psycopg


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=int, default=30)
    a = ap.parse_args()
    url = os.environ["DATABASE_URL"]
    connects, rtts, outage, first_fail, events = [], [], [], None, []
    end = time.time() + a.seconds
    held = None
    while time.time() < end:
        t = time.perf_counter()
        try:
            with psycopg.connect(url, connect_timeout=5) as c:
                c.execute("SELECT 1")
            connects.append((time.perf_counter() - t) * 1000)
            if held is None or held.closed:
                held = psycopg.connect(url, connect_timeout=5)
            t = time.perf_counter()
            role = held.execute("SELECT pg_is_in_recovery()").fetchone()[0]
            rtts.append((time.perf_counter() - t) * 1000)
            if first_fail is not None:
                outage.append(time.time() - first_fail)
                events.append({"recovered_after_s": round(time.time() - first_fail, 2), "now_reader": role})
                first_fail = None
        except psycopg.Error as exc:
            if first_fail is None:
                first_fail = time.time()
                events.append({"failure": type(exc).__name__})
            held = None
        time.sleep(0.5)
    print(json.dumps({
        "connect_ms_p50": round(statistics.median(connects), 1) if connects else None,
        "query_rtt_ms_p50": round(statistics.median(rtts), 2) if rtts else None,
        "outages_s": [round(x, 2) for x in outage], "events": events, "samples": len(connects)}, indent=2))


if __name__ == "__main__":
    main()
