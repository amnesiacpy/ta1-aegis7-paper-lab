"""Paper fill / queue simulator (stage 4): a deterministic, offline ``Venue``.

This module is test infrastructure. It does not talk to any network, it does not
place live orders, and a replay through it is **not** evidence of profitability.

``PaperVenue`` implements the same :class:`ta1.venue.Venue` interface the
execution engine already uses for ``SimVenue`` and ``CoinbaseVenue``.  Unlike
``SimVenue`` (which fills from a scripted fraction), it is driven by an event
stream of order-book snapshots and trade prints:

    venue = PaperVenue(cfg)                    # fees from cfg, or pass bps explicitly
    venue.on_book("BTC-USD", book)             # snapshot/update (OrderBook or dict)
    venue.on_trade("BTC-USD", 99.99, 3.0, "SELL")
    ack = venue.place_post_only("BTC-USD", Side.BUY, 2.0, 99.99, "cid-1")
    ...
    view = venue.get_order("cid-1")             # cumulative filled_qty / state

``side`` passed to :meth:`PaperVenue.on_trade` is the **aggressor** side (the
taker): ``"SELL"`` means a sell market order hit resting bids; ``"BUY"`` means a
buy market order lifted resting asks.  Coinbase's websocket ``market_trades``
field is the *maker* side, so :func:`ta1.replay.record_events` inverts it when
normalising raw feed messages.  If ``side`` is omitted/unknown the venue tries to
infer it from the current book; if that is ambiguous the trade does not fill
resting orders (stops still trigger from the print price).

Queue / fill model (conservative)
---------------------------------
* **Queue ahead.** A resting post-only buy at ``L`` is placed behind the
  displayed bid size at ``L`` (``0`` when ``L`` is a new price level, e.g. inside
  the spread).  A resting sell at ``L`` is placed behind the displayed ask size
  at ``L``.  Additional own orders at the same price queue behind earlier own
  orders.  Queue ahead is tracked **per price level**, not per order.
* **Trade at our price.** A sell-aggressor print at ``P == L`` first consumes the
  bid queue ahead of us, then fills our orders in time priority (partial fills
  allowed); a buy-aggressor print at ``P == L`` mirrors that for resting sells.
  Same-side prints never fill a resting order.
* **Trade through.** A sell-aggressor print strictly below our resting buy
  limit (or a buy-aggressor print strictly above our resting sell limit) is
  treated as evidence that our price level was cleared: the full remainder is
  filled at the order's limit price (no price improvement).  This is deliberately
  pessimistic: once the market trades through the limit we assume we were hit.
* **Book cross.** If a book update shows ``best_ask <= L`` for a resting buy
  (``best_bid >= L`` for a resting sell), the full remainder is filled at the
  limit price.  This is the "you never avoid an adverse fill once the market
  reaches your price" assumption.  Displayed size at the crossing level is *not*
  consumed (the snapshot is treated as evidence of a trade-through, not as
  executable liquidity for resting maker orders).  Partial fills therefore come
  from trade prints; a book cross fills the remainder all-or-nothing.
* **External cancels / depth changes.** By default queue ahead only shrinks from
  qualifying trade prints (conservative: we never assume the queue in front of
  us cancelled).  Set ``queue_tracks_book=True`` (or cfg
  ``paper_queue_tracks_book``) to also shrink queue ahead to the displayed size
  at our level on each book update; this assumes full-depth snapshots and is off
  by default.
* **Post-only.** A post-only order that would cross the touch (buy ``>=``
  best ask, sell ``<=`` best bid) is rejected.  If no book is known yet it is
  accepted with queue ahead 0 and can later fill on a trade/book cross.

Order lifecycle
---------------
* States: ``WORKING`` -> ``PARTIAL`` -> ``FILLED`` (fully filled), or
  ``CANCELLED`` (remainder cancelled).  ``PARTIAL`` is non-terminal (the order
  still rests).  Terminal states are exactly ``FILLED`` / ``CANCELLED`` /
  ``REJECTED``.  ``filled_qty`` and ``avg_fill_price`` are always cumulative.
* **Cancel latency.** ``cancel_order`` / ``cancel_all`` are immediate by default
  (``cancel_delay_ticks=0``).  With ``cancel_delay_ticks=N`` the order enters
  ``CANCEL_PENDING`` and remains fillable for the next ``N`` market events
  (``on_book`` / ``on_trade`` / ``advance_ticks``); at the end of the N-th tick
  it becomes ``CANCELLED`` unless it filled first.  That lets tests exercise a
  cancel/fill race and lets the engine's "cancel unconfirmed -> keep reservation"
  path be replayed faithfully.  One tick is one market event passed to the
  venue (any pair), or one ``advance_ticks`` step.
* **Stop-limit.** A sell stop triggers when the last trade is ``<= stop_price``;
  a buy stop when the last trade is ``>= stop_price``.  Book updates can also
  trigger: sell stop when ``best_bid <= stop_price``, buy stop when
  ``best_ask >= stop_price`` (``stop_trigger_on_book=True`` by default).
  ``raw["trigger_status"]`` becomes ``"STOP_TRIGGERED"`` and stays so.  A
  triggered stop "behaves as a limit": if the limit is marketable it executes
  against displayed levels with **taker** fee (price improvement possible); any
  remainder rests at the limit price and later fills as a maker with queue
  priority.  If it never fills it stays ``WORKING``/``PARTIAL`` with
  ``STOP_TRIGGERED`` -- it is never silently cancelled.
* **Market IOC.** Walks the opposite side level by level (VWAP, price improvement
  across levels) with **taker** fee and never rests.  If it cannot fill the whole
  requested quantity the remainder is cancelled: state ``CANCELLED`` with
  cumulative ``filled_qty > 0`` and ``raw["ioc_unfilled_qty"]``.  A reduce-only
  sell is capped at current held inventory (a reduce-only buy at short inventory,
  if one exists).
* **Idempotent client ids.** Re-submitting an existing ``client_id`` (any order
  type, any state) returns an ack mirroring the existing order with
  ``raw["idempotent"] = True``; no second order is created.  Rejected attempts
  are remembered too, so a retried rejected id stays rejected.

Accounting / limitations
-----------------------
* ``held[pair]`` is **signed** inventory (buys add, sells subtract); by default
  shorts are allowed so the sell-side queue model can be tested directly.  Pass
  ``allow_short=False`` (or cfg ``paper_allow_short=false``) to reject
  post-only/stop sells exceeding held and cap IOC sells to held.  The execution
  engine enforces spot reduce-only on exits independently.
* ``cash`` tracks USD cash flow net of fees; ``fees_paid_usd`` tracks fees;
  ``realized_pnl_usd`` is average-cost realized PnL **gross of fees**.
  :meth:`mark_to_market` returns equity, PnL (net of fees, marked), realized
  (gross/net), unrealized and per-pair average cost.
* No self-impact: simulated fills never mutate the observed book, and one
  order's fill does not reduce the book liquidity another order sees in the same
  event.  No latency/partial-queue-probability model beyond ``cancel_delay_ticks``.
* Timestamps: ``ts_ms`` arguments and book ``ts_ms`` are epoch milliseconds and
  become ``VenueOrderView.t_fill`` (seconds).  If no timestamp has been seen,
  ``t_fill`` is ``None``.  No wall clock is consulted unless ``clock_ms`` is
  explicitly supplied, so runs are deterministic.
* ``wait_order`` never blocks on its own.  An event-driven caller drives
  ``on_book`` / ``on_trade`` and polls :meth:`get_order`; when an advance hook is
  installed (``ReplayRunner`` installs one) ``wait_order`` synchronously advances
  the replay stream until the order is terminal or the simulated timeout
  expires, then requests cancellation like ``CoinbaseVenue.wait_order``.

Optional tuning fields (read with ``getattr(cfg, ..., default)``; no config file
change is required): ``paper_tick_size``, ``paper_tick_sizes``,
``paper_cancel_delay_ticks``, ``paper_queue_tracks_book``,
``paper_stop_trigger_on_book``, ``paper_allow_short``, ``paper_starting_cash``.
Fees default to the existing ``cfg.maker_fee_bps_assumed`` /
``cfg.taker_fee_bps_assumed``.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Optional

from .book import OrderBook
from .models import (
    TERMINAL_STATES,
    OrderAck,
    OrderState,
    OrderType,
    PreviewResult,
    Side,
)
from .venue import Venue, VenueOrderView

__all__ = ["PaperFill", "PaperVenue"]

_QTY_EPS = 1e-12
_PRICE_REL_EPS = 1e-9


def _price_tol(*prices: float) -> float:
    m = max((abs(float(p)) for p in prices), default=1.0)
    return _PRICE_REL_EPS * max(1.0, m)


def _price_close(a: float, b: float) -> bool:
    return abs(float(a) - float(b)) <= _price_tol(a, b)


def _finite(*values: float) -> bool:
    return all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))
               for v in values)


@dataclass(frozen=True)
class PaperFill:
    """One simulated execution (one per price level per triggering event).

    ``size`` is the base quantity of this execution and ``fee_usd`` the fee on
    it.  An order that fills across two levels, or in two partial prints,
    produces two ``PaperFill`` records; ``VenueOrderView.filled_qty`` /
    ``avg_fill_price`` / ``fee_usd`` aggregate them.
    """

    seq: int
    client_id: str
    order_id: Optional[str]
    pair: str
    side: str  # "BUY" | "SELL"
    price: float
    size: float
    fee_usd: float
    fee_bps: float
    is_maker: bool
    ts_ms: Optional[float]
    reason: str  # trade | trade_through | book_cross | ioc | stop_marketable
    trigger_status: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "client_id": self.client_id,
            "order_id": self.order_id,
            "pair": self.pair,
            "side": self.side,
            "price": self.price,
            "size": self.size,
            "fee_usd": self.fee_usd,
            "fee_bps": self.fee_bps,
            "is_maker": self.is_maker,
            "ts_ms": self.ts_ms,
            "reason": self.reason,
            "trigger_status": self.trigger_status,
        }


@dataclass
class _Level:
    """Our simulated orders resting at one (pair, side, price) level."""

    market_ahead: float = 0.0
    order_ids: list[str] = field(default_factory=list)


@dataclass
class _OrderMeta:
    client_id: str
    order_id: Optional[str]
    pair: str
    side: Side
    qty: float
    order_type: OrderType
    kind: str  # "limit" (post-only) | "stop" | "ioc"
    limit_price: Optional[float] = None
    stop_price: Optional[float] = None
    post_only: bool = False
    reduce_only: bool = False
    trigger_status: str = "NONE"  # NONE | NOT_TRIGGERED | STOP_TRIGGERED
    cancel_effective_tick: Optional[int] = None
    queue_ahead_at_entry: Optional[float] = None


class PaperVenue(Venue):
    """Deterministic queue/fill simulator for offline replay and tests.

    See the module docstring for the matching rules and limitations.
    ``live`` is always ``False``; no network or credential code is imported.
    """

    live = False

    # ------------------------------------------------------------------ setup
    def __init__(
        self,
        cfg: Any = None,
        *,
        books: Optional[Mapping[str, Any]] = None,
        tick_size: Optional[float] = None,
        tick_sizes: Optional[Mapping[str, float]] = None,
        maker_fee_bps: Optional[float] = None,
        taker_fee_bps: Optional[float] = None,
        cancel_delay_ticks: Optional[int] = None,
        queue_tracks_book: Optional[bool] = None,
        stop_trigger_on_book: Optional[bool] = None,
        allow_short: Optional[bool] = None,
        starting_cash: Optional[float] = None,
        clock_ms: Optional[Callable[[], Optional[float]]] = None,
        advance_hook: Optional[Callable[[str, Optional[float]], None]] = None,
    ):
        self.cfg = cfg
        self.live = False
        self.tick_size_default = float(self._cfg_opt(tick_size, "paper_tick_size", 0.01))
        cfg_tick_sizes = getattr(cfg, "paper_tick_sizes", None) or {}
        self._tick_sizes = {str(k): float(v) for k, v in dict(cfg_tick_sizes).items()}
        if tick_sizes:
            self._tick_sizes.update({str(k): float(v) for k, v in tick_sizes.items()})
        self.maker_fee_bps = float(self._cfg_opt(maker_fee_bps, "maker_fee_bps_assumed", 0.0))
        self.taker_fee_bps = float(self._cfg_opt(taker_fee_bps, "taker_fee_bps_assumed", 0.0))
        self.cancel_delay_ticks = max(0, int(self._cfg_opt(cancel_delay_ticks, "paper_cancel_delay_ticks", 0)))
        self.queue_tracks_book = bool(self._cfg_opt(queue_tracks_book, "paper_queue_tracks_book", False))
        self.stop_trigger_on_book = bool(self._cfg_opt(stop_trigger_on_book, "paper_stop_trigger_on_book", True))
        self.allow_short = bool(self._cfg_opt(allow_short, "paper_allow_short", True))
        self.starting_cash = float(self._cfg_opt(starting_cash, "paper_starting_cash", 0.0))
        self.clock_ms = clock_ms
        self._advance_hook = advance_hook

        self._books: dict[str, OrderBook] = {}
        for pair, book in (books or {}).items():
            self._books[str(pair)] = self._as_book(book)

        self.orders: dict[str, VenueOrderView] = {}
        self._meta: dict[str, _OrderMeta] = {}
        self._levels: dict[tuple[str, Side, float], _Level] = {}
        self.fills: list[PaperFill] = []
        self.last_trade: dict[str, dict[str, Any]] = {}

        self.held: dict[str, float] = defaultdict(float)
        self.cash: float = self.starting_cash
        self.fees_paid_usd: float = 0.0
        self.realized_pnl_usd: float = 0.0  # gross of fees, average-cost basis
        self._avg_cost: dict[str, float] = {}

        self.tick: int = 0  # number of market events processed
        self.now_ms: Optional[float] = None
        self._order_counter = 0
        self._auto_counter = 0

    def _cfg_opt(self, value: Any, cfg_attr: str, default: Any) -> Any:
        if value is not None:
            return value
        v = getattr(self.cfg, cfg_attr, None)
        return default if v is None else v

    @staticmethod
    def _as_book(book: Any) -> OrderBook:
        if isinstance(book, OrderBook):
            return book
        if isinstance(book, Mapping):
            ts = book.get("ts_ms", book.get("timestamp"))
            return OrderBook(book.get("bids", []) or [], book.get("asks", []) or [], ts_ms=ts)
        raise TypeError(f"PaperVenue expected an OrderBook or mapping, got {type(book).__name__}")

    def set_advance_hook(self, hook: Optional[Callable[[str, Optional[float]], None]]) -> None:
        """Install (or clear) the callback used by :meth:`wait_order` to advance a replay."""
        self._advance_hook = hook

    # ------------------------------------------------------------------ market data
    def book(self, pair: str) -> OrderBook:
        return self._books[pair]

    def tick_size(self, pair: str) -> float:
        return float(self._tick_sizes.get(pair, self.tick_size_default))

    def last_trade_price(self, pair: str) -> Optional[float]:
        rec = self.last_trade.get(pair)
        return None if rec is None else float(rec["price"])

    def _set_event_time(self, ts_ms: Optional[float]) -> None:
        if ts_ms is not None:
            self.now_ms = float(ts_ms)
        elif self.clock_ms is not None:
            v = self.clock_ms()
            if v is not None:
                self.now_ms = float(v)

    def on_book(self, pair: str, book: Any) -> list[PaperFill]:
        """Apply a full book snapshot/update and match resting orders against it.

        Accepts an :class:`OrderBook` or a ``{"bids", "asks", "ts_ms"}`` mapping.
        A resting buy fills when ``best_ask <= limit``; a resting sell fills when
        ``best_bid >= limit`` (see module docstring).  Stops can trigger from the
        quote (``stop_trigger_on_book``).  Returns the fills created by this event.
        """
        book = self._as_book(book)
        self.tick += 1
        self._set_event_time(book.ts_ms)
        self._books[pair] = book

        fills: list[PaperFill] = []
        if self.queue_tracks_book:
            self._shrink_queues_from_book(pair)
        fills.extend(self._cross_fills(pair))
        fills.extend(self._trigger_stops(pair, via="book"))
        self._finalize_due_cancels()
        return fills

    def apply_book(self, pair: str, book: Any) -> list[PaperFill]:
        """Alias for :meth:`on_book` (kept because callers may drive stops via ``apply_book``)."""
        return self.on_book(pair, book)

    def on_trade(
        self,
        pair: str,
        price: float,
        size: float,
        side: Any = None,
        ts_ms: Optional[float] = None,
    ) -> list[PaperFill]:
        """Apply a trade print and match resting orders / trigger stops.

        ``side`` is the **aggressor** side: ``"SELL"`` hits resting bids,
        ``"BUY"`` lifts resting asks.  When omitted it is inferred from the book
        (price at/above best ask -> BUY; at/below best bid -> SELL); if that is
        ambiguous the trade does not fill maker orders but still triggers stops
        by its print price.  Returns the fills created by this event.
        """
        try:
            price = float(price)
            size = float(size)
        except (TypeError, ValueError):
            return []
        if not _finite(price, size) or price <= 0 or size <= 0:
            return []

        self.tick += 1
        self._set_event_time(ts_ms)
        aggressor = self._resolve_trade_side(pair, price, side)
        self.last_trade[pair] = {
            "price": price,
            "size": size,
            "side": aggressor.value if aggressor is not None else (str(side) if side is not None else None),
            "ts_ms": self.now_ms,
        }

        fills: list[PaperFill] = []
        fills.extend(self._trade_through(pair, price, aggressor))
        if aggressor == Side.SELL:
            fills.extend(self._match_level_at_price(pair, Side.BUY, price, size))
        elif aggressor == Side.BUY:
            fills.extend(self._match_level_at_price(pair, Side.SELL, price, size))
        fills.extend(self._trigger_stops(pair, via="trade"))
        self._finalize_due_cancels()
        return fills

    def advance_ticks(self, n: int = 1) -> list[str]:
        """Advance idle ticks (no matching) so delayed cancels can take effect.

        Returns the client ids of orders that became ``CANCELLED``.
        """
        cancelled: list[str] = []
        for _ in range(max(0, int(n))):
            self.tick += 1
            if self.clock_ms is not None:
                self._set_event_time(None)
            cancelled.extend(self._finalize_due_cancels())
        return cancelled

    # ------------------------------------------------------------------ venue API
    def preview(self, pair: str, side: Side, qty: float, price: float) -> PreviewResult:
        """Conservative preview mirroring SimVenue: taker fee estimate, zero slippage.

        Preview is called by the engine before it decides to join; a post-only
        limit is not expected to cross, so no immediate slippage is estimated.
        """
        fee_bps = float(self.taker_fee_bps)
        fee_usd = float(qty) * float(price) * fee_bps / 10000.0
        return PreviewResult(fee_bps=fee_bps, fee_usd=fee_usd, est_slippage_bps=0.0,
                             est_slippage_usd=0.0, est_total_cost_usd=fee_usd)

    def place_post_only(self, pair: str, side: Side, qty: float, price: float,
                        client_id: str) -> OrderAck:
        side = Side(side)
        client_id = self._client_id_or_auto(client_id)
        if client_id in self.orders:
            return self._idempotent_ack(client_id)
        qty, price = float(qty), float(price)
        err = self._validate_qty_price(qty, price)
        if err is None and side == Side.SELL and not self.allow_short:
            held = float(self.held.get(pair, 0.0))
            if qty > held + _QTY_EPS:
                err = "sell qty exceeds held inventory (allow_short=False)"
        if err is None:
            book = self._books.get(pair)
            if book is not None:
                if side == Side.BUY and book.best_ask is not None and price >= book.best_ask - _price_tol(price, book.best_ask):
                    err = "post_only would cross the book (buy price >= best ask)"
                elif side == Side.SELL and book.best_bid is not None and price <= book.best_bid + _price_tol(price, book.best_bid):
                    err = "post_only would cross the book (sell price <= best bid)"
        if err is not None:
            return self._reject(client_id, pair, err, raw={
                "side": side.value, "qty": qty, "price": price,
                "order_type": OrderType.LIMIT_GTC.value, "post_only": True, "role": "entry"})

        oid = self._next_order_id()
        raw: dict[str, Any] = {
            "client_id": client_id, "pair": pair, "side": side.value, "qty": qty, "price": price,
            "order_type": OrderType.LIMIT_GTC.value, "post_only": True, "reduce_only": False,
            "role": "entry", "filled_qty": 0.0, "remaining_qty": qty,
            "maker_fee_bps": self.maker_fee_bps, "taker_fee_bps": self.taker_fee_bps,
        }
        view = VenueOrderView(client_id=client_id, order_id=oid, state=OrderState.WORKING, raw=raw)
        meta = _OrderMeta(client_id=client_id, order_id=oid, pair=pair, side=side, qty=qty,
                          order_type=OrderType.LIMIT_GTC, kind="limit", limit_price=price,
                          post_only=True)
        self.orders[client_id] = view
        self._meta[client_id] = meta
        self._join_level(pair, side, price, client_id)
        return OrderAck(oid, view.state, raw=dict(view.raw))

    def place_stop_limit(self, pair: str, side: Side, qty: float, stop_price: float,
                         limit_price: float, client_id: str) -> OrderAck:
        side = Side(side)
        client_id = self._client_id_or_auto(client_id)
        if client_id in self.orders:
            return self._idempotent_ack(client_id)
        qty, stop_price, limit_price = float(qty), float(stop_price), float(limit_price)
        err = self._validate_qty_price(qty, limit_price)
        if err is None and (not _finite(stop_price) or stop_price <= 0):
            err = "invalid stop price"
        if err is None and side == Side.SELL and not self.allow_short:
            held = float(self.held.get(pair, 0.0))
            if qty > held + _QTY_EPS:
                err = "stop sell qty exceeds held inventory (allow_short=False)"
        if err is not None:
            return self._reject(client_id, pair, err, raw={
                "side": side.value, "qty": qty, "stop_price": stop_price, "limit_price": limit_price,
                "order_type": OrderType.STOP_LIMIT_GTC.value, "role": "stop"})

        oid = self._next_order_id()
        raw: dict[str, Any] = {
            "client_id": client_id, "pair": pair, "side": side.value, "qty": qty,
            "price": limit_price, "order_type": OrderType.STOP_LIMIT_GTC.value,
            "stop_price": stop_price, "limit_price": limit_price,
            "trigger_status": "NOT_TRIGGERED", "triggered": False,
            "post_only": False, "reduce_only": False, "role": "stop",
            "filled_qty": 0.0, "remaining_qty": qty,
            "maker_fee_bps": self.maker_fee_bps, "taker_fee_bps": self.taker_fee_bps,
        }
        view = VenueOrderView(client_id=client_id, order_id=oid, state=OrderState.WORKING, raw=raw)
        meta = _OrderMeta(client_id=client_id, order_id=oid, pair=pair, side=side, qty=qty,
                          order_type=OrderType.STOP_LIMIT_GTC, kind="stop",
                          limit_price=limit_price, stop_price=stop_price,
                          trigger_status="NOT_TRIGGERED")
        self.orders[client_id] = view
        self._meta[client_id] = meta
        # A stop placed when the last trade (or, when enabled, the quote) is
        # already through the stop triggers immediately.  It may fill as a
        # marketable limit or rest at its limit price.
        self._trigger_stops(pair, via="placement")
        return OrderAck(oid, view.state, raw=dict(view.raw))

    def place_market_ioc(self, pair: str, side: Side, qty: float, client_id: str,
                         reduce_only: bool = False) -> OrderAck:
        side = Side(side)
        client_id = self._client_id_or_auto(client_id)
        if client_id in self.orders:
            return self._idempotent_ack(client_id)
        qty = float(qty)
        err = self._validate_qty_price(qty, 1.0)
        if err is not None:
            return self._reject(client_id, pair, err, raw={
                "side": side.value, "qty": qty, "order_type": OrderType.MARKET_IOC.value,
                "reduce_only": bool(reduce_only), "role": "exit" if reduce_only else "entry_ioc"})

        oid = self._next_order_id()
        raw: dict[str, Any] = {
            "client_id": client_id, "pair": pair, "side": side.value, "qty": qty, "price": None,
            "order_type": OrderType.MARKET_IOC.value, "post_only": False,
            "reduce_only": bool(reduce_only), "role": "exit" if reduce_only else "entry_ioc",
            "filled_qty": 0.0, "remaining_qty": qty,
            "maker_fee_bps": self.maker_fee_bps, "taker_fee_bps": self.taker_fee_bps,
        }
        view = VenueOrderView(client_id=client_id, order_id=oid, state=OrderState.WORKING, raw=raw)
        meta = _OrderMeta(client_id=client_id, order_id=oid, pair=pair, side=side, qty=qty,
                          order_type=OrderType.MARKET_IOC, kind="ioc", reduce_only=bool(reduce_only))
        self.orders[client_id] = view
        self._meta[client_id] = meta

        # Quantity that is allowed to execute under reduce-only / no-short rules.
        effective_qty = qty
        if side == Side.SELL and (reduce_only or not self.allow_short):
            effective_qty = min(effective_qty, max(0.0, float(self.held.get(pair, 0.0))))
        elif side == Side.BUY and reduce_only:
            effective_qty = min(effective_qty, max(0.0, -float(self.held.get(pair, 0.0))))
        raw["effective_qty"] = effective_qty

        book = self._books.get(pair)
        if book is not None and effective_qty > _QTY_EPS:
            levels = book.asks if side == Side.BUY else book.bids
            for level_price, level_size in levels:
                remaining_eff = effective_qty - view.filled_qty
                if remaining_eff <= _QTY_EPS:
                    break
                take = min(remaining_eff, float(level_size))
                if take <= _QTY_EPS:
                    continue
                self._record_fill(meta, float(level_price), take, is_maker=False, reason="ioc")

        if view.filled_qty <= _QTY_EPS:
            view.state = OrderState.CANCELLED
            raw["cancel_reason"] = "ioc_unfilled"
            raw["ioc_unfilled_qty"] = qty
        elif view.filled_qty >= qty - _QTY_EPS:
            view.state = OrderState.FILLED
        else:
            # IOC: the unexecuted remainder is cancelled immediately, so the
            # order is terminal CANCELLED with cumulative filled_qty > 0.
            view.state = OrderState.CANCELLED
            raw["cancel_reason"] = "ioc_remainder"
            raw["ioc_unfilled_qty"] = max(0.0, qty - view.filled_qty)
        raw["filled_qty"] = view.filled_qty
        raw["remaining_qty"] = max(0.0, qty - view.filled_qty)
        raw["avg_fill_price"] = view.avg_fill_price
        return OrderAck(oid, view.state, raw=dict(view.raw))

    def cancel_order(self, *, order_id: Optional[str] = None,
                     client_id: Optional[str] = None) -> bool:
        """Request cancellation.  True if a live order was found and the request accepted.

        With ``cancel_delay_ticks=0`` the order is ``CANCELLED`` immediately.
        With a positive delay it becomes ``CANCEL_PENDING`` and stays fillable
        for that many further market events.  Returns False for unknown or
        already-terminal orders.
        """
        target_cid: Optional[str] = None
        if client_id is not None and client_id in self.orders:
            target_cid = client_id
        elif order_id is not None:
            for cid, v in self.orders.items():
                if v.order_id == order_id:
                    target_cid = cid
                    break
        if target_cid is None:
            return False
        view = self.orders[target_cid]
        if view.state in TERMINAL_STATES:
            return False
        if view.state == OrderState.CANCEL_PENDING:
            return True  # idempotent while the cancel is in flight
        view.raw["cancel_requested_tick"] = self.tick
        view.raw["cancel_reason"] = "user"
        if self.cancel_delay_ticks <= 0:
            view.raw["cancel_effective_tick"] = self.tick
            view.state = OrderState.CANCEL_PENDING
            self._apply_cancel(target_cid)
            return True
        effective = self.tick + self.cancel_delay_ticks
        view.state = OrderState.CANCEL_PENDING
        view.raw["cancel_pending"] = True
        view.raw["cancel_effective_tick"] = effective
        self._meta[target_cid].cancel_effective_tick = effective
        return True

    def cancel_all(self, pair: str) -> list[str]:
        """Cancel every live order on ``pair``; returns accepted order ids (or client ids)."""
        out: list[str] = []
        for cid, view in list(self.orders.items()):
            if view.raw.get("pair") != pair:
                continue
            if view.state in TERMINAL_STATES:
                continue
            if self.cancel_order(client_id=cid):
                out.append(view.order_id or cid)
        return out

    def finalize_pending_cancels(self) -> list[str]:
        """Apply all in-flight cancels immediately (end-of-stream helper).

        No further market events can fill the orders, so ``CANCEL_PENDING``
        orders are settled to ``CANCELLED``.  Returns the affected client ids.
        """
        out: list[str] = []
        for cid, view in list(self.orders.items()):
            if view.state == OrderState.CANCEL_PENDING and self._apply_cancel(cid):
                out.append(cid)
        return out

    def cancel_ticks_remaining(self, client_id: str) -> int:
        """Ticks until a pending cancel takes effect (0 if not pending)."""
        meta = self._meta.get(client_id)
        view = self.orders.get(client_id)
        if meta is None or view is None or view.state != OrderState.CANCEL_PENDING:
            return 0
        if meta.cancel_effective_tick is None:
            return 0
        return max(0, meta.cancel_effective_tick - self.tick)

    def wait_order(self, client_id: str, timeout_sec: float) -> Optional[VenueOrderView]:
        """Return the order view, advancing replay events first when a hook is installed.

        Without an advance hook this is a non-blocking snapshot (the caller
        drives ``on_book`` / ``on_trade``).  ``ReplayRunner`` installs a hook so
        the execution engine's synchronous ``wait_order(cid, timeout)`` works
        against a deterministic event stream: events up to ``timeout_sec`` of
        simulated time are consumed; at expiry the order is cancelled (subject
        to ``cancel_delay_ticks``) and its resulting view is returned.
        """
        view = self.orders.get(client_id)
        if view is None:
            return None
        if view.state not in TERMINAL_STATES and self._advance_hook is not None:
            self._advance_hook(client_id, timeout_sec)
            view = self.orders.get(client_id)
        return view

    def get_order(self, client_id: str) -> Optional[VenueOrderView]:
        return self.orders.get(client_id)

    def open_orders(self) -> list[VenueOrderView]:
        return [v for v in self.orders.values() if v.state not in TERMINAL_STATES]

    def queue_ahead(self, client_id: str) -> Optional[float]:
        """Live queue ahead (market + earlier own orders) for a resting order, if resting."""
        meta = self._meta.get(client_id)
        if meta is None or meta.kind == "ioc" or meta.limit_price is None:
            return None
        if meta.kind == "stop" and meta.trigger_status != "STOP_TRIGGERED":
            return None
        key, level = self._find_level(meta.pair, meta.side, meta.limit_price)
        if level is None or client_id not in level.order_ids:
            return None
        idx = level.order_ids.index(client_id)
        own_ahead = sum(self._remaining(oid) for oid in level.order_ids[:idx])
        return level.market_ahead + own_ahead

    # ------------------------------------------------------------------ portfolio
    def mark_to_market(self, prices: Optional[Mapping[str, float]] = None) -> dict[str, Any]:
        """Mark inventory and return cash/equity/PnL accounting.

        ``pnl_usd`` is mark-to-market PnL **net of fees** relative to
        ``starting_cash``: ``cash + inventory_value - starting_cash``.
        ``realized_pnl_usd`` is average-cost realized PnL gross of fees;
        ``realized_pnl_net_usd`` subtracts all fees paid so far.  Marks fall back
        to the last trade price, then average cost, when not supplied.
        """
        prices = dict(prices or {})
        held_out = {p: float(q) for p, q in self.held.items() if abs(float(q)) > _QTY_EPS}
        inventory_value = 0.0
        unrealized = 0.0
        used_marks: dict[str, float] = {}
        for pair, qty in held_out.items():
            px = prices.get(pair)
            if px is None:
                px = self.last_trade.get(pair, {}).get("price")
            if px is None:
                px = self._avg_cost.get(pair, 0.0)
            px = float(px)
            used_marks[pair] = px
            inventory_value += qty * px
            unrealized += qty * (px - float(self._avg_cost.get(pair, 0.0)))
        equity = self.cash + inventory_value
        pnl = equity - self.starting_cash
        return {
            "starting_cash_usd": self.starting_cash,
            "cash_usd": self.cash,
            "inventory_value_usd": inventory_value,
            "equity_usd": equity,
            "pnl_usd": pnl,
            "realized_pnl_usd": self.realized_pnl_usd,
            "realized_pnl_net_usd": self.realized_pnl_usd - self.fees_paid_usd,
            "unrealized_pnl_usd": unrealized,
            "fees_paid_usd": self.fees_paid_usd,
            "held": held_out,
            "marks": used_marks,
            "avg_cost": {p: float(self._avg_cost.get(p, 0.0)) for p in held_out},
        }

    def equity(self, prices: Optional[Mapping[str, float]] = None) -> float:
        return float(self.mark_to_market(prices)["equity_usd"])

    # ------------------------------------------------------------------ internals: ids / rejection
    def _client_id_or_auto(self, client_id: Optional[str]) -> str:
        if client_id:
            return str(client_id)
        self._auto_counter += 1
        return f"paper-auto-{self._auto_counter:05d}"

    def _next_order_id(self) -> str:
        self._order_counter += 1
        return f"paper-{self._order_counter:06d}"

    @staticmethod
    def _validate_qty_price(qty: float, price: float) -> Optional[str]:
        if not _finite(qty, price) or qty <= 0 or price <= 0:
            return f"invalid qty/price: qty={qty!r} price={price!r}"
        return None

    def _reject(self, client_id: str, pair: str, error: str,
                raw: Optional[dict[str, Any]] = None) -> OrderAck:
        r = dict(raw or {})
        r.update({"client_id": client_id, "pair": pair, "reject_reason": error,
                  "filled_qty": 0.0, "remaining_qty": r.get("qty", 0.0)})
        view = VenueOrderView(client_id=client_id, order_id=None, state=OrderState.REJECTED, raw=r)
        self.orders[client_id] = view
        return OrderAck(None, OrderState.REJECTED, error=error, raw=dict(r))

    def _idempotent_ack(self, client_id: str) -> OrderAck:
        view = self.orders[client_id]
        err = view.raw.get("reject_reason") if view.state == OrderState.REJECTED else None
        raw: dict[str, Any] = {"idempotent": True, "client_id": client_id}
        if view.order_id:
            raw["order_id"] = view.order_id
        return OrderAck(view.order_id, view.state, error=err, raw=raw)

    def _remaining(self, client_id: str) -> float:
        view = self.orders.get(client_id)
        meta = self._meta.get(client_id)
        if view is None or meta is None:
            return 0.0
        return max(0.0, meta.qty - view.filled_qty)

    # ------------------------------------------------------------------ internals: queue levels
    def _find_level(self, pair: str, side: Side, price: float) -> tuple[Optional[tuple[str, Side, float]], Optional[_Level]]:
        for key, level in self._levels.items():
            if key[0] == pair and key[1] == side and _price_close(key[2], price):
                return key, level
        return None, None

    def _external_size_at(self, pair: str, side: Side, price: float) -> Optional[float]:
        """Displayed size at ``price``; 0 for a new/inside level, None if unknown (truncated)."""
        book = self._books.get(pair)
        if book is None:
            return None
        levels = book.bids if side == Side.BUY else book.asks
        for level_price, level_size in levels:
            if _price_close(level_price, price):
                return float(level_size)
        best = book.best_bid if side == Side.BUY else book.best_ask
        if best is None:
            return 0.0
        if side == Side.BUY:
            return 0.0 if price >= best - _price_tol(price, best) else None
        return 0.0 if price <= best + _price_tol(price, best) else None

    def _queue_ahead_for_new(self, pair: str, side: Side, price: float) -> float:
        ext = self._external_size_at(pair, side, price)
        return 0.0 if ext is None else max(0.0, float(ext))

    def _join_level(self, pair: str, side: Side, price: float, client_id: str) -> None:
        key, level = self._find_level(pair, side, price)
        meta = self._meta[client_id]
        view = self.orders[client_id]
        if level is None:
            ahead = self._queue_ahead_for_new(pair, side, price)
            level = _Level(market_ahead=ahead, order_ids=[client_id])
            self._levels[(pair, side, round(float(price), 10))] = level
            meta.queue_ahead_at_entry = ahead
        else:
            own_ahead = sum(self._remaining(oid) for oid in level.order_ids)
            meta.queue_ahead_at_entry = level.market_ahead + own_ahead
            level.order_ids.append(client_id)
        view.raw["queue_ahead_at_entry"] = meta.queue_ahead_at_entry
        view.raw["queue_ahead"] = meta.queue_ahead_at_entry

    def _remove_from_levels(self, client_id: str) -> None:
        meta = self._meta.get(client_id)
        if meta is None or meta.limit_price is None:
            return
        key, level = self._find_level(meta.pair, meta.side, meta.limit_price)
        if level is None or client_id not in level.order_ids:
            return
        level.order_ids.remove(client_id)
        if not level.order_ids:
            self._levels.pop(key, None)

    def _shrink_queues_from_book(self, pair: str) -> None:
        """Optional (queue_tracks_book): shrink queue ahead to the displayed size at our level."""
        for key, level in list(self._levels.items()):
            if key[0] != pair:
                continue
            _, side, price = key
            ext = self._external_size_at(pair, side, price)
            if ext is not None and ext < level.market_ahead:
                level.market_ahead = max(0.0, float(ext))

    # ------------------------------------------------------------------ internals: fills / accounting
    def _record_fill(self, meta: _OrderMeta, price: float, size: float, *,
                     is_maker: bool, reason: str) -> Optional[PaperFill]:
        view = self.orders[meta.client_id]
        if view.state in TERMINAL_STATES:
            return None
        remaining = meta.qty - view.filled_qty
        qty = min(float(size), max(0.0, remaining))
        if qty <= _QTY_EPS:
            return None
        price = float(price)
        notional = qty * price
        fee_bps = self.maker_fee_bps if is_maker else self.taker_fee_bps
        fee = notional * fee_bps / 10000.0
        prev_qty = view.filled_qty
        new_qty = prev_qty + qty
        if new_qty >= meta.qty - _QTY_EPS:
            qty = max(0.0, meta.qty - prev_qty)
            new_qty = meta.qty
        prev_avg = view.avg_fill_price if view.avg_fill_price is not None else price
        view.filled_qty = new_qty
        view.avg_fill_price = ((prev_avg * prev_qty) + price * qty) / new_qty if new_qty > 0 else None
        view.fee_usd += fee
        if self.now_ms is not None:
            view.t_fill = self.now_ms / 1000.0
            view.raw.setdefault("first_fill_ts_ms", self.now_ms)
            view.raw["t_fill"] = view.t_fill
        if new_qty >= meta.qty - _QTY_EPS:
            view.state = OrderState.FILLED
            view.raw["cancel_pending"] = False
            meta.cancel_effective_tick = None
        elif view.state != OrderState.CANCEL_PENDING:
            view.state = OrderState.PARTIAL
        view.raw["filled_qty"] = new_qty
        view.raw["remaining_qty"] = max(0.0, meta.qty - new_qty)
        view.raw["avg_fill_price"] = view.avg_fill_price

        self._apply_inventory(meta.pair, meta.side, qty, price, fee)
        fill = PaperFill(
            seq=len(self.fills) + 1, client_id=meta.client_id, order_id=meta.order_id,
            pair=meta.pair, side=meta.side.value, price=price, size=qty,
            fee_usd=fee, fee_bps=fee_bps, is_maker=is_maker, ts_ms=self.now_ms,
            reason=reason,
            trigger_status=(meta.trigger_status if meta.kind == "stop" else None),
        )
        self.fills.append(fill)
        return fill

    def _apply_inventory(self, pair: str, side: Side, qty: float, price: float, fee: float) -> None:
        signed = qty if side == Side.BUY else -qty
        pos = float(self.held.get(pair, 0.0))
        avg = float(self._avg_cost.get(pair, 0.0))
        new_pos = pos + signed
        closing = 0.0
        if pos != 0.0 and ((pos > 0) != (signed > 0)):
            # Reducing / closing / flipping: realise the closed portion first.
            closing = min(qty, abs(pos))
            if pos > 0:
                self.realized_pnl_usd += closing * (price - avg)
            else:
                self.realized_pnl_usd += closing * (avg - price)
            leftover = qty - closing
            if abs(new_pos) <= _QTY_EPS:
                new_pos = 0.0
                avg = 0.0
            elif leftover > _QTY_EPS:
                # Flipped through zero: the remainder opens at this fill price.
                avg = price
            # else partial close: average cost of the remaining position is unchanged
        elif abs(new_pos) <= _QTY_EPS:
            new_pos = 0.0
            avg = 0.0
        elif pos == 0.0 or (pos > 0) == (signed > 0):
            # Opening or adding to a position: weighted average cost.
            total = abs(pos) + qty
            avg = (abs(pos) * avg + qty * price) / total if total > 0 else 0.0
        else:
            # Defensive fallback (should be unreachable): re-base average at the fill price.
            avg = price
        self._avg_cost[pair] = avg
        self.held[pair] = new_pos
        self.cash += (-qty * price if side == Side.BUY else qty * price) - fee
        self.fees_paid_usd += fee

    # ------------------------------------------------------------------ internals: matching
    def _fill_level_fully(self, key: tuple[str, Side, float], level: _Level,
                          reason: str) -> list[PaperFill]:
        fills: list[PaperFill] = []
        level.market_ahead = 0.0
        for cid in list(level.order_ids):
            meta = self._meta.get(cid)
            view = self.orders.get(cid)
            if meta is None or view is None or meta.limit_price is None:
                continue
            if view.state in TERMINAL_STATES:
                continue
            remaining = meta.qty - view.filled_qty
            if remaining <= _QTY_EPS:
                continue
            fill = self._record_fill(meta, float(meta.limit_price), remaining,
                                     is_maker=True, reason=reason)
            if fill is not None:
                fills.append(fill)
        level.order_ids.clear()
        self._levels.pop(key, None)
        return fills

    def _cross_fills(self, pair: str) -> list[PaperFill]:
        """Fill remainder of resting limits whose price the updated book has locked/crossed."""
        book = self._books.get(pair)
        if book is None:
            return []
        fills: list[PaperFill] = []
        keys = sorted((k for k in self._levels if k[0] == pair), key=lambda k: (k[1].value, k[2]))
        for key in keys:
            level = self._levels.get(key)
            if level is None:
                continue
            _, side, price = key
            if side == Side.BUY:
                crossed = book.best_ask is not None and book.best_ask <= price + _price_tol(book.best_ask, price)
            else:
                crossed = book.best_bid is not None and book.best_bid >= price - _price_tol(book.best_bid, price)
            if crossed:
                fills.extend(self._fill_level_fully(key, level, reason="book_cross"))
        return fills

    def _trade_through(self, pair: str, trade_price: float, aggressor: Optional[Side]) -> list[PaperFill]:
        """A print strictly through our limit clears the level: fill the full remainder at the limit."""
        fills: list[PaperFill] = []
        if aggressor == Side.SELL:
            keys = sorted((k for k in self._levels
                           if k[0] == pair and k[1] == Side.BUY
                           and k[2] > trade_price and not _price_close(k[2], trade_price)),
                          key=lambda k: -k[2])
        elif aggressor == Side.BUY:
            keys = sorted((k for k in self._levels
                           if k[0] == pair and k[1] == Side.SELL
                           and k[2] < trade_price and not _price_close(k[2], trade_price)),
                          key=lambda k: k[2])
        else:
            return fills
        for key in keys:
            level = self._levels.get(key)
            if level is not None:
                fills.extend(self._fill_level_fully(key, level, reason="trade_through"))
        return fills

    def _match_level_at_price(self, pair: str, resting_side: Side, price: float,
                              trade_size: float) -> list[PaperFill]:
        """Consume queue ahead at ``price`` then fill our resting orders, in time priority."""
        key, level = self._find_level(pair, resting_side, price)
        if level is None:
            return []
        fills: list[PaperFill] = []
        avail = float(trade_size)
        ahead_consumed = min(level.market_ahead, avail)
        level.market_ahead -= ahead_consumed
        avail -= ahead_consumed
        while avail > _QTY_EPS and level.order_ids:
            cid = level.order_ids[0]
            meta = self._meta.get(cid)
            view = self.orders.get(cid)
            if meta is None or view is None:
                level.order_ids.pop(0)
                continue
            if view.state in TERMINAL_STATES:
                level.order_ids.pop(0)
                continue
            remaining = meta.qty - view.filled_qty
            if remaining <= _QTY_EPS:
                level.order_ids.pop(0)
                continue
            take = min(remaining, avail)
            fill = self._record_fill(meta, float(meta.limit_price), take,
                                     is_maker=True, reason="trade")
            if fill is None:
                break
            fills.append(fill)
            avail -= fill.size
            if view.state == OrderState.FILLED:
                level.order_ids.pop(0)
            # If the order is only partially filled, take == avail so avail is now ~0.
        if not level.order_ids:
            self._levels.pop(key, None)
        return fills

    def _resolve_trade_side(self, pair: str, price: float, side: Any) -> Optional[Side]:
        if side is not None:
            if isinstance(side, Side):
                return side
            s = str(side).strip().upper()
            if s in ("BUY", "BID", "B"):
                return Side.BUY
            if s in ("SELL", "ASK", "OFFER", "S", "A"):
                return Side.SELL
            # "UNKNOWN"/"NONE" etc.: fall through to inference
        book = self._books.get(pair)
        if book is not None:
            if book.best_ask is not None and price >= book.best_ask - _price_tol(price, book.best_ask):
                return Side.BUY
            if book.best_bid is not None and price <= book.best_bid + _price_tol(price, book.best_bid):
                return Side.SELL
        return None

    # ------------------------------------------------------------------ internals: stops
    def _trigger_stops(self, pair: str, via: str) -> list[PaperFill]:
        """Trigger (and activate) every untriggered stop for ``pair`` whose condition is met."""
        book = self._books.get(pair)
        last = self.last_trade.get(pair)
        last_px = float(last["price"]) if last is not None else None
        fills: list[PaperFill] = []
        for meta in list(self._meta.values()):
            if meta.kind != "stop" or meta.pair != pair:
                continue
            if meta.trigger_status == "STOP_TRIGGERED" or meta.stop_price is None:
                continue
            view = self.orders.get(meta.client_id)
            if view is None or view.state in TERMINAL_STATES or view.state == OrderState.CANCEL_PENDING:
                continue
            triggered = False
            if via in ("trade", "placement") and last_px is not None:
                if meta.side == Side.SELL:
                    triggered = last_px <= meta.stop_price + _price_tol(last_px, meta.stop_price)
                else:
                    triggered = last_px >= meta.stop_price - _price_tol(last_px, meta.stop_price)
            book_enabled = bool(self.stop_trigger_on_book) and via in ("book", "placement")
            if not triggered and book_enabled and book is not None:
                if meta.side == Side.SELL:
                    triggered = (book.best_bid is not None
                                 and book.best_bid <= meta.stop_price + _price_tol(book.best_bid, meta.stop_price))
                else:
                    triggered = (book.best_ask is not None
                                 and book.best_ask >= meta.stop_price - _price_tol(book.best_ask, meta.stop_price))
            if triggered:
                fills.extend(self._activate_stop(meta, via))
        return fills

    def _activate_stop(self, meta: _OrderMeta, via: str) -> list[PaperFill]:
        """Mark a stop STOP_TRIGGERED, execute any marketable part, rest the remainder."""
        view = self.orders[meta.client_id]
        if meta.trigger_status == "STOP_TRIGGERED" or meta.limit_price is None:
            return []
        meta.trigger_status = "STOP_TRIGGERED"
        view.raw["trigger_status"] = "STOP_TRIGGERED"
        view.raw["triggered"] = True
        view.raw["triggered_by"] = via
        view.raw["triggered_ts_ms"] = self.now_ms
        book = self._books.get(meta.pair)
        ref: Optional[float] = None
        if via == "trade":
            ref = self.last_trade_price(meta.pair)
        elif book is not None:
            ref = book.best_bid if meta.side == Side.SELL else book.best_ask
        if ref is not None:
            view.raw["trigger_ref_price"] = ref

        fills: list[PaperFill] = []
        if book is not None:
            if meta.side == Side.SELL:
                marketable = (book.best_bid is not None
                              and book.best_bid >= meta.limit_price - _price_tol(book.best_bid, meta.limit_price))
            else:
                marketable = (book.best_ask is not None
                              and book.best_ask <= meta.limit_price + _price_tol(book.best_ask, meta.limit_price))
            if marketable:
                fills.extend(self._execute_marketable_stop(meta, book))
        if view.state not in TERMINAL_STATES and (meta.qty - view.filled_qty) > _QTY_EPS:
            _, level = self._find_level(meta.pair, meta.side, meta.limit_price)
            already_resting = level is not None and meta.client_id in level.order_ids
            if not already_resting:
                self._join_level(meta.pair, meta.side, meta.limit_price, meta.client_id)
                view.raw["rested_after_trigger"] = True
        return fills

    def _execute_marketable_stop(self, meta: _OrderMeta, book: OrderBook) -> list[PaperFill]:
        """Triggered stop-limit whose limit crosses the book: walk levels (taker), remainder rests."""
        view = self.orders[meta.client_id]
        limit = float(meta.limit_price)
        fills: list[PaperFill] = []
        levels = book.bids if meta.side == Side.SELL else book.asks
        for level_price, level_size in levels:
            if meta.side == Side.SELL:
                if level_price < limit - _price_tol(level_price, limit):
                    break  # bids are descending; nothing below the limit is executable
            else:
                if level_price > limit + _price_tol(level_price, limit):
                    break  # asks are ascending
            remaining = meta.qty - view.filled_qty
            if remaining <= _QTY_EPS:
                break
            take = min(remaining, float(level_size))
            if take <= _QTY_EPS:
                continue
            fill = self._record_fill(meta, float(level_price), take, is_maker=False,
                                     reason="stop_marketable")
            if fill is not None:
                fills.append(fill)
        return fills

    # ------------------------------------------------------------------ internals: cancels
    def _apply_cancel(self, client_id: str) -> bool:
        view = self.orders.get(client_id)
        meta = self._meta.get(client_id)
        if view is None or meta is None or view.state in TERMINAL_STATES:
            return False
        view.state = OrderState.CANCELLED
        view.raw["cancel_pending"] = False
        view.raw.setdefault("cancel_reason", "user")
        view.raw.setdefault("cancel_requested_tick", self.tick)
        view.raw["cancel_done_tick"] = self.tick
        view.raw["filled_qty"] = view.filled_qty
        view.raw["remaining_qty"] = max(0.0, meta.qty - view.filled_qty)
        meta.cancel_effective_tick = None
        self._remove_from_levels(client_id)
        return True

    def _finalize_due_cancels(self) -> list[str]:
        out: list[str] = []
        for cid, view in list(self.orders.items()):
            if view.state != OrderState.CANCEL_PENDING:
                continue
            effective = self._meta[cid].cancel_effective_tick
            if effective is None or self.tick >= effective:
                if self._apply_cancel(cid):
                    out.append(cid)
        return out
