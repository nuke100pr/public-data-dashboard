"""Minimal SQL-file migration runner (see ADR-007).

Applies databases/postgresql/schema/NNN_*.sql in order, once each, recording them in
public.pdd_schema_migrations with a checksum. Files numbered 010+ are idempotent seed files
and are re-applied when their checksum changes.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import psycopg

SCHEMA_DIR = Path(__file__).resolve().parents[2] / "databases" / "postgresql" / "schema"


def apply_migrations(url: str, schema_dir: Path = SCHEMA_DIR) -> list[str]:
    applied: list[str] = []
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS public.pdd_schema_migrations (
                            filename text PRIMARY KEY, checksum text NOT NULL,
                            applied_at timestamptz NOT NULL DEFAULT now())""")
        done = dict(conn.execute("SELECT filename, checksum FROM public.pdd_schema_migrations").fetchall())
        for path in sorted(schema_dir.glob("[0-9][0-9][0-9]_*.sql")):
            sql = path.read_text(encoding="utf-8")
            checksum = hashlib.sha256(sql.encode()).hexdigest()
            rerunnable = int(path.name[:3]) >= 10 or path.name.startswith("003_")
            if path.name in done and (done[path.name] == checksum or not rerunnable):
                if done[path.name] != checksum:
                    raise RuntimeError(f"{path.name} changed after being applied; add a new migration instead")
                continue
            with conn.transaction():
                conn.execute(sql)  # type: ignore[arg-type]
                conn.execute("""INSERT INTO public.pdd_schema_migrations (filename, checksum) VALUES (%s, %s)
                                ON CONFLICT (filename) DO UPDATE SET checksum = EXCLUDED.checksum,
                                applied_at = now()""", (path.name, checksum))
            applied.append(path.name)
    return applied
