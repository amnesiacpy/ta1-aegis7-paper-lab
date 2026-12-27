"""Portfolio tail-risk measurements and deterministic stress scenarios."""
from __future__ import annotations
from dataclasses import dataclass
import math
from typing import Mapping, Sequence


@dataclass(frozen=True)
class TailRisk:
    observations: int
    var_loss: float
    expected_shortfall: float
    max_drawdown: float
    worst_return: float


def tail_risk(returns: Sequence[float], confidence: float = 0.95) -> TailRisk:
    xs = [float(x) for x in returns]
    if len(xs) < 2 or any(not math.isfinite(x) for x in xs):
        raise ValueError("at least two finite returns are required")
    if not 0.5 < confidence < 1:
        raise ValueError("confidence must be between 0.5 and 1")
    ordered = sorted(xs)
    idx = max(0, min(len(ordered)-1, math.floor((1-confidence)*len(ordered))))
    q = ordered[idx]
    tail = [x for x in xs if x <= q]
    wealth = peak = 1.0
    mdd = 0.0
    for r in xs:
        wealth *= max(0.0, 1.0 + r)
        peak = max(peak, wealth)
        if peak:
            mdd = max(mdd, 1.0 - wealth/peak)
    return TailRisk(len(xs), max(0.0, -q), max(0.0, -sum(tail)/len(tail)),
                    mdd, min(xs))


def portfolio_returns(asset_returns: Mapping[str, Sequence[float]],
                      weights: Mapping[str, float]) -> list[float]:
    names = sorted(weights)
    if not names or any(n not in asset_returns for n in names):
        raise ValueError("weights must reference available return series")
    n = min(len(asset_returns[k]) for k in names)
    if n < 2:
        raise ValueError("insufficient synchronized returns")
    # Caller must provide exactly synchronized chronological series. No silent date alignment.
    if any(len(asset_returns[k]) != n for k in names):
        raise ValueError("asset series lengths differ; align by timestamp before aggregation")
    if any(w < 0 for w in weights.values()) or sum(weights.values()) > 1.0 + 1e-9:
        raise ValueError("only long-only unlevered weights with gross <= 1 are supported")
    return [sum(float(weights[k]) * float(asset_returns[k][i]) for k in names)
               for i in range(n)]


def stress_scenarios(weights: Mapping[str, float],
                     shocks: Mapping[str, Mapping[str, float]]) -> dict[str, float]:
    """Return portfolio P&L for named per-asset simple-return shock vectors."""
    if any(w < 0 for w in weights.values()) or sum(weights.values()) > 1.0 + 1e-9:
        raise ValueError("long-only unlevered weights required")
    out = {}
    for scenario, vector in shocks.items():
        if set(weights) - set(vector):
            raise ValueError(f"scenario {scenario} is missing asset shocks")
        out[scenario] = sum(float(weights[a]) * float(vector[a]) for a in weights)
    return out
