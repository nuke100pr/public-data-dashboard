"""MongoDB experiment: semi-structured SOURCE records and dataset metadata as documents.

Why documents fit here: raw API pages vary by resource (field names like "Min_x0020_Price", optional fields,
nested API metadata). Storing each source record as received — plus its lineage — needs no schema migration
when a source changes shape. The cleaned, relational price facts stay in PostgreSQL.

    docker compose --profile mongodb up -d mongodb
    pip install pymongo
    python databases/mongodb/run_lab.py
"""
from __future__ import annotations

import gzip
import json
import os
from pathlib import Path

from pdd_bench.lab import report, subset, timed, timed_write
from pdd_core.db import connect
from pdd_core.storage import raw_store
from pymongo import ASCENDING, DESCENDING, MongoClient


def main() -> None:
    client = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
    db = client["pdd"]
    db.source_records.drop()
    db.dataset_metadata.drop()
    db.price_docs.drop()

    # 1) Source records exactly as received, with lineage (from the raw layer).
    pg = connect(autocommit=True)
    files = pg.execute("""SELECT r.raw_file_id, r.object_uri, r.file_format, r.request_params, r.retrieved_at, r.run_id
                          FROM raw_files r WHERE r.file_format = 'json' ORDER BY r.raw_file_id DESC LIMIT 200""").fetchall()
    store = raw_store()

    def load_sources() -> int:
        n = 0
        for f in files:
            payload = json.loads(gzip.decompress(store.get(store.key_from_uri(f["object_uri"]))))
            docs = [{"source": "ogd_india", "raw_file_id": f["raw_file_id"], "run_id": f["run_id"],
                     "retrieved_at": f["retrieved_at"], "request": f["request_params"], "row": i, "record": rec}
                    for i, rec in enumerate(payload.get("records", []), 1)]
            if docs:
                db.source_records.insert_many(docs)
                n += len(docs)
        return n
    results = {"load_source_records": timed_write(load_sources)}
    db.source_records.create_index([("record.commodity", ASCENDING), ("record.arrival_date", ASCENDING)])
    db.source_records.create_index([("raw_file_id", ASCENDING), ("row", ASCENDING)], unique=True)

    # 2) Dataset metadata: nested, evolving document (versions, quality reports) in ONE read.
    ds = pg.execute("SELECT * FROM datasets").fetchone()
    versions = pg.execute("SELECT * FROM dataset_versions ORDER BY dataset_version_id DESC LIMIT 20").fetchall()
    quality = pg.execute("SELECT * FROM data_quality_reports ORDER BY report_id DESC LIMIT 20").fetchall()
    # BSON has no date-only or Decimal type: round-trip through JSON (dates -> ISO strings) for this document.
    meta_doc = json.loads(json.dumps({**ds, "versions": versions, "quality_reports": quality}, default=str))
    db.dataset_metadata.insert_one(meta_doc)

    # 3) Price documents bucketed per market+commodity+month (the "bucket pattern" for time series).
    rows, desc = subset()
    buckets: dict = {}
    for r in rows:
        key = (r["market_id"], r["commodity_id"], r["arrival_date"].strftime("%Y-%m"))
        b = buckets.setdefault(key, {"market_id": r["market_id"], "market": r["market"], "state": r["state"],
                                     "commodity_id": r["commodity_id"], "commodity": r["commodity"], "month": key[2],
                                     "prices": []})
        b["prices"].append({"d": r["arrival_date"].isoformat(), "variety": r["variety"], "min": r["min_price"],
                            "max": r["max_price"], "modal": r["modal_price"]})
    results["load_price_buckets"] = timed_write(lambda: len(db.price_docs.insert_many(list(buckets.values())).inserted_ids))
    db.price_docs.create_index([("commodity_id", ASCENDING), ("market_id", ASCENDING), ("month", DESCENDING)])

    top_c = max({r["commodity_id"] for r in rows}, key=lambda c: sum(r["commodity_id"] == c for r in rows))
    commodity_name = next(r["commodity"] for r in rows if r["commodity_id"] == top_c)
    pipelines = {
        # Aggregation pipeline: average modal price per state per month (unwind the bucket array).
        "state_monthly_avg": [
            {"$match": {"commodity_id": top_c}},
            {"$unwind": "$prices"},
            {"$match": {"prices.modal": {"$ne": None}}},      # missing stays missing
            {"$group": {"_id": {"state": "$state", "month": "$month"}, "avg_modal": {"$avg": "$prices.modal"},
                        "n": {"$sum": 1}}},
            {"$sort": {"_id.state": 1, "_id.month": 1}}],
        # Source-record exploration: which raw field spellings appear (schema drift detection).
        "source_field_variants": [
            {"$limit": 5000}, {"$project": {"keys": {"$objectToArray": "$record"}}}, {"$unwind": "$keys"},
            {"$group": {"_id": "$keys.k", "count": {"$sum": 1}}}, {"$sort": {"count": -1}}],
        "raw_records_for_commodity": [
            {"$match": {"record.commodity": {"$regex": f"^{commodity_name}", "$options": "i"}}},
            {"$group": {"_id": "$record.market", "n": {"$sum": 1}}}, {"$sort": {"n": -1}}, {"$limit": 10}],
    }
    for name, pipe in pipelines.items():
        coll = db.source_records if name != "state_monthly_avg" else db.price_docs
        results[name] = timed(lambda p=pipe, c=coll: list(c.aggregate(p)))
        results[name]["explain_winning_plan"] = str(db.command("explain", {"aggregate": coll.name, "pipeline": pipe,
                                                                          "cursor": {}}, verbosity="queryPlanner"))[:1500]
    results["metadata_single_read"] = timed(lambda: [db.dataset_metadata.find_one({"code": ds["code"]})])
    stats = db.command("dbstats")
    results["storage_bytes"] = {"data": stats["dataSize"], "storage": stats["storageSize"], "indexes": stats["indexSize"]}
    report("mongodb", client.server_info()["version"], desc, results, [
        "Documents suit raw source records (shape varies by source) and nested metadata read as one unit.",
        "Relational price facts stay in PostgreSQL: joins, constraints and transactions across tables matter there.",
        "Bucket pattern: one document per market+commodity+month keeps time series reads to a few documents.",
    ], Path("benchmarks/results"))


if __name__ == "__main__":
    main()
