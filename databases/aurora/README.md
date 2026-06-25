# Amazon Aurora PostgreSQL — deployment & compatibility experiment

The public app does **not** need Aurora; it runs on any PostgreSQL 16. This module measures what Aurora changes.

| Aspect | How it is measured |
|---|---|
| Compatibility | `pdd migrate` + the full test suite against Aurora (`TEST_DATABASE_URL=…`) |
| Connection behaviour | `connection_probe.py`: connect time with TLS, query round-trip, reader endpoint |
| Failover | `aurora_experiment.sh failover` while the probe runs → measured unavailability window |
| Query performance | `pdd_bench.run` W1–W5 on Aurora vs the reference single instance (same data) |
| Scaling | Serverless v2 min/max ACU; reader replica lag (`aurora_replica_status()`) |
| Cost | ACU-hours + storage + I/O from Cost Explorer for the experiment window (tagged `project=public-data-dashboard`) |

Architecture difference to explain: Aurora separates compute from a distributed, 6-way replicated storage
layer; replicas read the same storage (low replica lag, fast failover), and storage grows automatically.
Single-instance PostgreSQL (or RDS) is simpler and usually cheaper at this project's size.

**Cost safety:** Serverless v2 with 0.5–2 ACU, 1-day backups, tags on every resource, and an explicit
`destroy` step. Do not leave it running.

**Verification status:** scripts not yet run against AWS (incurs cost — run deliberately).
