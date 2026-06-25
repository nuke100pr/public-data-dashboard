"""Product experiments (Feature 23): pre-registered A/B tests on dashboard layouts.

Public endpoints only assign variants and record anonymous events; analysis is admin-only and refuses to
report a result before the planned sample size is reached.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pdd_stats import experiments as ex
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..db import get_db, rows
from ..deps import admin_user
from ..models import ExperimentConfiguration

router = APIRouter(prefix="/experiments", tags=["experiments"])


def _exp(db: Session, key: str) -> ExperimentConfiguration:
    e = db.scalar(select(ExperimentConfiguration).where(ExperimentConfiguration.key == key))
    if e is None:
        raise HTTPException(404, "experiment not found")
    return e


class AssignIn(BaseModel):
    visitor_id: uuid.UUID


@router.post("/{key}/assign")
def assign(key: str, body: AssignIn, db: Session = Depends(get_db)):
    e = db.scalar(select(ExperimentConfiguration).where(ExperimentConfiguration.key == key))
    if e is None or e.status != "running":   # unknown or inactive experiment: everyone sees the default
        return {"variant": "control", "running": False}
    variant = ex.assign_variant(key, str(body.visitor_id), e.variants)
    db.execute(text("""INSERT INTO experiment_assignments (experiment_id, visitor_id, variant)
                       VALUES (:e, :v, :var) ON CONFLICT DO NOTHING"""),
               {"e": e.experiment_id, "v": body.visitor_id, "var": variant})
    return {"variant": variant, "running": True}


class EventIn(BaseModel):
    visitor_id: uuid.UUID
    event_type: Literal["exposure", "search_started", "commodity_found", "filter_used", "download"]
    value_ms: int | None = Field(None, ge=0, le=3_600_000)


@router.post("/{key}/events", status_code=204)
def event(key: str, body: EventIn, db: Session = Depends(get_db)):
    e = _exp(db, key)
    if e.status != "running":
        return
    exists = db.execute(text("SELECT 1 FROM experiment_assignments WHERE experiment_id = :e AND visitor_id = :v"),
                        {"e": e.experiment_id, "v": body.visitor_id}).first()
    if not exists:
        raise HTTPException(409, "visitor is not assigned")
    db.execute(text("""INSERT INTO experiment_events (experiment_id, visitor_id, event_type, value_ms)
                       VALUES (:e, :v, :t, :ms)"""),
               {"e": e.experiment_id, "v": body.visitor_id, "t": body.event_type, "ms": body.value_ms})


class ExperimentIn(BaseModel):
    key: str = Field(pattern=r"^[a-z0-9_]{3,60}$")
    hypothesis: str = Field(min_length=10, max_length=1000)
    primary_metric: Literal["search_completion_rate", "time_to_find_ms", "filter_usage_rate", "download_rate"]
    secondary_metrics: list[str] = Field(default_factory=list)
    variants: dict[str, float] = Field(default_factory=lambda: {"control": 0.5, "treatment": 0.5})
    baseline_rate: float | None = Field(None, gt=0, lt=1, description="for rate metrics")
    baseline_std_ms: float | None = Field(None, gt=0, description="for time_to_find_ms")
    min_detectable_effect: float = Field(gt=0)
    alpha: float = Field(0.05, gt=0, lt=0.5)
    power: float = Field(0.8, gt=0.5, lt=1)


@router.post("", status_code=201, dependencies=[Depends(admin_user)])
def create(body: ExperimentIn, db: Session = Depends(get_db)):
    if "control" not in body.variants:
        raise HTTPException(422, "variants must include 'control'")
    if body.primary_metric == "time_to_find_ms":
        if body.baseline_std_ms is None:
            raise HTTPException(422, "baseline_std_ms is required for time_to_find_ms")
        n = ex.required_sample_mean(body.baseline_std_ms, body.min_detectable_effect, body.alpha, body.power)
    else:
        if body.baseline_rate is None:
            raise HTTPException(422, "baseline_rate is required for rate metrics")
        n = ex.required_sample_proportion(body.baseline_rate, body.min_detectable_effect, body.alpha, body.power)
    e = ExperimentConfiguration(key=body.key, hypothesis=body.hypothesis, primary_metric=body.primary_metric,
                                secondary_metrics=body.secondary_metrics, variants=body.variants,
                                min_detectable_effect=body.min_detectable_effect, alpha=body.alpha, power=body.power,
                                required_sample_per_variant=n)
    db.add(e)
    db.flush()
    return {"data": {"experiment_id": e.experiment_id, "required_sample_per_variant": n}}


@router.post("/{key}/{action}", dependencies=[Depends(admin_user)])
def lifecycle(key: str, action: Literal["start", "stop"], db: Session = Depends(get_db)):
    e = _exp(db, key)
    if action == "start" and e.status == "draft":
        e.status, e.started_at = "running", datetime.now(UTC)
    elif action == "stop" and e.status == "running":
        e.status, e.stopped_at = "stopped", datetime.now(UTC)
    else:
        raise HTTPException(409, f"cannot {action} an experiment that is {e.status}")
    return {"data": {"key": key, "status": e.status}}


@router.get("/{key}/analysis", dependencies=[Depends(admin_user)])
def analysis(key: str, db: Session = Depends(get_db)):
    e = _exp(db, key)
    params = {"e": e.experiment_id}
    if e.primary_metric == "time_to_find_ms":
        r = rows(db, """SELECT a.variant, ev.value_ms FROM experiment_events ev
                        JOIN experiment_assignments a USING (experiment_id, visitor_id)
                        WHERE ev.experiment_id = :e AND ev.event_type = 'commodity_found' AND ev.value_ms IS NOT NULL""", params)
        samples: dict[str, list[float]] = {v: [] for v in e.variants}
        for x in r:
            samples.setdefault(x["variant"], []).append(float(x["value_ms"]))
        result = ex.analyse_means(samples, e.required_sample_per_variant, float(e.alpha))
    else:
        event = {"search_completion_rate": "commodity_found", "filter_usage_rate": "filter_used",
                 "download_rate": "download"}[e.primary_metric]
        r = rows(db, """SELECT a.variant, count(DISTINCT a.visitor_id) AS visitors,
                               count(DISTINCT ev.visitor_id) FILTER (WHERE ev.event_type = :ev) AS converted
                        FROM experiment_assignments a
                        LEFT JOIN experiment_events ev USING (experiment_id, visitor_id)
                        WHERE a.experiment_id = :e GROUP BY a.variant""", {**params, "ev": event})
        trials = {v: 0 for v in e.variants} | {x["variant"]: x["visitors"] for x in r}
        succ = {v: 0 for v in e.variants} | {x["variant"]: x["converted"] for x in r}
        result = ex.analyse_proportion(succ, trials, e.required_sample_per_variant, float(e.alpha))
    if result["status"] == "analysed" and e.status == "stopped":
        for variant, v in result["variants"].items():
            db.execute(text("""INSERT INTO experiment_results (experiment_id, metric, variant, sample_size, estimate,
                                   ci_low, ci_high, p_value, test_used)
                               VALUES (:e, :m, :v, :n, :est, :lo, :hi, :p, :t)
                               ON CONFLICT (experiment_id, metric, variant) DO UPDATE SET sample_size = EXCLUDED.sample_size,
                                   estimate = EXCLUDED.estimate, ci_low = EXCLUDED.ci_low, ci_high = EXCLUDED.ci_high,
                                   p_value = EXCLUDED.p_value, analysed_at = now()"""),
                       {"e": e.experiment_id, "m": e.primary_metric, "v": variant, "n": v["n"],
                        "est": v.get("rate", v.get("mean")), "lo": (v.get("ci_95") or [None, None])[0],
                        "hi": (v.get("ci_95") or [None, None])[1], "p": v.get("p_value", v.get("welch_p")),
                        "t": "two-proportion z" if "rate" in v else "Welch t"})
        e.status = "analysed"
    return {"data": {"experiment": e.key, "hypothesis": e.hypothesis, "status": e.status,
                     "primary_metric": e.primary_metric, "required_sample_per_variant": e.required_sample_per_variant,
                     **result}}
