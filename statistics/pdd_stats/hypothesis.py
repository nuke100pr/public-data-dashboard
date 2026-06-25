"""Hypothesis tests and correlation on real price series (Feature 20).

Two-sample comparison of daily modal prices (two markets, or two periods):
* Welch's t-test (unequal variances) for the difference in means, with a 95% CI and Hedges' g
* Mann–Whitney U as a distribution-free check (prices are often skewed)
* Assumption notes: normality (Shapiro–Wilk on up to 5000 points), and the big caveat —
  daily prices are autocorrelated, so observations are not independent and p-values are optimistic.
  A block-bootstrap CI over weekly blocks is reported to reflect that dependence.
"""
from __future__ import annotations

from typing import Any

import numpy as np
from scipy import stats


def _clean(x: list[float | None]) -> np.ndarray:
    a = np.asarray([v for v in x if v is not None], dtype=float)
    return a[np.isfinite(a)]


def lag1_autocorrelation(a: np.ndarray) -> float | None:
    if len(a) < 3 or np.std(a) == 0:
        return None
    return float(np.corrcoef(a[:-1], a[1:])[0, 1])


def block_bootstrap_diff_ci(a: np.ndarray, b: np.ndarray, block: int = 7, n_boot: int = 2000,
                            seed: int = 42) -> tuple[float, float]:
    rng = np.random.default_rng(seed)

    def resample(x: np.ndarray) -> np.ndarray:
        if len(x) <= block:
            return rng.choice(x, size=len(x), replace=True)
        starts = rng.integers(0, len(x) - block + 1, size=int(np.ceil(len(x) / block)))
        return np.concatenate([x[s:s + block] for s in starts])[: len(x)]

    diffs = np.array([resample(a).mean() - resample(b).mean() for _ in range(n_boot)])
    return float(np.percentile(diffs, 2.5)), float(np.percentile(diffs, 97.5))


def two_sample_test(a_values: list[float | None], b_values: list[float | None], *, alpha: float = 0.05,
                    labels: tuple[str, str] = ("A", "B")) -> dict[str, Any]:
    a, b = _clean(a_values), _clean(b_values)
    if len(a) < 5 or len(b) < 5:
        return {"ok": False, "reason": "Need at least 5 reported days in each group.", "n_a": len(a), "n_b": len(b)}
    t = stats.ttest_ind(a, b, equal_var=False)
    va, vb = a.var(ddof=1) / len(a), b.var(ddof=1) / len(b)
    df = (va + vb) ** 2 / (va ** 2 / (len(a) - 1) + vb ** 2 / (len(b) - 1))
    diff = a.mean() - b.mean()
    half = stats.t.ppf(1 - alpha / 2, df) * np.sqrt(va + vb)
    pooled = np.sqrt(((len(a) - 1) * a.var(ddof=1) + (len(b) - 1) * b.var(ddof=1)) / (len(a) + len(b) - 2))
    g = diff / pooled * (1 - 3 / (4 * (len(a) + len(b)) - 9)) if pooled else float("nan")
    mw = stats.mannwhitneyu(a, b, alternative="two-sided")
    sh_a = stats.shapiro(a[:5000]) if len(a) >= 3 else None
    sh_b = stats.shapiro(b[:5000]) if len(b) >= 3 else None
    ac_a, ac_b = lag1_autocorrelation(a), lag1_autocorrelation(b)
    boot = block_bootstrap_diff_ci(a, b)
    significant = t.pvalue < alpha
    out = {
        "ok": True, "labels": list(labels), "n_a": len(a), "n_b": len(b),
        "mean_a": round(float(a.mean()), 2), "mean_b": round(float(b.mean()), 2),
        "difference_in_means": round(float(diff), 2),
        "welch_t": {"t": round(float(t.statistic), 4), "df": round(float(df), 1), "p_value": float(t.pvalue),
                    "ci_95": [round(float(diff - half), 2), round(float(diff + half), 2)]},
        "hedges_g": round(float(g), 3) if np.isfinite(g) else None,
        "mann_whitney": {"u": float(mw.statistic), "p_value": float(mw.pvalue)},
        "block_bootstrap_ci_95": [round(boot[0], 2), round(boot[1], 2)],
        "assumptions": {
            "normality_shapiro_p": [float(sh_a.pvalue) if sh_a else None, float(sh_b.pvalue) if sh_b else None],
            "lag1_autocorrelation": [ac_a, ac_b],
            "independence": "violated if lag-1 autocorrelation is high; prefer the block-bootstrap interval",
        },
        "alpha": alpha,
    }
    strong_ac = any(x is not None and x > 0.5 for x in (ac_a, ac_b))
    out["interpretation"] = [
        f"Average modal price: {labels[0]} ₹{out['mean_a']:,} vs {labels[1]} ₹{out['mean_b']:,} "
        f"(difference ₹{out['difference_in_means']:,}).",
        ("The difference is statistically significant" if significant else
         "The data do not show a statistically significant difference") + f" at the {int(alpha * 100)}% level "
        f"(Welch p = {t.pvalue:.3g}).",
        f"Effect size (Hedges' g) = {out['hedges_g']}: " + _g_words(out["hedges_g"]) + ".",
    ]
    if strong_ac:
        out["interpretation"].append("Daily prices are strongly autocorrelated, so the t-test p-value is too "
                                     "optimistic; the weekly block-bootstrap interval "
                                     f"[{boot[0]:,.0f}, {boot[1]:,.0f}] is the more honest range.")
    out["interpretation"].append("A difference in reported prices does not say where it is better to sell: "
                                 "transport, fees and quality also matter.")
    return out


def _g_words(g: float | None) -> str:
    if g is None:
        return "not defined"
    a = abs(g)
    return "negligible" if a < 0.2 else "small" if a < 0.5 else "medium" if a < 0.8 else "large"


def correlation(dates_a: list, a_values: list, dates_b: list, b_values: list) -> dict[str, Any]:
    """Correlation of two daily series on dates where BOTH reported (no filling)."""
    da = {d: v for d, v in zip(dates_a, a_values, strict=True) if v is not None}
    db = {d: v for d, v in zip(dates_b, b_values, strict=True) if v is not None}
    common = sorted(set(da) & set(db))
    if len(common) < 10:
        return {"ok": False, "reason": "Need at least 10 days on which both series reported.", "n": len(common)}
    x = np.array([da[d] for d in common], float)
    y = np.array([db[d] for d in common], float)
    p = stats.pearsonr(x, y)
    s = stats.spearmanr(x, y)
    dx, dy = np.diff(x), np.diff(y)
    pc = stats.pearsonr(dx, dy) if len(dx) > 2 and dx.std() and dy.std() else None
    return {"ok": True, "n": len(common),
            "pearson": {"r": round(float(p.statistic), 4), "p_value": float(p.pvalue)},
            "spearman": {"rho": round(float(s.statistic), 4), "p_value": float(s.pvalue)},
            "pearson_of_daily_changes": {"r": round(float(pc.statistic), 4), "p_value": float(pc.pvalue)} if pc else None,
            "interpretation": ["Correlation of price LEVELS is inflated by shared trends and seasons; the "
                               "correlation of day-to-day changes is the better measure of co-movement.",
                               "Correlation does not imply that one market's price drives the other's."]}
