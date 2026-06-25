"""Price endpoints: records, latest, history, compare, regions, statistics."""
from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pdd_stats.descriptive import describe_series
from sqlalchemy.orm import Session

from ..db import get_db, rows
from ..deps import DateRange, date_range, market_ids_param
from ..meta import envelope

router = APIRouter(prefix="/prices", tags=["prices"])
COMPARE_NOTE = ("Reported prices alone do not show the best place to sell or buy: transport costs, market fees, "
                "quality and timing also matter.")


def _num(v):
    return None if v is None else float(v)


@router.get("")
def list_prices(commodity_id: int, rng: DateRange = Depends(date_range), state_id: int | None = None,
                district_id: int | None = None, market_ids: str | None = Query(None, pattern=r"^\d+(,\d+){0,49}$"),
                variety_id: int | None = None, limit: int = Query(500, ge=1, le=5000),
                cursor: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}_\d+$"), db: Session = Depends(get_db)):
    """Record-level prices (one row per market, commodity, variety, grade and date). Keyset pagination."""
    cdate, cid = (cursor.split("_") if cursor else (None, None))
    data = rows(db, "prices_page", {
        "commodity_id": commodity_id, "date_from": rng.date_from, "date_to": rng.date_to, "state_id": state_id,
        "district_id": district_id, "market_ids": [int(x) for x in market_ids.split(",")] if market_ids else None,
        "variety_id": variety_id, "cursor_date": date.fromisoformat(cdate) if cdate else None,
        "cursor_id": int(cid) if cid else None, "limit": limit})
    nxt = f"{data[-1]['arrival_date']}_{data[-1]['price_id']}" if len(data) == limit else None
    return envelope(db, data, next_cursor=nxt)


@router.get("/latest")
def latest(commodity_id: int, state_id: int | None = None, district_id: int | None = None,
           limit: int = Query(100, ge=1, le=1000), db: Session = Depends(get_db)):
    """Last reported day per market for a commodity (each row shows its own reporting date)."""
    return envelope(db, rows(db, "latest_prices", {"commodity_id": commodity_id, "state_id": state_id,
                                                   "district_id": district_id, "limit": limit}))


def _history(db: Session, commodity_id: int, market_ids: list[int], rng: DateRange, grain: str) -> list[dict]:
    data = rows(db, f"history_{grain}", {"commodity_id": commodity_id, "market_ids": market_ids,
                                         "date_from": rng.date_from, "date_to": rng.date_to})
    names = {r["market_id"]: r for r in rows(db, """
        SELECT m.market_id, m.name AS market, di.name AS district, s.name AS state
        FROM markets m JOIN districts di USING (district_id) JOIN states s USING (state_id)
        WHERE m.market_id = ANY(:ids)""", {"ids": market_ids})}
    series = []
    for mid in market_ids:
        pts = [{"period": r["period"], "min_price": _num(r["min_price"]), "max_price": _num(r["max_price"]),
                "modal_price": _num(r["modal_price"]), "reporting_days": r["reporting_days"]}
               for r in data if r["market_id"] == mid]
        info = names.get(mid, {"market": None, "district": None, "state": None})
        series.append({"market_id": mid, "market": info["market"], "district": info["district"],
                       "state": info["state"], "points": pts})
    return series


@router.get("/history")
def history(commodity_id: int, market_ids: list[int] = Depends(market_ids_param),
            rng: DateRange = Depends(date_range), grain: Literal["day", "week", "month"] = "day",
            db: Session = Depends(get_db)):
    """Time series per market. Gaps are periods without a report (no filling)."""
    return envelope(db, _history(db, commodity_id, market_ids, rng, grain), grain=grain,
                    date_from=rng.date_from, date_to=rng.date_to)


@router.get("/compare")
def compare(commodity_id: int, market_ids: list[int] = Depends(market_ids_param),
            rng: DateRange = Depends(date_range), grain: Literal["day", "week", "month"] = "week",
            db: Session = Depends(get_db)):
    if len(market_ids) < 2:
        raise HTTPException(422, "select at least 2 markets to compare")
    summary = rows(db, "compare_markets", {"commodity_id": commodity_id, "market_ids": market_ids,
                                           "date_from": rng.date_from, "date_to": rng.date_to})
    base = next((s["period_avg_modal"] for s in summary if s["market_id"] == market_ids[0]), None)
    for s in summary:
        for k in list(s):
            if k.startswith(("last_", "period_")) and k != "last_reported_date":
                s[k] = _num(s[k])
        s["diff_vs_first_selected"] = (round(s["period_avg_modal"] - float(base), 2)
                                       if base is not None and s["period_avg_modal"] is not None else None)
    missing = [m for m in market_ids if m not in {s["market_id"] for s in summary}]
    return envelope(db, {"summary": summary, "markets_without_reports": missing,
                         "series": _history(db, commodity_id, market_ids, rng, grain)},
                    grain=grain, note=COMPARE_NOTE, date_from=rng.date_from, date_to=rng.date_to,
                    difference_basis="period average modal price minus that of the first selected market")


@router.get("/regions")
def regions(commodity_id: int, level: Literal["state", "district"] = "state", state_id: int | None = None,
            rng: DateRange = Depends(date_range), db: Session = Depends(get_db)):
    if level == "district" and state_id is None:
        raise HTTPException(422, "state_id is required for district comparison")
    q = "region_states" if level == "state" else "region_districts"
    data = rows(db, q, {"commodity_id": commodity_id, "state_id": state_id,
                        "date_from": rng.date_from, "date_to": rng.date_to})
    for r in data:
        for k in ("mean_of_market_means", "median", "p25", "p75", "min_market_mean", "max_market_mean"):
            r[k] = _num(r[k])
    return envelope(db, data, level=level, aggregation_method=(
        "For each market: mean of its daily modal prices over reporting days in the period. "
        "For each region: mean, median and quartiles ACROSS those market means (each market counts once)."))


@router.get("/regions/trend")
def region_trend(commodity_id: int, state_ids: str = Query(..., pattern=r"^\d+(,\d+){0,9}$"),
                 rng: DateRange = Depends(date_range), db: Session = Depends(get_db)):
    ids = [int(x) for x in state_ids.split(",")]
    data = rows(db, "region_monthly_trend", {"commodity_id": commodity_id, "state_ids": ids,
                                             "date_from": rng.date_from, "date_to": rng.date_to})
    for r in data:
        r["mean_of_market_means"] = _num(r["mean_of_market_means"])
        r["pct_change_mom"] = _num(r["pct_change_mom"])
    return envelope(db, data)


@router.get("/statistics")
def statistics(commodity_id: int, market_id: int | None = None, state_id: int | None = None,
               district_id: int | None = None, rng: DateRange = Depends(date_range), db: Session = Depends(get_db)):
    """Descriptive statistics for one market, or for a region's daily cross-market mean."""
    if market_id is not None:
        series = rows(db, "series_for_market", {"commodity_id": commodity_id, "market_id": market_id,
                                                "date_from": rng.date_from, "date_to": rng.date_to})
        scope = "market"
    else:
        series = rows(db, "series_for_region", {"commodity_id": commodity_id, "state_id": state_id,
                                                "district_id": district_id, "date_from": rng.date_from,
                                                "date_to": rng.date_to})
        scope = "district" if district_id else "state" if state_id else "all markets"
    out = describe_series([r["arrival_date"] for r in series], [_num(r["modal_price"]) for r in series])
    out["scope"] = scope
    return envelope(db, out, method="Daily modal price; for regions, the mean across markets reporting that day.")
