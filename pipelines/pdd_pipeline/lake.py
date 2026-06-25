"""Parquet layers in the lake store (validated, rejected, clean, aggregated)."""
from __future__ import annotations

import io

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from pdd_core.storage import ObjectStore

CLEAN_COLUMNS = ["arrival_date", "state_id", "district_id", "market_id", "commodity_id", "variety_id", "grade_id",
                 "min_price", "max_price", "modal_price", "price_unit_id", "quality_flags", "record_hash",
                 "raw_file_id", "source_row_number"]


def to_parquet_bytes(df: pd.DataFrame) -> bytes:
    frame = df.copy()
    for col in frame.columns:
        if frame[col].map(lambda v: isinstance(v, bytes)).any():
            frame[col] = frame[col].map(lambda v: v.hex() if isinstance(v, bytes) else v)
    buf = io.BytesIO()
    pq.write_table(pa.Table.from_pandas(frame, preserve_index=False), buf, compression="snappy")
    return buf.getvalue()


def read_parquet(store: ObjectStore, key: str) -> pd.DataFrame:
    return pq.read_table(io.BytesIO(store.get(key))).to_pandas()


def write_run_layers(store: ObjectStore, dataset_code: str, run_id: int, validated: pd.DataFrame,
                     rejected: pd.DataFrame, clean: pd.DataFrame) -> dict[str, list[str]]:
    """Validated/rejected per run; clean per run AND per (year, month) partition for engines to read."""
    out: dict[str, list[str]] = {"validated": [], "rejected": [], "clean": []}
    out["validated"].append(store.put(f"validated/dataset={dataset_code}/run_id={run_id}/part-0.parquet",
                                      to_parquet_bytes(validated), overwrite=True))
    if not rejected.empty:
        out["rejected"].append(store.put(f"rejected/dataset={dataset_code}/run_id={run_id}/part-0.parquet",
                                         to_parquet_bytes(rejected), overwrite=True))
    if not clean.empty:
        c = clean[CLEAN_COLUMNS].copy()
        c["year"] = pd.to_datetime(c["arrival_date"]).dt.year
        c["month"] = pd.to_datetime(c["arrival_date"]).dt.month
        for (y, m), part in c.groupby(["year", "month"]):
            key = f"clean/dataset={dataset_code}/year={y}/month={m:02d}/run_id={run_id}.parquet"
            out["clean"].append(store.put(key, to_parquet_bytes(part.drop(columns=["year", "month"])),
                                          overwrite=True))
    return out
