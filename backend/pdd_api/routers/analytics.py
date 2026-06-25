"""Optional analysis tools on real data: statistics/tests, regression, sourcing optimisation."""
from __future__ import annotations

import time
from datetime import date, timedelta
from typing import Literal

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException
from pdd_stats import hypothesis, optimisation, regression
from pdd_stats.descriptive import describe_series
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session

from ..db import get_db, rows
from ..deps import optional_user
from ..meta import envelope
from ..models import StatisticalAnalysis, User

router = APIRouter(prefix="/analytics", tags=["analytics"])


def _series(db: Session, commodity_id: int, market_id: int, d0: date, d1: date) -> tuple[list, list]:
    r = rows(db, "series_for_market", {"commodity_id": commodity_id, "market_id": market_id,
                                       "date_from": d0, "date_to": d1})
    return [x["arrival_date"] for x in r], [float(x["modal_price"]) if x["modal_price"] is not None else None for x in r]


def _record(db: Session, user: User | None, kind: str, params: dict, result: dict, started: float,
            n: int | None, limitations: str) -> int:
    meta_version = rows(db, "SELECT current_version_id FROM v_dataset_freshness LIMIT 1")
    a = StatisticalAnalysis(user_id=user.user_id if user else None, analysis_type=kind, parameters=params,
                            dataset_version_id=meta_version[0]["current_version_id"] if meta_version else None,
                            sample_size=n, results=result, assumptions_checked=result.get("assumptions"),
                            limitations=limitations, duration_ms=int((time.perf_counter() - started) * 1000))
    db.add(a)
    db.flush()
    return a.analysis_id


class Group(BaseModel):
    label: str = Field(max_length=60)
    market_id: int
    date_from: date
    date_to: date


class StatsIn(BaseModel):
    commodity_id: int
    analysis: Literal["describe", "two_sample", "correlation"]
    groups: list[Group] = Field(min_length=1, max_length=2)

    @model_validator(mode="after")
    def check(self):
        if self.analysis in {"two_sample", "correlation"} and len(self.groups) != 2:
            raise ValueError(f"{self.analysis} needs exactly two groups")
        for g in self.groups:
            if g.date_from > g.date_to or (g.date_to - g.date_from).days > 3700:
                raise ValueError("invalid or too long period")
        return self


@router.post("/statistics")
def run_statistics(body: StatsIn, db: Session = Depends(get_db), user: User | None = Depends(optional_user)):
    t0 = time.perf_counter()
    series = [_series(db, body.commodity_id, g.market_id, g.date_from, g.date_to) for g in body.groups]
    if body.analysis == "describe":
        result = describe_series(*series[0])
    elif body.analysis == "two_sample":
        result = hypothesis.two_sample_test(series[0][1], series[1][1],
                                            labels=(body.groups[0].label, body.groups[1].label))
    else:
        result = hypothesis.correlation(series[0][0], series[0][1], series[1][0], series[1][1])
    n = sum(len([v for v in s[1] if v is not None]) for s in series)
    aid = _record(db, user, "hypothesis_test" if body.analysis == "two_sample" else
                  "correlation" if body.analysis == "correlation" else "descriptive",
                  body.model_dump(mode="json"), result, t0, n, "Daily reported modal prices; missing days excluded.")
    return envelope(db, {**result, "analysis_id": aid})


class RegressionIn(BaseModel):
    commodity_id: int
    market_id: int
    date_from: date
    date_to: date
    features: list[Literal["trend", "month", "lag_1", "lag_7", "other_market"]] = Field(min_length=1)
    other_market_id: int | None = None
    test_fraction: float = Field(0.2, ge=0.1, le=0.5)

    @model_validator(mode="after")
    def check(self):
        if "other_market" in self.features and self.other_market_id is None:
            raise ValueError("other_market feature needs other_market_id")
        if self.date_from >= self.date_to or (self.date_to - self.date_from).days > 3700:
            raise ValueError("invalid or too long period")
        return self


@router.post("/regression")
def run_regression(body: RegressionIn, db: Session = Depends(get_db), user: User | None = Depends(optional_user)):
    t0 = time.perf_counter()
    dates, values = _series(db, body.commodity_id, body.market_id, body.date_from, body.date_to)
    other = None
    if body.other_market_id is not None:
        od, ov = _series(db, body.commodity_id, body.other_market_id, body.date_from, body.date_to)
        other = pd.Series(ov, index=pd.to_datetime(od), dtype="float64")
    result = regression.fit(dates, values, list(body.features), other=other, test_fraction=body.test_fraction)
    aid = _record(db, user, "regression", body.model_dump(mode="json"),
                  {k: v for k, v in result.items() if k not in {"fitted", "residuals"}}, t0,
                  result.get("n_train", 0) + result.get("n_test", 0), "Exploratory OLS; not a forecast.")
    return envelope(db, {**result, "analysis_id": aid})


class MarketInput(BaseModel):
    market_id: int
    transport_cost_per_quintal: float = Field(0, ge=0, le=1_000_000)
    available_quantity: float | None = Field(None, gt=0, le=1e9)


class OptimisationIn(BaseModel):
    commodity_id: int
    required_quantity_quintals: float = Field(gt=0, le=1e8)
    markets: list[MarketInput] = Field(min_length=1, max_length=20)
    budget: float | None = Field(None, gt=0)
    max_share: float | None = Field(None, gt=0, le=1)
    price_basis: Literal["latest_modal", "avg_modal_30d"] = "latest_modal"


@router.post("/optimisation")
def run_optimisation(body: OptimisationIn, db: Session = Depends(get_db), user: User | None = Depends(optional_user)):
    t0 = time.perf_counter()
    ids = [m.market_id for m in body.markets]
    latest = {r["market_id"]: r for r in rows(db, """
        SELECT l.market_id, m.name, l.last_reported_date, l.avg_modal_price
        FROM mv_latest_prices l JOIN markets m USING (market_id)
        WHERE l.commodity_id = :c AND l.market_id = ANY(:ids)""", {"c": body.commodity_id, "ids": ids})}
    names = {r["market_id"]: r["name"] for r in rows(db, "SELECT market_id, name FROM markets WHERE market_id = ANY(:ids)",
                                                     {"ids": ids})}
    prices: dict[int, tuple[float | None, str | None]] = {}
    for mid in ids:
        lt = latest.get(mid)
        if lt is None:
            prices[mid] = (None, None)
        elif body.price_basis == "latest_modal":
            prices[mid] = (float(lt["avg_modal_price"]) if lt["avg_modal_price"] is not None else None,
                           str(lt["last_reported_date"]))
        else:
            end = lt["last_reported_date"]
            r = rows(db, """SELECT avg(avg_modal_price) AS p FROM daily_price_summaries
                            WHERE commodity_id = :c AND market_id = :m AND arrival_date > :d0 AND arrival_date <= :d1""",
                     {"c": body.commodity_id, "m": mid, "d0": end - timedelta(days=30), "d1": end})
            prices[mid] = (float(r[0]["p"]) if r and r[0]["p"] is not None else None,
                           f"{end - timedelta(days=29)}..{end}")
    markets = [{"market_id": m.market_id, "name": names.get(m.market_id, f"market {m.market_id}"),
                "price": prices[m.market_id][0], "price_date": prices[m.market_id][1],
                "transport_cost": m.transport_cost_per_quintal, "available_quantity": m.available_quantity}
               for m in body.markets]
    if any(m["market_id"] not in names for m in markets):
        raise HTTPException(404, "unknown market id")
    result = optimisation.allocate(markets, body.required_quantity_quintals, body.budget, body.max_share)
    result["label"] = "HYPOTHETICAL — based on your inputs and reported prices; not a trading recommendation."
    aid = _record(db, user, "optimisation", body.model_dump(mode="json"), result, t0, len(markets),
                  "User-supplied costs and quantities; reported prices are not quotes.")
    return envelope(db, {**result, "analysis_id": aid})
