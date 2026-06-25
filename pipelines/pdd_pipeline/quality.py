"""Validation + cleaning (pandas reference implementation of rules R01–R10).

Input: parsed source strings. Output:
  accepted  — typed, normalised rows with quality_flags and record_hash
  rejected  — source rows with reject_reasons
  counts    — rule counts for the data-quality report
Corrections are formatting-only; no value is invented or changed.
"""
from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
from pdd_core.normalise import is_missing, normalise_name

from . import rules as R


@dataclass
class QualityResult:
    accepted: pd.DataFrame
    rejected: pd.DataFrame
    counts: Counter = field(default_factory=Counter)
    received: int = 0
    corrected: int = 0
    duplicates_exact: int = 0
    duplicates_conflicting: int = 0


def record_hash(row: pd.Series) -> bytes:
    """sha256 over SOURCE strings joined by U+241F; None -> empty. Matches the Spark implementation."""
    parts = ["" if is_missing(row[c]) else str(row[c])
             for c in R.HASH_COLUMNS]
    return hashlib.sha256("\u241f".join(parts).encode("utf-8")).digest()


def parse_date(text: str | None) -> date | None:
    if is_missing(text):
        return None
    t = str(text).strip()
    for fmt in R.DATE_FORMATS:
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            continue
    return None


def _clean_price(series: pd.Series) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Returns (numeric value or NaN, was_unparseable, was_reformatted)."""
    text = series.astype("string")
    stripped = text.str.replace(R.PRICE_STRIP_PATTERN, "", regex=True)
    value = pd.to_numeric(stripped, errors="coerce")
    present = text.notna() & (text.str.strip() != "")
    unparseable = present & value.isna()
    reformatted = present & value.notna() & (stripped != text.str.strip())
    return value.astype("float64"), unparseable.fillna(False), reformatted.fillna(False)


def validate_and_clean(parsed: pd.DataFrame, ingest_date: date | None = None) -> QualityResult:
    ingest_date = ingest_date or date.today()
    df = parsed.copy().reset_index(drop=True)
    n = len(df)
    result = QualityResult(accepted=pd.DataFrame(), rejected=pd.DataFrame(), received=n)
    reasons: list[list[str]] = [[] for _ in range(n)]
    flags: list[list[str]] = [[] for _ in range(n)]
    corrected = np.zeros(n, dtype=bool)

    def reject(mask: pd.Series | np.ndarray, reason: str) -> None:
        for i in np.flatnonzero(np.asarray(mask, dtype=bool)):
            reasons[i].append(reason)

    def flag(mask: pd.Series | np.ndarray, reason: str) -> None:
        for i in np.flatnonzero(np.asarray(mask, dtype=bool)):
            flags[i].append(reason)

    # Normalised names (formatting-only correction). R01 uses the normalised value.
    for col in R.SOURCE_TEXT_COLUMNS:
        df[f"{col}_n"] = df[col].map(normalise_name)
        raw_upper = df[col].astype("string").str.strip().str.upper()
        corrected |= (df[f"{col}_n"].notna() & (df[f"{col}_n"].astype("string") != raw_upper)).fillna(False).to_numpy()
    for col in ("variety_n", "grade_n"):
        df[col] = df[col].fillna(R.UNSPECIFIED)

    # R01 required
    missing = np.zeros(n, dtype=bool)
    for col in R.REQUIRED:
        target = f"{col}_n" if col in R.SOURCE_TEXT_COLUMNS else col
        missing |= df[target].isna().to_numpy()
    reject(missing, "missing_required")

    # R02 / R03 dates
    df["arrival_date"] = df["arrival_date_raw"].map(parse_date)
    bad_date = df["arrival_date_raw"].notna() & df["arrival_date"].isna()
    reject(bad_date, "bad_date")
    corrected |= (df["arrival_date"].notna() & ~df["arrival_date_raw"].astype("string").str.strip()
                  .str.fullmatch(r"\d{2}/\d{2}/\d{4}").fillna(False)).to_numpy()
    upper = ingest_date + timedelta(days=R.MAX_FUTURE_DAYS)
    out_of_range = df["arrival_date"].map(lambda d: d is not None and not (R.MIN_DATE <= d <= upper))
    reject(out_of_range, "date_out_of_range")

    # R06 / R04 / R05 prices
    any_price = np.zeros(n, dtype=bool)
    non_positive = np.zeros(n, dtype=bool)
    for col in R.PRICE_COLUMNS:
        value, unparseable, reformatted = _clean_price(df[f"{col}_raw"])
        flag(unparseable, "price_unparseable")
        corrected |= reformatted.to_numpy()
        non_positive |= (value <= 0).fillna(False).to_numpy()
        df[col] = value.where(value > 0)          # non-positive never stored (row rejected below)
        any_price |= value.notna().to_numpy()
    reject(~any_price, "no_price")
    reject(non_positive, "price_non_positive")

    # R07 order: min <= modal <= max where present
    lo, mid, hi = df["min_price"], df["modal_price"], df["max_price"]
    disorder = ((lo > mid) | (mid > hi) | (lo > hi)).fillna(False)
    flag(disorder, "price_order")

    # R08 unit
    unit = df["unit"].map(lambda u: R.DEFAULT_UNIT if is_missing(u) else _unit_code(u))
    reject(unit.isna(), "unknown_unit")
    df["price_unit"] = unit

    df["record_hash"] = df.apply(record_hash, axis=1)
    df["reject_reasons"] = reasons
    df["quality_flags"] = flags
    df["corrected"] = corrected

    rejected = df[df["reject_reasons"].map(bool)].copy()
    ok = df[~df["reject_reasons"].map(bool)].copy()

    # R09 exact duplicates (all source fields identical) -> keep first
    dup_exact = ok.duplicated(subset=list(R.HASH_COLUMNS), keep="first")
    result.duplicates_exact = int(dup_exact.sum())
    ok = ok[~dup_exact]

    # R10 conflicting duplicates: same natural key, different source values -> quarantine all copies
    key_hashes = ok.groupby(list(R.NATURAL_KEY), dropna=False)["record_hash"].transform("nunique")
    conflict = key_hashes > 1
    result.duplicates_conflicting = int(conflict.sum())
    conflicted = ok[conflict].copy()
    conflicted["reject_reasons"] = conflicted["reject_reasons"].map(lambda r: [*r, "duplicate_conflict"])
    ok = ok[~conflict]
    rejected = pd.concat([rejected, conflicted], ignore_index=True)

    counts: Counter = Counter()
    for r in rejected["reject_reasons"]:
        counts.update(r)
    for f in ok["quality_flags"]:
        counts.update(f)
    if result.duplicates_exact:
        counts["duplicate_exact"] = result.duplicates_exact
    result.counts = counts
    result.corrected = int(ok["corrected"].sum())
    result.accepted = ok.reset_index(drop=True)
    result.rejected = rejected.reset_index(drop=True)
    return result


def _unit_code(text: str) -> str | None:
    t = (normalise_name(text) or "").replace(" /", "/").replace("/ ", "/")
    if t in {"RS QUINTAL", "RS/QUINTAL", "RS / QUINTAL", "INR/QUINTAL", "RUPEES PER QUINTAL", "INR_PER_QUINTAL",
             "INR PER QUINTAL", "RS PER QUINTAL"}:
        return "INR_PER_QUINTAL"
    return None
