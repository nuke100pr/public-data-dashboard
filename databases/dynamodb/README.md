# Amazon DynamoDB — key-value / access-pattern modelling

Single-table design built from the access patterns first (see the docstring of `run_lab.py`):

| Item | PK | SK | GSI1PK / GSI1SK | GSI2PK / GSI2SK |
|---|---|---|---|---|
| Daily price | `MKT#<m>#COM#<c>` | `D#<date>#V#<variety>#G#<grade>` | `COM#<c>#D#<date>` / `MKT#<m>#V#…` | — |
| Latest price | `MKT#<m>#COM#<c>` | `LATEST` | — | `COM#<c>#ST#<state>` / `MKT#<m>` (sparse index) |

- **Partition key** spreads load by market+commodity (high cardinality → no hot partition); **sort key** gives
  ordered date ranges (`between`) and `Limit=1` latest reads.
- **GSI1** inverts the access path (all markets on a date). **GSI2** is *sparse*: only `LATEST` items carry its keys,
  so it stays small.
- **Capacity:** reads cost 1 RCU per 4 KB (half for eventually consistent); each write costs 1 WCU per 1 KB
  per index it touches — the script prints these numbers for the real item sizes.
- **Anti-pattern shown:** an aggregate the keys were not designed for needs a `Scan` of the whole table.

Run locally: `docker compose --profile dynamodb up -d dynamodb && python databases/dynamodb/run_lab.py`.
Against AWS: set `DYNAMODB_ENDPOINT=` (empty) and credentials; the table is on-demand — delete it afterwards.

**Why not in production:** PostgreSQL already serves AP1–AP4 with indexes *and* answers ad-hoc analytical
questions; DynamoDB would add a second source of truth for no product need.

**Verification status:** not yet run against DynamoDB Local or AWS.
