"""PostgreSQL access for ETL and scripts (psycopg 3). The API uses SQLAlchemy on the same URL."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row

from .config import get_settings


def connect(url: str | None = None, autocommit: bool = False) -> psycopg.Connection:
    settings = get_settings()
    conn = psycopg.connect(url or settings.database_url, autocommit=autocommit, row_factory=dict_row)
    conn.execute(f"SET search_path = {settings.db_schema}, public")
    if not autocommit:
        conn.commit()
    return conn


@contextmanager
def transaction(url: str | None = None) -> Iterator[psycopg.Connection]:
    """One connection, one transaction: commit on success, rollback on error."""
    conn = connect(url)
    try:
        with conn.transaction():
            yield conn
    finally:
        conn.close()


def sqlalchemy_url(url: str | None = None) -> str:
    raw = url or get_settings().database_url
    return raw.replace("postgresql://", "postgresql+psycopg://", 1).replace("postgres://", "postgresql+psycopg://", 1)
