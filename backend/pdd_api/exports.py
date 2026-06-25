"""Export service (Feature 13): async job -> ZIP(data file + DATA_DICTIONARY.md + SOURCE.txt) in the export store.

CSV formula injection: any text cell starting with = + - @ TAB or CR is prefixed with a single quote
(OWASP recommendation), so spreadsheet apps show it as text instead of evaluating it.
Missing values are written as empty cells (CSV), null (JSON) or null (Parquet) — never 0.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import threading
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from pdd_core.storage import export_store
from sqlalchemy import text

from .db import _sessionmaker, sql
from .routers.catalog import DATA_DICTIONARY

log = logging.getLogger(__name__)
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="export")
_lock = threading.Lock()
DANGEROUS_PREFIX = ("=", "+", "-", "@", "\t", "\r")
FIELDS = ["arrival_date", "state", "district", "market", "commodity", "variety", "grade", "min_price",
          "max_price", "modal_price", "price_unit", "quality_flags", "dataset_version_id"]


def safe_cell(v: Any) -> Any:
    if v is None:
        return ""
    if isinstance(v, list):
        v = ";".join(map(str, v))
    if isinstance(v, (Decimal, float, int)):
        return str(v)
    s = str(v)
    return "'" + s if s.startswith(DANGEROUS_PREFIX) else s


def _json_default(v: Any) -> Any:
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    raise TypeError(type(v))


def iter_rows(db, filters: dict[str, Any], max_rows: int):
    """Stream rows in keyset pages so memory stays flat for large exports."""
    cursor_date, cursor_id, n = None, None, 0
    while n < max_rows:
        page = [dict(r) for r in db.execute(text(sql("prices_page")), {
            **filters, "cursor_date": cursor_date, "cursor_id": cursor_id,
            "limit": min(5000, max_rows - n)}).mappings()]
        if not page:
            return
        yield from page
        n += len(page)
        cursor_date, cursor_id = page[-1]["arrival_date"], page[-1]["price_id"]


def build_zip(rows: list[dict[str, Any]], fmt: str, meta: dict[str, Any], filters: dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        if fmt == "csv":
            s = io.StringIO()
            w = csv.writer(s)
            w.writerow(FIELDS)
            for r in rows:
                w.writerow([safe_cell(r.get(f)) for f in FIELDS])
            z.writestr("prices.csv", "\ufeff" + s.getvalue())   # BOM so Excel reads UTF-8 (₹, Indic names)
        elif fmt == "json":
            z.writestr("prices.json", json.dumps([{f: r.get(f) for f in FIELDS} for r in rows],
                                                 default=_json_default, ensure_ascii=False))
        else:
            import pandas as pd
            from pdd_pipeline.lake import to_parquet_bytes

            df = pd.DataFrame([{f: r.get(f) for f in FIELDS} for r in rows], columns=FIELDS)
            for c in ("min_price", "max_price", "modal_price"):
                df[c] = pd.to_numeric(df[c])
            z.writestr("prices.parquet", to_parquet_bytes(df))
        dd = "# Data dictionary\n\n| Field | Type | Description |\n|---|---|---|\n" + "".join(
            f"| {d['field']} | {d['type']} | {d['description']} |\n" for d in DATA_DICTIONARY)
        z.writestr("DATA_DICTIONARY.md", dd)
        z.writestr("SOURCE.txt", "\n".join([
            f"Source: {meta.get('source')}", f"Dataset: {meta.get('dataset')} — {meta.get('dataset_url')}",
            f"Licence: {meta.get('licence')} — {meta.get('licence_url')}",
            f"Dataset version: {meta.get('dataset_version_id')}",
            f"Last reported date in dataset: {meta.get('last_reported_date')}",
            f"Exported at (UTC): {datetime.now(UTC).isoformat(timespec='seconds')}",
            f"Filters: {json.dumps(filters, default=str)}", f"Rows: {len(rows)}", "",
            meta.get("notice", ""), "", f"Limitations: {meta.get('limitations')}",
            "Prepared with the Public Data Dashboard (open source). Attribute the original source when reusing."]))
    return buf.getvalue()


def run_export(export_id: uuid.UUID, max_rows: int) -> None:
    from .meta import dataset_meta
    from .models import ExportJob

    db = _sessionmaker()()
    try:
        job = db.get(ExportJob, export_id)
        job.status = "running"
        db.commit()
        f = dict(job.filters)
        params = {"commodity_id": f["commodity_id"], "date_from": date.fromisoformat(f["date_from"]),
                  "date_to": date.fromisoformat(f["date_to"]), "state_id": f.get("state_id"),
                  "district_id": f.get("district_id"), "market_ids": f.get("market_ids"),
                  "variety_id": f.get("variety_id")}
        data = list(iter_rows(db, params, max_rows + 1))
        truncated = len(data) > max_rows
        data = data[:max_rows]
        meta = dataset_meta(db)
        blob = build_zip(data, job.format, meta, f)
        uri = export_store().put(f"exports/{export_id}.zip", blob, overwrite=True)
        job.status, job.row_count, job.byte_size, job.object_uri = "ready", len(data), len(blob), uri
        job.dataset_version_id = meta.get("dataset_version_id")
        job.error_message = f"truncated to {max_rows} rows; narrow the filters or sign in" if truncated else None
        job.finished_at = datetime.now(UTC)
        db.commit()
    except Exception as exc:  # noqa: BLE001
        log.exception("export %s failed", export_id)
        db.rollback()
        job = db.get(ExportJob, export_id)
        job.status, job.error_message, job.finished_at = "failed", str(exc)[:500], datetime.now(UTC)
        db.commit()
    finally:
        db.close()


def submit(export_id: uuid.UUID, max_rows: int, sync: bool = False) -> None:
    if sync:
        run_export(export_id, max_rows)
    else:
        _pool.submit(run_export, export_id, max_rows)
