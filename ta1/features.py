"""Microstructure features and the frozen-default composite signal layer (§5)."""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import Iterable, Optional

from .book import OrderBook

BARS_PER_YEAR = 525600  # 1-minute bars


def log_returns(closes: list[float]) -> list[float]:
    return [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes)) if closes[i - 1] > 0 and closes[i] > 0]


def realized_vol(closes: list[float]) -> float:
    """Annualized stdev of 1-minute log returns (×sqrt(525600))."""
    r = log_returns(closes)
    if len(r) < 2:
        return 0.0
    return statistics.stdev(r) * math.sqrt(BARS_PER_YEAR)


def realized_vol_series(closes_1m: list[float], bar_minutes: int = 30) -> list[float]:
    """v4.1 F-12: one annualized RV value per 30-minute bar over the input 1m closes.

    The trailing 7-day percentile series is built from these 30-min-bar values.
    """
    if bar_minutes < 2 or len(closes_1m) < bar_minutes + 1:
        return []
    out: list[float] = []
    for end in range(bar_minutes, len(closes_1m) + 1, bar_minutes):
        out.append(realized_vol(closes_1m[end - bar_minutes:end]))
    return out


def trend_tstat(closes: list[float]) -> float:
    """OLS slope t-statistic of closes (equally spaced). Returns 0 if not enough data."""
    n = len(closes)
    if n < 3:
        return 0.0
    xs = list(range(n))
    mx = sum(xs) / n
    my = sum(closes) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return 0.0
    b = sum((x - mx) * (y - my) for x, y in zip(xs, closes)) / sxx
    a = my - b * mx
    resid = [y - (a + b * x) for x, y in zip(xs, closes)]
    sse = sum(e * e for e in resid)
    if n <= 2 or sse == 0:
        return 0.0
    se = math.sqrt((sse / (n - 2)) / sxx)
    return b / se if se > 0 else 0.0


def sign_consistent(closes: list[float], bars: int = 20, checks: int = 3) -> bool:
    """Clear trend requires sign consistency over the last `checks` bars of length `bars`."""
    if len(closes) < bars * checks + 1:
        return False
    signs = []
    for i in range(checks):
        end = len(closes) - i * bars
        start = end - bars
        if start < 0:
            return False
        signs.append(closes[end - 1] - closes[start])
    return all(s > 0 for s in signs) or all(s < 0 for s in signs)


def regime_label(vol_pctile: float, closes: list[float]) -> str:
    """Map vol percentile + trend evidence to the four §5.3 regime labels."""
    t = trend_tstat(closes)
    clear = abs(t) > 2.0 and sign_consistent(closes)
    quiet = vol_pctile < 50.0
    if quiet and clear:
        return "quiet-trend"
    if quiet and not clear:
        return "quiet-range"
    if not quiet and clear:
        return "violent-trend"
    return "violent-range"


def obi(book: OrderBook, levels: int = 5) -> float:
    return book.imbalance(levels)


def microprice_edge(book: OrderBook) -> float:
    return book.microprice() - book.mid()


def trade_flow_imbalance(trades: Iterable[dict], now_ms: float, window_ms: float = 180000.0) -> float:
    """Signed taker volume over the window: +size for buy aggressor, -size for sell."""
    total = 0.0
    net = 0.0
    for t in trades:
        ts = t.get("ts_ms", t.get("time_ms", 0))
        if ts < now_ms - window_ms or ts > now_ms:
            continue
        q = float(t.get("size", t.get("qty", 0.0)))
        side = str(t.get("side", "")).upper()
        if side == "BUY":
            net += q
        elif side == "SELL":
            net -= q
        total += q
    return net / total if total > 0 else 0.0


def trade_intensity(trades: Iterable[dict], now_ms: float, window_ms: float = 60000.0) -> float:
    lo = now_ms - window_ms
    return float(sum(1 for t in trades if lo <= t.get("ts_ms", t.get("time_ms", 0)) <= now_ms))


def zscore(value: float, history: list[float]) -> float:
    if len(history) < 2:
        return 0.0
    sd = statistics.stdev(history)
    return (value - statistics.mean(history)) / sd if sd > 0 else 0.0


def composite_score(obi_z: float, micro_edge: float, flow_z: float, trend_z: float, weights: dict[str, float]) -> float:
    return (weights["obi"] * obi_z + weights["microprice"] * micro_edge
            + weights["trade_flow"] * flow_z + weights["trend"] * trend_z)


def orderflow_toxicity(spread_bps: float, imbalance: float, realized_vol_pct: float, flow: float) -> float:
    """Simple 0..1 heuristic for a *veto* feature, not a return forecast.

    It is intentionally crude because the spec does not define a formula; the
    pipeline only uses its trailing percentile. Do not treat it as validated alpha.
    """
    s = min(1.0, max(0.0, spread_bps / 25.0))
    i = min(1.0, abs(imbalance))
    v = min(1.0, realized_vol_pct / 100.0)
    f = min(1.0, abs(flow))
    return (s + i + v + f) / 4.0


@dataclass
class SignalDecision:
    allow: bool
    reason: str
    score: float = 0.0
    regime: Optional[str] = None
    vol_pctile: Optional[float] = None


def entry_allowed(score: float, vol_pctile: float, spread_bps: float, cfg_risk, cfg_strategy,
                  toxicity_pctile: float, bucket_is_no_trade: bool) -> SignalDecision:
    if bucket_is_no_trade:
        return SignalDecision(False, "no_trade_bucket", score)
    if score <= cfg_strategy.score_threshold:
        return SignalDecision(False, "score below threshold", score)
    lo, hi = cfg_risk.vol_band_pct
    if not (lo <= vol_pctile <= hi):
        return SignalDecision(False, "vol outside band", score, vol_pctile=vol_pctile)
    if spread_bps > cfg_risk.max_spread_bps:
        return SignalDecision(False, "spread too wide", score, vol_pctile=vol_pctile)
    if toxicity_pctile >= cfg_strategy.toxicity_veto_pctile:
        return SignalDecision(False, "toxicity veto", score, vol_pctile=vol_pctile)
    return SignalDecision(True, "entry", score, vol_pctile=vol_pctile)
