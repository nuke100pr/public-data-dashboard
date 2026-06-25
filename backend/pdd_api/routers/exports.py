"""Export endpoints. Anonymous exports are row-capped and rate-limited per hashed IP."""
from __future__ import annotations

import os
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pdd_core.storage import export_store
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import exports
from ..db import get_db
from ..deps import MAX_RANGE_DAYS, optional_user
from ..models import ExportJob, User
from ..ratelimit import policies
from ..security import hash_ip

router = APIRouter(prefix="/exports", tags=["exports"])
ANON_EXPORTS_PER_HOUR = 10


class ExportIn(BaseModel):
    format: Literal["csv", "json", "parquet"] = "csv"
    commodity_id: int
    date_from: date
    date_to: date
    state_id: int | None = None
    district_id: int | None = None
    market_ids: list[int] | None = Field(None, max_length=50)
    variety_id: int | None = None

    @model_validator(mode="after")
    def check_range(self):
        if self.date_from > self.date_to:
            raise ValueError("date_from must not be after date_to")
        if (self.date_to - self.date_from).days > MAX_RANGE_DAYS:
            raise ValueError("date range too large")
        return self


def _view(j: ExportJob) -> dict:
    return {"export_id": str(j.export_id), "status": j.status, "format": j.format, "row_count": j.row_count,
            "byte_size": j.byte_size, "note": j.error_message, "created_at": j.created_at,
            "finished_at": j.finished_at, "expires_at": j.expires_at,
            "download_url": f"/api/v1/exports/{j.export_id}/download" if j.status == "ready" else None}


@router.post("", status_code=202)
def create_export(body: ExportIn, request: Request, user: User | None = Depends(optional_user),
                  db: Session = Depends(get_db)):
    ip_hash = hash_ip(request.client.host if request.client else "unknown")
    if user is None:
        recent = db.scalar(select(func.count()).select_from(ExportJob).where(
            ExportJob.requester_ip_hash == ip_hash, ExportJob.user_id.is_(None),
            ExportJob.created_at > datetime.now(UTC) - timedelta(hours=1)))
        if recent >= ANON_EXPORTS_PER_HOUR:
            raise HTTPException(429, "export limit reached; try again later or sign in")
    policy = "admin" if user and user.role == "admin" else "registered" if user else "anonymous"
    max_rows = policies.get(policy)[1] or 5_000_000
    job = ExportJob(export_id=uuid.uuid4(), user_id=user.user_id if user else None,
                    requester_ip_hash=None if user else ip_hash, format=body.format,
                    filters=body.model_dump(mode="json"), status="queued")
    db.add(job)
    db.commit()
    exports.submit(job.export_id, max_rows, sync=os.environ.get("PDD_SYNC_EXPORTS") == "1")
    db.refresh(job)
    return {"data": _view(job)}


def _get(db: Session, export_id: uuid.UUID, user: User | None) -> ExportJob:
    job = db.get(ExportJob, export_id)
    # Owned exports are private; anonymous ones are reachable only by their unguessable UUID.
    if job is None or (job.user_id is not None and (user is None or user.user_id != job.user_id)):
        raise HTTPException(404, "export not found")
    return job


@router.get("/{export_id}")
def get_export(export_id: uuid.UUID, user: User | None = Depends(optional_user), db: Session = Depends(get_db)):
    return {"data": _view(_get(db, export_id, user))}


@router.get("/{export_id}/download")
def download(export_id: uuid.UUID, user: User | None = Depends(optional_user), db: Session = Depends(get_db)):
    job = _get(db, export_id, user)
    if job.status != "ready" or not job.object_uri or job.expires_at < datetime.now(UTC):
        raise HTTPException(409, f"export is {job.status if job.status != 'ready' else 'expired'}")
    store = export_store()
    data = store.get(store.key_from_uri(job.object_uri))
    name = f"commodity-prices-{job.created_at:%Y%m%d}-{str(job.export_id)[:8]}.zip"
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
