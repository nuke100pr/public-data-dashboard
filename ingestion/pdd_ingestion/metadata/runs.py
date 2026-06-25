"""Bookkeeping for datasets, jobs and runs (ingestion_runs is the audit trail)."""
from __future__ import annotations

import json
from datetime import date
from typing import Any

import psycopg


class RunAlreadyActiveError(RuntimeError):
    pass


def get_dataset(conn: psycopg.Connection, code: str = "agmarknet_daily_prices") -> dict[str, Any]:
    row = conn.execute("SELECT * FROM datasets WHERE code = %s", (code,)).fetchone()
    if row is None:
        raise LookupError(f"dataset {code!r} not found — run `pdd migrate` first")
    return row


def get_job(conn: psycopg.Connection, name: str) -> dict[str, Any]:
    row = conn.execute("SELECT j.*, d.code AS dataset_code FROM ingestion_jobs j JOIN datasets d USING (dataset_id) "
                       "WHERE j.name = %s", (name,)).fetchone()
    if row is None:
        raise LookupError(f"ingestion job {name!r} not found")
    return row


def mark_resource_verified(conn: psycopg.Connection, dataset_id: int, resource_id: str,
                           api_params: dict[str, Any]) -> None:
    conn.execute("""UPDATE datasets SET api_resource_id = %s, api_params = %s, resource_verified_at = now()
                    WHERE dataset_id = %s""", (resource_id, json.dumps(api_params), dataset_id))


def create_run(conn: psycopg.Connection, job_id: int, trigger: str, window_start: date, window_end: date,
               *, triggered_by: int | None = None, parent_run_id: int | None = None,
               code_version: str = "dev") -> int:
    """Insert a queued run. The partial unique index rejects a second active run for the same window."""
    attempt = 1
    if parent_run_id:
        parent = conn.execute("SELECT attempt FROM ingestion_runs WHERE run_id = %s", (parent_run_id,)).fetchone()
        attempt = (parent["attempt"] if parent else 0) + 1
    try:
        with conn.transaction():
            row = conn.execute(
                """INSERT INTO ingestion_runs (job_id, trigger, window_start, window_end, status, attempt,
                                               parent_run_id, triggered_by, code_version)
                   VALUES (%s, %s, %s, %s, 'queued', %s, %s, %s, %s) RETURNING run_id""",
                (job_id, trigger, window_start, window_end, attempt, parent_run_id, triggered_by, code_version),
            ).fetchone()
    except psycopg.errors.UniqueViolation as exc:
        raise RunAlreadyActiveError(f"a run for job {job_id} {window_start}..{window_end} is already active") from exc
    assert row is not None
    return int(row["run_id"])


def start_run(conn: psycopg.Connection, run_id: int) -> None:
    conn.execute("UPDATE ingestion_runs SET status = 'running', started_at = now() WHERE run_id = %s", (run_id,))


def add_progress(conn: psycopg.Connection, run_id: int, pages: int, records: int) -> None:
    conn.execute("""UPDATE ingestion_runs SET pages_fetched = pages_fetched + %s,
                    records_received = records_received + %s WHERE run_id = %s""", (pages, records, run_id))


def finish_run(conn: psycopg.Connection, run_id: int, status: str, *, error_class: str | None = None,
               error_message: str | None = None, dataset_version_id: int | None = None) -> None:
    conn.execute(
        """UPDATE ingestion_runs SET status = %s, error_class = %s, error_message = %s,
                  dataset_version_id = COALESCE(%s, dataset_version_id), finished_at = now()
           WHERE run_id = %s""",
        (status, error_class, (error_message or "")[:2000] or None, dataset_version_id, run_id),
    )


def last_published_max_date(conn: psycopg.Connection, dataset_id: int) -> date | None:
    row = conn.execute("""SELECT max(max_arrival_date) AS d FROM dataset_versions
                          WHERE dataset_id = %s AND status IN ('published', 'superseded')""",
                       (dataset_id,)).fetchone()
    return row["d"] if row else None
