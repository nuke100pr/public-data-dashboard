"""Search comparison: PostgreSQL pg_trgm vs OpenSearch vs Elasticsearch.

Measures latency (p50/p95 over N repetitions) and relevance (top-1 hit rate) for a query set of
prefixes, misspellings and alternative names that YOU define from real user searches in
queries.json: [{"q": "tamatar", "expected": "Tomato"}, ...].

    python databases/search/compare_search.py --queries databases/search/queries.json \
        --opensearch http://localhost:9200 --elasticsearch http://localhost:9201
"""
from __future__ import annotations

import argparse
import json
import platform
import statistics
import time

import httpx
from pdd_core.db import connect

PG_SQL = (open(__import__("pathlib").Path(__file__).parents[2] / "backend/pdd_api/queries/commodity_search.sql").read())


def pg_search(conn, q):
    return [r["name"] for r in conn.execute(PG_SQL.replace(":q", "%(q)s"), {"q": q}).fetchall()][:10]


def engine_search(url, q):
    body = {"size": 10, "query": {"bool": {"should": [
        {"match_phrase_prefix": {"name": {"query": q, "boost": 3}}},
        {"match": {"aliases": {"query": q, "fuzziness": "AUTO", "boost": 2}}},
        {"match": {"name": {"query": q, "fuzziness": "AUTO"}}}], "minimum_should_match": 1}}}
    r = httpx.post(f"{url}/pdd-commodities/_search", json=body, timeout=5)
    r.raise_for_status()
    return [h["_source"]["name"] for h in r.json()["hits"]["hits"]]


def measure(fn, queries, reps):
    lat, hits = [], 0
    for item in queries:
        res = None
        for _ in range(reps):
            t = time.perf_counter()
            res = fn(item["q"])
            lat.append((time.perf_counter() - t) * 1000)
        hits += int(bool(res) and res[0] == item["expected"])
    lat.sort()
    return {"p50_ms": round(statistics.median(lat), 2), "p95_ms": round(lat[int(len(lat) * 0.95) - 1], 2),
            "top1_accuracy": round(hits / len(queries), 3), "queries": len(queries), "repetitions": reps}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--queries", required=True)
    ap.add_argument("--opensearch")
    ap.add_argument("--elasticsearch")
    ap.add_argument("--reps", type=int, default=20)
    a = ap.parse_args()
    queries = json.load(open(a.queries))
    conn = connect(autocommit=True)
    out = {"host": platform.platform(), "python": platform.python_version(), "results": {}}
    out["results"]["postgresql_pg_trgm"] = measure(lambda q: pg_search(conn, q), queries, a.reps)
    if a.opensearch:
        out["results"]["opensearch"] = measure(lambda q: engine_search(a.opensearch, q), queries, a.reps)
    if a.elasticsearch:
        out["results"]["elasticsearch"] = measure(lambda q: engine_search(a.elasticsearch, q), queries, a.reps)
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
