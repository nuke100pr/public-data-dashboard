"""Validation rule catalogue — shared constants for the pandas and PySpark implementations.

Rule IDs and reason codes appear in data_quality_reports.rule_counts and rejected Parquet files.
"""
from __future__ import annotations

from datetime import date

SOURCE_TEXT_COLUMNS = ("state", "district", "market", "commodity", "variety", "grade")
PRICE_COLUMNS = ("min_price", "max_price", "modal_price")
NATURAL_KEY = ("arrival_date", "state_n", "district_n", "market_n", "commodity_n", "variety_n", "grade_n")
HASH_COLUMNS = ("state", "district", "market", "commodity", "variety", "grade", "arrival_date_raw",
                "min_price_raw", "max_price_raw", "modal_price_raw")

DATE_FORMATS = ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y")
MIN_DATE = date(2000, 1, 1)
MAX_FUTURE_DAYS = 1
UNSPECIFIED = "UNSPECIFIED"
KNOWN_UNITS = {"INR_PER_QUINTAL"}
DEFAULT_UNIT = "INR_PER_QUINTAL"

# Outlier band (R12): modal price outside [median / F, median * F] of the trailing window.
OUTLIER_FACTOR = 5.0
OUTLIER_WINDOW_DAYS = 90
OUTLIER_MIN_HISTORY = 10

RULES: dict[str, dict[str, str]] = {
    "R01": {"reason": "missing_required", "action": "reject"},
    "R02": {"reason": "bad_date", "action": "reject"},
    "R03": {"reason": "date_out_of_range", "action": "reject"},
    "R04": {"reason": "no_price", "action": "reject"},
    "R05": {"reason": "price_non_positive", "action": "reject"},
    "R06": {"reason": "price_unparseable", "action": "flag"},
    "R07": {"reason": "price_order", "action": "flag"},
    "R08": {"reason": "unknown_unit", "action": "reject"},
    "R09": {"reason": "duplicate_exact", "action": "drop"},
    "R10": {"reason": "duplicate_conflict", "action": "reject"},
    "R11": {"reason": "new_entity", "action": "flag"},
    "R12": {"reason": "outlier_modal", "action": "flag"},
}
REQUIRED = ("state", "district", "market", "commodity", "arrival_date_raw")

# Characters stripped from numeric text before parsing ("1,200" -> "1200", "₹ 1200" -> "1200").
PRICE_STRIP_PATTERN = r"[,\s₹]|Rs\.?"
