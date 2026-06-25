"""Request dependencies: current user, admin guard, shared query parameters."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from fastapi import Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from .db import get_db
from .models import User
from .security import decode_access_token

MAX_RANGE_DAYS = 366 * 15


def optional_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    auth = request.headers.get("Authorization", "")
    if not auth.lower().startswith("bearer "):
        return None
    payload = decode_access_token(auth[7:].strip())
    if not payload:
        raise HTTPException(401, "Invalid or expired access token")
    user = db.get(User, int(payload["sub"]))
    if user is None or not user.is_active or user.deleted_at is not None:
        raise HTTPException(401, "Account is not active")
    request.state.user_id = user.user_id
    return user


def current_user(user: User | None = Depends(optional_user)) -> User:
    if user is None:
        raise HTTPException(401, "Sign in required")
    return user


def admin_user(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(403, "Administrator role required")
    return user


@dataclass
class DateRange:
    date_from: date
    date_to: date


def date_range(date_from: date | None = Query(None, alias="from", description="YYYY-MM-DD; default 365 days before 'to'"),
               date_to: date | None = Query(None, alias="to", description="YYYY-MM-DD; default today")) -> DateRange:
    end = date_to or date.today()
    start = date_from or end - timedelta(days=365)
    if start > end:
        raise HTTPException(422, "'from' must not be after 'to'")
    if (end - start).days > MAX_RANGE_DAYS:
        raise HTTPException(422, f"date range is limited to {MAX_RANGE_DAYS} days")
    return DateRange(start, end)


def market_ids_param(market_ids: str = Query(..., description="comma-separated market ids (max 5)",
                                             pattern=r"^\d+(,\d+){0,9}$")) -> list[int]:
    ids = list(dict.fromkeys(int(x) for x in market_ids.split(",")))
    if len(ids) > 5:
        raise HTTPException(422, "at most 5 markets can be selected")
    return ids
