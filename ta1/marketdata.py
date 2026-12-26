"""Market-data quality controller (§12.7).

This module validates level-2 updates supplied by a feed. It is the gate that
sets RiskState.data_quality for G9. A WebSocket transport is not started by this
file; live-shadow operation must supply a live feed and REST snapshot.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import statistics
from typing import Optional

from .book import OrderBook


@dataclass
class PairQuality:
    last_seq: Optional[int] = None
    last_msg_ms: Optional[float] = None
    quality_ok: bool = False
    warmup_until_ms: Optional[float] = None
    awaiting_snapshot: bool = True
    stale_events_ms: list[float] = field(default_factory=list)
    last_reason: str = "no snapshot yet"


class DataQualityController:
    def __init__(self, cfg, *, clock_ms=None):
        import time as _time
        self.cfg = cfg
        self.clock_ms = clock_ms or (lambda: _time.time() * 1000.0)
        self.pairs: dict[str, PairQuality] = {p: PairQuality() for p in cfg.universe}
        self.halt_required = False
        # (agent receive ms, observed latency ms) samples for F-13 median adjustment
        self.latency_samples: list[tuple[float, float]] = []

    def _now(self, now_ms: Optional[float] = None) -> float:
        return float(self.clock_ms() if now_ms is None else now_ms)

    def _stale(self, pair: str, now_ms: float, reason: str) -> None:
        q = self.pairs[pair]
        q.quality_ok = False
        q.last_reason = reason
        q.stale_events_ms.append(now_ms)
        cutoff = now_ms - 10 * 60 * 1000.0
        q.stale_events_ms = [t for t in q.stale_events_ms if t >= cutoff]
        if len(q.stale_events_ms) >= 3:
            self.halt_required = True

    def on_snapshot(self, pair: str, book: OrderBook, *, seq: Optional[int] = None,
                    ts_ms: Optional[float] = None, now_ms: Optional[float] = None) -> bool:
        """Fresh REST snapshot after a gap/reconnect; requires book_warmup_sec live before trading."""
        now = self._now(now_ms)
        q = self.pairs.setdefault(pair, PairQuality())
        if not book.is_valid():
            q.quality_ok = False
            q.awaiting_snapshot = True
            q.last_reason = "invalid snapshot"
            return False
        q.last_seq = seq
        q.last_msg_ms = now
        q.warmup_until_ms = now + float(self.cfg.book_warmup_sec) * 1000.0
        q.awaiting_snapshot = False
        q.quality_ok = False
        q.last_reason = "warming up after snapshot"
        if ts_ms is not None:
            q.last_msg_ms = float(ts_ms)  # informational for snapshot timestamp
        return True

    def on_level2(self, pair: str, seq: int, bids: list, asks: list, *,
                  ts_ms: Optional[float] = None, now_ms: Optional[float] = None,
                  rest_best_bid: Optional[float] = None,
                  rest_best_ask: Optional[float] = None) -> bool:
        now = self._now(now_ms)
        q = self.pairs.setdefault(pair, PairQuality())
        if q.awaiting_snapshot:
            q.quality_ok = False
            q.last_reason = "awaiting fresh snapshot after gap/reconnect"
            return False
        if q.last_seq is not None and seq != q.last_seq + 1:
            q.awaiting_snapshot = True
            self._stale(pair, now, f"sequence gap: {q.last_seq} -> {seq}")
            return False
        q.last_seq = seq
        book = OrderBook(bids, asks)
        if not book.is_valid():
            q.quality_ok = False
            q.last_reason = "crossed or missing best bid/ask"
            return False
        observed_latency = None
        if ts_ms is not None:
            observed_latency = now - float(ts_ms)
            window_ms = float(getattr(self.cfg, "ts_divergence_latency_window_sec", 60)) * 1000.0
            prior = [lat for t, lat in self.latency_samples if t >= now - window_ms]
            baseline = statistics.median(prior) if prior else 0.0
            if abs(observed_latency - baseline) > float(self.cfg.market_data_max_ts_divergence_ms):
                q.quality_ok = False
                q.last_reason = "timestamp divergence"
                return False
        if rest_best_bid is not None and rest_best_ask is not None:
            if abs(book.best_bid - rest_best_bid) > 1e-9 or abs(book.best_ask - rest_best_ask) > 1e-9:
                q.quality_ok = False
                q.last_reason = "REST/WS best bid/ask disagreement"
                return False
        q.last_msg_ms = now
        q.quality_ok = True
        q.last_reason = "ok"
        if observed_latency is not None:
            self.latency_samples.append((now, observed_latency))
            cutoff = now - float(getattr(self.cfg, "ts_divergence_latency_window_sec", 60)) * 1000.0
            self.latency_samples = [(t, lat) for t, lat in self.latency_samples if t >= cutoff]
        if q.warmup_until_ms is not None and now < q.warmup_until_ms:
            q.quality_ok = False
            q.last_reason = "warming up"
            # Fresh book is valid, but G9 must block until warmup completes.
            return False
        return True

    def check_staleness(self, now_ms: Optional[float] = None) -> None:
        now = self._now(now_ms)
        for pair, q in self.pairs.items():
            if q.awaiting_snapshot:
                continue
            if (q.last_msg_ms is not None
                    and now - q.last_msg_ms > float(self.cfg.market_data_max_stale_sec) * 1000.0
                    and q.last_reason != "stale order book"):
                self._stale(pair, now, "stale order book")

    def ok(self, pair: str) -> bool:
        q = self.pairs.get(pair)
        return bool(q and q.quality_ok and not q.awaiting_snapshot)

    def apply_to_state(self, state, *, now_ms: Optional[float] = None) -> bool:
        self.check_staleness(now_ms)
        for pair in self.pairs:
            state.data_quality[pair] = self.ok(pair)
        return not any(self.pairs[p].stale_events_ms for p in self.pairs)
