"""Admin alerts: webhook (Slack/Teams/generic JSON) if configured, always logged."""
from __future__ import annotations

import logging

import httpx
from pdd_core.config import get_settings

log = logging.getLogger("pdd.alerts")


def alert(message: str) -> None:
    log.warning("ALERT: %s", message)
    url = get_settings().alert_webhook_url
    if not url:
        return
    try:
        httpx.post(url, json={"text": message}, timeout=10)
    except httpx.HTTPError as exc:  # alerts must never break ingestion
        log.error("alert webhook failed: %s", exc)
