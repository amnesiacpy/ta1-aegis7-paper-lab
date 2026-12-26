"""Order-book utilities. `depth_usd` is notional liquidity; `depth_slope` is a feature."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Optional


@dataclass
class OrderBook:
    bids: list[tuple[float, float]]
    asks: list[tuple[float, float]]
    ts_ms: Optional[float] = None

    def __post_init__(self) -> None:
        self.bids = sorted(((float(p), float(s)) for p, s in self.bids if s > 0), key=lambda x: -x[0])
        self.asks = sorted(((float(p), float(s)) for p, s in self.asks if s > 0), key=lambda x: x[0])

    @property
    def best_bid(self) -> Optional[float]:
        return self.bids[0][0] if self.bids else None

    @property
    def best_ask(self) -> Optional[float]:
        return self.asks[0][0] if self.asks else None

    @property
    def best_bid_size(self) -> float:
        return self.bids[0][1] if self.bids else 0.0

    @property
    def best_ask_size(self) -> float:
        return self.asks[0][1] if self.asks else 0.0

    def mid(self) -> float:
        bb, ba = self.best_bid, self.best_ask
        if bb is None or ba is None:
            raise ValueError("book has no two-sided quote")
        return (bb + ba) / 2.0

    def spread_bps(self) -> float:
        m = self.mid()
        return (self.best_ask - self.best_bid) / m * 10000.0 if m else float("inf")

    def is_valid(self) -> bool:
        bb, ba = self.best_bid, self.best_ask
        if bb is None or ba is None or bb <= 0 or ba <= 0:
            return False
        if not (math.isfinite(bb) and math.isfinite(ba)):
            return False
        if bb >= ba:
            return False
        return True

    def depth_usd(self, bps: float) -> float:
        """Notional USD within `bps` of the touch, summed across both sides.

        For bids: levels at or above best_bid*(1-bps/10000).
        For asks: levels at or below best_ask*(1+bps/10000).
        This is the liquidity measure used by G7 and sizing.
        """
        if not self.bids or not self.asks:
            return 0.0
        bb, ba = self.best_bid, self.best_ask
        b_floor = bb * (1.0 - bps / 10000.0)
        a_ceil = ba * (1.0 + bps / 10000.0)
        total = sum(p * s for p, s in self.bids if p >= b_floor)
        total += sum(p * s for p, s in self.asks if p <= a_ceil)
        return float(total)

    def depth_slope(self, max_bps: float = 25.0) -> float:
        """Feature only: cumulative size per basis point away from each touch.

        Average of the bid-side and ask-side least-squares slopes of cumulative
        size against distance (in bps) from the touch, over levels within
        max_bps. Never use this as a USD-depth measure.
        """
        def side_slope(levels: list[tuple[float, float]], is_bid: bool) -> Optional[float]:
            if len(levels) < 2:
                return None
            touch = levels[0][0]
            pts = []
            cum = 0.0
            for price, size in levels:
                dist = abs(touch - price) / touch * 10000.0
                if dist > max_bps:
                    break
                cum += size
                pts.append((dist, cum))
            if len(pts) < 2:
                return None
            n = len(pts)
            mx = sum(x for x, _ in pts) / n
            my = sum(y for _, y in pts) / n
            den = sum((x - mx) ** 2 for x, _ in pts)
            if den == 0:
                return None
            return sum((x - mx) * (y - my) for x, y in pts) / den

        slopes = [s for s in (side_slope(self.bids, True), side_slope(self.asks, False)) if s is not None]
        return float(sum(slopes) / len(slopes)) if slopes else 0.0

    def imbalance(self, levels: int = 5) -> float:
        """Size-weighted order-book imbalance over the top k levels each side."""
        bid = sum(s for _, s in self.bids[:levels])
        ask = sum(s for _, s in self.asks[:levels])
        return (bid - ask) / (bid + ask) if (bid + ask) else 0.0

    def microprice(self) -> float:
        bb, ba = self.best_bid, self.best_ask
        bs, as_ = self.best_bid_size, self.best_ask_size
        if not (bs + as_):
            return self.mid()
        return (bb * as_ + ba * bs) / (bs + as_)

    def snapshot(self) -> dict:
        return {"bids": self.bids, "asks": self.asks, "ts_ms": self.ts_ms}
