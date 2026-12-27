"""Volatility-targeted fixed-fractional sizing from TA-1 v4 §7."""
from __future__ import annotations


def size(equity: float, entry: float, stop: float, realized_vol: float, cfg, depth_usd: float) -> float:
    """Return base quantity. Vol scaling only reduces, never increases.

    G2's exposure check runs against e_reserved() in the execution engine; this
    function only caps against the per-position and book-share limits.
    """
    if entry <= 0 or stop <= 0 or equity <= 0:
        return 0.0
    risk_per_unit = abs(entry - stop)
    if risk_per_unit < 1e-9:
        return 0.0
    base = equity * cfg.risk_per_trade_pct / 100.0 / risk_per_unit
    # Fail closed on missing/invalid volatility. Never impose a 50% sizing floor:
    # in a volatility shock the multiplier must be allowed to approach zero.
    if realized_vol <= 0:
        return 0.0
    k = min(1.0, max(0.0, cfg.vol_target_pct / realized_vol))
    q = base * k
    q = min(q, cfg.max_position_pct / 100.0 * equity / entry)
    q = min(q, cfg.max_book_share_pct / 100.0 * max(depth_usd, 0.0) / entry)
    return max(0.0, q)
