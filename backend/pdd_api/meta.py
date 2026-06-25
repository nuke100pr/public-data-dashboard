"""The `meta` block attached to every data response: source, licence, version, freshness (Feature 14)."""
from __future__ import annotations

import time
from typing import Any

from sqlalchemy.orm import Session

from .db import rows

NOTICE = ("Government-reported wholesale prices for the reporting dates shown — not live or guaranteed "
          "trading prices. Missing reports are shown as missing, never as zero.")
_cache: dict[str, Any] = {"at": 0.0, "value": None}


def dataset_meta(db: Session, dataset_code: str = "agmarknet_daily_prices") -> dict[str, Any]:
    if _cache["value"] is not None and time.monotonic() - _cache["at"] < 30:
        return _cache["value"]
    r = rows(db, """SELECT f.*, d.limitations, d.coverage_notes FROM v_dataset_freshness f
                    JOIN datasets d USING (dataset_id) WHERE f.code = :code""", {"code": dataset_code})
    if not r:
        return {"notice": NOTICE}
    f = r[0]
    value = {
        "source": f["organisation"], "dataset": f["title"], "dataset_url": f["original_url"],
        "licence": f["licence_name"], "licence_url": f["licence_url"],
        "dataset_version_id": f["current_version_id"],
        "last_reported_date": f["last_reported_date"], "last_ingested_at": f["last_ingested_at"],
        "is_stale": f["is_stale"], "price_unit": "INR per quintal (100 kg)",
        "limitations": f["limitations"], "notice": NOTICE,
    }
    _cache.update(at=time.monotonic(), value=value)
    return value


def envelope(db: Session, data: Any, **extra: Any) -> dict[str, Any]:
    return {"data": data, "meta": {**dataset_meta(db), **extra}}
