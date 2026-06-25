# Apache Cassandra — distributed wide-column time series

**Design rule:** start from the queries, then build one table per query (data is duplicated on purpose).

| Query | Table | Partition key | Clustering |
|---|---|---|---|
| Q1 history of a market+commodity | `prices_by_market` | `(commodity_id, market_id, year)` | `arrival_date DESC, variety, grade` |
| Q2 all markets in a state on a date | `prices_by_state_day` | `(commodity_id, state_id, arrival_date)` | `market_id, variety, grade` |
| Q3 latest price per market | `latest_by_commodity` | `(commodity_id)` | `market_id` |

How Cassandra distributes data: the partition key is hashed (Murmur3) onto a token ring; each node owns token
ranges and replicas live on the next RF nodes. Writes go to a commit log + memtable and are flushed to immutable
SSTables, merged by compaction — that is why writes are cheap and why deletes/nulls create **tombstones**
(the loader leaves missing prices *unset* instead). Consistency is tunable per query (`ONE`, `QUORUM`, …).

**Compared with PostgreSQL:** linear write scaling and multi-datacentre availability; but no joins, no ad-hoc
aggregates outside the partition key (the script shows such a query being rejected), and every new question
needs a new table. For this dataset's size and query variety, PostgreSQL is the better fit — Cassandra suits
very high write volumes of time series with known read paths.

Run: `docker compose --profile cassandra up -d cassandra && pip install cassandra-driver && python databases/cassandra/run_lab.py`

**Verification status:** not yet run against a live Cassandra node.
