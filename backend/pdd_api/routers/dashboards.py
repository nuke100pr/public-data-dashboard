"""Saved dashboards (Feature 12) — owner-only access, enforced in every query."""
from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user
from ..models import DashboardFilter, SavedDashboard, User

router = APIRouter(prefix="/dashboards", tags=["dashboards"])
MAX_DASHBOARDS = 50


class FilterIn(BaseModel):
    filter_type: Literal["commodity", "state", "district", "market", "variety", "date_range", "relative_range", "grain"]
    commodity_id: int | None = None
    state_id: int | None = None
    district_id: int | None = None
    market_id: int | None = None
    variety_id: int | None = None
    date_from: date | None = None
    date_to: date | None = None
    value_text: str | None = Field(None, max_length=40)

    @model_validator(mode="after")
    def matches_type(self):
        need = {"commodity": self.commodity_id, "state": self.state_id, "district": self.district_id,
                "market": self.market_id, "variety": self.variety_id, "date_range": self.date_from,
                "relative_range": self.value_text, "grain": self.value_text}[self.filter_type]
        if need is None:
            raise ValueError(f"{self.filter_type} filter is missing its value")
        return self


class DashboardIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(None, max_length=1000)
    layout: dict = Field(default_factory=dict)
    is_favourite: bool = False
    filters: list[FilterIn] = Field(default_factory=list, max_length=40)


def _out(d: SavedDashboard) -> dict:
    return {"dashboard_id": d.dashboard_id, "name": d.name, "description": d.description, "layout": d.layout,
            "is_favourite": d.is_favourite, "created_at": d.created_at, "updated_at": d.updated_at,
            "filters": [{k: getattr(f, k) for k in FilterIn.model_fields} for f in d.filters]}


def _owned(db: Session, dashboard_id: int, user: User) -> SavedDashboard:
    d = db.scalar(select(SavedDashboard).where(SavedDashboard.dashboard_id == dashboard_id,
                                               SavedDashboard.user_id == user.user_id))
    if d is None:
        raise HTTPException(404, "dashboard not found")   # same answer whether it exists for someone else or not
    return d


@router.get("")
def list_dashboards(user: User = Depends(current_user), db: Session = Depends(get_db)):
    ds = db.scalars(select(SavedDashboard).where(SavedDashboard.user_id == user.user_id)
                    .order_by(SavedDashboard.is_favourite.desc(), SavedDashboard.updated_at.desc()))
    return {"data": [_out(d) for d in ds]}


@router.post("", status_code=201)
def create_dashboard(body: DashboardIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if len(db.scalars(select(SavedDashboard.dashboard_id).where(SavedDashboard.user_id == user.user_id)).all()) >= MAX_DASHBOARDS:
        raise HTTPException(422, f"limit of {MAX_DASHBOARDS} dashboards reached")
    d = SavedDashboard(user_id=user.user_id, name=body.name, description=body.description, layout=body.layout,
                       is_favourite=body.is_favourite,
                       filters=[DashboardFilter(position=i, **f.model_dump()) for i, f in enumerate(body.filters)])
    db.add(d)
    try:
        db.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "you already have a dashboard with this name, or a filter references an unknown id") from exc
    db.refresh(d)
    return {"data": _out(d)}


@router.get("/{dashboard_id}")
def get_dashboard(dashboard_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"data": _out(_owned(db, dashboard_id, user))}


@router.put("/{dashboard_id}")
def update_dashboard(dashboard_id: int, body: DashboardIn, user: User = Depends(current_user),
                     db: Session = Depends(get_db)):
    d = _owned(db, dashboard_id, user)
    d.name, d.description, d.layout, d.is_favourite = body.name, body.description, body.layout, body.is_favourite
    d.filters = [DashboardFilter(position=i, **f.model_dump()) for i, f in enumerate(body.filters)]
    d.updated_at = datetime.now(UTC)
    try:
        db.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "name already used or unknown id in filters") from exc
    db.refresh(d)
    return {"data": _out(d)}


@router.delete("/{dashboard_id}", status_code=204)
def delete_dashboard(dashboard_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(_owned(db, dashboard_id, user))
