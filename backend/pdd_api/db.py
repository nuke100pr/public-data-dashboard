"""SQLAlchemy engine/session + helpers for explicit SQL files."""
from __future__ import annotations

from collections.abc import Iterator
from functools import cache, lru_cache
from pathlib import Path
from typing import Any

from pdd_core.config import get_settings
from pdd_core.db import sqlalchemy_url
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

QUERY_DIR = Path(__file__).parent / "queries"


@lru_cache
def get_engine() -> Engine:
    s = get_settings()
    return create_engine(sqlalchemy_url(s.database_url), pool_pre_ping=True, pool_size=10, max_overflow=10,
                         connect_args={"options": f"-c search_path={s.db_schema},public -c statement_timeout=15000"})


@lru_cache
def _sessionmaker() -> sessionmaker:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = _sessionmaker()()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@cache
def sql(name: str) -> str:
    """Load a named query from queries/<name>.sql (names are code constants, never user input)."""
    return (QUERY_DIR / f"{name}.sql").read_text(encoding="utf-8")


def rows(db: Session, query: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    stmt = text(sql(query) if "\n" not in query and " " not in query else query)
    return [dict(r) for r in db.execute(stmt, params or {}).mappings().all()]


def one(db: Session, query: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
    r = rows(db, query, params)
    return r[0] if r else None
