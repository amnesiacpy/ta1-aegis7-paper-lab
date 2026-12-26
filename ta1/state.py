"""Risk state, reserved-risk accounting, and position/stop lifecycle state."""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from .models import Order, Position, TERMINAL_STATES


@dataclass
class RiskState:
    equity: float = 0.0
    day_start_equity: float = 0.0
    day_peak: float = 0.0
    realized_pnl_today: float = 0.0

    positions: dict[str, Position] = field(default_factory=dict)
    working_entries: dict[str, Order] = field(default_factory=dict)
    pending_entries: dict[str, Order] = field(default_factory=dict)

    regimes: dict[str, str] = field(default_factory=dict)
    planned_stops: dict[str, float] = field(default_factory=dict)
    data_quality: dict[str, bool] = field(default_factory=dict)
    marks: dict[str, float] = field(default_factory=dict)
    listing_ages: dict[str, int] = field(default_factory=dict)
    spot_pairs: set[str] = field(default_factory=set)
    bucket_map: dict[str, str] = field(default_factory=dict)

    halted: bool = False
    in_window: bool = True
    api_unhealthy: bool = False
    has_derivative_position: bool = False
    loss_streak: int = 0
    minutes_since_last_loss: float = float("inf")
    entries_last_hour: int = 0

    @classmethod
    def from_config(cls, cfg) -> "RiskState":
        return cls(
            equity=0.0, day_start_equity=0.0, day_peak=0.0,
            spot_pairs=set(cfg.universe), bucket_map=dict(cfg.bucket_map),
        )

    # ---- equity / drawdown ----
    @property
    def pnl_today(self) -> float:
        return self.equity - self.day_start_equity

    @property
    def drawdown_from_peak(self) -> float:
        return max(0.0, self.day_peak - self.equity)

    # ---- reservations ----
    def _mark(self, pair: str, fallback: float) -> float:
        return self.marks.get(pair, fallback)

    @property
    def e_filled(self) -> float:
        total = 0.0
        for pair, pos in self.positions.items():
            if pos.qty > 0:
                total += pos.qty * self._mark(pair, pos.avg_entry)
        return total

    @property
    def e_working(self) -> float:
        return sum(o.qty * (o.price or 0.0) for o in self.working_entries.values()
                   if not o.is_terminal)

    @property
    def e_pending(self) -> float:
        return sum(o.qty * (o.price or 0.0) for o in self.pending_entries.values()
                   if not o.is_terminal)

    def e_reserved(self) -> float:
        return self.e_filled + self.e_working + self.e_pending

    # v4.1 explicit names: reservations include ENTRY intents only.
    # Stops/exits are tracked outside working_entries/pending_entries.
    def e_reserved_entries(self) -> float:
        return self.e_reserved()

    def n_effective_entries(self) -> int:
        return self.n_effective()

    def position_notional_on_pair(self, pair: str) -> float:
        pos = self.positions.get(pair)
        if pos is None or pos.qty <= 0:
            return 0.0
        return pos.qty * self._mark(pair, pos.avg_entry)

    def reserved_breakdown(self) -> dict[str, float]:
        return {
            "e_filled": self.e_filled,
            "e_working": self.e_working,
            "e_pending": self.e_pending,
            "e_reserved": self.e_reserved(),
            "n_effective": float(self.n_effective()),
        }

    def n_effective(self) -> int:
        return len(self.positions) + len(self.working_entries) + len(self.pending_entries)

    def _bucket(self, pair: str) -> str:
        return self.bucket_map.get(pair, f"pair:{pair}")

    def bucket_count(self, pair: str) -> int:
        target = self._bucket(pair)
        count = sum(1 for p in self.positions if self._bucket(p) == target)
        count += sum(1 for o in self.working_entries.values() if self._bucket(o.pair) == target)
        count += sum(1 for o in self.pending_entries.values() if self._bucket(o.pair) == target)
        return count

    # ---- lookups used by gates ----
    def is_spot(self, pair: str) -> bool:
        return pair in self.spot_pairs

    def listing_age_days(self, pair: str) -> int:
        # Fail closed: absent metadata is "too new" until a venue/feed populates it.
        return int(self.listing_ages.get(pair, 0))

    def data_quality_ok(self, pair: str) -> bool:
        # Fail closed: absent data-quality observation is not permission to trade.
        return bool(self.data_quality.get(pair, False))

    def regime_at_submit(self, pair: str) -> Optional[str]:
        # Fail closed: no measured regime => the router must refuse the proposal.
        return self.regimes.get(pair)

    def planned_stop(self, pair: str) -> Optional[float]:
        return self.planned_stops.get(pair)

    def stop_for(self, pair: str) -> Optional[float]:
        pos = self.positions.get(pair)
        return pos.stop_price if pos else None

    # ---- event helpers ----
    def mark(self, pair: str, price: float) -> None:
        self.marks[pair] = float(price)

    def remove_working(self, client_id: str) -> Optional[Order]:
        return self.working_entries.pop(client_id, None)

    def remove_pending(self, client_id: str) -> Optional[Order]:
        return self.pending_entries.pop(client_id, None)

    def all_open_orders(self) -> list[Order]:
        return list(self.working_entries.values()) + list(self.pending_entries.values())

    def unresolved_orders(self) -> list[Order]:
        from .models import OrderState
        return [o for o in self.all_open_orders() if o.state in (OrderState.UNKNOWN, OrderState.RECONCILING)]
