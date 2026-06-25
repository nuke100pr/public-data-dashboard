"""Commodities, locations and dataset metadata."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..db import get_db, one, rows
from ..meta import envelope
from ..search import search_commodities

router = APIRouter(tags=["catalogue"])


@router.get("/commodities")
def list_commodities(db: Session = Depends(get_db), category: str | None = None,
                     with_data_only: bool = True):
    data = rows(db, """
        SELECT c.commodity_id, c.name, c.category, c.status, cov.first_reported_date, cov.last_reported_date,
               coalesce(cov.market_count, 0) AS market_count
        FROM commodities c LEFT JOIN mv_commodity_coverage cov USING (commodity_id)
        WHERE c.status <> 'merged' AND (CAST(:category AS text) IS NULL OR c.category = :category)
          AND (NOT :with_data OR cov.commodity_id IS NOT NULL)
        ORDER BY c.name""", {"category": category, "with_data": with_data_only})
    return envelope(db, data)


@router.get("/commodities/search")
def commodity_search(q: str = Query(..., min_length=1, max_length=60), limit: int = Query(10, ge=1, le=50),
                     db: Session = Depends(get_db)):
    hits, engine = search_commodities(db, q, limit)
    return envelope(db, hits, search_engine=engine)


@router.get("/commodities/{commodity_id}")
def get_commodity(commodity_id: int, db: Session = Depends(get_db)):
    c = one(db, """SELECT c.*, cov.first_reported_date, cov.last_reported_date, cov.market_count, cov.market_days
                   FROM commodities c LEFT JOIN mv_commodity_coverage cov USING (commodity_id)
                   WHERE c.commodity_id = :id""", {"id": commodity_id})
    if not c:
        raise HTTPException(404, "commodity not found")
    c["varieties"] = rows(db, "SELECT variety_id, name FROM varieties WHERE commodity_id = :id ORDER BY name",
                          {"id": commodity_id})
    c["alternative_names"] = [r["normalised_name"] for r in rows(
        db, "SELECT normalised_name FROM commodity_aliases WHERE commodity_id = :id AND is_search_synonym",
        {"id": commodity_id})]
    return envelope(db, c)


@router.get("/states")
def list_states(commodity_id: int | None = None, db: Session = Depends(get_db)):
    data = rows(db, """
        SELECT s.state_id, s.name, count(DISTINCT l.market_id) AS markets_reporting
        FROM states s
        LEFT JOIN mv_latest_prices l ON l.state_id = s.state_id
             AND (CAST(:cid AS int) IS NULL OR l.commodity_id = :cid)
        GROUP BY s.state_id, s.name
        HAVING CAST(:cid AS int) IS NULL OR count(l.market_id) > 0
        ORDER BY s.name""", {"cid": commodity_id})
    return envelope(db, data)


@router.get("/districts")
def list_districts(state_id: int, commodity_id: int | None = None, db: Session = Depends(get_db)):
    data = rows(db, """
        SELECT di.district_id, di.name, di.state_id, count(DISTINCT l.market_id) AS markets_reporting
        FROM districts di
        LEFT JOIN mv_latest_prices l ON l.district_id = di.district_id
             AND (CAST(:cid AS int) IS NULL OR l.commodity_id = :cid)
        WHERE di.state_id = :sid
        GROUP BY di.district_id, di.name, di.state_id
        HAVING CAST(:cid AS int) IS NULL OR count(l.market_id) > 0
        ORDER BY di.name""", {"sid": state_id, "cid": commodity_id})
    return envelope(db, data)


@router.get("/markets")
def list_markets(state_id: int | None = None, district_id: int | None = None, commodity_id: int | None = None,
                 q: str | None = Query(None, max_length=60), limit: int = Query(200, ge=1, le=1000),
                 db: Session = Depends(get_db)):
    if state_id is None and district_id is None and commodity_id is None and not q:
        raise HTTPException(422, "filter by state_id, district_id, commodity_id or q")
    data = rows(db, """
        SELECT m.market_id, m.name, m.status, di.district_id, di.name AS district, s.state_id, s.name AS state,
               max(l.last_reported_date) AS last_reported_date
        FROM markets m JOIN districts di USING (district_id) JOIN states s USING (state_id)
        LEFT JOIN mv_latest_prices l ON l.market_id = m.market_id
             AND (CAST(:cid AS int) IS NULL OR l.commodity_id = :cid)
        WHERE m.status <> 'merged'
          AND (CAST(:sid AS int) IS NULL OR s.state_id = :sid)
          AND (CAST(:did AS int) IS NULL OR di.district_id = :did)
          AND (CAST(:q AS text) IS NULL OR upper(m.name) LIKE '%' || upper(:q) || '%' OR upper(m.name) % upper(:q))
        GROUP BY m.market_id, m.name, m.status, di.district_id, di.name, s.state_id, s.name
        HAVING CAST(:cid AS int) IS NULL OR max(l.last_reported_date) IS NOT NULL
        ORDER BY s.name, di.name, m.name
        LIMIT :limit""", {"sid": state_id, "did": district_id, "cid": commodity_id, "q": q, "limit": limit})
    return envelope(db, data)


@router.get("/markets/{market_id}")
def get_market(market_id: int, db: Session = Depends(get_db)):
    m = one(db, """SELECT m.market_id, m.name, m.status, m.merged_into, di.district_id, di.name AS district,
                          s.state_id, s.name AS state
                   FROM markets m JOIN districts di USING (district_id) JOIN states s USING (state_id)
                   WHERE m.market_id = :id""", {"id": market_id})
    if not m:
        raise HTTPException(404, "market not found")
    m["commodities"] = rows(db, """
        SELECT c.commodity_id, c.name, l.last_reported_date, l.avg_modal_price AS last_modal_price
        FROM mv_latest_prices l JOIN commodities c USING (commodity_id)
        WHERE l.market_id = :id ORDER BY l.last_reported_date DESC, c.name""", {"id": market_id})
    return envelope(db, m)


DATA_DICTIONARY = [
    {"field": "arrival_date", "type": "date", "description": "Reporting (arrival) date of the price at the market"},
    {"field": "state / district / market", "type": "text", "description": "Location, standardised names"},
    {"field": "commodity / variety / grade", "type": "text", "description": "Product as reported; blank variety or grade = 'Unspecified'"},
    {"field": "min_price", "type": "number", "description": "Minimum reported wholesale price, ₹ per quintal; empty = not reported"},
    {"field": "max_price", "type": "number", "description": "Maximum reported wholesale price, ₹ per quintal; empty = not reported"},
    {"field": "modal_price", "type": "number", "description": "Most common reported price, ₹ per quintal; empty = not reported"},
    {"field": "price_unit", "type": "text", "description": "Unit of the prices (INR_PER_QUINTAL)"},
    {"field": "quality_flags", "type": "list", "description": "Validation notes, e.g. price_order, outlier_modal, new_entity"},
    {"field": "dataset_version_id", "type": "integer", "description": "Version of the dataset the row was loaded in"},
]


@router.get("/datasets")
def list_datasets(db: Session = Depends(get_db)):
    return envelope(db, rows(db, """SELECT dataset_id, code, title, description, original_url,
                                           publication_frequency, is_public FROM datasets WHERE is_public
                                    ORDER BY title"""))


@router.get("/datasets/{dataset_id}")
def get_dataset(dataset_id: int, db: Session = Depends(get_db)):
    d = one(db, """SELECT d.dataset_id, d.code, d.title, d.description, d.original_url, d.publication_frequency,
                          d.coverage_notes, d.limitations, s.organisation, s.licence_name, s.licence_url,
                          f.last_reported_date, f.last_ingested_at, f.is_stale, f.current_version_id
                   FROM datasets d JOIN data_sources s USING (source_id)
                   JOIN v_dataset_freshness f USING (dataset_id)
                   WHERE d.dataset_id = :id AND d.is_public""", {"id": dataset_id})
    if not d:
        raise HTTPException(404, "dataset not found")
    return envelope(db, d)


@router.get("/datasets/{dataset_id}/metadata")
def dataset_metadata(dataset_id: int, db: Session = Depends(get_db)):
    d = get_dataset(dataset_id, db)["data"]
    d["coverage"] = one(db, """SELECT min(first_reported_date) AS first_reported_date,
                                      max(last_reported_date) AS last_reported_date,
                                      count(*) AS commodities, sum(market_days) AS market_commodity_days
                               FROM mv_commodity_coverage""")
    d["markets_reporting"] = one(db, "SELECT count(DISTINCT market_id) AS n FROM mv_latest_prices")["n"]
    d["recent_versions"] = rows(db, """SELECT dataset_version_id, version_label, status, min_arrival_date,
                                              max_arrival_date, rows_inserted, rows_updated, rows_unchanged,
                                              transform_code_version, published_at
                                       FROM dataset_versions WHERE dataset_id = :id
                                       ORDER BY dataset_version_id DESC LIMIT 10""", {"id": dataset_id})
    d["last_quality_report"] = one(db, """SELECT q.records_received, q.records_accepted, q.records_corrected,
                                                 q.records_flagged, q.records_rejected, q.rule_counts, q.created_at
                                          FROM data_quality_reports q JOIN ingestion_runs r USING (run_id)
                                          JOIN ingestion_jobs j USING (job_id)
                                          WHERE j.dataset_id = :id ORDER BY q.report_id DESC LIMIT 1""",
                                   {"id": dataset_id})
    d["data_dictionary"] = DATA_DICTIONARY
    d["aggregation_methods"] = {
        "daily": "Per market and commodity: min of minimums, max of maximums, unweighted mean and median of variety modal prices.",
        "weekly/monthly": "Per market: mean of daily values over reporting days only (no filling of missing days).",
        "regions": "Mean and median ACROSS markets of each market's period mean, so every market counts once.",
    }
    return envelope(db, d)
