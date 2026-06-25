"""Process one ingestion run: raw -> validated/rejected -> clean -> PostgreSQL (pandas engine).

Every step is recorded in data_transformations; the database load is a single transaction.
"""
from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from typing import Any

import pandas as pd
import psycopg
from pdd_core.config import get_settings
from pdd_core.db import connect
from pdd_core.storage import ObjectStore, lake_store, raw_store
from pdd_ingestion.metadata import runs
from pdd_ingestion.notify import alert
from pdd_ingestion.raw_storage.writer import read_raw

from . import rules as R
from .entities import resolve_entities
from .lake import write_run_layers
from .load import load_run
from .parse import parse_payload
from .quality import validate_and_clean

log = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


def flag_outliers(conn: psycopg.Connection, df: pd.DataFrame) -> pd.DataFrame:
    """R12: modal price outside [median/F, median*F] of the trailing window for that market+commodity.

    Flags only (never removes). Needs >= OUTLIER_MIN_HISTORY prior reporting days.
    """
    if df.empty:
        return df
    keys = df[["commodity_id", "market_id"]].drop_duplicates()
    min_date = pd.to_datetime(df["arrival_date"]).min().date()
    rows = conn.execute(
        """SELECT d.commodity_id, d.market_id,
                  percentile_cont(0.5) WITHIN GROUP (ORDER BY d.avg_modal_price) AS median_modal, count(*) AS n
           FROM daily_price_summaries d
           JOIN unnest(%s::int[], %s::int[]) AS k(c, m) ON d.commodity_id = k.c AND d.market_id = k.m
           WHERE d.arrival_date >= %s::date - %s AND d.arrival_date < %s AND d.avg_modal_price IS NOT NULL
           GROUP BY 1, 2""",
        (keys["commodity_id"].astype(int).tolist(), keys["market_id"].astype(int).tolist(), min_date,
         R.OUTLIER_WINDOW_DAYS, min_date)).fetchall()
    med = {(r["commodity_id"], r["market_id"]): float(r["median_modal"]) for r in rows
           if r["n"] >= R.OUTLIER_MIN_HISTORY}
    if not med:
        return df
    out = df.copy()

    def check(row: pd.Series) -> list[str]:
        m = med.get((int(row["commodity_id"]), int(row["market_id"])))
        v = row["modal_price"]
        if m and v == v and v is not None and not (m / R.OUTLIER_FACTOR <= v <= m * R.OUTLIER_FACTOR):
            return [*row["quality_flags"], "outlier_modal"]
        return row["quality_flags"]

    out["quality_flags"] = out.apply(check, axis=1)
    return out


def process_run(run_id: int, *, raw_file_ids: list[int] | None = None, final_status: str | None = None,
                raw: ObjectStore | None = None, lake: ObjectStore | None = None,
                ingest_date: date | None = None) -> dict[str, Any]:
    settings = get_settings()
    raw, lake = raw or raw_store(), lake or lake_store()
    conn = connect(autocommit=True)
    transformations: list[dict[str, Any]] = []
    try:
        run = conn.execute("""SELECT r.*, j.dataset_id, d.code AS dataset_code FROM ingestion_runs r
                              JOIN ingestion_jobs j USING (job_id) JOIN datasets d USING (dataset_id)
                              WHERE run_id = %s""", (run_id,)).fetchone()
        if run is None:
            raise LookupError(f"run {run_id} not found")
        if raw_file_ids is None:
            raw_file_ids = [r["raw_file_id"] for r in conn.execute(
                "SELECT raw_file_id FROM raw_files WHERE run_id = %s ORDER BY raw_file_id", (run_id,))]
        files = conn.execute("""SELECT raw_file_id, object_uri, file_format, processing_status FROM raw_files
                                WHERE raw_file_id = ANY(%s) ORDER BY raw_file_id""",
                             (list(set(raw_file_ids)),)).fetchall()
        # Pages identical to an earlier capture that was already processed add nothing new.
        files = [f for f in files if not (f["processing_status"] == "processed" and f["raw_file_id"] not in
                 {r["raw_file_id"] for r in conn.execute("SELECT raw_file_id FROM raw_files WHERE run_id = %s",
                                                          (run_id,))})]

        t0 = _now()
        frames = [parse_payload(read_raw(raw, f["object_uri"]), f["file_format"], f["raw_file_id"]) for f in files]
        parsed = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
        transformations.append({"step": "parse", "engine": "pandas", "input_uris": [f["object_uri"] for f in files],
                                "output_uris": [], "rows_in": len(parsed), "rows_out": len(parsed),
                                "started_at": t0, "finished_at": _now()})

        t1 = _now()
        if parsed.empty:
            q = None
            accepted = rejected = pd.DataFrame()
        else:
            q = validate_and_clean(parsed, ingest_date or run["created_at"].date())
            accepted, rejected = q.accepted, q.rejected
        transformations.append({"step": "validate", "engine": "pandas", "input_uris": [], "output_uris": [],
                                "rows_in": len(parsed), "rows_out": len(accepted), "started_at": t1,
                                "finished_at": _now(), "params": {"rules": list(R.RULES)}})

        with conn.transaction():
            t2 = _now()
            clean, ent = resolve_entities(conn, accepted)
            clean = flag_outliers(conn, clean)
            transformations.append({"step": "clean", "engine": "pandas", "input_uris": [], "output_uris": [],
                                    "rows_in": len(accepted), "rows_out": len(clean), "started_at": t2,
                                    "finished_at": _now()})
            t3 = _now()
            uris = write_run_layers(lake, run["dataset_code"], run_id, accepted, rejected, clean)
            transformations[-2]["output_uris"] = uris["validated"] + uris["rejected"]
            transformations[-1]["output_uris"] = uris["clean"]

            counts = q.counts if q else {}
            flags_counter: dict[str, int] = dict(counts)
            new_entity_rows = int(clean["quality_flags"].map(lambda f: "new_entity" in f).sum()) if not clean.empty else 0
            outliers = int(clean["quality_flags"].map(lambda f: "outlier_modal" in f).sum()) if not clean.empty else 0
            if new_entity_rows:
                flags_counter["new_entity"] = new_entity_rows
            if outliers:
                flags_counter["outlier_modal"] = outliers
            quality = {
                "received": q.received if q else 0,
                "accepted": len(clean),
                "corrected": q.corrected if q else 0,
                "flagged": int(clean["quality_flags"].map(bool).sum()) if not clean.empty else 0,
                "rejected": len(rejected),
                "duplicates_exact": q.duplicates_exact if q else 0,
                "duplicates_conflicting": q.duplicates_conflicting if q else 0,
                "rule_counts": flags_counter,
                "rejected_uri": uris["rejected"][0] if uris["rejected"] else None,
                "new_entities": ent["new_provisional_entities"],
            }
            transformations.append({"step": "load", "engine": "sql", "input_uris": uris["clean"],
                                    "output_uris": ["postgresql://pdd.market_prices"], "rows_in": len(clean),
                                    "started_at": t3, "finished_at": _now()})
            result = load_run(conn, run_id=run_id, dataset_id=run["dataset_id"], clean=clean,
                              code_version=settings.code_version, quality=quality,
                              transformations=transformations)
            status = final_status or "succeeded"
            runs.finish_run(conn, run_id, status, dataset_version_id=result.dataset_version_id)
        conn.execute("SELECT refresh_public_views()")
        stale = conn.execute("SELECT is_stale, lag_days FROM v_dataset_freshness WHERE dataset_id = %s",
                             (run["dataset_id"],)).fetchone()
        if stale and stale["is_stale"]:
            alert(f"Dataset {run['dataset_code']} is stale: last reported date is {stale['lag_days']} days old")
        return {"status": status, "run_id": run_id, "dataset_version_id": result.dataset_version_id,
                "inserted": result.inserted, "updated": result.updated, "unchanged": result.unchanged,
                **{k: v for k, v in quality.items() if k not in {"new_entities"}},
                "new_entities": ent["new_provisional_entities"]}
    except Exception as exc:
        log.exception("processing run %s failed", run_id)
        runs.finish_run(conn, run_id, "failed", error_class="permanent", error_message=f"pipeline: {exc}")
        alert(f"Pipeline failed for run {run_id}: {exc}")
        raise
    finally:
        conn.close()
