"""Venue interface and deterministic in-memory SimVenue for tests/static validation."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any, Optional

from .book import OrderBook
from .models import OrderAck, OrderState, OrderType, PreviewResult, Side


@dataclass
class VenueOrderView:
    client_id: str
    order_id: Optional[str]
    state: OrderState
    filled_qty: float = 0.0
    avg_fill_price: Optional[float] = None
    fee_usd: float = 0.0
    t_fill: Optional[float] = None
    near_miss: bool = False
    near_miss_drift_bps: Optional[float] = None
    time_to_near_miss_sec: Optional[float] = None
    markout_5s_bps: Optional[float] = None
    markout_30s_bps: Optional[float] = None
    timed_out: bool = False
    raw: dict[str, Any] = field(default_factory=dict)


class Venue(ABC):
    live: bool = False

    @abstractmethod
    def book(self, pair: str) -> OrderBook: ...
    @abstractmethod
    def tick_size(self, pair: str) -> float: ...
    @abstractmethod
    def preview(self, pair: str, side: Side, qty: float, price: float) -> PreviewResult: ...
    @abstractmethod
    def place_post_only(self, pair: str, side: Side, qty: float, price: float, client_id: str) -> OrderAck: ...
    @abstractmethod
    def place_stop_limit(self, pair: str, side: Side, qty: float, stop_price: float,
                         limit_price: float, client_id: str) -> OrderAck: ...
    @abstractmethod
    def place_market_ioc(self, pair: str, side: Side, qty: float, client_id: str,
                         reduce_only: bool = False) -> OrderAck: ...
    @abstractmethod
    def cancel_order(self, *, order_id: Optional[str] = None, client_id: Optional[str] = None) -> bool: ...
    @abstractmethod
    def cancel_all(self, pair: str) -> list[str]: ...
    @abstractmethod
    def wait_order(self, client_id: str, timeout_sec: float) -> Optional[VenueOrderView]: ...
    @abstractmethod
    def get_order(self, client_id: str) -> Optional[VenueOrderView]: ...
    @abstractmethod
    def open_orders(self) -> list[VenueOrderView]: ...


class SimVenue(Venue):
    """Deterministic stand-in venue used for static and scenario tests.

    It never touches the network. `entry_fill_plan` supplies one fill fraction
    for each successive post-only entry: 1.0 full fill, 0<f<1 partial fill then
    cancel, 0.0 no fill then cancel. `ioc_fill_fraction` controls market IOC.
    `stop_limit_to_held` reproduces the venue rule where a stop qty greater than
    held inventory is rejected (triggering the §4.3 stop re-sizing path).
    """

    live = False

    def __init__(self, cfg, books: dict[str, OrderBook], *, entry_fill_plan: Optional[list[float]] = None,
                 ioc_fill_fraction: float = 1.0, stop_limit_to_held: bool = True,
                 tick_size: float = 0.01, near_miss_on_cancel: bool = True,
                 equity: float = 0.0, clock=None):
        import time as _time
        self.cfg = cfg
        self._books = dict(books)
        self.entry_fill_plan = deque(entry_fill_plan or [])
        self.ioc_fill_fraction = ioc_fill_fraction
        self.stop_limit_to_held = stop_limit_to_held
        self._tick = tick_size
        self.near_miss_on_cancel = near_miss_on_cancel
        self.equity = equity
        self.clock = clock or _time.time
        self.orders: dict[str, VenueOrderView] = {}
        self._plans: dict[str, float] = {}
        self._roles: dict[str, str] = {}
        self._prices: dict[str, float] = {}
        self._qtys: dict[str, float] = {}
        self.held: dict[str, float] = defaultdict(float)
        self._counter = 0
        self.fills: list[VenueOrderView] = []

    def book(self, pair: str) -> OrderBook:
        return self._books[pair]

    def tick_size(self, pair: str) -> float:
        return self._tick

    def set_book(self, pair: str, book: OrderBook) -> None:
        self._books[pair] = book

    def preview(self, pair: str, side: Side, qty: float, price: float) -> PreviewResult:
        fee_bps = float(self.cfg.taker_fee_bps_assumed)
        fee_usd = qty * price * fee_bps / 10000.0
        return PreviewResult(fee_bps=fee_bps, fee_usd=fee_usd, est_slippage_bps=0.0,
                             est_slippage_usd=0.0, est_total_cost_usd=fee_usd)

    def _next_id(self) -> tuple[str, str]:
        self._counter += 1
        oid = f"sim-{self._counter:05d}"
        return oid, oid

    def place_post_only(self, pair: str, side: Side, qty: float, price: float, client_id: str) -> OrderAck:
        if client_id in self.orders:
            v = self.orders[client_id]
            return OrderAck(v.order_id, v.state, raw={"idempotent": True})
        oid, _ = self._next_id()
        v = VenueOrderView(client_id=client_id, order_id=oid, state=OrderState.WORKING,
                           raw={"pair": pair, "side": side.value, "qty": qty, "price": price, "order_type": OrderType.LIMIT_GTC.value})
        self.orders[client_id] = v
        self._plans[client_id] = self.entry_fill_plan.popleft() if self.entry_fill_plan else 1.0
        self._roles[client_id] = "entry"
        self._prices[client_id] = price
        self._qtys[client_id] = qty
        return OrderAck(oid, OrderState.WORKING)

    def place_stop_limit(self, pair: str, side: Side, qty: float, stop_price: float,
                         limit_price: float, client_id: str) -> OrderAck:
        if client_id in self.orders:
            v = self.orders[client_id]
            return OrderAck(v.order_id, v.state, raw={"idempotent": True})
        if self.stop_limit_to_held and qty > self.held.get(pair, 0.0) + 1e-12:
            return OrderAck(None, OrderState.REJECTED, error="stop qty exceeds held inventory",
                            raw={"qty": qty, "held": self.held.get(pair, 0.0)})
        oid, _ = self._next_id()
        v = VenueOrderView(client_id=client_id, order_id=oid, state=OrderState.WORKING,
                           raw={"pair": pair, "side": side.value, "qty": qty, "stop_price": stop_price,
                                "limit_price": limit_price, "order_type": OrderType.STOP_LIMIT_GTC.value})
        self.orders[client_id] = v
        self._roles[client_id] = "stop"
        self._prices[client_id] = limit_price
        self._qtys[client_id] = qty
        return OrderAck(oid, OrderState.WORKING, raw={"stop_price": stop_price, "limit_price": limit_price})

    def place_market_ioc(self, pair: str, side: Side, qty: float, client_id: str, reduce_only: bool = False) -> OrderAck:
        oid, _ = self._next_id()
        px = self._books[pair].mid()
        frac = self.ioc_fill_fraction
        fill_qty = qty * max(0.0, min(1.0, frac))
        if reduce_only and side == Side.SELL:
            fill_qty = min(fill_qty, self.held.get(pair, 0.0))
        state = OrderState.FILLED if fill_qty >= qty - 1e-12 else (OrderState.PARTIAL if fill_qty > 0 else OrderState.CANCELLED)
        v = VenueOrderView(client_id=client_id, order_id=oid, state=state, filled_qty=fill_qty,
                           avg_fill_price=px if fill_qty else None, fee_usd=fill_qty * px * self.cfg.taker_fee_bps_assumed / 10000.0,
                           t_fill=self.clock() if fill_qty else None,
                           raw={"pair": pair, "side": side.value, "qty": qty, "price": px,
                                "order_type": OrderType.MARKET_IOC.value, "reduce_only": reduce_only})
        self.orders[client_id] = v
        self._roles[client_id] = "exit" if reduce_only else "entry_ioc"
        self._prices[client_id] = px
        self._qtys[client_id] = qty
        if fill_qty > 0:
            self._apply_fill(pair, side, fill_qty, px, client_id, state)
        return OrderAck(oid, state, raw=v.raw)

    def _apply_fill(self, pair: str, side: Side, qty: float, price: float, client_id: str, state: OrderState) -> None:
        if side == Side.BUY:
            self.held[pair] = self.held.get(pair, 0.0) + qty
        else:
            self.held[pair] = max(0.0, self.held.get(pair, 0.0) - qty)
        v = self.orders.get(client_id)
        if v is not None:
            self.fills.append(v)

    def wait_order(self, client_id: str, timeout_sec: float) -> Optional[VenueOrderView]:
        v = self.orders.get(client_id)
        if v is None:
            return None
        if v.state != OrderState.WORKING:
            return v
        frac = self._plans.pop(client_id, 0.0)
        qty = self._qtys.get(client_id, v.raw.get("qty", 0.0))
        price = self._prices.get(client_id, 0.0)
        pair = v.raw.get("pair")
        side = Side(v.raw.get("side"))
        now = self.clock()
        v.raw["fill_fraction"] = frac
        v.t_fill = None
        if frac >= 1.0 - 1e-12:
            v.state = OrderState.FILLED
            v.filled_qty = qty
            v.avg_fill_price = price
            v.t_fill = now
            v.fee_usd = qty * price * self.cfg.maker_fee_bps_assumed / 10000.0
            self._apply_fill(pair, side, qty, price, client_id, v.state)
        else:
            # Partial fills are filled then cancelled; no-fill cancels at timeout.
            filled = qty * max(0.0, min(1.0, frac))
            if filled > 0:
                v.filled_qty = filled
                v.avg_fill_price = price
                v.t_fill = now
                v.fee_usd = filled * price * self.cfg.maker_fee_bps_assumed / 10000.0
                self._apply_fill(pair, side, filled, price, client_id, OrderState.PARTIAL)
            else:
                v.near_miss = self.near_miss_on_cancel
                v.near_miss_drift_bps = 4.0 if v.near_miss else None
                v.time_to_near_miss_sec = 10.0 if v.near_miss else None
            v.state = OrderState.CANCELLED
            v.timed_out = True
        return v

    def get_order(self, client_id: str) -> Optional[VenueOrderView]:
        return self.orders.get(client_id)

    def cancel_order(self, *, order_id: Optional[str] = None, client_id: Optional[str] = None) -> bool:
        target = None
        if client_id is not None:
            target = self.orders.get(client_id)
        if target is None and order_id is not None:
            target = next((v for v in self.orders.values() if v.order_id == order_id), None)
        if target is None:
            return False
        if target.state in (OrderState.WORKING, OrderState.PARTIAL, OrderState.CANCEL_PENDING):
            target.state = OrderState.CANCELLED
        return True

    def cancel_all(self, pair: str) -> list[str]:
        out = []
        for cid, v in list(self.orders.items()):
            if v.raw.get("pair") == pair and v.state in (OrderState.WORKING, OrderState.PARTIAL, OrderState.CANCEL_PENDING):
                v.state = OrderState.CANCELLED
                out.append(v.order_id or cid)
        return out

    def open_orders(self) -> list[VenueOrderView]:
        return [v for v in self.orders.values() if v.state not in (OrderState.FILLED, OrderState.CANCELLED, OrderState.REJECTED)]

    def trigger_stop(self, pair: str, limit_price: Optional[float] = None) -> Optional[VenueOrderView]:
        """Test helper: fill the latest active stop for `pair` at its limit price."""
        cand = [v for cid, v in self.orders.items() if self._roles.get(cid) == "stop"
                and v.raw.get("pair") == pair and v.state == OrderState.WORKING]
        if not cand:
            return None
        v = cand[-1]
        qty = self._qtys.get(v.client_id, v.raw.get("qty", 0.0))
        price = limit_price if limit_price is not None else v.raw.get("limit_price", self._prices.get(v.client_id, 0.0))
        v.state = OrderState.FILLED
        v.filled_qty = qty
        v.avg_fill_price = price
        v.t_fill = self.clock()
        v.fee_usd = qty * price * self.cfg.taker_fee_bps_assumed / 10000.0
        v.raw["triggered"] = True
        self._apply_fill(pair, Side.SELL, qty, price, v.client_id, v.state)
        return v
