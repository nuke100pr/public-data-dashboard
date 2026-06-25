"""Commodity / market search: OpenSearch when configured and healthy, PostgreSQL pg_trgm otherwise (AD-6)."""
from __future__ import annotations

import logging
import os
import time
from typing import Any

import httpx
from sqlalchemy.orm import Session

from .db import rows

log = logging.getLogger(__name__)
_down_until = 0.0


def _opensearch_url() -> str | None:
    return os.environ.get("OPENSEARCH_URL") or None


def search_commodities(db: Session, q: str, limit: int = 10) -> tuple[list[dict[str, Any]], str]:
    global _down_until
    url = _opensearch_url()
    if url and time.monotonic() > _down_until:
        try:
            body = {"size": limit, "query": {"bool": {"should": [
                        {"match_phrase_prefix": {"name": {"query": q, "boost": 3}}},
                        {"match": {"aliases": {"query": q, "fuzziness": "AUTO", "boost": 2}}},
                        {"match": {"name": {"query": q, "fuzziness": "AUTO"}}}],
                    "minimum_should_match": 1}},
                    "sort": ["_score", {"market_count": "desc"}]}
            r = httpx.post(f"{url.rstrip('/')}/pdd-commodities/_search", json=body, timeout=1.5)
            r.raise_for_status()
            hits = [{**h["_source"], "score": h["_score"]} for h in r.json()["hits"]["hits"]]
            return hits, "opensearch"
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            log.warning("OpenSearch unavailable (%s); falling back to PostgreSQL for 60 s", exc)
            _down_until = time.monotonic() + 60
    found = rows(db, "commodity_search", {"q": q})
    seen: dict[int, dict[str, Any]] = {}
    for r in found:
        if r["commodity_id"] not in seen:
            seen[r["commodity_id"]] = {"commodity_id": r["commodity_id"], "name": r["name"],
                                       "category": r["category"], "matched_alias": r["matched_alias"],
                                       "market_count": r["market_count"],
                                       "last_reported_date": r["last_reported_date"], "score": float(r["score"])}
        if len(seen) >= limit:
            break
    return list(seen.values()), "postgresql"
