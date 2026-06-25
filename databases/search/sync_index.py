"""Synchronise PostgreSQL -> OpenSearch/Elasticsearch search indexes (blue/green, zero downtime).

    python databases/search/sync_index.py --url http://localhost:9200            # OpenSearch
    python databases/search/sync_index.py --url http://localhost:9201            # Elasticsearch (same API subset)

Builds a new timestamped index, bulk-loads it, then atomically moves the alias (pdd-commodities,
pdd-markets) to it and deletes the old index. PostgreSQL stays the source of truth; the index can be
rebuilt at any time. Run after each published dataset version (the worker can call it).
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import httpx
from pdd_core.db import connect

HERE = Path(__file__).parent


def _docs_commodities(conn):
    rows = conn.execute("""
        SELECT c.commodity_id, c.name, c.category, coalesce(cov.market_count, 0) AS market_count, cov.last_reported_date,
               coalesce(array_agg(DISTINCT a.normalised_name) FILTER (WHERE a.normalised_name IS NOT NULL), '{}') AS aliases,
               coalesce(array_agg(DISTINCT s.name) FILTER (WHERE s.name IS NOT NULL), '{}') AS states
        FROM commodities c
        LEFT JOIN mv_commodity_coverage cov USING (commodity_id)
        LEFT JOIN commodity_aliases a USING (commodity_id)
        LEFT JOIN mv_latest_prices l USING (commodity_id)
        LEFT JOIN states s ON s.state_id = l.state_id
        WHERE c.status <> 'merged'
        GROUP BY c.commodity_id, c.name, c.category, cov.market_count, cov.last_reported_date""").fetchall()
    for r in rows:
        yield r["commodity_id"], {**r, "aliases": [x.lower() for x in r["aliases"]]}


def _docs_markets(conn):
    rows = conn.execute("""
        SELECT m.market_id, m.name, di.name AS district, s.name AS state, s.state_id,
               coalesce(array_agg(DISTINCT l.commodity_id) FILTER (WHERE l.commodity_id IS NOT NULL), '{}') AS commodity_ids,
               max(l.last_reported_date) AS last_reported_date
        FROM markets m JOIN districts di USING (district_id) JOIN states s USING (state_id)
        LEFT JOIN mv_latest_prices l ON l.market_id = m.market_id
        WHERE m.status <> 'merged'
        GROUP BY m.market_id, m.name, di.name, s.name, s.state_id""").fetchall()
    for r in rows:
        yield r["market_id"], r


def rebuild(url: str, alias: str, mapping_file: str, docs) -> dict:
    http = httpx.Client(base_url=url.rstrip("/"), timeout=60)
    index = f"{alias}-{int(time.time())}"
    http.put(f"/{index}", json=json.loads((HERE / mapping_file).read_text())).raise_for_status()
    n, batch = 0, []
    def flush():
        if batch:
            body = "\n".join(batch) + "\n"
            r = http.post("/_bulk", content=body, headers={"Content-Type": "application/x-ndjson"})
            r.raise_for_status()
            if r.json().get("errors"):
                raise RuntimeError(f"bulk errors: {r.text[:500]}")
            batch.clear()
    for doc_id, doc in docs:
        batch += [json.dumps({"index": {"_index": index, "_id": doc_id}}), json.dumps(doc, default=str)]
        n += 1
        if len(batch) >= 2000:
            flush()
    flush()
    http.post(f"/{index}/_refresh").raise_for_status()
    old = http.get(f"/_alias/{alias}")
    actions = [{"add": {"index": index, "alias": alias}}]
    old_indexes = list(old.json().keys()) if old.status_code == 200 else []
    actions += [{"remove": {"index": o, "alias": alias}} for o in old_indexes]
    http.post("/_aliases", json={"actions": actions}).raise_for_status()
    for o in old_indexes:
        http.delete(f"/{o}")
    return {"alias": alias, "index": index, "documents": n}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:9200")
    a = ap.parse_args()
    conn = connect(autocommit=True)
    try:
        print(rebuild(a.url, "pdd-commodities", "commodities_index.json", _docs_commodities(conn)))
        print(rebuild(a.url, "pdd-markets", "markets_index.json", _docs_markets(conn)))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
