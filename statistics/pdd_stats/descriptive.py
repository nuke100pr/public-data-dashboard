"""Descriptive statistics with plain-language explanations (Feature 11)."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd


def _r(x: float | None, nd: int = 2) -> float | None:
    return None if x is None or not np.isfinite(x) else round(float(x), nd)


def describe_series(dates: list, values: list[float | None]) -> dict[str, Any]:
    """Summary of a daily price series. Missing days are NOT filled; statistics use reported values only."""
    s = pd.Series(values, index=pd.to_datetime(dates), dtype="float64").sort_index().dropna()
    n = len(s)
    if n == 0:
        return {"n": 0, "explanation": "No reported prices in the selected period."}
    mean, median, std = s.mean(), s.median(), s.std(ddof=1) if n > 1 else float("nan")
    cv = std / mean if n > 1 and mean else float("nan")
    first_week = s[s.index < s.index[0] + pd.Timedelta(days=7)].mean()
    last_week = s[s.index > s.index[-1] - pd.Timedelta(days=7)].mean()
    pct = (last_week - first_week) / first_week * 100 if first_week else float("nan")
    daily = s.asfreq("D")  # gaps stay NaN so rolling windows are calendar-based
    ma7 = daily.rolling("7D", min_periods=1).mean().reindex(s.index)
    ma30 = daily.rolling("30D", min_periods=1).mean().reindex(s.index)
    returns = np.log(s).diff().dropna()
    out = {
        "n": n,
        "first_date": s.index[0].date().isoformat(), "last_date": s.index[-1].date().isoformat(),
        "mean": _r(mean), "median": _r(median), "min": _r(s.min()), "max": _r(s.max()),
        "std": _r(std), "cv": _r(cv, 3),
        "pct_change_first_to_last_week": _r(pct, 1),
        "volatility_log_change_std": _r(returns.std(ddof=1) if len(returns) > 1 else float("nan"), 4),
        "moving_average_7d": [{"date": d.date().isoformat(), "value": _r(v)} for d, v in ma7.items()],
        "moving_average_30d": [{"date": d.date().isoformat(), "value": _r(v)} for d, v in ma30.items()],
    }
    out["explanation"] = explain(out)
    return out


def explain(st: dict[str, Any]) -> list[str]:
    lines = [f"Based on {st['n']} reported days between {st['first_date']} and {st['last_date']}."]
    if st["mean"] is not None:
        lines.append(f"The average reported modal price was ₹{st['mean']:,} per quintal; half of the days were "
                     f"below ₹{st['median']:,} (the median).")
    if st["cv"] is not None:
        level = "low" if st["cv"] < 0.1 else "moderate" if st["cv"] < 0.25 else "high"
        lines.append(f"Prices varied by about {st['cv'] * 100:.0f}% of the average (coefficient of variation) — "
                     f"{level} variability.")
    if st["pct_change_first_to_last_week"] is not None:
        direction = "higher" if st["pct_change_first_to_last_week"] > 0 else "lower"
        lines.append(f"The last week's average was {abs(st['pct_change_first_to_last_week'])}% {direction} than "
                     f"the first week's.")
    lines.append("Days without a report are left out, not counted as zero.")
    return lines
