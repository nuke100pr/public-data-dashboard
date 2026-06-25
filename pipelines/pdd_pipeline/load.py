"""ELT step inside PostgreSQL: COPY to staging -> merge -> summaries -> publish, in ONE transaction."""
from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pandas as pd
import psycopg

STAGE_COLUMNS = ("run_id", "arrival_date", "market_id", "commodity_id", "variety_id", "grade_id", "min_price",
                 "max_price", "modal_price", "price_unit_id", "quality_flags", "record_hash", "raw_file_id")


@dataclass
class LoadResult:
    dataset_version_id: int
    inserted: int
    updated: int
    unchanged: int


def _num(v: Any) -> Any:
    return None if v is None or (isinstance(v, float) and v != v) else v


def copy_to_staging(conn: psycopg.Connection, run_id: int, df: pd.DataFrame, *, truncate: bool = True) -> int:
    if truncate:
        conn.execute("DELETE FROM stg_market_prices WHERE run_id = %s", (run_id,))
    with conn.cursor().copy(f"COPY stg_market_prices ({', '.join(STAGE_COLUMNS)}) FROM STDIN") as copy:
        for r in df.itertuples(index=False):
            copy.write_row((run_id, r.arrival_date, int(r.market_id), int(r.commodity_id), int(r.variety_id),
                            int(r.grade_id), _num(r.min_price), _num(r.max_price), _num(r.modal_price),
                            int(r.price_unit_id), list(r.quality_flags), r.record_hash, int(r.raw_file_id)))
    return len(df)


def load_run(conn: psycopg.Connection, *, run_id: int, dataset_id: int, clean: pd.DataFrame | None,
             code_version: str, quality: dict[str, Any], transformations: list[dict[str, Any]],
             clean_chunks: Iterable[pd.DataFrame] | None = None) -> LoadResult:
    """Caller owns the transaction (conn.transaction()) so all of this commits or nothing does."""
    label = f"{datetime.now(UTC):%Y-%m-%dT%H:%M:%SZ}#run-{run_id}"
    v = conn.execute("""INSERT INTO dataset_versions (dataset_id, version_label, transform_code_version)
                        VALUES (%s, %s, %s) RETURNING dataset_version_id""",
                     (dataset_id, label, code_version)).fetchone()
    assert v is not None
    version_id = int(v["dataset_version_id"])
    conn.execute("DELETE FROM stg_market_prices WHERE run_id = %s", (run_id,))
    for chunk in ([clean] if clean is not None else []) if clean_chunks is None else clean_chunks:
        copy_to_staging(conn, run_id, chunk, truncate=False)
    span = conn.execute("""SELECT min(arrival_date) AS lo, max(arrival_date) AS hi,
                                  array_agg(DISTINCT raw_file_id) AS raw_ids
                           FROM stg_market_prices WHERE run_id = %s""", (run_id,)).fetchone()
    assert span is not None
    m = conn.execute("SELECT * FROM merge_staged_prices(%s, %s)", (run_id, version_id)).fetchone()
    assert m is not None
    conn.execute("SELECT refresh_summaries_for_version(%s)", (version_id,))
    changed = int(m["inserted"]) + int(m["updated"])
    if changed:
        conn.execute("""UPDATE dataset_versions SET status = 'superseded'
                        WHERE dataset_id = %s AND status = 'published'""", (dataset_id,))
    conn.execute(
        """UPDATE dataset_versions SET status = %s, published_at = CASE WHEN %s THEN now() END,
               min_arrival_date = %s, max_arrival_date = %s,
               rows_inserted = %s, rows_updated = %s, rows_unchanged = %s
           WHERE dataset_version_id = %s""",
        # A run that changed nothing does not replace the current published version.
        ("published" if changed else "superseded", bool(changed),
         span["lo"], span["hi"],
         m["inserted"], m["updated"], m["unchanged"], version_id))
    conn.execute(
        """INSERT INTO data_quality_reports (run_id, records_received, records_accepted, records_corrected,
               records_flagged, records_rejected, duplicates_exact, duplicates_conflicting, rule_counts,
               rejected_uri, new_provisional_entities)
           VALUES (%(run_id)s, %(received)s, %(accepted)s, %(corrected)s, %(flagged)s, %(rejected)s,
                   %(duplicates_exact)s, %(duplicates_conflicting)s, %(rule_counts)s, %(rejected_uri)s,
                   %(new_entities)s)
           ON CONFLICT (run_id) DO UPDATE SET records_received = EXCLUDED.records_received,
               records_accepted = EXCLUDED.records_accepted, records_corrected = EXCLUDED.records_corrected,
               records_flagged = EXCLUDED.records_flagged, records_rejected = EXCLUDED.records_rejected,
               duplicates_exact = EXCLUDED.duplicates_exact,
               duplicates_conflicting = EXCLUDED.duplicates_conflicting, rule_counts = EXCLUDED.rule_counts,
               rejected_uri = EXCLUDED.rejected_uri, new_provisional_entities = EXCLUDED.new_provisional_entities""",
        {**quality, "run_id": run_id, "rule_counts": json.dumps(quality["rule_counts"]),
         "new_entities": json.dumps(quality["new_entities"])})
    for t in transformations:
        conn.execute(
            """INSERT INTO data_transformations (run_id, step, engine, input_uris, output_uris, rows_in, rows_out,
                                                 code_version, params, started_at, finished_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (run_id, t["step"], t["engine"], t["input_uris"], t["output_uris"], t.get("rows_in"),
             t.get("rows_out"), code_version, json.dumps(t.get("params", {})), t["started_at"], t["finished_at"]))
    raw_ids = [int(x) for x in (span["raw_ids"] or []) if x is not None]
    conn.execute("UPDATE raw_files SET processing_status = 'processed' WHERE raw_file_id = ANY(%s)", (raw_ids,))
    conn.execute("UPDATE raw_files SET processing_status = 'processed' WHERE run_id = %s AND "
                 "processing_status = 'pending'", (run_id,))
    return LoadResult(version_id, int(m["inserted"]), int(m["updated"]), int(m["unchanged"]))
