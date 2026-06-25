"""Hypothetical sourcing allocation as a linear programme (Feature 22). Solver: SciPy linprog/HiGHS (ADR-013).

minimise   Σ_i q_i · (price_i + transport_i)
subject to Σ_i q_i = Q                                  (required quantity, quintals)
           0 ≤ q_i ≤ cap_i                              (available quantity, if the user provides it)
           Σ_i q_i · (price_i + transport_i) ≤ budget   (optional)
           q_i ≤ max_share · Q                          (optional diversification limit)

All inputs other than reported prices come from the user. Output is a HYPOTHETICAL allocation under
those assumptions — not a trading recommendation.
"""
from __future__ import annotations

from typing import Any

import numpy as np
from scipy.optimize import linprog

ASSUMPTIONS = [
    "Prices are government-reported modal prices for the dates shown, not quotes you can buy at.",
    "Transport costs and available quantities are your own estimates.",
    "Fees, commissions, quality differences, spoilage and price changes are not modelled.",
    "This is a hypothetical calculation, not a trading recommendation.",
]


def allocate(markets: list[dict[str, Any]], required_quantity: float, budget: float | None = None,
             max_share: float | None = None) -> dict[str, Any]:
    """markets: [{market_id, name, price, price_date, transport_cost, available_quantity|None}] (₹/quintal)."""
    usable = [m for m in markets if m.get("price") is not None]
    skipped = [m["name"] for m in markets if m.get("price") is None]
    if required_quantity <= 0:
        return {"status": "invalid", "reason": "required quantity must be positive"}
    if not usable:
        return {"status": "invalid", "reason": "no selected market has a reported price"}
    unit = np.array([float(m["price"]) + float(m.get("transport_cost") or 0) for m in usable])
    upper = [m.get("available_quantity") for m in usable]
    if max_share is not None:
        upper = [min(u, max_share * required_quantity) if u is not None else max_share * required_quantity
                 for u in upper]
    bounds = [(0, u) for u in upper]
    a_ub, b_ub = (np.array([unit]), np.array([budget])) if budget is not None else (None, None)
    res = linprog(c=unit, A_ub=a_ub, b_ub=b_ub, A_eq=np.ones((1, len(usable))), b_eq=[required_quantity],
                  bounds=bounds, method="highs")
    if res.status != 0:
        reason = {2: "No allocation satisfies the quantity, availability and budget limits together.",
                  3: "Problem is unbounded (check inputs)."}.get(res.status, res.message)
        return {"status": "infeasible" if res.status == 2 else "failed", "reason": reason,
                "assumptions": ASSUMPTIONS, "skipped_no_price": skipped}
    alloc = []
    binding: list[str] = []
    for m, qty, u, cap in zip(usable, res.x, unit, upper, strict=True):
        qty = float(max(qty, 0.0))
        alloc.append({"market_id": m["market_id"], "name": m["name"], "price": m["price"],
                      "price_date": m.get("price_date"), "transport_cost": m.get("transport_cost") or 0,
                      "unit_cost": round(float(u), 2), "quantity": round(qty, 3), "cost": round(qty * float(u), 2)})
        if cap is not None and abs(qty - cap) < 1e-6:
            binding.append(f"capacity:{m['name']}")
    if budget is not None and res.ineqlin is not None and abs(res.ineqlin.residual[0]) < 1e-6:
        binding.append("budget")
    total = float(res.fun)
    return {"status": "optimal", "total_cost": round(total, 2),
            "average_cost_per_quintal": round(total / required_quantity, 2),
            "allocation": sorted(alloc, key=lambda a: -a["quantity"]), "binding_constraints": binding,
            "solver": "scipy.optimize.linprog (HiGHS)", "assumptions": ASSUMPTIONS, "skipped_no_price": skipped}
