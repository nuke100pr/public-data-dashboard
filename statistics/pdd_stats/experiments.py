"""A/B experiment design and analysis for dashboard layouts (Feature 23).

Design is fixed BEFORE launch: hypothesis, primary metric, minimum detectable effect (MDE), alpha, power
-> required sample per variant. Analysis refuses to declare a result until that sample size is reached
(no peeking-driven "wins").
"""
from __future__ import annotations

import hashlib
import math
from typing import Any

import numpy as np
from scipy import stats


def required_sample_proportion(baseline: float, mde_abs: float, alpha: float = 0.05, power: float = 0.8) -> int:
    """Per-variant n for a two-sided two-proportion z-test (e.g. search completion rate)."""
    p1, p2 = baseline, baseline + mde_abs
    pbar = (p1 + p2) / 2
    za, zb = stats.norm.ppf(1 - alpha / 2), stats.norm.ppf(power)
    n = ((za * math.sqrt(2 * pbar * (1 - pbar)) + zb * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2))) ** 2) / mde_abs ** 2
    return int(math.ceil(n))


def required_sample_mean(std: float, mde_abs: float, alpha: float = 0.05, power: float = 0.8) -> int:
    """Per-variant n for a two-sided two-sample comparison of means (e.g. time to find a commodity)."""
    za, zb = stats.norm.ppf(1 - alpha / 2), stats.norm.ppf(power)
    return int(math.ceil(2 * ((za + zb) * std / mde_abs) ** 2))


def assign_variant(experiment_key: str, visitor_id: str, weights: dict[str, float]) -> str:
    """Deterministic, uniform hashing: same visitor -> same variant; no state needed to stay consistent."""
    h = int(hashlib.sha256(f"{experiment_key}:{visitor_id}".encode()).hexdigest()[:15], 16) / 16 ** 15
    acc = 0.0
    total = sum(weights.values())
    for variant, w in sorted(weights.items()):
        acc += w / total
        if h < acc:
            return variant
    return sorted(weights)[-1]


def analyse_proportion(successes: dict[str, int], trials: dict[str, int], required_n: int,
                       alpha: float = 0.05, control: str = "control") -> dict[str, Any]:
    variants = sorted(trials)
    if any(trials[v] < required_n for v in variants):
        return {"status": "insufficient_sample", "required_per_variant": required_n,
                "observed": trials, "message": "Planned sample size not reached; no conclusion is drawn."}
    out: dict[str, Any] = {"status": "analysed", "variants": {}}
    pc = successes[control] / trials[control]
    for v in variants:
        p = successes[v] / trials[v]
        res: dict[str, Any] = {"n": trials[v], "rate": round(p, 4)}
        if v != control:
            se = math.sqrt(pc * (1 - pc) / trials[control] + p * (1 - p) / trials[v])
            diff = p - pc
            pooled = (successes[v] + successes[control]) / (trials[v] + trials[control])
            se0 = math.sqrt(pooled * (1 - pooled) * (1 / trials[v] + 1 / trials[control]))
            z = diff / se0 if se0 else 0.0
            pval = 2 * (1 - stats.norm.cdf(abs(z)))
            zc = stats.norm.ppf(1 - alpha / 2)
            res.update({"diff_vs_control": round(diff, 4), "ci_95": [round(diff - zc * se, 4), round(diff + zc * se, 4)],
                        "z": round(z, 3), "p_value": pval, "significant": pval < alpha})
        out["variants"][v] = res
    return out


def analyse_means(samples: dict[str, list[float]], required_n: int, alpha: float = 0.05,
                  control: str = "control") -> dict[str, Any]:
    if any(len(s) < required_n for s in samples.values()):
        return {"status": "insufficient_sample", "required_per_variant": required_n,
                "observed": {k: len(v) for k, v in samples.items()},
                "message": "Planned sample size not reached; no conclusion is drawn."}
    c = np.asarray(samples[control], float)
    out: dict[str, Any] = {"status": "analysed", "variants": {}}
    for v, vals in samples.items():
        a = np.asarray(vals, float)
        res: dict[str, Any] = {"n": len(a), "mean": round(float(a.mean()), 2), "median": round(float(np.median(a)), 2)}
        if v != control:
            t = stats.ttest_ind(a, c, equal_var=False)
            mw = stats.mannwhitneyu(a, c, alternative="two-sided")
            res.update({"diff_vs_control": round(float(a.mean() - c.mean()), 2), "welch_p": float(t.pvalue),
                        "mann_whitney_p": float(mw.pvalue), "significant": t.pvalue < alpha})
        out["variants"][v] = res
    return out
