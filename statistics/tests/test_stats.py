"""Statistics module tests: checked against independent calculations / known answers."""
from datetime import date, timedelta

import numpy as np
import pytest
from pdd_stats import descriptive, experiments, hypothesis, optimisation, regression
from scipy import stats


def days(n, start=date(2024, 1, 1)):
    return [start + timedelta(days=i) for i in range(n)]


def test_describe_series_ignores_missing_not_zero():
    out = descriptive.describe_series(days(4), [100.0, None, 300.0, 200.0])
    assert out["n"] == 3 and out["mean"] == 200.0 and out["median"] == 200.0 and out["min"] == 100.0
    assert out["std"] == pytest.approx(np.std([100, 300, 200], ddof=1), abs=0.01)


def test_two_sample_matches_scipy():
    rng = np.random.default_rng(1)
    a, b = rng.normal(100, 10, 60), rng.normal(110, 12, 50)
    out = hypothesis.two_sample_test(list(a), list(b))
    ref = stats.ttest_ind(a, b, equal_var=False)
    assert out["welch_t"]["p_value"] == pytest.approx(ref.pvalue)
    lo, hi = out["welch_t"]["ci_95"]
    assert lo < a.mean() - b.mean() < hi


def test_two_sample_needs_data():
    assert hypothesis.two_sample_test([1, 2], [3, 4, 5, 6, 7])["ok"] is False


def test_correlation_uses_common_dates_only():
    d = days(30)
    a = [float(i) for i in range(30)]
    b = [None if i % 2 else float(2 * i) for i in range(30)]
    out = hypothesis.correlation(d, a, d, b)
    assert out["n"] == 15 and out["pearson"]["r"] == pytest.approx(1.0)


def test_regression_recovers_trend_and_uses_time_split():
    d = days(200)
    rng = np.random.default_rng(0)
    y = [1000 + 2.0 * i + rng.normal(0, 5) for i in range(200)]
    out = regression.fit(d, y, ["trend"])
    trend = next(c for c in out["coefficients"] if c["name"] == "trend")
    assert trend["estimate"] == pytest.approx(2.0, abs=0.05)
    assert out["train_period"][1] < out["test_period"][0]


def test_regression_rejects_short_series():
    assert regression.fit(days(10), [1.0] * 10, ["trend"])["ok"] is False


def test_optimisation_picks_cheapest_landed_cost_with_capacity():
    markets = [{"market_id": 1, "name": "A", "price": 1000, "transport_cost": 300, "available_quantity": None},
               {"market_id": 2, "name": "B", "price": 1100, "transport_cost": 50, "available_quantity": 40},
               {"market_id": 3, "name": "C", "price": 1200, "transport_cost": 0, "available_quantity": None}]
    out = optimisation.allocate(markets, 100)
    q = {a["market_id"]: a["quantity"] for a in out["allocation"]}
    assert out["status"] == "optimal" and q[2] == 40 and q[3] == 60 and q[1] == 0
    assert out["total_cost"] == 40 * 1150 + 60 * 1200


def test_optimisation_infeasible_budget():
    out = optimisation.allocate([{"market_id": 1, "name": "A", "price": 1000, "transport_cost": 0}], 10, budget=5000)
    assert out["status"] == "infeasible"


def test_sample_size_and_assignment():
    n = experiments.required_sample_proportion(0.5, 0.05)
    assert 1500 < n < 1600   # textbook value ≈ 1565 per arm
    v = {experiments.assign_variant("exp", str(i), {"control": 1, "treatment": 1}) for i in range(200)}
    assert v == {"control", "treatment"}
    assert experiments.assign_variant("exp", "same", {"control": 1, "treatment": 1}) == \
        experiments.assign_variant("exp", "same", {"control": 1, "treatment": 1})


def test_experiment_refuses_early_conclusion():
    out = experiments.analyse_proportion({"control": 10, "treatment": 20}, {"control": 50, "treatment": 50}, 1000)
    assert out["status"] == "insufficient_sample"
