"""Register an officially downloaded CSV (historical backfill) into the raw layer.

The file is stored byte-for-byte (gzipped) and processed by the same pipeline as API pages.
The operator records where it came from (`--source-url`), which is kept in raw_files.request_url.
"""
from __future__ import annotations

import csv
import io
from datetime import date
from pathlib import Path

from pdd_core.config import get_settings
from pdd_core.db import connect
from pdd_core.storage import ObjectStore, raw_store

from ..metadata import runs
from ..raw_storage.writer import RawWriter


def register_csv(path: Path, source_url: str, *, job_name: str = "ogd_daily_prices_backfill",
                 store: ObjectStore | None = None, process: bool = True) -> dict:
    body = path.read_bytes()
    text = body.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    record_count = sum(1 for _ in reader)
    conn = connect(autocommit=True)
    try:
        job = runs.get_job(conn, job_name)
        dataset = runs.get_dataset(conn, job["dataset_code"])
        today = date.today()
        run_id = runs.create_run(conn, job["job_id"], "backfill", today, today,
                                 code_version=get_settings().code_version)
        runs.start_run(conn, run_id)
        src = conn.execute("SELECT code FROM data_sources WHERE source_id = %s", (dataset["source_id"],)).fetchone()
        writer = RawWriter(store or raw_store(), conn, source_code=src["code"], dataset_code=dataset["code"],
                           dataset_id=dataset["dataset_id"], run_id=run_id)
        rec = writer.write(body, name=path.name, partition="bulk", file_format="csv", request_url=source_url,
                           request_params={"original_filename": path.name}, http_status=None,
                           record_count=record_count)
        runs.add_progress(conn, run_id, 1, record_count)
        writer.write_manifest({"bulk_file": path.name, "source_url": source_url})
    finally:
        conn.close()
    result = {"run_id": run_id, "raw_file_id": rec.raw_file_id, "duplicate": rec.is_duplicate,
              "records": record_count}
    if process:
        from pdd_pipeline.process import process_run

        result["pipeline"] = process_run(run_id, raw_file_ids=[rec.raw_file_id])
    return result
