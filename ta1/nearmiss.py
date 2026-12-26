"""Live near-miss shadow and markout tracking for TA-1 v4.1.

This module is deliberately pure/offline-testable: it never opens a socket and
places no orders.  A live feed (``ta1.ws_feed.CoinbaseWSFeed``) calls the
``on_book`` hooks below once per level-2 book event.

Units and conventions
---------------------
* Timestamps passed to this module are **float seconds** since the epoch
  (``time.time()`` compatible).  Coinbase event timestamps are millisecond
  values in ``ta1.ws_feed``; the feed converts them to seconds for callbacks.
  Audit fields (``near_miss_event_ts``, ``t_send``-style) are also seconds.
* ``near_miss_drift_bps`` is the largest distance, in basis points **relative
  to the cancelled order's limit price**, that the approaching side traded
  through the limit during the shadow horizon.  It is non-negative; ``0.0``
  means the approaching side touched the limit exactly.
* Markout is signed by the entry side: BUY = +1, SELL = -1.  Positive means
  the mid moved in favour of the filled side, negative means adverse
  selection.  ``markout_*_bps = side_sign * (mid_later - mid_at_fill) /
  mid_at_fill * 10000``.

Near-miss direction (v4.1 F-29 / spec 6.6)
------------------------------------------
* BUY  near-miss when ``best_ask <= limit_price`` (the ask is approaching).
* SELL near-miss when ``best_bid >= limit_price`` (the bid is approaching).

The opposite side is the resting side and never produces a near-miss by
itself.  Events observed while the caller reports ``data_quality_ok=False``
(i.e. ``DataQualityController.ok(pair)`` is false) are discarded and counted
per order in ``near_miss_discarded_stale``.  A missing or crossed touch is
treated the same way (fail closed).
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
import threading
import time
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence

from .models import Side

__all__ = [
    "DEFAULT_NEAR_MISS_HORIZON_SEC",
    "MARKOUT_HORIZONS_SEC",
    "NEAR_MISS_AUDIT_FIELDS",
    "MARKOUT_AUDIT_FIELDS",
    "normalise_side",
    "crossing_drift_bps",
    "markout_bps",
    "NearMissOrder",
    "NearMissShadow",
    "NearMissTracker",
    "MarkoutRecord",
    "MarkoutTracker",
]

DEFAULT_NEAR_MISS_HORIZON_SEC = 30.0
MARKOUT_HORIZONS_SEC = (5.0, 30.0)

NEAR_MISS_AUDIT_FIELDS = (
    "near_miss",
    "near_miss_drift_bps",
    "time_to_near_miss_sec",
    "near_miss_event_ts",
    "near_miss_discarded_stale",
)
MARKOUT_AUDIT_FIELDS = ("markout_5s_bps", "markout_30s_bps")


# ---------------------------------------------------------------------------
# small pure helpers
# ---------------------------------------------------------------------------

def normalise_side(side: Any) -> str:
    """Return ``"BUY"`` or ``"SELL"`` for a ``Side``/string-ish input."""
    if isinstance(side, Side):
        return side.value
    raw = getattr(side, "value", side)
    text = str(raw).strip().upper()
    if text in ("BUY", "BID"):
        return "BUY"
    if text in ("SELL", "ASK", "OFFER"):
        return "SELL"
    raise ValueError(f"unsupported side {side!r}; expected BUY or SELL")


def _positive_finite(value: Any, name: str) -> float:
    try:
        f = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a positive finite number, got {value!r}") from exc
    if not math.isfinite(f) or f <= 0:
        raise ValueError(f"{name} must be a positive finite number, got {value!r}")
    return f


def crossing_drift_bps(side: Any, limit_price: float, best_bid: Optional[float],
                       best_ask: Optional[float]) -> Optional[float]:
    """Return near-miss drift (bps past the limit) or ``None`` if not crossed.

    BUY uses the ask (``best_ask <= limit_price``); SELL uses the bid
    (``best_bid >= limit_price``).  Drift is measured relative to the limit.
    """
    side_n = normalise_side(side)
    limit = _positive_finite(limit_price, "limit_price")
    if side_n == "BUY":
        if best_ask is None:
            return None
        try:
            ask = float(best_ask)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(ask) or ask <= 0:
            return None
        if ask <= limit:
            return (limit - ask) / limit * 10000.0
        return None
    if best_bid is None:
        return None
    try:
        bid = float(best_bid)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(bid) or bid <= 0:
        return None
    if bid >= limit:
        return (bid - limit) / limit * 10000.0
    return None


def markout_bps(side: Any, mid_at_fill: float, mid_later: float) -> float:
    """Signed markout in bps: BUY = +1, SELL = -1, positive = favourable."""
    side_n = normalise_side(side)
    fill_mid = _positive_finite(mid_at_fill, "mid_at_fill")
    later_mid = _positive_finite(mid_later, "mid_later")
    sign = 1.0 if side_n == "BUY" else -1.0
    return sign * (later_mid - fill_mid) / fill_mid * 10000.0


def _resolve_horizon(calib: Any, horizon_sec: Optional[float]) -> float:
    if horizon_sec is not None:
        return _positive_finite(horizon_sec, "horizon_sec")
    value: Any = None
    if calib is not None:
        if isinstance(calib, Mapping):
            value = calib.get("near_miss_horizon_sec")
        else:
            value = getattr(calib, "near_miss_horizon_sec", None)
            if value is None and isinstance(getattr(calib, "raw", None), Mapping):
                value = calib.raw.get("near_miss_horizon_sec")
    if value is None:
        value = DEFAULT_NEAR_MISS_HORIZON_SEC
    return _positive_finite(value, "near_miss_horizon_sec")


def _seconds_ts(ts: Any, fallback: float) -> float:
    if ts is None:
        return float(fallback)
    try:
        f = float(ts)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"timestamp must be seconds since epoch, got {ts!r}") from exc
    if not math.isfinite(f):
        raise ValueError(f"timestamp must be finite, got {ts!r}")
    return f


# ---------------------------------------------------------------------------
# Near-miss shadow
# ---------------------------------------------------------------------------

@dataclass
class NearMissOrder:
    """Shadow state and audit fields for one cancelled maker order."""

    client_id: str
    pair: str
    side: str
    limit_price: float
    cancel_ts: float
    horizon_sec: float
    near_miss: bool = False
    near_miss_drift_bps: Optional[float] = None
    time_to_near_miss_sec: Optional[float] = None
    near_miss_event_ts: Optional[float] = None
    near_miss_discarded_stale: int = 0
    # diagnostics (not audit fields)
    first_crossing_ts: Optional[float] = None
    last_event_ts: Optional[float] = None
    resolved: bool = False

    @property
    def deadline_ts(self) -> float:
        return self.cancel_ts + self.horizon_sec

    def audit_fields(self) -> dict[str, Any]:
        """Audit-compatible fields (see ``NEAR_MISS_AUDIT_FIELDS``)."""
        return {
            "near_miss": bool(self.near_miss),
            "near_miss_drift_bps": self.near_miss_drift_bps,
            "time_to_near_miss_sec": self.time_to_near_miss_sec,
            "near_miss_event_ts": self.near_miss_event_ts,
            "near_miss_discarded_stale": int(self.near_miss_discarded_stale),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "client_id": self.client_id,
            "pair": self.pair,
            "side": self.side,
            "limit_price": self.limit_price,
            "cancel_ts": self.cancel_ts,
            "horizon_sec": self.horizon_sec,
            "first_crossing_ts": self.first_crossing_ts,
            "last_event_ts": self.last_event_ts,
            "resolved": self.resolved,
            **self.audit_fields(),
        }


def _empty_near_miss_fields() -> dict[str, Any]:
    return {
        "near_miss": False,
        "near_miss_drift_bps": None,
        "time_to_near_miss_sec": None,
        "near_miss_event_ts": None,
        "near_miss_discarded_stale": 0,
    }


class NearMissShadow:
    """Shadow the book for cancelled post-only orders (spec 6.6 / v4.1 F-11).

    Typical wiring::

        shadow = NearMissShadow(calib)               # horizon from calib
        feed.add_book_listener(shadow.on_book)       # (pair, book, ts, dq_ok)
        ...
        shadow.register(client_id, pair, side, limit_price, cancel_ts)
        ...
        fields = shadow.audit_fields(client_id)      # merge into the audit row

    The tracker places nothing and never talks to a venue.  ``on_book`` is
    thread-safe and accepts either a ``ta1.book.OrderBook`` (or any object with
    ``best_bid``/``best_ask``/``ts_ms``) or a raw ``(best_bid, best_ask)``
    pair via ``on_touch``.
    """

    def __init__(self, calib: Any = None, *, horizon_sec: Optional[float] = None,
                 clock: Optional[Callable[[], float]] = None):
        self.horizon_sec = _resolve_horizon(calib, horizon_sec)
        self.clock = clock or time.time
        self.orders: dict[str, NearMissOrder] = {}
        self._lock = threading.RLock()

    # -- registration -------------------------------------------------
    def register(self, client_id: str, pair: str, side: Any, limit_price: float,
                 cancel_ts: Optional[float] = None, horizon_sec: Optional[float] = None) -> NearMissOrder:
        """Register a cancelled maker order and start its shadow horizon.

        ``cancel_ts`` defaults to the injected clock (seconds).  ``horizon_sec``
        defaults to ``calib.near_miss_horizon_sec`` (or 30 s when no calib is
        supplied).  Re-registering an existing ``client_id`` raises ValueError.
        """
        cid = str(client_id)
        if not cid:
            raise ValueError("client_id must be non-empty")
        pair_s = str(pair)
        if not pair_s:
            raise ValueError("pair must be non-empty")
        side_n = normalise_side(side)
        limit = _positive_finite(limit_price, "limit_price")
        if cancel_ts is None:
            cancel_ts_f = float(self.clock())
        else:
            cancel_ts_f = _seconds_ts(cancel_ts, float(self.clock()))
        horizon = self.horizon_sec if horizon_sec is None else _positive_finite(horizon_sec, "horizon_sec")
        with self._lock:
            if cid in self.orders:
                raise ValueError(f"near-miss order already registered: {cid}")
            order = NearMissOrder(
                client_id=cid, pair=pair_s, side=side_n, limit_price=limit,
                cancel_ts=cancel_ts_f, horizon_sec=horizon,
            )
            self.orders[cid] = order
            return order

    # -- book events --------------------------------------------------
    def on_book(self, pair: str, book: Any, ts: Optional[float] = None,
                data_quality_ok: bool = True) -> list[NearMissOrder]:
        """Update all active shadows for ``pair`` from a book event.

        ``book`` is normally an ``OrderBook`` view built by the feed.  A
        ``(best_bid, best_ask)`` tuple/list is also accepted.  ``ts`` is the
        event timestamp in **seconds**; when omitted the book's ``ts_ms``
        (milliseconds) is used, then the injected clock.  This signature is
        directly usable as a feed book listener: ``(pair, book, ts, dq_ok)``.
        """
        best_bid: Optional[float] = None
        best_ask: Optional[float] = None
        if isinstance(book, (tuple, list)) and len(book) == 2:
            best_bid, best_ask = book[0], book[1]
        elif book is not None:
            if not (hasattr(book, "best_bid") and hasattr(book, "best_ask")):
                raise TypeError("book must expose best_bid/best_ask, be a (bid, ask) pair, or be None")
            best_bid = book.best_bid
            best_ask = book.best_ask
            if ts is None:
                ts_ms = getattr(book, "ts_ms", None)
                if ts_ms is not None:
                    try:
                        ts = float(ts_ms) / 1000.0
                    except (TypeError, ValueError):
                        ts = None
        return self.on_touch(pair, best_bid, best_ask, ts=ts, data_quality_ok=data_quality_ok)

    def on_touch(self, pair: str, best_bid: Optional[float], best_ask: Optional[float],
                 ts: Optional[float] = None, data_quality_ok: bool = True) -> list[NearMissOrder]:
        """Update all active shadows for ``pair`` from a raw touch.

        Events before ``cancel_ts`` are ignored.  An event strictly after
        ``cancel_ts + horizon_sec`` closes the order (boundary is inclusive).
        When ``data_quality_ok`` is false -- or the touch is missing/crossed --
        the event is discarded and increments ``near_miss_discarded_stale`` for
        each active order on the pair; it cannot create a near-miss.
        """
        event_ts = _seconds_ts(ts, float(self.clock()))
        usable_touch = False
        bb_f: Optional[float] = None
        ba_f: Optional[float] = None
        try:
            if best_bid is not None and best_ask is not None:
                bb_f = float(best_bid)
                ba_f = float(best_ask)
                if (math.isfinite(bb_f) and math.isfinite(ba_f)
                        and bb_f > 0 and ba_f > 0 and bb_f < ba_f):
                    usable_touch = True
        except (TypeError, ValueError):
            usable_touch = False

        evaluated: list[NearMissOrder] = []
        with self._lock:
            for order in self.orders.values():
                if order.pair != pair or order.resolved:
                    continue
                if event_ts < order.cancel_ts:
                    continue
                if event_ts > order.deadline_ts:
                    order.resolved = True
                    continue
                order.last_event_ts = event_ts
                evaluated.append(order)
                if not data_quality_ok or not usable_touch:
                    order.near_miss_discarded_stale += 1
                    continue
                drift = crossing_drift_bps(order.side, order.limit_price, bb_f, ba_f)
                if drift is None:
                    continue
                if not order.near_miss:
                    order.near_miss = True
                    order.first_crossing_ts = event_ts
                    order.near_miss_event_ts = event_ts
                    order.time_to_near_miss_sec = event_ts - order.cancel_ts
                    order.near_miss_drift_bps = float(drift)
                elif drift > (order.near_miss_drift_bps or 0.0):
                    order.near_miss_drift_bps = float(drift)
        return evaluated

    # -- lifecycle / lookup -------------------------------------------
    def finalize_expired(self, now_ts: Optional[float] = None) -> list[NearMissOrder]:
        """Mark orders whose horizon has elapsed (by wall/event clock) resolved."""
        now = _seconds_ts(now_ts, float(self.clock()))
        newly: list[NearMissOrder] = []
        with self._lock:
            for order in self.orders.values():
                if not order.resolved and now > order.deadline_ts:
                    order.resolved = True
                    newly.append(order)
        return newly

    def get(self, client_id: str) -> Optional[NearMissOrder]:
        with self._lock:
            return self.orders.get(str(client_id))

    def orders_for_pair(self, pair: str, *, include_resolved: bool = False) -> list[NearMissOrder]:
        with self._lock:
            return [o for o in self.orders.values()
                    if o.pair == pair and (include_resolved or not o.resolved)]

    def active_orders(self) -> list[NearMissOrder]:
        with self._lock:
            return [o for o in self.orders.values() if not o.resolved]

    def audit_fields(self, client_id: str) -> dict[str, Any]:
        """Audit fields for ``client_id``; safe defaults if not registered."""
        with self._lock:
            order = self.orders.get(str(client_id))
            return order.audit_fields() if order is not None else _empty_near_miss_fields()

    def __len__(self) -> int:
        with self._lock:
            return len(self.orders)

    def __contains__(self, client_id: object) -> bool:
        with self._lock:
            return str(client_id) in self.orders


# The task brief calls this a "near-miss tracker"; keep both names.
NearMissTracker = NearMissShadow


# ---------------------------------------------------------------------------
# Markout tracker
# ---------------------------------------------------------------------------

@dataclass
class MarkoutRecord:
    """Markout state for one entry fill."""

    client_id: str
    pair: str
    side: str
    fill_price: float
    mid_at_fill: float
    fill_ts: float
    markout_5s_bps: Optional[float] = None
    markout_30s_bps: Optional[float] = None
    markout_5s_mid: Optional[float] = None
    markout_30s_mid: Optional[float] = None
    markout_5s_ts: Optional[float] = None
    markout_30s_ts: Optional[float] = None

    @property
    def complete(self) -> bool:
        return self.markout_5s_bps is not None and self.markout_30s_bps is not None

    def audit_fields(self) -> dict[str, Any]:
        return {
            "markout_5s_bps": self.markout_5s_bps,
            "markout_30s_bps": self.markout_30s_bps,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "client_id": self.client_id,
            "pair": self.pair,
            "side": self.side,
            "fill_price": self.fill_price,
            "mid_at_fill": self.mid_at_fill,
            "fill_ts": self.fill_ts,
            "markout_5s_mid": self.markout_5s_mid,
            "markout_30s_mid": self.markout_30s_mid,
            "markout_5s_ts": self.markout_5s_ts,
            "markout_30s_ts": self.markout_30s_ts,
            "complete": self.complete,
            **self.audit_fields(),
        }


def _empty_markout_fields() -> dict[str, Any]:
    return {"markout_5s_bps": None, "markout_30s_bps": None}


class MarkoutTracker:
    """Record mid at fill and mark it out at +5 s / +30 s.

    Two equivalent clocks are supported:

    * **Event-time** -- call ``on_book(pair, book, ts=event_ts_sec)``.  The
      first book at or after ``fill_ts + 5`` (resp. ``+30``) fixes the
      markout.  Event timestamps are the exchange event time in seconds.
    * **Clock mode** -- omit ``ts`` so the injected ``clock`` (seconds) is
      used, and call ``poll(now=None)`` (or ``on_book``) after time passes.
      ``poll`` uses the latest book mid observed at/after the fill, if any.

    The near-miss stale filter is not applied here by default: a markout is a
    measurement, and the feed only publishes books reconstructed from a valid
    snapshot + contiguous updates.  Pass ``require_quality=True`` to skip book
    events whose ``data_quality_ok`` flag is false.  Crossed/invalid
    ``OrderBook`` objects are always rejected.
    """

    def __init__(self, clock: Optional[Callable[[], float]] = None, *,
                 short_horizon_sec: float = 5.0, long_horizon_sec: float = 30.0,
                 require_quality: bool = False):
        short = _positive_finite(short_horizon_sec, "short_horizon_sec")
        long = _positive_finite(long_horizon_sec, "long_horizon_sec")
        if short > long:
            raise ValueError("short_horizon_sec must be <= long_horizon_sec")
        self.short_horizon_sec = short
        self.long_horizon_sec = long
        self.clock = clock or time.time
        self.require_quality = bool(require_quality)
        self.records: dict[str, MarkoutRecord] = {}
        self._latest_mid: dict[str, float] = {}
        self._latest_mid_ts: dict[str, float] = {}
        self._lock = threading.RLock()

    # -- fill registration --------------------------------------------
    def on_fill(self, client_id: str, pair: str, side: Any, fill_price: float,
                mid: Optional[float] = None, ts: Optional[float] = None, *,
                book: Any = None, mid_at_fill: Optional[float] = None) -> MarkoutRecord:
        """Record an entry fill (idempotent per ``client_id``).

        ``mid`` is the mid at fill; if omitted it is taken from ``book.mid()``
        or the latest book mid cached for ``pair``.  ``ts`` is the fill
        timestamp in seconds (defaults to the injected clock).  ``mid_at_fill``
        is accepted as a keyword alias for ``mid``.
        """
        cid = str(client_id)
        if not cid:
            raise ValueError("client_id must be non-empty")
        pair_s = str(pair)
        if not pair_s:
            raise ValueError("pair must be non-empty")
        side_n = normalise_side(side)
        fill = _positive_finite(fill_price, "fill_price")
        with self._lock:
            existing = self.records.get(cid)
            if existing is not None:
                return existing
            if mid is None:
                mid = mid_at_fill
            if mid is None and book is not None:
                mid = self._mid_from_book(book)
            if mid is None:
                mid = self._latest_mid.get(pair_s)
            if mid is None:
                raise ValueError(
                    f"mid at fill is required for {cid}: pass mid=, book=, or call on_book first"
                )
            mid_f = _positive_finite(mid, "mid")
            fill_ts = _seconds_ts(ts, float(self.clock()))
            rec = MarkoutRecord(
                client_id=cid, pair=pair_s, side=side_n, fill_price=fill,
                mid_at_fill=mid_f, fill_ts=fill_ts,
            )
            self.records[cid] = rec
            return rec

    @staticmethod
    def _mid_from_book(book: Any) -> Optional[float]:
        if book is None:
            return None
        is_valid = getattr(book, "is_valid", None)
        if callable(is_valid):
            try:
                if not is_valid():
                    return None
            except Exception:
                return None
        mid_fn = getattr(book, "mid", None)
        if callable(mid_fn):
            try:
                mid = float(mid_fn())
            except (ValueError, TypeError, ZeroDivisionError):
                return None
            return mid if math.isfinite(mid) and mid > 0 else None
        # Fallback for lightweight book-like objects: derive mid from the touch.
        try:
            bb = getattr(book, "best_bid", None)
            ba = getattr(book, "best_ask", None)
            if bb is not None and ba is not None:
                f = (float(bb) + float(ba)) / 2.0
                return f if math.isfinite(f) and f > 0 else None
        except (TypeError, ValueError):
            return None
        if isinstance(book, (int, float)) and not isinstance(book, bool):
            f = float(book)
            return f if math.isfinite(f) and f > 0 else None
        return None

    # -- book events ---------------------------------------------------
    def on_book(self, pair: str, book: Any, ts: Optional[float] = None,
                data_quality_ok: bool = True) -> list[MarkoutRecord]:
        """Advance markouts for ``pair`` from a book/mid event.

        ``book`` may be an ``OrderBook`` (or anything with ``mid()`` /
        ``is_valid()``), or a numeric mid.  ``ts`` is seconds; when omitted the
        book's ``ts_ms`` (ms) is used, then the injected clock.  Signature is
        directly usable as a feed book listener: ``(pair, book, ts, dq_ok)``.
        """
        if self.require_quality and not data_quality_ok:
            return []
        if book is None:
            return []
        mid = self._mid_from_book(book)
        if mid is None:
            return []
        if ts is None:
            ts_ms = getattr(book, "ts_ms", None)
            if ts_ms is not None:
                try:
                    ts = float(ts_ms) / 1000.0
                except (TypeError, ValueError):
                    ts = None
        event_ts = _seconds_ts(ts, float(self.clock()))
        updated: list[MarkoutRecord] = []
        with self._lock:
            latest_ts = self._latest_mid_ts.get(pair)
            if latest_ts is None or event_ts >= latest_ts:
                self._latest_mid[pair] = mid
                self._latest_mid_ts[pair] = event_ts
            for rec in self.records.values():
                if rec.pair != pair or rec.complete:
                    continue
                if event_ts < rec.fill_ts:
                    continue
                if self._strike_markout(rec, mid, event_ts):
                    updated.append(rec)
        return updated

    def on_mid(self, pair: str, mid: float, ts: Optional[float] = None,
               data_quality_ok: bool = True) -> list[MarkoutRecord]:
        """Convenience wrapper for a raw numeric mid."""
        return self.on_book(pair, mid, ts=ts, data_quality_ok=data_quality_ok)

    def _strike_markout(self, rec: MarkoutRecord, mid: float, when_ts: float) -> bool:
        """Fill due targets using ``mid`` evaluated at ``when_ts``.  Caller locks."""
        changed = False
        if rec.markout_5s_bps is None and when_ts >= rec.fill_ts + self.short_horizon_sec:
            rec.markout_5s_bps = markout_bps(rec.side, rec.mid_at_fill, mid)
            rec.markout_5s_mid = mid
            rec.markout_5s_ts = when_ts
            changed = True
        if rec.markout_30s_bps is None and when_ts >= rec.fill_ts + self.long_horizon_sec:
            rec.markout_30s_bps = markout_bps(rec.side, rec.mid_at_fill, mid)
            rec.markout_30s_mid = mid
            rec.markout_30s_ts = when_ts
            changed = True
        return changed

    def poll(self, now: Optional[float] = None) -> list[MarkoutRecord]:
        """Clock-mode scheduling: strike due markouts at ``now`` using latest mids.

        Only mids observed at or after the fill are used.  If no book has been
        seen since the fill, the markout stays ``None`` (missing).
        """
        now_ts = _seconds_ts(now, float(self.clock()))
        updated: list[MarkoutRecord] = []
        with self._lock:
            for rec in self.records.values():
                if rec.complete:
                    continue
                mid = self._latest_mid.get(rec.pair)
                mid_ts = self._latest_mid_ts.get(rec.pair)
                if mid is None or mid_ts is None or mid_ts < rec.fill_ts:
                    continue
                if self._strike_markout(rec, mid, now_ts):
                    updated.append(rec)
        return updated

    # -- lookup --------------------------------------------------------
    def get(self, client_id: str) -> Optional[MarkoutRecord]:
        with self._lock:
            return self.records.get(str(client_id))

    def audit_fields(self, client_id: str) -> dict[str, Any]:
        """Audit-compatible fields; ``None`` markouts if unknown/not yet due."""
        with self._lock:
            rec = self.records.get(str(client_id))
            return rec.audit_fields() if rec is not None else _empty_markout_fields()

    def latest_mid(self, pair: str) -> Optional[float]:
        with self._lock:
            return self._latest_mid.get(pair)

    def __len__(self) -> int:
        with self._lock:
            return len(self.records)

    def __contains__(self, client_id: object) -> bool:
        with self._lock:
            return str(client_id) in self.records
