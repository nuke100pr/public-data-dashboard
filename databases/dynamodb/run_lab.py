"""DynamoDB experiment: access-pattern-first single-table design (DynamoDB Local by default).

Access patterns (decided BEFORE the keys):
  AP1  price history for a market+commodity in a date range      -> Query PK=MKT#<m>#COM#<c>, SK between D#<from>..D#<to>
  AP2  latest reported price for a market+commodity              -> Query same PK, ScanIndexForward=false, Limit=1
  AP3  all markets' prices for a commodity on one date           -> GSI1: PK=COM#<c>#D#<date>, SK=MKT#<m>
  AP4  markets in a state reporting a commodity (latest only)    -> GSI2 on LATEST items: PK=COM#<c>#ST#<s>, SK=MKT#<m>

    docker compose --profile dynamodb up -d dynamodb      # local endpoint http://localhost:8001
    python databases/dynamodb/run_lab.py
"""
from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path

import boto3
from boto3.dynamodb.conditions import Key
from pdd_bench.lab import report, subset, timed, timed_write

TABLE = "pdd_prices"


def dec(v):
    return None if v is None else Decimal(str(v))


def main() -> None:
    endpoint = os.environ.get("DYNAMODB_ENDPOINT", "http://localhost:8001")
    ddb = boto3.resource("dynamodb", endpoint_url=endpoint or None, region_name="ap-south-1",
                         aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID", "local"),
                         aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY", "local"))
    if TABLE in [t.name for t in ddb.tables.all()]:
        ddb.Table(TABLE).delete()
        ddb.Table(TABLE).wait_until_not_exists()
    table = ddb.create_table(
        TableName=TABLE, BillingMode="PAY_PER_REQUEST",
        KeySchema=[{"AttributeName": "PK", "KeyType": "HASH"}, {"AttributeName": "SK", "KeyType": "RANGE"}],
        AttributeDefinitions=[{"AttributeName": n, "AttributeType": "S"} for n in ("PK", "SK", "GSI1PK", "GSI1SK", "GSI2PK", "GSI2SK")],
        GlobalSecondaryIndexes=[
            {"IndexName": "GSI1", "KeySchema": [{"AttributeName": "GSI1PK", "KeyType": "HASH"}, {"AttributeName": "GSI1SK", "KeyType": "RANGE"}],
             "Projection": {"ProjectionType": "INCLUDE", "NonKeyAttributes": ["market", "modal", "min", "max"]}},
            {"IndexName": "GSI2", "KeySchema": [{"AttributeName": "GSI2PK", "KeyType": "HASH"}, {"AttributeName": "GSI2SK", "KeyType": "RANGE"}],
             "Projection": {"ProjectionType": "ALL"}},   # sparse: only LATEST items carry GSI2 keys
        ])
    table.wait_until_exists()
    rows, desc = subset()
    latest: dict = {}

    def load() -> int:
        with table.batch_writer(overwrite_by_pkeys=["PK", "SK"]) as w:
            for r in rows:
                d = r["arrival_date"].isoformat()
                item = {"PK": f"MKT#{r['market_id']}#COM#{r['commodity_id']}", "SK": f"D#{d}#V#{r['variety']}#G#{r['grade']}",
                        "GSI1PK": f"COM#{r['commodity_id']}#D#{d}", "GSI1SK": f"MKT#{r['market_id']}#V#{r['variety']}",
                        "market": r["market"], "state": r["state"], "date": d,
                        "min": dec(r["min_price"]), "max": dec(r["max_price"]), "modal": dec(r["modal_price"])}
                w.put_item(Item={k: v for k, v in item.items() if v is not None})   # missing = attribute absent, never 0
                k = (r["market_id"], r["commodity_id"])
                if k not in latest or d >= latest[k]["date"]:
                    latest[k] = {**item, "state_id": r["state_id"]}
            for (m, c), it in latest.items():
                w.put_item(Item={**{k: v for k, v in it.items() if v is not None and k not in ("GSI1PK", "GSI1SK", "state_id")},
                                 "PK": f"MKT#{m}#COM#{c}", "SK": "LATEST",
                                 "GSI2PK": f"COM#{c}#ST#{it['state_id']}", "GSI2SK": f"MKT#{m}"})
        return len(rows) + len(latest)

    results = {"load": timed_write(load)}
    top = max(latest, key=lambda k: sum(1 for r in rows if (r["market_id"], r["commodity_id"]) == k))
    m, c = top
    state_id = latest[top]["state_id"]
    some_date = latest[top]["date"]
    pk = f"MKT#{m}#COM#{c}"

    def query_all(**kw):
        out, resp = [], table.query(**kw)
        out += resp["Items"]
        while "LastEvaluatedKey" in resp:
            resp = table.query(ExclusiveStartKey=resp["LastEvaluatedKey"], **kw)
            out += resp["Items"]
        return out

    results["AP1_history_range"] = timed(lambda: query_all(KeyConditionExpression=Key("PK").eq(pk) & Key("SK").between(f"D#{desc['date_range'][0]}", f"D#{desc['date_range'][1]}~")))
    results["AP2_latest"] = timed(lambda: table.query(KeyConditionExpression=Key("PK").eq(pk) & Key("SK").eq("LATEST"))["Items"])
    results["AP3_all_markets_on_date"] = timed(lambda: query_all(IndexName="GSI1", KeyConditionExpression=Key("GSI1PK").eq(f"COM#{c}#D#{some_date}")))
    results["AP4_markets_in_state"] = timed(lambda: query_all(IndexName="GSI2", KeyConditionExpression=Key("GSI2PK").eq(f"COM#{c}#ST#{state_id}")))
    # What a missing access pattern costs: "average modal price per state" needs a full Scan.
    results["anti_pattern_scan_for_aggregate"] = timed(lambda: table.scan(Select="COUNT")["Count"], reps=3)
    # Capacity reasoning (on-demand pricing aside): 1 RCU = one strongly consistent read of up to 4 KB/s.
    avg_item = 220   # bytes, approx from the attributes above
    results["capacity_notes"] = {
        "item_size_bytes_approx": avg_item,
        "AP1_rcu_per_year_of_daily_items_eventual": round(365 * avg_item / 4096 / 2, 1),
        "write_units_per_item": 1 + 1,   # base table + GSI1 (GSI2 only for LATEST items)
    }
    report("dynamodb", "dynamodb-local" if endpoint else "aws", desc, results, [
        "Keys were designed from access patterns AP1-AP4; anything else (ad-hoc aggregates) needs a Scan.",
        "Missing prices are absent attributes, never stored as 0.",
        "Not used in production: PostgreSQL already serves these patterns plus ad-hoc analytics.",
    ], Path("benchmarks/results"))


if __name__ == "__main__":
    main()
