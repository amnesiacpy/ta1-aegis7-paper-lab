"""Performance attribution: separate signal from execution cost (§13)."""
from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass
class TradeAttribution:
    pair: str
    side: str
    qty: float
    entry_mid: float
    exit_mid: float
    entry_price: float
    exit_price: float
    fee_usd: float
    entry_half_spread_usd: float
    exit_half_spread_usd: float
    other_usd: float = 0.0

    @property
    def side_sign(self) -> float:
        return 1.0 if self.side.upper() in ("BUY", "LONG") else -1.0

    @property
    def p_gross(self) -> float:
        # P_gross = (exit_mid_at_decision - entry_mid_at_decision) * qty * side
        return (self.exit_mid - self.entry_mid) * self.qty * self.side_sign

    @property
    def c_spread(self) -> float:
        return self.entry_half_spread_usd + self.exit_half_spread_usd

    @property
    def c_slippage(self) -> float:
        # adverse execution versus mid at execution, for long (and mirrored short)
        entry_slip = (self.entry_price - self.entry_mid) * self.qty * self.side_sign
        exit_slip = (self.exit_mid - self.exit_price) * self.qty * self.side_sign
        return entry_slip + exit_slip

    @property
    def p_net(self) -> float:
        return self.p_gross - self.fee_usd - self.c_spread - self.c_slippage - self.other_usd

    def summary(self) -> dict:
        d = asdict(self)
        d.update(p_gross=round(self.p_gross, 6), c_fees=round(self.fee_usd, 6),
                 c_spread=round(self.c_spread, 6), c_slippage=round(self.c_slippage, 6),
                 c_other=round(self.other_usd, 6), p_net=round(self.p_net, 6))
        return d


def summarize_attribution(trades: list[TradeAttribution]) -> dict:
    gross = sum(t.p_gross for t in trades)
    fees = sum(t.fee_usd for t in trades)
    spread = sum(t.c_spread for t in trades)
    slip = sum(t.c_slippage for t in trades)
    other = sum(t.other_usd for t in trades)
    net = gross - fees - spread - slip - other
    return {
        "n_trades": len(trades), "p_gross": round(gross, 6), "c_fees": round(fees, 6),
        "c_spread": round(spread, 6), "c_slippage": round(slip, 6), "c_other": round(other, 6),
        "p_net": round(net, 6), "identity_ok": abs(net - sum(t.p_net for t in trades)) < 1e-9,
    }
