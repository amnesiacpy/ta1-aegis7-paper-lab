"""Ordered, non-skippable risk gates from TA-1 v4 §3."""
from __future__ import annotations

from typing import NamedTuple, Optional

from .book import OrderBook
from .state import RiskState


class GateResult(NamedTuple):
    ok: bool
    gate: Optional[str]
    reason: str

    def __bool__(self) -> bool:
        return self.ok


def gates(pair: str, qty: float, price: float, stop: Optional[float],
          cfg, state: RiskState, book: OrderBook) -> GateResult:
    """Check G1..G9 in order; first failure returns immediately.

    Callers MUST NOT skip a gate. G2 and G6 use reserved exposure and effective
    position counts, not just confirmed positions.
    """
    equity = state.equity

    # DQ — data quality first (v4.1 F-21): a crossed/stale book must not reach price gates.
    if not state.data_quality_ok(pair):
        return GateResult(False, "DQ", "data quality")

    # G1 — allowlist, spot, listing age
    if pair not in cfg.universe:
        return GateResult(False, "G1", "not allowlisted")
    if not state.is_spot(pair):
        return GateResult(False, "G1", "not spot")
    if state.listing_age_days(pair) < cfg.min_listing_age_days:
        return GateResult(False, "G1", "too new")

    # G2 — position cap and reserved exposure cap
    if qty <= 0 or price <= 0:
        return GateResult(False, "G2", "non-positive qty/price")
    if state.position_notional_on_pair(pair) + qty * price > cfg.max_position_pct / 100.0 * equity:
        return GateResult(False, "G2", "position cap")
    if state.e_reserved_entries() + qty * price > cfg.max_exposure_pct / 100.0 * equity:
        return GateResult(False, "G2", "exposure cap")

    # G3 — mandatory stop price and risk-per-trade cap
    if stop is None:
        return GateResult(False, "G3", "no stop")
    if stop <= 0:
        return GateResult(False, "G3", "invalid stop")
    if abs(price - stop) * qty > cfg.risk_per_trade_pct / 100.0 * equity:
        return GateResult(False, "G3", "risk per trade")

    # G4 — leverage and derivative flag
    if cfg.leverage != 1.0:
        return GateResult(False, "G4", "leverage not 1.0")
    if state.has_derivative_position and not cfg.derivatives_enabled:
        return GateResult(False, "G4", "derivatives disabled")

    # G5 — daily loss, drawdown, streak
    if state.pnl_today <= -cfg.daily_loss_cap_pct / 100.0 * state.day_start_equity:
        return GateResult(False, "G5", "daily loss cap")
    if state.drawdown_from_peak > cfg.daily_drawdown_cap_pct / 100.0 * state.day_peak:
        return GateResult(False, "G5", "drawdown cap")
    if state.loss_streak >= cfg.max_consecutive_losses:
        return GateResult(False, "G5", "loss streak")

    # G6 — correlation bucket AND effective position count
    if state.bucket_count(pair) >= cfg.max_per_bucket:
        return GateResult(False, "G6", "correlation")
    if state.n_effective_entries() >= cfg.max_simultaneous_positions:
        return GateResult(False, "G6", "max positions")

    # G7 — spread, minimum book depth, book share (all USD-denominated)
    if not book.is_valid():
        return GateResult(False, "G7", "invalid book")
    if book.spread_bps() > cfg.max_spread_bps:
        return GateResult(False, "G7", "spread")
    depth_usd = book.depth_usd(cfg.max_spread_bps)
    if depth_usd < cfg.min_book_depth_usd:
        return GateResult(False, "G7", "book too thin")
    if qty * price > cfg.max_book_share_pct / 100.0 * depth_usd:
        return GateResult(False, "G7", "liquidity")

    # G8 — rate limit and cooldown
    if state.entries_last_hour >= cfg.max_trades_per_hour:
        return GateResult(False, "G8", "rate limit")
    if state.loss_streak >= 2 and state.minutes_since_last_loss < cfg.cooldown_min_after_2_losses:
        return GateResult(False, "G8", "cooldown")

    # G9 — halt, window, venue health (data quality is DQ at the top)
    if state.halted:
        return GateResult(False, "G9", "halted")
    if not state.in_window:
        return GateResult(False, "G9", "window closed")
    if state.api_unhealthy:
        return GateResult(False, "G9", "api unhealthy")
    return GateResult(True, None, "all gates passed")
