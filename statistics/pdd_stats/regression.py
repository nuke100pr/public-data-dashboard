"""Exploratory regression on a market's daily modal price (Feature 21).

Model (OLS, statsmodels): modal_t = b0 + b1*trend + month dummies [+ b*lag1] [+ b*lag7] [+ b*other_market_t]
Evaluation uses a TIME-ORDERED split (train = earlier part, test = later part) — never a random split,
which would leak the future into training. Test metrics are compared against a naive baseline
("tomorrow = last reported value"); a model that cannot beat it has no predictive value.

This is exploratory analysis, not a price forecast.
"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import statsmodels.api as sm

ALLOWED_FEATURES = {"trend", "month", "lag_1", "lag_7", "other_market"}


def build_frame(dates: list, values: list, features: list[str], other: pd.Series | None = None) -> pd.DataFrame:
    s = pd.Series(values, index=pd.to_datetime(dates), dtype="float64").sort_index()
    s = s[~s.index.duplicated()].asfreq("D")            # calendar days; missing days stay NaN
    df = pd.DataFrame({"y": s})
    if "trend" in features:
        df["trend"] = (df.index - df.index[0]).days.astype(float)
    if "month" in features:
        months = pd.get_dummies(df.index.month, prefix="m", drop_first=True, dtype=float)
        months.index = df.index
        df = df.join(months)
    if "lag_1" in features:
        df["lag_1"] = df["y"].shift(1)
    if "lag_7" in features:
        df["lag_7"] = df["y"].shift(7)
    if "other_market" in features and other is not None:
        o = other.sort_index()
        df["other_market"] = o[~o.index.duplicated()].reindex(df.index)
    df["naive"] = df["y"].ffill().shift(1)
    return df.dropna(subset=["y"]).dropna()            # rows with every regressor present


def _metrics(y: np.ndarray, yhat: np.ndarray) -> dict[str, float]:
    err = y - yhat
    return {"rmse": round(float(np.sqrt(np.mean(err ** 2))), 2), "mae": round(float(np.mean(np.abs(err))), 2),
            "mape_pct": round(float(np.mean(np.abs(err / y)) * 100), 2)}


def fit(dates: list, values: list, features: list[str], *, other: pd.Series | None = None,
        test_fraction: float = 0.2) -> dict[str, Any]:
    bad = set(features) - ALLOWED_FEATURES
    if bad:
        return {"ok": False, "reason": f"unknown features {sorted(bad)}"}
    df = build_frame(dates, values, features, other)
    xcols = [c for c in df.columns if c not in {"y", "naive"}]
    if not xcols:
        return {"ok": False, "reason": "select at least one feature"}
    if len(df) < 30:
        return {"ok": False, "reason": f"only {len(df)} usable days; need at least 30", "n": len(df)}
    cut = int(len(df) * (1 - test_fraction))
    train, test = df.iloc[:cut], df.iloc[cut:]
    X_train = sm.add_constant(train[xcols], has_constant="add")
    model = sm.OLS(train["y"], X_train).fit()
    X_test = sm.add_constant(test[xcols], has_constant="add")[X_train.columns]
    pred_test = model.predict(X_test)
    ci = model.conf_int()
    coefs = [{"name": n, "estimate": round(float(model.params[n]), 4), "std_error": round(float(model.bse[n]), 4),
              "p_value": float(model.pvalues[n]), "ci_95": [round(float(ci.loc[n, 0]), 4), round(float(ci.loc[n, 1]), 4)]}
             for n in model.params.index]
    test_m = _metrics(test["y"].to_numpy(), pred_test.to_numpy())
    naive_m = _metrics(test["y"].to_numpy(), test["naive"].to_numpy())
    resid = model.resid
    dw = float(sm.stats.durbin_watson(resid))
    return {
        "ok": True, "features": features, "n_train": len(train), "n_test": len(test),
        "train_period": [train.index[0].date().isoformat(), train.index[-1].date().isoformat()],
        "test_period": [test.index[0].date().isoformat(), test.index[-1].date().isoformat()],
        "coefficients": coefs,
        "r_squared": round(float(model.rsquared), 4), "adj_r_squared": round(float(model.rsquared_adj), 4),
        "train_metrics": _metrics(train["y"].to_numpy(), model.fittedvalues.to_numpy()),
        "test_metrics": test_m, "naive_baseline_test_metrics": naive_m,
        "beats_naive_baseline": test_m["rmse"] < naive_m["rmse"],
        "durbin_watson": round(dw, 3),
        "fitted": [{"date": d.date().isoformat(), "observed": round(float(o), 2), "predicted": round(float(p), 2),
                    "set": "train"} for d, o, p in zip(train.index, train["y"], model.fittedvalues, strict=True)]
                  + [{"date": d.date().isoformat(), "observed": round(float(o), 2), "predicted": round(float(p), 2),
                      "set": "test"} for d, o, p in zip(test.index, test["y"], pred_test, strict=True)],
        "residuals": [{"date": d.date().isoformat(), "value": round(float(r), 2)} for d, r in resid.items()],
        "notes": [
            "Exploratory model, not a forecast or trading advice.",
            "Evaluated on the most recent "
            f"{len(test)} days, which the model did not see during fitting.",
            ("The model beats" if test_m["rmse"] < naive_m["rmse"] else "The model does NOT beat")
            + " a naive 'same as last reported price' baseline on that period.",
            f"Durbin–Watson = {dw:.2f} (≈2 means little residual autocorrelation; far below 2 means standard "
            "errors are understated).",
        ],
    }
