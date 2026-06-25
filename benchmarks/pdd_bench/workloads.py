"""Benchmark workloads W1–W5, written idiomatically per engine (same question, engine-native SQL).

Parameters are filled from real data by `pick_params` (the most-reported commodity, its most active market
and state, and the full date span), so every engine answers the same questions on the same snapshot.
Table names: PostgreSQL uses the production schema; other engines use the snapshot tables
`facts` (denormalised) + `dim_markets`, `dim_commodities`, `dim_states`.
"""
from __future__ import annotations

WORKLOADS: dict[str, dict[str, str]] = {
    # W1: monthly average modal price per state for one commodity, all years (scan + low-cardinality group by)
    "W1_state_monthly": {
        "postgresql": """SELECT di.state_id, date_trunc('month', mp.arrival_date) AS m, avg(mp.modal_price)
                         FROM market_prices mp JOIN markets mk USING (market_id) JOIN districts di USING (district_id)
                         WHERE mp.commodity_id = {commodity_id} GROUP BY 1, 2""",
        "clickhouse": """SELECT state_id, toStartOfMonth(arrival_date) AS m, avg(modal_price)
                         FROM facts WHERE commodity_id = {commodity_id} GROUP BY state_id, m""",
        "starrocks": """SELECT state_id, date_trunc('month', arrival_date) AS m, avg(modal_price)
                        FROM facts WHERE commodity_id = {commodity_id} GROUP BY 1, 2""",
        "trino": """SELECT state_id, date_trunc('month', arrival_date) AS m, avg(modal_price)
                    FROM hive.pdd.facts WHERE commodity_id = {commodity_id} GROUP BY 1, 2""",
        "mysql": """SELECT d.state_id, DATE_FORMAT(mp.arrival_date, '%Y-%m-01') AS m, AVG(mp.modal_price)
                    FROM market_prices mp JOIN markets mk ON mk.market_id = mp.market_id
                    JOIN districts d ON d.district_id = mk.district_id
                    WHERE mp.commodity_id = {commodity_id} GROUP BY d.state_id, m""",
    },
    # W2: top 20 markets by average modal price in a period (filter + group + sort)
    "W2_top_markets": {
        "postgresql": """SELECT market_id, avg(modal_price) a FROM market_prices
                         WHERE commodity_id = {commodity_id} AND arrival_date BETWEEN '{date_from}' AND '{date_to}'
                         GROUP BY market_id HAVING count(modal_price) >= 5 ORDER BY a DESC LIMIT 20""",
        "clickhouse": """SELECT market_id, avg(modal_price) AS a FROM facts
                         WHERE commodity_id = {commodity_id} AND arrival_date BETWEEN '{date_from}' AND '{date_to}'
                         GROUP BY market_id HAVING count(modal_price) >= 5 ORDER BY a DESC LIMIT 20""",
        "starrocks": """SELECT market_id, avg(modal_price) AS a FROM facts
                        WHERE commodity_id = {commodity_id} AND arrival_date BETWEEN '{date_from}' AND '{date_to}'
                        GROUP BY market_id HAVING count(modal_price) >= 5 ORDER BY a DESC LIMIT 20""",
        "trino": """SELECT market_id, avg(modal_price) AS a FROM hive.pdd.facts
                    WHERE commodity_id = {commodity_id} AND arrival_date BETWEEN DATE '{date_from}' AND DATE '{date_to}'
                    GROUP BY market_id HAVING count(modal_price) >= 5 ORDER BY a DESC LIMIT 20""",
        "mysql": """SELECT market_id, AVG(modal_price) a FROM market_prices
                    WHERE commodity_id = {commodity_id} AND arrival_date BETWEEN '{date_from}' AND '{date_to}'
                    GROUP BY market_id HAVING COUNT(modal_price) >= 5 ORDER BY a DESC LIMIT 20""",
    },
    # W3: 7-day moving average for one market over the whole span (narrow range + window)
    "W3_moving_average": {
        "postgresql": """SELECT arrival_date, avg(m) OVER (ORDER BY arrival_date
                             RANGE BETWEEN INTERVAL '6 days' PRECEDING AND CURRENT ROW)
                         FROM (SELECT arrival_date, avg(modal_price) AS m FROM market_prices
                               WHERE commodity_id = {commodity_id} AND market_id = {market_id} GROUP BY arrival_date) t""",
        "clickhouse": """SELECT arrival_date, avg(m) OVER (ORDER BY arrival_date
                             RANGE BETWEEN 6 PRECEDING AND CURRENT ROW)
                         FROM (SELECT arrival_date, avg(modal_price) AS m FROM facts
                               WHERE commodity_id = {commodity_id} AND market_id = {market_id} GROUP BY arrival_date)""",
        "starrocks": """SELECT arrival_date, avg(m) OVER (ORDER BY arrival_date ROWS BETWEEN 6 PRECEDING AND CURRENT ROW)
                        FROM (SELECT arrival_date, avg(modal_price) AS m FROM facts
                              WHERE commodity_id = {commodity_id} AND market_id = {market_id} GROUP BY arrival_date) t""",
        "trino": """SELECT arrival_date, avg(m) OVER (ORDER BY arrival_date
                        RANGE BETWEEN INTERVAL '6' DAY PRECEDING AND CURRENT ROW)
                    FROM (SELECT arrival_date, avg(modal_price) AS m FROM hive.pdd.facts
                          WHERE commodity_id = {commodity_id} AND market_id = {market_id} GROUP BY arrival_date)""",
        "mysql": """SELECT arrival_date, AVG(m) OVER (ORDER BY arrival_date
                        RANGE BETWEEN INTERVAL 6 DAY PRECEDING AND CURRENT ROW)
                    FROM (SELECT arrival_date, AVG(modal_price) m FROM market_prices
                          WHERE commodity_id = {commodity_id} AND market_id = {market_id} GROUP BY arrival_date) t""",
    },
    # W4: coefficient of variation for every commodity over the last year of data (wide scan)
    "W4_commodity_cv": {
        "postgresql": """SELECT commodity_id, stddev_samp(modal_price) / nullif(avg(modal_price), 0) cv FROM market_prices
                         WHERE arrival_date > DATE '{date_to}' - 365 GROUP BY commodity_id HAVING count(*) >= 100""",
        "clickhouse": """SELECT commodity_id, stddevSamp(modal_price) / nullIf(avg(modal_price), 0) AS cv FROM facts
                         WHERE arrival_date > toDate('{date_to}') - 365 GROUP BY commodity_id HAVING count() >= 100""",
        "starrocks": """SELECT commodity_id, stddev_samp(modal_price) / nullif(avg(modal_price), 0) AS cv FROM facts
                        WHERE arrival_date > date_sub('{date_to}', 365) GROUP BY commodity_id HAVING count(*) >= 100""",
        "trino": """SELECT commodity_id, stddev_samp(modal_price) / nullif(avg(modal_price), 0) AS cv FROM hive.pdd.facts
                    WHERE arrival_date > DATE '{date_to}' - INTERVAL '365' DAY GROUP BY commodity_id HAVING count(*) >= 100""",
        "mysql": """SELECT commodity_id, STDDEV_SAMP(modal_price) / NULLIF(AVG(modal_price), 0) cv FROM market_prices
                    WHERE arrival_date > DATE_SUB('{date_to}', INTERVAL 365 DAY) GROUP BY commodity_id HAVING COUNT(*) >= 100""",
    },
    # W5: each market's average vs its state's average (join to dimensions + two-level aggregation)
    "W5_market_vs_state": {
        "postgresql": """WITH mm AS (SELECT mp.market_id, di.state_id, avg(mp.modal_price) a
                                     FROM market_prices mp JOIN markets mk USING (market_id) JOIN districts di USING (district_id)
                                     WHERE mp.commodity_id = {commodity_id} GROUP BY 1, 2)
                         SELECT market_id, a - avg(a) OVER (PARTITION BY state_id) FROM mm""",
        "clickhouse": """SELECT market_id, a - avg(a) OVER (PARTITION BY state_id)
                         FROM (SELECT f.market_id, m.state_id, avg(f.modal_price) AS a FROM facts f
                               JOIN dim_markets m ON m.market_id = f.market_id
                               WHERE f.commodity_id = {commodity_id} GROUP BY f.market_id, m.state_id)""",
        "starrocks": """SELECT market_id, a - avg(a) OVER (PARTITION BY state_id)
                        FROM (SELECT f.market_id, m.state_id, avg(f.modal_price) AS a FROM facts f
                              JOIN dim_markets m ON m.market_id = f.market_id
                              WHERE f.commodity_id = {commodity_id} GROUP BY f.market_id, m.state_id) t""",
        "trino": """SELECT market_id, a - avg(a) OVER (PARTITION BY state_id)
                    FROM (SELECT f.market_id, m.state_id, avg(f.modal_price) AS a FROM hive.pdd.facts f
                          JOIN postgresql.pdd.markets mk ON mk.market_id = f.market_id
                          JOIN postgresql.pdd.districts m ON m.district_id = mk.district_id
                          WHERE f.commodity_id = {commodity_id} GROUP BY f.market_id, m.state_id)""",
        "mysql": """WITH mm AS (SELECT mp.market_id, d.state_id, AVG(mp.modal_price) a FROM market_prices mp
                                JOIN markets mk ON mk.market_id = mp.market_id JOIN districts d ON d.district_id = mk.district_id
                                WHERE mp.commodity_id = {commodity_id} GROUP BY mp.market_id, d.state_id)
                    SELECT market_id, a - AVG(a) OVER (PARTITION BY state_id) FROM mm""",
    },
}


def pick_params(pg_conn) -> dict:
    """Choose parameters from the real data (never hard-coded ids)."""
    c = pg_conn.execute("""SELECT commodity_id FROM mv_commodity_coverage ORDER BY market_days DESC LIMIT 1""").fetchone()
    if c is None:
        raise RuntimeError("no data loaded — run ingestion first")
    m = pg_conn.execute("""SELECT market_id FROM daily_price_summaries WHERE commodity_id = %s
                           GROUP BY market_id ORDER BY count(*) DESC LIMIT 1""", (c["commodity_id"],)).fetchone()
    span = pg_conn.execute("SELECT min(arrival_date) lo, max(arrival_date) hi FROM daily_price_summaries").fetchone()
    return {"commodity_id": c["commodity_id"], "market_id": m["market_id"],
            "date_from": str(span["lo"]), "date_to": str(span["hi"])}
