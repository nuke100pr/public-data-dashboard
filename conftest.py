"""Shared pytest fixtures.

DB tests need TEST_DATABASE_URL pointing at a PostgreSQL 16 server where the user may CREATE DATABASE,
e.g. postgresql://pdd:pdd@localhost:5432/postgres. Each test module gets a fresh database.

All records used in tests are SYNTHETIC (markets named 'TEST …'); they exist only to exercise code.
"""
from __future__ import annotations

import json
import os
import uuid
from collections.abc import Iterator
from urllib.parse import parse_qs, urlparse

import httpx
import psycopg
import pytest

ADMIN_URL = os.environ.get("TEST_DATABASE_URL")


def _db_url(base: str, name: str) -> str:
    p = urlparse(base)
    return p._replace(path=f"/{name}").geturl()


@pytest.fixture(scope="module")
def database_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """A fresh database per test module, so suites cannot see each other's rows."""
    if not ADMIN_URL:
        pytest.skip("TEST_DATABASE_URL not set")
    name = f"pdd_test_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(ADMIN_URL, autocommit=True) as c:
        c.execute(f'CREATE DATABASE "{name}"')
    url = _db_url(ADMIN_URL, name)
    from pdd_core.migrate import apply_migrations

    apply_migrations(url)
    root = tmp_path_factory.mktemp("stores")
    os.environ.update({
        "DATABASE_URL": url,
        "RAW_STORE_URI": f"file://{root}/raw",
        "LAKE_STORE_URI": f"file://{root}/lake",
        "EXPORT_STORE_URI": f"file://{root}/exports",
        "OGD_API_KEY": "test-key",
        "OGD_RESOURCE_ID": "00000000-test-resource",
        "OGD_THROTTLE_SECONDS": "0",
        "JWT_SECRET": "test-secret-test-secret-test-secret",
        "ADMIN_EMAILS": "admin@example.org",
    })
    from pdd_core.config import get_settings

    get_settings.cache_clear()
    from pdd_api import db as api_db
    from pdd_api import meta

    api_db.get_engine.cache_clear()
    api_db._sessionmaker.cache_clear()
    meta._cache["value"] = None
    yield url
    api_db.get_engine().dispose()
    with psycopg.connect(ADMIN_URL, autocommit=True) as c:
        c.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


# ----------------------------------------------------------------- fake OGD API
def synthetic_records(day: str, n_markets: int = 3, price_shift: int = 0) -> list[dict]:
    """SYNTHETIC rows in the OGD field layout. Not real prices."""
    rows = []
    for i in range(n_markets):
        rows.append({"state": "Test State", "district": "Test District", "market": f"TEST MARKET {chr(65 + i)}",
                     "commodity": "Tomato", "variety": "Hybrid", "grade": "FAQ", "arrival_date": day,
                     "min_price": str(1000 + 100 * i + price_shift), "max_price": str(1400 + 100 * i + price_shift),
                     "modal_price": str(1200 + 100 * i + price_shift)})
    return rows


class FakeOGD:
    """httpx transport emulating paging + filters[arrival_date] (DD/MM/YYYY)."""

    def __init__(self, data: dict[str, list[dict]], fail_first: int = 0, status: int = 200):
        self.data, self.fail_first, self.status, self.calls = data, fail_first, status, 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        if self.fail_first > 0:
            self.fail_first -= 1
            return httpx.Response(503)
        if self.status != 200:
            return httpx.Response(self.status)
        q = {k: v[0] for k, v in parse_qs(urlparse(str(request.url)).query).items()}
        day = q.get("filters[arrival_date]")
        rows = self.data.get(day, []) if day else [r for v in self.data.values() for r in v]
        off, lim = int(q.get("offset", 0)), int(q.get("limit", 10))
        page = rows[off:off + lim]
        body = {"status": "ok", "total": len(rows), "count": len(page), "offset": off, "limit": lim,
                "field": [{"id": k, "name": k} for k in (rows[0].keys() if rows else [])], "records": page}
        return httpx.Response(200, content=json.dumps(body).encode())

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)


@pytest.fixture
def fake_ogd_factory():
    return FakeOGD
