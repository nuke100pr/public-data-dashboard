# MongoDB — document model experiment

| Collection | Content | Why a document |
|---|---|---|
| `source_records` | Every raw source record as received + lineage (`raw_file_id`, `row`, request) | Shape differs between sources and over time; no migration needed to keep it |
| `dataset_metadata` | Dataset + recent versions + quality reports embedded | Read together, always; nested by nature |
| `price_docs` | Bucket pattern: one doc per market × commodity × month with a `prices` array | Shows time-series modelling in a document store |

Indexes: compound `(record.commodity, record.arrival_date)`, unique `(raw_file_id, row)` (idempotent re-load),
`(commodity_id, market_id, month)`. Aggregation pipelines: `$match → $unwind → $group → $sort`, plus a
`$objectToArray` pipeline that lists the field spellings seen in raw data (schema-drift detection).

**When documents are preferable to relational storage:** variable or evolving structure, data read and written
as one aggregate, no cross-entity constraints. **When not:** many-to-many relations, joins, uniqueness across
collections, multi-entity transactions — the price facts, entities and users stay in PostgreSQL.

Run: `docker compose --profile mongodb up -d mongodb && pip install pymongo && python databases/mongodb/run_lab.py`

**Verification status:** not yet run against a live MongoDB server.
