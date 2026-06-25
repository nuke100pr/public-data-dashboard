"""Client for the data.gov.in Open Government Data (OGD) resource API.

GET {base}/resource/{resource_id}?api-key=…&format=json&offset=…&limit=…&filters[field]=value

Design notes (see documentation/data-lineage/ingestion-architecture.md):
* The response body is returned byte-for-byte so the raw layer stores exactly what was sent.
* The API key is never logged or stored: `redacted_url` replaces it.
* Transient errors (timeouts, 429, 5xx) are retried with exponential back-off + jitter and
  `Retry-After`; permanent errors (401/403/404, malformed JSON) raise immediately.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from urllib.parse import urlencode

import httpx
from tenacity import (
    RetryCallState,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

log = logging.getLogger(__name__)

# Canonical field -> accepted source spellings (compared case-insensitively).
FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "state": ("state",),
    "district": ("district",),
    "market": ("market",),
    "commodity": ("commodity",),
    "variety": ("variety",),
    "grade": ("grade",),
    "arrival_date": ("arrival_date", "arrival date", "date"),
    "min_price": ("min_price", "min_x0020_price", "min price"),
    "max_price": ("max_price", "max_x0020_price", "max price"),
    "modal_price": ("modal_price", "modal_x0020_price", "modal price"),
    "commodity_code": ("commodity_code",),
}
REQUIRED_FIELDS = ("state", "district", "market", "commodity", "arrival_date",
                   "min_price", "max_price", "modal_price")
DATE_FILTER_FORMATS = ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y")


class TransientSourceError(Exception):
    """Worth retrying: timeout, connection error, 429, 5xx."""

    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class PermanentSourceError(Exception):
    """Not worth retrying: bad key, missing resource, contract drift, malformed response."""


@dataclass
class Page:
    body: bytes
    payload: dict[str, Any]
    redacted_url: str
    params: dict[str, Any]
    status: int
    records: list[dict[str, Any]] = field(default_factory=list)

    @property
    def total(self) -> int | None:
        value = self.payload.get("total")
        try:
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None


def resolve_field_map(source_fields: list[str]) -> dict[str, str]:
    """Map canonical names to the exact source field ids present in a response."""
    lowered = {f.lower(): f for f in source_fields}
    mapping: dict[str, str] = {}
    for canonical, spellings in FIELD_ALIASES.items():
        for spelling in spellings:
            if spelling in lowered:
                mapping[canonical] = lowered[spelling]
                break
    return mapping


def _wait(retry_state: RetryCallState) -> float:
    exc = retry_state.outcome.exception() if retry_state.outcome else None
    if isinstance(exc, TransientSourceError) and exc.retry_after:
        return min(exc.retry_after, 120.0)
    return wait_exponential_jitter(initial=1, max=30)(retry_state)


class OGDClient:
    def __init__(self, base_url: str, api_key: str, resource_id: str, *, throttle_seconds: float = 1.0,
                 timeout_seconds: float = 60.0, max_retries: int = 5,
                 transport: httpx.BaseTransport | None = None):
        if not api_key:
            raise PermanentSourceError("OGD_API_KEY is not set")
        if not resource_id:
            raise PermanentSourceError("OGD resource id is not set")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.resource_id = resource_id
        self.throttle_seconds = throttle_seconds
        self.max_retries = max_retries
        self._last_request = 0.0
        self._http = httpx.Client(timeout=httpx.Timeout(timeout_seconds, connect=10.0),
                                  headers={"User-Agent": "public-data-dashboard/0.1 (+open data research)"},
                                  transport=transport, follow_redirects=False)

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> OGDClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------------ requests
    def _url(self, params: dict[str, Any], redact: bool) -> str:
        query = {"api-key": "REDACTED" if redact else self.api_key, "format": "json", **params}
        return f"{self.base_url}/resource/{self.resource_id}?{urlencode(query)}"

    def _throttle(self) -> None:
        wait = self.throttle_seconds - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.monotonic()

    def fetch_page(self, offset: int, limit: int, filters: dict[str, str] | None = None) -> Page:
        params: dict[str, Any] = {"offset": offset, "limit": limit}
        for key, value in (filters or {}).items():
            params[f"filters[{key}]"] = value

        @retry(retry=retry_if_exception_type(TransientSourceError), wait=_wait,
               stop=stop_after_attempt(self.max_retries), reraise=True)
        def _do() -> Page:
            self._throttle()
            try:
                resp = self._http.get(self._url(params, redact=False))
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                raise TransientSourceError(f"{type(exc).__name__}: {exc}") from exc
            if resp.status_code == 429 or resp.status_code >= 500:
                retry_after = resp.headers.get("Retry-After")
                raise TransientSourceError(f"HTTP {resp.status_code}",
                                           float(retry_after) if retry_after and retry_after.isdigit() else None)
            if resp.status_code != 200:
                raise PermanentSourceError(f"HTTP {resp.status_code} for {self._url(params, redact=True)}")
            try:
                payload = json.loads(resp.content)
            except json.JSONDecodeError as exc:
                raise PermanentSourceError("response is not JSON") from exc
            if not isinstance(payload, dict) or not isinstance(payload.get("records", []), list):
                raise PermanentSourceError("unexpected response shape (no 'records' list)")
            if str(payload.get("status", "ok")).lower() == "error":
                raise PermanentSourceError(f"API error: {payload.get('message')}")
            return Page(body=resp.content, payload=payload, redacted_url=self._url(params, redact=True),
                        params=params, status=resp.status_code, records=payload.get("records", []))

        return _do()

    def iter_pages(self, limit: int, filters: dict[str, str] | None = None, max_pages: int = 10_000):
        """Yield pages until a short or empty page. Offset paging; `total` is informative only."""
        offset = 0
        for _ in range(max_pages):
            page = self.fetch_page(offset, limit, filters)
            yield page
            if len(page.records) < limit:
                return
            offset += limit
        raise PermanentSourceError(f"more than {max_pages} pages; refusing to continue")

    # ------------------------------------------------------------------ probe
    def probe(self, sample_date: date | None = None) -> dict[str, Any]:
        """Verify the resource before ingestion is allowed. Returns api_params to store on the dataset.

        Checks: response shape, required fields present (contract), paging works,
        and which date format the server-side `arrival_date` filter accepts.
        """
        first = self.fetch_page(0, 5)
        fields = [f.get("id") or f.get("name") for f in first.payload.get("field", []) if isinstance(f, dict)]
        if not fields and first.records:
            fields = list(first.records[0].keys())
        field_map = resolve_field_map([f for f in fields if f])
        missing = [f for f in REQUIRED_FIELDS if f not in field_map]
        if missing:
            raise PermanentSourceError(f"source contract drift: missing fields {missing}; got {fields}")
        if not first.records:
            raise PermanentSourceError("resource returned no records")
        second = self.fetch_page(5, 5)
        paging_ok = not second.records or second.records != first.records

        # Find the date filter format using a date we know exists (from the sample).
        date_field = field_map["arrival_date"]
        known = str(first.records[0].get(date_field, "")).strip()
        filter_format = None
        for fmt in DATE_FILTER_FORMATS:
            try:
                d = sample_date or _parse_date(known)
            except ValueError:
                break
            candidate = d.strftime(fmt)
            if self.fetch_page(0, 1, {date_field: candidate}).records:
                filter_format = fmt
                break
        if filter_format is None:
            raise PermanentSourceError("server-side date filter did not match any supported format")
        return {
            "field_map": field_map,
            "date_filter_field": date_field,
            "date_filter_format": filter_format,
            "paging_ok": paging_ok,
            "total_reported": first.total,
            "sample_fields": fields,
        }


def _parse_date(text: str) -> date:
    from datetime import datetime

    for fmt in DATE_FILTER_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unparseable date {text!r}")
