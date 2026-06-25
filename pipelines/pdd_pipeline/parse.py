"""Parse raw payloads (API JSON pages or bulk CSV) into a frame of SOURCE STRINGS.

No cleaning happens here: values stay exactly as sent so record_hash reflects the source.
"""
from __future__ import annotations

import csv
import io
import json
from typing import Any

import pandas as pd
from pdd_ingestion.connectors.ogd_api import resolve_field_map

PARSED_COLUMNS = ["state", "district", "market", "commodity", "variety", "grade", "arrival_date_raw",
                  "min_price_raw", "max_price_raw", "modal_price_raw", "commodity_code", "unit",
                  "raw_file_id", "source_row_number"]

_TARGET = {"arrival_date": "arrival_date_raw", "min_price": "min_price_raw", "max_price": "max_price_raw",
           "modal_price": "modal_price_raw"}


def _to_text(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, float) and v != v:  # NaN
        return None
    s = str(v)
    return s if s.strip() != "" else None


def _rows_to_frame(rows: list[dict[str, Any]], raw_file_id: int) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=PARSED_COLUMNS)
    fmap = resolve_field_map(list(rows[0].keys()))
    unit_key = next((k for k in rows[0] if k.lower() in {"unit", "price_unit", "unit_of_price"}), None)
    out = []
    for i, r in enumerate(rows, start=1):
        rec: dict[str, Any] = {c: None for c in PARSED_COLUMNS}
        for canonical, source_key in fmap.items():
            rec[_TARGET.get(canonical, canonical)] = _to_text(r.get(source_key))
        rec["unit"] = _to_text(r.get(unit_key)) if unit_key else None
        rec["raw_file_id"] = raw_file_id
        rec["source_row_number"] = i
        out.append(rec)
    return pd.DataFrame(out, columns=PARSED_COLUMNS)


def parse_payload(body: bytes, file_format: str, raw_file_id: int) -> pd.DataFrame:
    if file_format == "json":
        payload = json.loads(body)
        rows = payload.get("records", []) if isinstance(payload, dict) else payload
        return _rows_to_frame(rows, raw_file_id)
    if file_format == "csv":
        text = body.decode("utf-8-sig", errors="replace")
        rows = list(csv.DictReader(io.StringIO(text)))
        return _rows_to_frame(rows, raw_file_id)
    raise ValueError(f"unsupported raw format {file_format}")
