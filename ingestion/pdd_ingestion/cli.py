"""`pdd` command line: migrate, probe, ingest, backfill, register CSV, reprocess, worker, maintenance."""
from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from pathlib import Path

import typer
from pdd_core.config import get_settings
from pdd_core.db import connect

app = typer.Typer(help="Public Data Dashboard operations", no_args_is_help=True)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


def _print(obj: object) -> None:
    typer.echo(json.dumps(obj, indent=2, default=str))


@app.command()
def migrate() -> None:
    """Apply database migrations (idempotent)."""
    from pdd_core.migrate import apply_migrations

    _print({"applied": apply_migrations(get_settings().database_url)})


@app.command()
def probe(dataset: str = "agmarknet_daily_prices", resource_id: str = typer.Option("", help="overrides OGD_RESOURCE_ID")) -> None:
    """Verify the OGD resource (fields, paging, date filter) and record it on the dataset."""
    from .connectors.ogd_api import OGDClient
    from .metadata import runs

    s = get_settings()
    rid = resource_id or s.ogd_resource_id
    with OGDClient(s.ogd_base_url, s.ogd_api_key, rid, throttle_seconds=s.ogd_throttle_seconds) as client:
        report = client.probe()
    conn = connect(autocommit=True)
    try:
        ds = runs.get_dataset(conn, dataset)
        runs.mark_resource_verified(conn, ds["dataset_id"], rid, report)
    finally:
        conn.close()
    _print({"verified": True, "resource_id": rid, **report})


@app.command()
def ingest(job: str = "ogd_daily_prices_incremental",
           start: str | None = typer.Option(None, "--from", help="YYYY-MM-DD; default = planned window"),
           end: str | None = typer.Option(None, "--to")) -> None:
    """Run one ingestion now (fetch -> raw -> pipeline)."""
    from .service import run_ingestion

    res = run_ingestion(job, date.fromisoformat(start) if start else None, date.fromisoformat(end) if end else None)
    _print(res.__dict__)


@app.command()
def backfill(start: str = typer.Option(..., "--from"), end: str = typer.Option(..., "--to"),
             chunk_days: int = 31) -> None:
    """Backfill history through the API in month-sized runs (resumable: finished windows are skipped)."""
    from .service import run_ingestion

    d0, d1 = date.fromisoformat(start), date.fromisoformat(end)
    conn = connect(autocommit=True)
    done = {(r["window_start"], r["window_end"]) for r in conn.execute(
        """SELECT window_start, window_end FROM ingestion_runs r JOIN ingestion_jobs j USING (job_id)
           WHERE j.name = 'ogd_daily_prices_backfill' AND r.status = 'succeeded'""")}
    conn.close()
    cur = d0
    while cur <= d1:
        stop = min(cur + timedelta(days=chunk_days - 1), d1)
        if (cur, stop) in done:
            typer.echo(f"skip {cur}..{stop} (already succeeded)")
        else:
            res = run_ingestion("ogd_daily_prices_backfill", cur, stop, trigger="backfill")
            typer.echo(f"{cur}..{stop}: {res.status} pages={res.pages} records={res.records}")
        cur = stop + timedelta(days=1)


@app.command("register-csv")
def register_csv_cmd(path: Path, source_url: str = typer.Option(..., help="official download URL of this file")) -> None:
    """Load an officially downloaded CSV (backfill) through raw -> pipeline."""
    from .connectors.bulk_csv import register_csv

    _print(register_csv(path, source_url))


@app.command()
def reprocess(run_id: int) -> None:
    """Re-run the pipeline for a run from its raw files (e.g. after a cleaning-rule change)."""
    from pdd_pipeline.process import process_run

    _print(process_run(run_id))


@app.command()
def worker() -> None:
    """Start the scheduler worker (scheduled jobs + queued manual runs)."""
    from .scheduling.worker import run_worker

    run_worker()


@app.command()
def maintenance() -> None:
    """Retention: expire exports/sessions, purge soft-deleted users, delete expired export files."""
    from pdd_core.storage import export_store

    conn = connect(autocommit=True)
    try:
        expired = conn.execute("""SELECT export_id, object_uri FROM export_jobs
                                  WHERE status = 'ready' AND expires_at < now()""").fetchall()
        store = export_store()
        for e in expired:
            if e["object_uri"]:
                store.delete(store.key_from_uri(e["object_uri"]))
        _print(conn.execute("SELECT purge_expired_data() AS r").fetchone()["r"])
    finally:
        conn.close()


@app.command("serve-api")
def serve_api(host: str = "127.0.0.1", port: int = 8000) -> None:
    import uvicorn

    uvicorn.run("pdd_api.main:app", host=host, port=port, proxy_headers=True)


if __name__ == "__main__":
    app()
