"""Research-grade Bayesian edge estimation and constrained portfolio allocation.

All outputs are proposals for replay/paper research. This module never submits orders.
"""
from __future__ import annotations
from dataclasses import dataclass
import math
from typing import Mapping, Sequence

@dataclass(frozen=True)
class EdgePosterior:
    win_probability_mean: float
    win_probability_low: float
    expected_return: float
    expected_variance: float
    fractional_kelly: float
    observations: int

@dataclass(frozen=True)
class Allocation:
    weights: dict[str, float]
    expected_return: float
    volatility: float
    concentration: float
    status: str


def bayesian_edge(returns: Sequence[float], *, prior_alpha: float = 2.0,
                  prior_beta: float = 2.0, payoff_ratio: float = 1.0,
                  fee_bps: float = 8.0, slippage_bps: float = 3.0,
                  funding_bps: float = 0.0, confidence_z: float = 1.645,
                  kelly_fraction: float = 0.20) -> EdgePosterior:
    """Beta-Bernoulli win posterior + conservative payoff model.

    Returns are per-trade decimal returns before modeled costs. A trade is a win
    when return > 0. Costs are deducted from the payoff model. Lower bound is a
    Wilson-style normal approximation to the posterior beta variance.
    """
    if prior_alpha <= 0 or prior_beta <= 0 or payoff_ratio <= 0:
        raise ValueError("priors and payoff_ratio must be positive")
    if not 0 < kelly_fraction <= 1 or confidence_z < 0:
        raise ValueError("invalid Kelly fraction or confidence multiplier")
    clean = [float(x) for x in returns if math.isfinite(float(x))]
    wins = sum(x > 0 for x in clean)
    a, b = prior_alpha + wins, prior_beta + len(clean) - wins
    p = a / (a + b)
    var_p = a * b / ((a + b) ** 2 * (a + b + 1))
    p_low = max(0.0, p - confidence_z * math.sqrt(var_p))
    cost = (fee_bps + slippage_bps + funding_bps) / 10000.0
    # Use empirical average win/loss magnitudes when available, with bounded fallbacks.
    ws = [x for x in clean if x > 0]
    ls = [-x for x in clean if x < 0]
    win = sum(ws) / len(ws) if ws else 0.001 * payoff_ratio
    loss = sum(ls) / len(ls) if ls else 0.001
    b_ratio = max(1e-9, (win - cost)) / max(1e-9, loss + cost)
    # Conservative posterior edge: use lower confidence win probability.
    raw_kelly = (p_low * b_ratio - (1.0 - p_low)) / b_ratio
    f = min(0.25, max(0.0, raw_kelly * kelly_fraction))
    exp = p * win - (1.0 - p) * loss - cost
    second = p * (win - cost) ** 2 + (1.0 - p) * (loss + cost) ** 2
    return EdgePosterior(p, p_low, exp, max(0.0, second - exp * exp), f, len(clean))


def covariance_matrix(returns: Mapping[str, Sequence[float]], *, shrinkage: float = 0.25) -> tuple[list[str], list[list[float]]]:
    """Pairwise-complete sample covariance with diagonal-target shrinkage."""
    if not 0 <= shrinkage <= 1:
        raise ValueError("shrinkage must be in [0,1]")
    names = sorted(returns)
    if not names:
        return [], []
    series = {k: [float(x) for x in returns[k] if math.isfinite(float(x))] for k in names}
    # Align by tail length; caller must supply synchronized return bars.
    n = min(map(len, series.values())) if series else 0
    if n < 2:
        return names, [[0.0 for _ in names] for _ in names]
    xs = {k: series[k][-n:] for k in names}
    means = {k: sum(xs[k]) / n for k in names}
    raw = [[sum((xs[a][t]-means[a])*(xs[b][t]-means[b]) for t in range(n))/(n-1)
            for b in names] for a in names]
    for i in range(len(names)):
        for j in range(len(names)):
            if i != j: raw[i][j] *= (1.0 - shrinkage)
    return names, raw


def allocate_portfolio(expected_returns: Mapping[str, float], cov: Mapping[str, Mapping[str, float]],
                       edge_fractions: Mapping[str, float], *, risk_aversion: float = 8.0,
                       max_weight: float = 0.10, max_gross: float = 0.25,
                       max_asset_vol: float = 0.03, iterations: int = 500,
                       learning_rate: float = 0.02) -> Allocation:
    """Projected-gradient optimizer for mu'w - lambda/2*w'Σw.

    Long-only, no leverage; weights are capped by posterior Kelly, asset cap,
    gross cap and per-asset volatility. Missing covariance is treated as zero.
    """
    names = sorted(expected_returns)
    if not names: return Allocation({}, 0.0, 0.0, 0.0, "NO_CANDIDATES")
    if risk_aversion <= 0 or max_weight < 0 or max_gross < 0 or iterations < 1:
        raise ValueError("invalid optimizer constraints")
    caps = {}
    for k in names:
        variance = max(0.0, float(cov.get(k, {}).get(k, 0.0)))
        vol_cap = max_asset_vol / math.sqrt(variance) if variance > 0 and max_asset_vol > 0 else max_weight
        caps[k] = max(0.0, min(max_weight, max_gross, float(edge_fractions.get(k, 0.0)), vol_cap))
    w = {k: 0.0 for k in names}
    for _ in range(iterations):
        grad = {}
        for k in names:
            marginal = sum(float(cov.get(k, {}).get(j, 0.0))*w[j] for j in names)
            grad[k] = float(expected_returns[k]) - risk_aversion*marginal
        nxt = {k: max(0.0, min(caps[k], w[k] + learning_rate*grad[k])) for k in names}
        total = sum(nxt.values())
        if total > max_gross and total > 0:
            nxt = {k: v*max_gross/total for k,v in nxt.items()}
        if max(abs(nxt[k]-w[k]) for k in names) < 1e-10:
            w = nxt; break
        w = nxt
    mu = sum(float(expected_returns[k])*w[k] for k in names)
    variance = sum(w[a]*w[b]*float(cov.get(a, {}).get(b, 0.0)) for a in names for b in names)
    vol = math.sqrt(max(0.0, variance))
    concentration = sum(v*v for v in w.values())
    status = "ALLOCATED_RESEARCH_ONLY" if sum(w.values()) > 0 else "NO_POSITIVE_NET_EDGE"
    return Allocation(w, mu, vol, concentration, status)


@dataclass(frozen=True)
class BootstrapEdge:
    observations: int
    mean_return: float
    lower_bound: float
    upper_bound: float
    block_length: int
    resamples: int


def block_bootstrap_mean(returns: Sequence[float], *, block_length: int = 5,
                         resamples: int = 2000, confidence: float = 0.95,
                         seed: int = 7) -> BootstrapEdge:
    """Moving-block bootstrap CI for mean net returns; preserves short-range dependence.

    Inputs must already be chronological, point-in-time, and net of all modeled costs.
    This is a diagnostic, not a guarantee; regime changes beyond the block length remain.
    """
    import random
    clean = [float(x) for x in returns]
    if any(not math.isfinite(x) for x in clean):
        raise ValueError("returns must be finite")
    n = len(clean)
    if n < max(30, block_length * 4):
        raise ValueError("insufficient observations for block bootstrap")
    if block_length < 1 or block_length > n or resamples < 100 or not 0.5 < confidence < 1:
        raise ValueError("invalid bootstrap settings")
    rng = random.Random(seed)
    means = []
    blocks_needed = math.ceil(n / block_length)
    starts = list(range(0, n - block_length + 1))
    for _ in range(resamples):
        sample = []
        for _ in range(blocks_needed):
            j = rng.choice(starts)
            sample.extend(clean[j:j + block_length])
        sample = sample[:n]
        means.append(sum(sample) / n)
    means.sort()
    alpha = (1.0 - confidence) / 2.0
    lo = means[max(0, int(alpha * (resamples - 1)))]
    hi = means[min(resamples - 1, int((1.0 - alpha) * (resamples - 1)))]
    return BootstrapEdge(n, sum(clean) / n, lo, hi, block_length, resamples)


def covariance_matrix_aligned(
    returns_by_asset: Mapping[str, Mapping[int, float]], *, shrinkage: float = 0.25,
    min_observations: int = 30,
) -> tuple[list[str], list[list[float]], list[int]]:
    """Covariance using exact shared timestamps; never tail-align unrelated samples."""
    if not 0 <= shrinkage <= 1:
        raise ValueError("shrinkage must be in [0,1]")
    names = sorted(returns_by_asset)
    if not names:
        return [], [], []
    common = set(returns_by_asset[names[0]])
    for name in names[1:]:
        common.intersection_update(returns_by_asset[name])
    timestamps = sorted(common)
    if len(timestamps) < min_observations:
        raise ValueError(f"only {len(timestamps)} synchronized observations; need {min_observations}")
    xs = {k: [float(returns_by_asset[k][t]) for t in timestamps] for k in names}
    if any(not math.isfinite(x) for v in xs.values() for x in v):
        raise ValueError("aligned returns must be finite")
    means = {k: sum(xs[k]) / len(timestamps) for k in names}
    raw = [[
        sum((xs[a][i] - means[a]) * (xs[b][i] - means[b]) for i in range(len(timestamps)))
        / (len(timestamps) - 1)
        for b in names
    ] for a in names]
    for i in range(len(names)):
        for j in range(len(names)):
            if i != j:
                raw[i][j] *= (1.0 - shrinkage)
    return names, raw, timestamps
