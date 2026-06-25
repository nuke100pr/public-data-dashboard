"""Administration: ingestion runs, data quality, entity review, API limits, users, freshness."""
from __future__ import annotations

from datetime import date
from typing import Literal

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import get_db, one, rows
from ..deps import admin_user
from ..models import ApiLimitPolicy, User

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(admin_user)])


class RunIn(BaseModel):
    job_name: str = "ogd_daily_prices_incremental"
    date_from: date
    date_to: date


@router.post("/ingestion/run", status_code=202)
def queue_run(body: RunIn, db: Session = Depends(get_db), admin: User = Depends(admin_user)):
    """Queue a manual run; the worker picks it up within ~30 s."""
    if body.date_from > body.date_to or (body.date_to - body.date_from).days > 92:
        raise HTTPException(422, "window must be 0–92 days; use the CLI backfill for longer ranges")
    job = one(db, "SELECT job_id FROM ingestion_jobs WHERE name = :n", {"n": body.job_name})
    if not job:
        raise HTTPException(404, "unknown job")
    try:
        r = db.execute(text("""INSERT INTO ingestion_runs (job_id, trigger, window_start, window_end, status, triggered_by)
                               VALUES (:j, 'manual', :a, :b, 'queued', :u) RETURNING run_id"""),
                       {"j": job["job_id"], "a": body.date_from, "b": body.date_to, "u": admin.user_id}).scalar_one()
    except IntegrityError as exc:
        raise HTTPException(409, "a run for this job and window is already queued or running") from exc
    return {"data": {"run_id": r, "status": "queued"}}


@router.get("/ingestion/history")
def history(limit: int = Query(50, le=500), status: str | None = None, db: Session = Depends(get_db)):
    return {"data": rows(db, """
        SELECT r.run_id, j.name AS job, r.trigger, r.window_start, r.window_end, r.status, r.attempt,
               r.parent_run_id, r.pages_fetched, r.records_received, r.dataset_version_id, r.error_class,
               r.error_message, r.started_at, r.finished_at,
               extract(epoch FROM r.finished_at - r.started_at) AS duration_s,
               q.records_accepted, q.records_rejected, q.records_flagged
        FROM ingestion_runs r JOIN ingestion_jobs j USING (job_id)
        LEFT JOIN data_quality_reports q USING (run_id)
        WHERE CAST(:s AS text) IS NULL OR r.status = :s
        ORDER BY r.run_id DESC LIMIT :limit""", {"s": status, "limit": limit})}


@router.get("/ingestion/runs/{run_id}")
def run_detail(run_id: int, db: Session = Depends(get_db)):
    run = one(db, "SELECT r.*, j.name AS job FROM ingestion_runs r JOIN ingestion_jobs j USING (job_id) WHERE run_id = :id",
              {"id": run_id})
    if not run:
        raise HTTPException(404, "run not found")
    run["raw_files"] = rows(db, """SELECT raw_file_id, object_uri, request_url, http_status, file_format, byte_size,
                                          encode(sha256, 'hex') AS sha256, record_count, retrieved_at, processing_status
                                   FROM raw_files WHERE run_id = :id ORDER BY raw_file_id LIMIT 500""", {"id": run_id})
    run["transformations"] = rows(db, """SELECT step, engine, input_uris, output_uris, rows_in, rows_out, code_version,
                                                params, started_at, finished_at
                                         FROM data_transformations WHERE run_id = :id ORDER BY transformation_id""",
                                  {"id": run_id})
    run["quality_report"] = one(db, "SELECT * FROM data_quality_reports WHERE run_id = :id", {"id": run_id})
    run["children"] = rows(db, "SELECT run_id, status, attempt FROM ingestion_runs WHERE parent_run_id = :id", {"id": run_id})
    return {"data": run}


@router.get("/ingestion/jobs")
def jobs(db: Session = Depends(get_db)):
    return {"data": rows(db, """SELECT job_id, name, mode, schedule_cron, params, is_enabled, max_retries
                                FROM ingestion_jobs ORDER BY job_id""")}


class JobPatch(BaseModel):
    is_enabled: bool | None = None
    schedule_cron: str | None = Field(None, pattern=r"^[\d*/,\- ]{9,60}$")


@router.patch("/ingestion/jobs/{job_id}")
def patch_job(job_id: int, body: JobPatch, db: Session = Depends(get_db)):
    sets = {k: v for k, v in body.model_dump().items() if v is not None}
    if not sets:
        raise HTTPException(422, "nothing to change")
    cols = ", ".join(f"{k} = :{k}" for k in sets)   # keys come from the Pydantic model, not the client
    db.execute(text(f"UPDATE ingestion_jobs SET {cols} WHERE job_id = :id"), {**sets, "id": job_id})
    return jobs(db)


@router.get("/data-quality")
def data_quality(limit: int = Query(30, le=200), db: Session = Depends(get_db)):
    return {"data": rows(db, """
        SELECT q.*, r.window_start, r.window_end, r.status AS run_status
        FROM data_quality_reports q JOIN ingestion_runs r USING (run_id)
        ORDER BY q.report_id DESC LIMIT :limit""", {"limit": limit}),
            "totals": one(db, """SELECT sum(records_received) AS received, sum(records_accepted) AS accepted,
                                        sum(records_rejected) AS rejected, sum(records_flagged) AS flagged
                                 FROM data_quality_reports""")}


@router.get("/freshness")
def freshness(db: Session = Depends(get_db)):
    return {"data": rows(db, "SELECT * FROM v_dataset_freshness"),
            "default_partition_rows": one(db, "SELECT count(*) AS n FROM market_prices_default")["n"]}


@router.get("/entities/provisional")
def provisional(db: Session = Depends(get_db)):
    return {"data": {
        "markets": rows(db, """SELECT m.market_id, m.name, di.name AS district, s.name AS state, m.created_at,
                                      (SELECT count(*) FROM market_prices mp WHERE mp.market_id = m.market_id) AS rows
                               FROM markets m JOIN districts di USING (district_id) JOIN states s USING (state_id)
                               WHERE m.status = 'provisional' ORDER BY m.created_at DESC LIMIT 500"""),
        "commodities": rows(db, """SELECT c.commodity_id, c.name, c.created_at,
                                          (SELECT count(*) FROM market_prices mp WHERE mp.commodity_id = c.commodity_id) AS rows
                                   FROM commodities c WHERE c.status = 'provisional' ORDER BY c.created_at DESC""")}}


class EntityAction(BaseModel):
    entity: Literal["market", "commodity"]
    from_id: int
    into_id: int | None = None
    category: str | None = Field(None, max_length=60)


@router.post("/entities/confirm")
def confirm(body: EntityAction, db: Session = Depends(get_db)):
    table, col = ("markets", "market_id") if body.entity == "market" else ("commodities", "commodity_id")
    db.execute(text(f"UPDATE {table} SET status = 'confirmed' WHERE {col} = :id AND status = 'provisional'"),
               {"id": body.from_id})
    if body.entity == "commodity" and body.category:
        db.execute(text("UPDATE commodities SET category = :c WHERE commodity_id = :id"),
                   {"c": body.category, "id": body.from_id})
    return {"data": {"confirmed": body.from_id}}


@router.post("/entities/merge")
def merge(body: EntityAction, db: Session = Depends(get_db)):
    if body.into_id is None:
        raise HTTPException(422, "into_id is required")
    fn = "merge_market" if body.entity == "market" else "merge_commodity"
    try:
        r = db.execute(text(f"SELECT * FROM {fn}(:a, :b)"), {"a": body.from_id, "b": body.into_id}).mappings().one()
    except Exception as exc:
        if isinstance(getattr(exc, "orig", None), psycopg.Error):
            raise HTTPException(422, str(exc.orig).splitlines()[0]) from exc
        raise
    db.execute(text("SELECT refresh_public_views()"))
    return {"data": {"moved_rows": r["moved"], "conflicting_rows_left_on_merged_entity": r["conflicts"]}}


@router.get("/api-limits")
def get_limits(db: Session = Depends(get_db)):
    return {"data": [{"name": p.name, "requests_per_minute": p.requests_per_minute, "max_export_rows": p.max_export_rows}
                     for p in db.scalars(select(ApiLimitPolicy).order_by(ApiLimitPolicy.name))]}


class LimitIn(BaseModel):
    requests_per_minute: int = Field(gt=0, le=100_000)
    max_export_rows: int | None = Field(None, gt=0)


@router.put("/api-limits/{name}")
def set_limit(name: str, body: LimitIn, db: Session = Depends(get_db)):
    p = db.scalar(select(ApiLimitPolicy).where(ApiLimitPolicy.name == name))
    if p is None:
        raise HTTPException(404, "unknown policy")
    p.requests_per_minute, p.max_export_rows = body.requests_per_minute, body.max_export_rows
    return get_limits(db)


@router.get("/users")
def list_users(q: str | None = None, limit: int = Query(100, le=1000), db: Session = Depends(get_db)):
    return {"data": rows(db, """SELECT user_id, email, display_name, role, is_active, created_at, last_login_at, deleted_at
                                FROM users WHERE CAST(:q AS text) IS NULL OR email ILIKE '%' || :q || '%'
                                ORDER BY user_id DESC LIMIT :limit""", {"q": q, "limit": limit})}


class UserPatch(BaseModel):
    role: Literal["user", "admin"] | None = None
    is_active: bool | None = None


@router.patch("/users/{user_id}")
def patch_user(user_id: int, body: UserPatch, db: Session = Depends(get_db), admin: User = Depends(admin_user)):
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(404, "user not found")
    if user_id == admin.user_id and (body.role == "user" or body.is_active is False):
        raise HTTPException(422, "you cannot demote or deactivate yourself")
    if body.role is not None:
        u.role = body.role
    if body.is_active is not None:
        u.is_active = body.is_active
    return {"data": {"user_id": u.user_id, "role": u.role, "is_active": u.is_active}}
