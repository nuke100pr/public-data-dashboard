"""Ingestion orchestration: plan window -> fetch pages -> raw layer -> hand off to the pipeline."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

import psycopg
from pdd_core.config import get_settings
from pdd_core.db import connect
from pdd_core.storage import ObjectStore, raw_store

from .connectors.ogd_api import OGDClient, PermanentSourceError, TransientSourceError
from .metadata import runs
from .notify import alert
from .raw_storage.writer import RawWriter

log = logging.getLogger(__name__)


@dataclass
class IngestResult:
    run_id: int
    status: str
    pages: int = 0
    records: int = 0
    raw_file_ids: list[int] = field(default_factory=list)
    pipeline: dict[str, Any] | None = None
    error: str | None = None


def plan_incremental_window(conn: psycopg.Connection, job: dict[str, Any], today: date) -> tuple[date, date]:
    """[last published max arrival date - lookback, today]. First ever run: last `lookback_days`."""
    lookback = int(job["params"].get("lookback_days", 7))
    last = runs.last_published_max_date(conn, job["dataset_id"])
    start = (last - timedelta(days=lookback)) if last else today - timedelta(days=lookback)
    return start, today


def _daterange(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def make_client(dataset: dict[str, Any], **kwargs: Any) -> OGDClient:
    s = get_settings()
    return OGDClient(s.ogd_base_url, s.ogd_api_key, dataset["api_resource_id"] or s.ogd_resource_id,
                     throttle_seconds=s.ogd_throttle_seconds, timeout_seconds=s.ogd_timeout_seconds,
                     max_retries=s.ogd_max_retries, **kwargs)


def run_ingestion(job_name: str, window_start: date | None = None, window_end: date | None = None, *,
                  trigger: str = "manual", existing_run_id: int | None = None, triggered_by: int | None = None,
                  client: OGDClient | None = None, store: ObjectStore | None = None,
                  process: bool = True, today: date | None = None) -> IngestResult:
    settings = get_settings()
    conn = connect(autocommit=True)
    try:
        job = runs.get_job(conn, job_name)
        dataset = runs.get_dataset(conn, job["dataset_code"])
        if dataset["resource_verified_at"] is None:
            raise PermanentSourceError("dataset resource is not verified — run `pdd probe` first")
        if window_start is None or window_end is None:
            window_start, window_end = plan_incremental_window(conn, job, today or date.today())
        run_id = existing_run_id or runs.create_run(conn, job["job_id"], trigger, window_start, window_end,
                                                    triggered_by=triggered_by, code_version=settings.code_version)
        runs.start_run(conn, run_id)
        result = IngestResult(run_id=run_id, status="running")
        source_code = conn.execute("SELECT code FROM data_sources WHERE source_id = %s",
                                   (dataset["source_id"],)).fetchone()["code"]
        writer = RawWriter(store or raw_store(), conn, source_code=source_code, dataset_code=dataset["code"],
                           dataset_id=dataset["dataset_id"], run_id=run_id)
        params = dataset["api_params"] or {}
        page_size = int(job["params"].get("page_size", 1000))
        own_client = client is None
        client = client or make_client(dataset)
        try:
            for day in _daterange(window_start, window_end):
                filters = {params["date_filter_field"]: day.strftime(params["date_filter_format"])}
                for page_no, page in enumerate(client.iter_pages(page_size, filters), start=1):
                    rec = writer.write(page.body, name=f"page-{page_no:05d}.json", partition=f"arrival_date={day}",
                                       file_format="json", request_url=page.redacted_url,
                                       request_params=page.params, http_status=page.status,
                                       record_count=len(page.records))
                    result.pages += 1
                    result.records += len(page.records)
                    result.raw_file_ids.append(rec.raw_file_id)
                    runs.add_progress(conn, run_id, 1, len(page.records))
        except (TransientSourceError, PermanentSourceError) as exc:
            klass = "transient" if isinstance(exc, TransientSourceError) else "permanent"
            status = "partial" if result.pages else "failed"
            writer.write_manifest({"status": status, "error": str(exc)})
            runs.finish_run(conn, run_id, status, error_class=klass, error_message=str(exc))
            alert(f"Ingestion run {run_id} ({job_name}) {status}: {exc}")
            result.status, result.error = status, str(exc)
            if not result.pages:
                return result
        finally:
            if own_client:
                client.close()
        writer.write_manifest({"window": [window_start, window_end], "pages": result.pages,
                               "records": result.records, "code_version": settings.code_version})
        if process:
            from pdd_pipeline.process import process_run

            result.pipeline = process_run(run_id, raw_file_ids=result.raw_file_ids,
                                          final_status=None if result.status == "running" else result.status)
            result.status = result.pipeline["status"]
        return result
    finally:
        conn.close()
