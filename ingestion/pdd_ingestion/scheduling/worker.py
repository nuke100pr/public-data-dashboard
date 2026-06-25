"""Scheduler worker (ADR-005): APScheduler + PostgreSQL advisory locks.

* Cron jobs come from ingestion_jobs.schedule_cron (UTC), reloaded every 10 minutes.
* Manual runs queued by the admin API (ingestion_runs.status = 'queued') are picked up every 30 s.
* Failed/partial scheduled runs get one automatic retry run 30 minutes later (parent_run_id chain),
  up to ingestion_jobs.max_retries attempts. Permanent errors are not retried.
* pg_try_advisory_lock(job_id) ensures one execution per job across any number of workers.
* A daily maintenance task applies retention rules.
"""
from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from pdd_core.db import connect

from ..metadata import runs
from ..notify import alert
from ..service import run_ingestion

log = logging.getLogger(__name__)
LOCK_NAMESPACE = 7_201_000


def _with_lock(job_id: int, fn) -> bool:
    conn = connect(autocommit=True)
    try:
        got = conn.execute("SELECT pg_try_advisory_lock(%s) AS ok", (LOCK_NAMESPACE + job_id,)).fetchone()["ok"]
        if not got:
            log.info("job %s already running elsewhere; skipping", job_id)
            return False
        try:
            fn()
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_NAMESPACE + job_id,))
        return True
    finally:
        conn.close()


def run_scheduled_job(job_name: str, job_id: int, scheduler: BlockingScheduler | None = None) -> None:
    def go() -> None:
        try:
            res = run_ingestion(job_name, trigger="schedule")
        except runs.RunAlreadyActiveError as exc:
            log.info("%s", exc)
            return
        log.info("job %s run %s -> %s", job_name, res.run_id, res.status)
        if res.status in {"failed", "partial"} and scheduler is not None:
            schedule_retry(scheduler, job_name, job_id, res.run_id)

    _with_lock(job_id, go)


def schedule_retry(scheduler: BlockingScheduler, job_name: str, job_id: int, run_id: int) -> None:
    conn = connect(autocommit=True)
    try:
        run = conn.execute("""SELECT r.attempt, r.error_class, r.window_start, r.window_end, j.max_retries
                              FROM ingestion_runs r JOIN ingestion_jobs j USING (job_id) WHERE run_id = %s""",
                           (run_id,)).fetchone()
    finally:
        conn.close()
    if run is None or run["error_class"] == "permanent" or run["attempt"] >= run["max_retries"]:
        alert(f"{job_name} run {run_id} will not be retried automatically")
        return

    def retry() -> None:
        c = connect(autocommit=True)
        try:
            new_id = runs.create_run(c, job_id, "retry", run["window_start"], run["window_end"],
                                     parent_run_id=run_id)
        finally:
            c.close()
        _with_lock(job_id, lambda: run_ingestion(job_name, run["window_start"], run["window_end"],
                                                  trigger="retry", existing_run_id=new_id))

    scheduler.add_job(retry, "date", run_date=datetime.now(UTC) + timedelta(minutes=30),
                      id=f"retry-{run_id}", replace_existing=True)


def run_queued_manual_runs() -> None:
    conn = connect(autocommit=True)
    try:
        queued = conn.execute("""SELECT r.run_id, r.window_start, r.window_end, r.job_id, j.name
                                 FROM ingestion_runs r JOIN ingestion_jobs j USING (job_id)
                                 WHERE r.status = 'queued' AND r.trigger = 'manual'
                                 ORDER BY r.created_at LIMIT 5""").fetchall()
    finally:
        conn.close()
    for q in queued:
        _with_lock(q["job_id"], lambda q=q: run_ingestion(q["name"], q["window_start"], q["window_end"],
                                                          trigger="manual", existing_run_id=q["run_id"]))


def sync_jobs(scheduler: BlockingScheduler) -> None:
    conn = connect(autocommit=True)
    try:
        jobs = conn.execute("""SELECT job_id, name, schedule_cron FROM ingestion_jobs
                               WHERE is_enabled AND schedule_cron IS NOT NULL""").fetchall()
    finally:
        conn.close()
    wanted = {f"job-{j['job_id']}" for j in jobs}
    for existing in scheduler.get_jobs():
        if existing.id.startswith("job-") and existing.id not in wanted:
            existing.remove()
    for j in jobs:
        scheduler.add_job(run_scheduled_job, CronTrigger.from_crontab(j["schedule_cron"], timezone=UTC),
                          args=[j["name"], j["job_id"], scheduler], id=f"job-{j['job_id']}",
                          replace_existing=True, max_instances=1, coalesce=True, misfire_grace_time=3600)


def maintenance() -> None:
    from ..cli import maintenance as m

    m()


def run_worker() -> None:
    scheduler = BlockingScheduler(timezone=UTC)
    sync_jobs(scheduler)
    scheduler.add_job(sync_jobs, "interval", minutes=10, args=[scheduler], id="sync-jobs")
    scheduler.add_job(run_queued_manual_runs, "interval", seconds=30, id="manual-runs", max_instances=1)
    scheduler.add_job(maintenance, "cron", hour=22, minute=0, id="maintenance")
    log.info("worker started with jobs: %s (today %s)", [j.id for j in scheduler.get_jobs()], date.today())
    scheduler.start()
