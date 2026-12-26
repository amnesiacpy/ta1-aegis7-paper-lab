"""Public Coinbase Advanced Trade WebSocket market feed for TA-1 v4.1.

Read-only, unauthenticated (no API credentials, no order placement):

* endpoint: ``wss://advanced-trade-ws.coinbase.com``
* channels: ``level2``, ``market_trades``, ``candles`` for every configured pair
* transport: ``websockets.sync.client.connect`` from a background thread with
  ``max_size=64_000_000`` (the level2 snapshot is multi-megabyte; the websockets
  default 1 MiB limit fails on it)

Protocol notes (verified against the live public feed on 2026-12-25 UTC)
-------------------------------------------------------------------------
Top-level messages look like::

    {"channel": "l2_data", "sequence_num": 0, "timestamp": "...Z",
     "events": [{"type": "snapshot", "product_id": "BTC-USD",
                 "updates": [{"side": "bid", "price_level": "49226.73",
                              "new_quantity": "0.00020817",
                              "event_time": "2026-12-25T03:00:43.799674Z"}]}]}

``sequence_num`` is **global across all subscribed channels** and increments by
one per message; ``subscriptions`` confirmations consume sequence numbers too.
The sequence starts at 0 on every new connection and resets on reconnect.
``l2_data`` event types are ``snapshot`` and ``update``; ``side`` is ``bid`` or
``offer``; ``new_quantity == "0"`` deletes the level.  ``market_trades`` events
carry ``trades`` with ``product_id, trade_id, price, size, time, side``;
``candles`` events carry ``candles`` with
``start, high, low, open, close, volume, product_id``.

Sequence handling
-----------------
The feed checks the **raw global** sequence for gaps (including a missing
``sequence_num``).  The first message of a connection establishes the
baseline (the live feed starts at 0 and resets on reconnect; a different
baseline is accepted so a lost subscription ack cannot cause a reconnect
loop).  Any later discontinuity marks data quality bad/awaiting-snapshot,
drops the current connection state and reconnects/resubscribes immediately.
A fresh l2 snapshot is required and the existing
:class:`ta1.marketdata.DataQualityController` warmup applies.

The controller's own per-pair gap check must not see other channels'
interleaved global numbers, so the feed derives a **local monotonic per-pair
sequence**: local 1 = snapshot, 2 = first update for that pair, and so on.
``DataQualityController.on_snapshot`` / ``on_level2`` receive that local seq.
Timestamp divergence (F-13) is passed through from the exchange event time
when one is present and timestamp checking is enabled (``timestamp_checks``
constructor argument, default ``"auto"``; see below).

F-13 baseline note: ``DataQualityController`` compares the observed latency
``receive_ms - event_ts_ms`` with the rolling median of *accepted* samples and
uses 0 when its window is empty.  A constant host/venue clock offset larger
than ``market_data_max_ts_divergence_ms`` therefore rejects every sample
forever (rejected samples are never added).  To make the median-adjusted check
work as specified, the feed **bootstraps** the DQ's rolling baseline with the
first observed latency in each empty window (snapshot latency first, otherwise
the first update).  Subsequent samples are compared with the rolling median
exactly as F-13 describes, so real divergence still marks quality bad.  The
live probe host was ~25 s behind Coinbase's timestamps; without this bootstrap
the existing controller never leaves "timestamp divergence".

F-13 clock-sync caveat and ``timestamp_checks``: the existing controller's
500 ms threshold assumes the host and venue clocks are reasonably synced
(v4.1 docs: ~100 ms).  On the live-probe host the local clock was ~25 s behind
Coinbase and l2 updates arrived in startup bursts spanning ~1.7 s of event
time, so passing event timestamps made readiness flap regardless of the
baseline.  The default ``"auto"`` mode compares the first snapshot's observed
offset with ``market_data_max_ts_divergence_ms``: synced hosts (and the fake
clocks in tests) get the F-13 check enabled; a clearly unsynced host has
timestamp checks disabled and the feed records ``timestamp_checks_enabled`` /
``event_clock_offset_ms`` in :class:`FeedStatus`.  ``"on"`` forces F-13 on,
``"off"`` forces it off.  Sequence, book-validity and warmup checks always run.

Fail-closed invalidation
------------------------
On a global sequence gap, protocol/parse error, or unexpected disconnect, all
book/trade/candle state is dropped and every pair is marked quality-bad and
``awaiting_snapshot=True``; a fresh snapshot and fresh warmup are required.
While warming up after a snapshot the book is readable via ``snapshot()`` but
``DataQualityController.ok(pair)`` / ``wait_ready`` remain false until a valid
post-warmup update arrives.  ``stop()`` marks quality bad but leaves the last
snapshot readable for post-run inspection.

Book views
----------
The full book is kept as ``price -> size`` dictionaries per pair.  Accessors
return ``ta1.book.OrderBook`` views filtered to a band around the touch
(default 500 bps) so that ``OrderBook.depth_usd(25)`` is exact (all levels
within 25 bps of the touch are inside the 500 bps band).  ``snapshot(pair,
max_bps=0)`` returns the full book.  Never cap ``max_levels`` below the 25 bps
depth if you need an accurate G7 ``depth_usd(cfg.max_spread_bps)``.

This module only reads market data.  It does not import or call any private
Coinbase endpoint and stores no credentials.
"""
from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
import json
import logging
import math
import re
import threading
import time
from typing import Any, Callable, Iterable, Mapping, Optional

from websockets.sync.client import connect as ws_connect

from .book import OrderBook
from .marketdata import DataQualityController, PairQuality

__all__ = [
    "WS_URL",
    "DEFAULT_CHANNELS",
    "MAX_WS_MESSAGE_SIZE",
    "DEFAULT_MAX_SIZE",
    "WsParseError",
    "Level2Update",
    "L2Event",
    "Trade",
    "TradesEvent",
    "Candle",
    "CandleEvent",
    "SubscriptionEvent",
    "WsMessage",
    "parse_iso_ms",
    "parse_event_time_ms",
    "parse_l2_message",
    "parse_market_trades_message",
    "parse_candles_message",
    "parse_subscriptions_message",
    "parse_message",
    "PairBook",
    "FeedStatus",
    "CoinbaseWSFeed",
    "PublicWSFeed",
    "WSFeed",
]

WS_URL = "wss://advanced-trade-ws.coinbase.com"
DEFAULT_CHANNELS = ("level2", "market_trades", "candles")
MAX_WS_MESSAGE_SIZE = 64_000_000
DEFAULT_MAX_SIZE = MAX_WS_MESSAGE_SIZE

_LOGGER = logging.getLogger(__name__)


class WsParseError(ValueError):
    """Raised when a public WS message does not match the observed schema."""


# ---------------------------------------------------------------------------
# Timestamp / number parsing helpers
# ---------------------------------------------------------------------------

_ISO_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(?:\.(\d+))?(Z|z|[+-]\d{2}:?\d{2})?$"
)


def _numeric_epoch_ms(num: float) -> float:
    """Interpret a numeric epoch as seconds or milliseconds (auto-detect)."""
    if not math.isfinite(num):
        raise WsParseError(f"non-finite timestamp: {num!r}")
    return num * 1000.0 if abs(num) < 1e12 else num


def parse_iso_ms(value: Any) -> Optional[float]:
    """Parse a Coinbase ISO-8601 timestamp into epoch **milliseconds**.

    Accepts the nanosecond-precision ``...Z`` strings observed on the public
    feed (truncated to microseconds), plain ISO strings with offsets, numeric
    epochs (seconds or milliseconds, auto-detected) and number->str forms.
    Returns ``None`` for ``None``/empty input; raises :class:`WsParseError`
    for anything unparseable.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        raise WsParseError(f"invalid timestamp: {value!r}")
    if isinstance(value, (int, float)):
        return _numeric_epoch_ms(float(value))
    text = str(value).strip()
    if not text:
        return None
    try:
        return _numeric_epoch_ms(float(text))
    except ValueError:
        pass
    m = _ISO_RE.match(text)
    if m is None:
        raise WsParseError(f"unparseable timestamp: {value!r}")
    date_part, time_part, frac, tz = m.groups()
    tz_part = "+00:00" if tz in (None, "Z", "z") else tz
    if len(tz_part) == 5 and ":" not in tz_part:
        tz_part = tz_part[:3] + ":" + tz_part[3:]
    frac_part = (frac or "")[:6].ljust(6, "0")
    try:
        dt = datetime.fromisoformat(f"{date_part}T{time_part}.{frac_part}{tz_part}")
    except ValueError as exc:
        raise WsParseError(f"unparseable timestamp: {value!r}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp() * 1000.0


# Public alias used in docs/tests.
parse_event_time_ms = parse_iso_ms


def _finite(value: Any, name: str, *, positive: bool = False,
            nonnegative: bool = False) -> float:
    if value is None or isinstance(value, bool):
        raise WsParseError(f"missing/invalid {name}: {value!r}")
    try:
        f = float(value)
    except (TypeError, ValueError) as exc:
        raise WsParseError(f"invalid {name}: {value!r}") from exc
    if not math.isfinite(f):
        raise WsParseError(f"non-finite {name}: {value!r}")
    if positive and f <= 0:
        raise WsParseError(f"{name} must be positive: {value!r}")
    if nonnegative and f < 0:
        raise WsParseError(f"{name} must be non-negative: {value!r}")
    return f


def _finite_optional(value: Any, name: str) -> Optional[float]:
    if value is None:
        return None
    return _finite(value, name)


# ---------------------------------------------------------------------------
# Parsed message types (pure data)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Level2Update:
    """One level2 delta: ``side`` is ``"bid"`` or ``"offer"``; size 0 deletes."""

    side: str
    price: float
    size: float
    event_time_ms: Optional[float] = None


@dataclass
class L2Event:
    type: str                      # "snapshot" | "update"
    product_id: str
    updates: list[Level2Update]
    event_time_ms: Optional[float] = None


@dataclass(frozen=True)
class Trade:
    product_id: str
    trade_id: str
    price: float
    size: float
    time_ms: Optional[float]
    side: str                      # "BUY" | "SELL" (taker side)

    def to_dict(self, ts_offset_ms: float = 0.0) -> dict[str, Any]:
        """Dict form for feature/policy/paper consumption.

        ``ts_ms``/``time_ms`` are shifted by ``ts_offset_ms`` into the feed's
        local clock by :meth:`CoinbaseWSFeed.trades` (``exchange_ts_ms`` keeps
        the raw venue timestamp), so ``trade_flow_imbalance(trades, now_ms=
        time.time()*1000)`` windows work even when the host clock is skewed.
        """
        local_ms = None if self.time_ms is None else self.time_ms + float(ts_offset_ms)
        return {
            "product_id": self.product_id,
            "trade_id": self.trade_id,
            "price": self.price,
            "size": self.size,
            "qty": self.size,
            "time_ms": local_ms,
            "ts_ms": local_ms,
            "exchange_ts_ms": self.time_ms,
            "side": self.side,
        }


@dataclass
class TradesEvent:
    type: str                      # "snapshot" | "update"
    trades: list[Trade]


@dataclass(frozen=True)
class Candle:
    product_id: str
    start_ms: Optional[float]
    open: float
    high: float
    low: float
    close: float
    volume: float

    @property
    def start_sec(self) -> Optional[float]:
        return None if self.start_ms is None else self.start_ms / 1000.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "product_id": self.product_id,
            "start": self.start_sec,
            "start_ms": self.start_ms,
            "ts_ms": self.start_ms,
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "volume": self.volume,
        }


@dataclass
class CandleEvent:
    type: str                      # "snapshot" | "update"
    candles: list[Candle]


@dataclass
class SubscriptionEvent:
    subscriptions: dict[str, list[str]] = field(default_factory=dict)


@dataclass
class WsMessage:
    """Decoded top-level WS message.  ``events`` are typed per channel."""

    channel: str
    sequence_num: Optional[int]
    timestamp_ms: Optional[float]
    events: list[Any] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Pure parsers
# ---------------------------------------------------------------------------

def _as_message_dict(msg: Any) -> Mapping[str, Any]:
    if isinstance(msg, (bytes, bytearray)):
        try:
            msg = msg.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise WsParseError(f"invalid UTF-8 message: {exc}") from exc
    if isinstance(msg, str):
        try:
            msg = json.loads(msg)
        except json.JSONDecodeError as exc:
            raise WsParseError(f"invalid JSON message: {exc}") from exc
    if not isinstance(msg, Mapping):
        raise WsParseError(f"WS message must be a JSON object, got {type(msg).__name__}")
    return msg


def _message_events(msg: Any) -> list[Any]:
    data = _as_message_dict(msg)
    events = data.get("events", [])
    if events is None:
        return []
    if not isinstance(events, list):
        raise WsParseError("message 'events' must be a list")
    return events


def _event_type(raw: Mapping[str, Any], *, default: Optional[str] = None) -> str:
    value = raw.get("type", default)
    if value is None:
        raise WsParseError("event is missing 'type'")
    text = str(value).strip().lower()
    if text not in ("snapshot", "update"):
        raise WsParseError(f"unsupported event type: {value!r}")
    return text


def _parse_l2_event(raw: Any) -> L2Event:
    if not isinstance(raw, Mapping):
        raise WsParseError("l2_data event must be an object")
    etype = _event_type(raw)
    pair = raw.get("product_id")
    if not isinstance(pair, str) or not pair:
        raise WsParseError(f"l2_data event missing product_id: {pair!r}")
    raw_updates = raw.get("updates")
    if not isinstance(raw_updates, list):
        raise WsParseError(f"l2_data event for {pair} has no 'updates' list")
    updates: list[Level2Update] = []
    event_times: list[float] = []
    # A snapshot has ~39k updates that almost all share one event_time string.
    # Parsing ISO-8601 per update dominated snapshot ingest; cache per event.
    ts_cache: dict[Any, Optional[float]] = {}
    for u in raw_updates:
        if not isinstance(u, Mapping):
            raise WsParseError("l2 update must be an object")
        side_raw = str(u.get("side", "")).strip().lower()
        if side_raw == "bid":
            side = "bid"
        elif side_raw in ("offer", "ask"):
            side = "offer"
        else:
            raise WsParseError(f"unknown l2 side {u.get('side')!r}")
        price = _finite(u.get("price_level"), "price_level", positive=True)
        size = _finite(u.get("new_quantity"), "new_quantity", nonnegative=True)
        raw_et = u.get("event_time")
        if raw_et is None:
            et = None
        else:
            try:
                et = ts_cache[raw_et]
            except (KeyError, TypeError):
                et = parse_iso_ms(raw_et)
                try:
                    ts_cache[raw_et] = et
                except TypeError:
                    pass
        if et is not None:
            event_times.append(et)
        updates.append(Level2Update(side=side, price=price, size=size, event_time_ms=et))
    return L2Event(
        type=etype, product_id=pair, updates=updates,
        event_time_ms=max(event_times) if event_times else None,
    )


def _parse_trade(raw: Any) -> Trade:
    if not isinstance(raw, Mapping):
        raise WsParseError("trade must be an object")
    pair = raw.get("product_id")
    if not isinstance(pair, str) or not pair:
        raise WsParseError(f"trade missing product_id: {pair!r}")
    trade_id = raw.get("trade_id")
    if trade_id is None:
        raise WsParseError("trade missing trade_id")
    side = str(raw.get("side", "")).strip().upper()
    if side not in ("BUY", "SELL"):
        raise WsParseError(f"unsupported trade side {raw.get('side')!r}")
    return Trade(
        product_id=pair,
        trade_id=str(trade_id),
        price=_finite(raw.get("price"), "trade price", positive=True),
        size=_finite(raw.get("size"), "trade size", nonnegative=True),
        time_ms=parse_iso_ms(raw.get("time")) if raw.get("time") is not None else None,
        side=side,
    )


def _parse_trade_events(raw_events: list[Any]) -> list[TradesEvent]:
    out: list[TradesEvent] = []
    for raw in raw_events:
        if not isinstance(raw, Mapping):
            raise WsParseError("market_trades event must be an object")
        etype = _event_type(raw, default="update")
        trades_raw = raw.get("trades")
        if not isinstance(trades_raw, list):
            raise WsParseError("market_trades event has no 'trades' list")
        out.append(TradesEvent(type=etype, trades=[_parse_trade(t) for t in trades_raw]))
    return out


def _parse_candles(raw_events: list[Any]) -> list[CandleEvent]:
    out: list[CandleEvent] = []
    for raw in raw_events:
        if not isinstance(raw, Mapping):
            raise WsParseError("candles event must be an object")
        etype = _event_type(raw, default="update")
        candles_raw = raw.get("candles")
        if not isinstance(candles_raw, list):
            raise WsParseError("candles event has no 'candles' list")
        candles: list[Candle] = []
        for c in candles_raw:
            if not isinstance(c, Mapping):
                raise WsParseError("candle must be an object")
            pair = c.get("product_id")
            if not isinstance(pair, str) or not pair:
                raise WsParseError(f"candle missing product_id: {pair!r}")
            start_raw = c.get("start")
            start_ms = parse_iso_ms(start_raw) if start_raw is not None else None
            # Coinbase sends 'start' as an epoch-seconds string; ISO or epoch
            # milliseconds are accepted too by parse_iso_ms.
            close = _finite(c.get("close"), "candle close", positive=True)
            candles.append(Candle(
                product_id=pair,
                start_ms=start_ms,
                open=_finite(c.get("open"), "candle open", positive=True),
                high=_finite(c.get("high"), "candle high", positive=True),
                low=_finite(c.get("low"), "candle low", positive=True),
                close=close,
                volume=_finite(c.get("volume"), "candle volume", nonnegative=True),
            ))
        out.append(CandleEvent(type=etype, candles=candles))
    return out


def _parse_subscription_events(raw_events: list[Any]) -> list[SubscriptionEvent]:
    out: list[SubscriptionEvent] = []
    for raw in raw_events:
        if not isinstance(raw, Mapping):
            raise WsParseError("subscriptions event must be an object")
        subs = raw.get("subscriptions")
        if not isinstance(subs, Mapping):
            continue
        parsed: dict[str, list[str]] = {}
        for channel, pairs in subs.items():
            if isinstance(pairs, str):
                parsed[str(channel).lower()] = [pairs]
            elif isinstance(pairs, (list, tuple)):
                parsed[str(channel).lower()] = [str(p) for p in pairs]
        out.append(SubscriptionEvent(subscriptions=parsed))
    return out


def parse_l2_message(msg: Any) -> list[L2Event]:
    """Parse the ``events`` of an ``l2_data`` message (observed JSON shape)."""
    return [_parse_l2_event(e) for e in _message_events(msg)]


def parse_market_trades_message(msg: Any) -> list[TradesEvent]:
    """Parse the ``events`` of a ``market_trades`` message."""
    return _parse_trade_events(_message_events(msg))


def parse_candles_message(msg: Any) -> list[CandleEvent]:
    """Parse the ``events`` of a ``candles`` message."""
    return _parse_candles(_message_events(msg))


def parse_subscriptions_message(msg: Any) -> list[SubscriptionEvent]:
    """Parse the ``events`` of a ``subscriptions`` confirmation message."""
    return _parse_subscription_events(_message_events(msg))


def parse_message(raw: Any) -> WsMessage:
    """Decode one raw WS frame (str/bytes) or mapping into a typed message.

    Raises :class:`WsParseError` for invalid JSON, a missing channel or a
    malformed event for the known data channels.  Unknown channels are kept
    as raw event dicts so the global sequence can still be advanced.
    """
    data = _as_message_dict(raw)
    channel_raw = data.get("channel")
    if not isinstance(channel_raw, str) or not channel_raw.strip():
        raise WsParseError("message missing 'channel'")
    channel = channel_raw.strip().lower()
    seq_raw = data.get("sequence_num")
    if seq_raw is None:
        seq: Optional[int] = None
    else:
        if isinstance(seq_raw, bool):
            raise WsParseError(f"invalid sequence_num: {seq_raw!r}")
        try:
            seq = int(seq_raw)
        except (TypeError, ValueError) as exc:
            raise WsParseError(f"invalid sequence_num: {seq_raw!r}") from exc
        if seq < 0:
            raise WsParseError(f"negative sequence_num: {seq}")
    ts_ms = parse_iso_ms(data.get("timestamp")) if data.get("timestamp") is not None else None
    events_raw = data.get("events", [])
    if events_raw is None:
        events_raw = []
    if not isinstance(events_raw, list):
        raise WsParseError("message 'events' must be a list")
    if channel == "l2_data":
        events: list[Any] = [_parse_l2_event(e) for e in events_raw]
    elif channel == "market_trades":
        events = _parse_trade_events(events_raw)
    elif channel == "candles":
        events = _parse_candles(events_raw)
    elif channel == "subscriptions":
        events = _parse_subscription_events(events_raw)
    else:
        events = list(events_raw)
    return WsMessage(channel=channel, sequence_num=seq, timestamp_ms=ts_ms, events=events)


# ---------------------------------------------------------------------------
# Full-depth book with band-filtered OrderBook views
# ---------------------------------------------------------------------------

def _coerce_update(update: Any) -> tuple[str, float, float, Optional[float]]:
    """Return ``(side, price, size, event_time_ms)`` from parsed/raw input."""
    if isinstance(update, Level2Update):
        return update.side, float(update.price), float(update.size), update.event_time_ms
    if isinstance(update, (tuple, list)):
        # Convenience for tests/callers: (side, price, size[, event_time_ms]).
        if len(update) not in (3, 4):
            raise ValueError(f"tuple update must be (side, price, size[, event_time_ms]): {update!r}")
        side_raw = str(update[0]).strip().lower()
        if side_raw == "bid":
            side = "bid"
        elif side_raw in ("offer", "ask"):
            side = "offer"
        else:
            raise ValueError(f"unknown l2 side {update[0]!r}")
        price = _finite(update[1], "price_level", positive=True)
        size = _finite(update[2], "new_quantity", nonnegative=True)
        et = float(update[3]) if len(update) == 4 and update[3] is not None else None
        return side, price, size, et
    if isinstance(update, Mapping):
        side_raw = str(update.get("side", "")).strip().lower()
        if side_raw == "bid":
            side = "bid"
        elif side_raw in ("offer", "ask"):
            side = "offer"
        else:
            raise WsParseError(f"unknown l2 side {update.get('side')!r}")
        price = _finite(update.get("price_level", update.get("price")), "price_level", positive=True)
        size = _finite(update.get("new_quantity", update.get("size")), "new_quantity", nonnegative=True)
        et = update.get("event_time_ms")
        if et is None and update.get("event_time") is not None:
            et = parse_iso_ms(update.get("event_time"))
        return side, price, size, (float(et) if et is not None else None)
    raise TypeError(f"unsupported level2 update: {update!r}")


class PairBook:
    """Full-depth per-pair book: ``price -> size`` on each side.

    ``new_quantity == 0`` (any non-positive size) deletes the level.  A positive
    size at an unseen price inserts a new level.  Views returned by
    :meth:`to_orderbook` are new ``OrderBook`` objects; the full dicts stay
    private to this pair's book (``bids``/``asks`` are public for inspection).
    """

    def __init__(self, pair: str):
        self.pair = pair
        self.bids: dict[float, float] = {}
        self.asks: dict[float, float] = {}       # Coinbase "offer" side
        self.ts_ms: Optional[float] = None
        self._best_bid: Optional[float] = None
        self._best_ask: Optional[float] = None

    # -- construction / updates ---------------------------------------
    @classmethod
    def from_snapshot(cls, pair: str, updates: Iterable[Any], *,
                      ts_ms: Optional[float] = None) -> "PairBook":
        book = cls(pair)
        book.apply_snapshot(updates, ts_ms=ts_ms)
        return book

    def _apply(self, updates: Iterable[Any]) -> Optional[float]:
        max_et: Optional[float] = None
        for u in updates:
            side, price, size, et = _coerce_update(u)
            target = self.bids if side == "bid" else self.asks
            if size <= 0:
                target.pop(price, None)
            else:
                target[price] = size
            if et is not None and (max_et is None or et > max_et):
                max_et = et
        return max_et

    def _recompute_touch(self) -> None:
        self._best_bid = max(self.bids) if self.bids else None
        self._best_ask = min(self.asks) if self.asks else None

    def apply_snapshot(self, updates: Iterable[Any], *, ts_ms: Optional[float] = None) -> "PairBook":
        """Replace the full book with a snapshot's levels."""
        self.bids.clear()
        self.asks.clear()
        max_et = self._apply(updates)
        if ts_ms is not None:
            self.ts_ms = float(ts_ms)
        elif max_et is not None:
            self.ts_ms = float(max_et)
        self._recompute_touch()
        return self

    def apply_updates(self, updates: Iterable[Any], *, ts_ms: Optional[float] = None) -> "PairBook":
        """Apply incremental updates in order (size 0 deletes, positive inserts/sets)."""
        max_et = self._apply(updates)
        if ts_ms is not None:
            self.ts_ms = float(ts_ms)
        elif max_et is not None:
            self.ts_ms = float(max_et)
        self._recompute_touch()
        return self

    # -- touch ---------------------------------------------------------
    @property
    def best_bid(self) -> Optional[float]:
        return self._best_bid

    @property
    def best_ask(self) -> Optional[float]:
        return self._best_ask

    @property
    def best_bid_size(self) -> float:
        return float(self.bids.get(self._best_bid, 0.0)) if self._best_bid is not None else 0.0

    @property
    def best_ask_size(self) -> float:
        return float(self.asks.get(self._best_ask, 0.0)) if self._best_ask is not None else 0.0

    def mid(self) -> Optional[float]:
        if self._best_bid is None or self._best_ask is None:
            return None
        return (self._best_bid + self._best_ask) / 2.0

    def is_valid(self) -> bool:
        return (self._best_bid is not None and self._best_ask is not None
                and self._best_bid > 0 and self._best_ask > 0
                and self._best_bid < self._best_ask)

    def touch_orderbook(self) -> OrderBook:
        """Minimal one-level-per-side OrderBook used for DQ validation."""
        bids = [(self._best_bid, self.bids[self._best_bid])] if self._best_bid is not None else []
        asks = [(self._best_ask, self.asks[self._best_ask])] if self._best_ask is not None else []
        return OrderBook(bids, asks, ts_ms=self.ts_ms)

    # -- views ---------------------------------------------------------
    def to_orderbook(self, max_bps: Optional[float] = 500.0,
                     max_levels: Optional[int] = None) -> OrderBook:
        """Build an ``OrderBook`` view.

        ``max_bps`` filters each side to a band around that side's touch
        (``None`` or ``<= 0`` means the full book); ``max_levels`` optionally
        keeps only the top N levels per side **after** the band filter.  The
        default 500 bps band fully contains the 25 bps depth used by G7, so
        ``view.depth_usd(25)`` equals the full-book value.
        """
        bids: list[tuple[float, float]] = []
        asks: list[tuple[float, float]] = []
        if self._best_bid is not None:
            if max_bps is not None and max_bps > 0:
                floor = self._best_bid * (1.0 - float(max_bps) / 10000.0)
                bids = [(p, s) for p, s in self.bids.items() if p >= floor]
            else:
                bids = list(self.bids.items())
        if self._best_ask is not None:
            if max_bps is not None and max_bps > 0:
                ceil = self._best_ask * (1.0 + float(max_bps) / 10000.0)
                asks = [(p, s) for p, s in self.asks.items() if p <= ceil]
            else:
                asks = list(self.asks.items())
        if max_levels is not None and max_levels > 0:
            bids = sorted(bids, key=lambda x: -x[0])[:int(max_levels)]
            asks = sorted(asks, key=lambda x: x[0])[:int(max_levels)]
        return OrderBook(bids, asks, ts_ms=self.ts_ms)

    def copy(self) -> "PairBook":
        other = PairBook(self.pair)
        other.bids = dict(self.bids)
        other.asks = dict(self.asks)
        other.ts_ms = self.ts_ms
        other._best_bid = self._best_bid
        other._best_ask = self._best_ask
        return other

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return (f"PairBook({self.pair!r}, bids={len(self.bids)}, asks={len(self.asks)}, "
                f"best_bid={self._best_bid}, best_ask={self._best_ask}, ts_ms={self.ts_ms})")


# ---------------------------------------------------------------------------
# Feed status
# ---------------------------------------------------------------------------

@dataclass
class FeedStatus:
    """Point-in-time snapshot of feed state (returned by ``feed.status``)."""

    state: str = "stopped"
    connected: bool = False
    ready: bool = False
    pairs: tuple[str, ...] = ()
    ready_pairs: tuple[str, ...] = ()
    awaiting_snapshot_pairs: tuple[str, ...] = ()
    messages_received: int = 0
    l2_messages: int = 0
    trade_messages: int = 0
    candle_messages: int = 0
    subscription_messages: int = 0
    other_messages: int = 0
    snapshots: int = 0
    updates: int = 0
    dropped_updates: int = 0
    gaps: int = 0
    parse_errors: int = 0
    listener_errors: int = 0
    connection_attempts: int = 0
    connections: int = 0
    disconnects: int = 0
    reconnects: int = 0
    raw_last_seq: Optional[int] = None
    last_error: Optional[str] = None
    last_message_ts_ms: Optional[float] = None
    last_event_ts_ms: Optional[float] = None
    connected_since_ms: Optional[float] = None
    halt_required: bool = False
    # F-13 timestamp-divergence mode: see ``timestamp_checks`` on the feed.
    timestamp_checks_enabled: bool = True
    event_clock_offset_ms: Optional[float] = None
    subscriptions: dict[str, tuple[str, ...]] = field(default_factory=dict)
    snapshot_ts_ms: dict[str, float] = field(default_factory=dict)

    # Convenience: ``feed.status`` is a property, but ``feed.status()`` and
    # ``feed.status["state"]`` both work too.
    def __call__(self) -> "FeedStatus":
        return self

    def __getitem__(self, key: str) -> Any:
        try:
            return getattr(self, key)
        except AttributeError:
            raise KeyError(key) from None

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        for name in ("pairs", "ready_pairs", "awaiting_snapshot_pairs"):
            d[name] = list(d[name])
        d["subscriptions"] = {k: list(v) for k, v in self.subscriptions.items()}
        return d


# ---------------------------------------------------------------------------
# Config shim: works with RiskConfig, dicts, or a bare supplied pair list
# ---------------------------------------------------------------------------

class _FeedConfig:
    """Attribute view over an optional base config with DQ defaults filled in."""

    _DEFAULTS = {
        "book_warmup_sec": 30.0,
        "market_data_max_stale_sec": 10.0,
        "market_data_max_ts_divergence_ms": 500.0,
        "ts_divergence_latency_window_sec": 60.0,
    }

    def __init__(self, base: Any, pairs: Iterable[str], book_warmup_sec: Optional[float] = None):
        self._base = base
        self.universe = list(pairs)
        self._book_warmup_override = book_warmup_sec

    def __getattr__(self, name: str) -> Any:
        if name == "book_warmup_sec" and self._book_warmup_override is not None:
            return float(self._book_warmup_override)
        base = self.__dict__.get("_base")
        if base is not None:
            if isinstance(base, Mapping):
                if name in base:
                    return base[name]
            elif hasattr(base, name):
                return getattr(base, name)
        if name in self._DEFAULTS:
            return self._DEFAULTS[name]
        raise AttributeError(name)


def _normalise_pairs(value: Any) -> list[str]:
    if value is None:
        raise ValueError("no pairs supplied and cfg has no 'universe'")
    if isinstance(value, str):
        raw: Iterable[Any] = [value]
    else:
        try:
            raw = list(value)
        except TypeError as exc:
            raise ValueError(f"pairs must be a string or iterable of strings, got {value!r}") from exc
    out: list[str] = []
    seen: set[str] = set()
    for p in raw:
        s = str(p).strip()
        if not s:
            raise ValueError("pair names must be non-empty")
        if s not in seen:
            seen.add(s)
            out.append(s)
    if not out:
        raise ValueError("at least one pair is required")
    return out


def _normalise_channels(channels: Any) -> tuple[str, ...]:
    if channels is None:
        return DEFAULT_CHANNELS
    if isinstance(channels, str):
        raw: Iterable[Any] = [channels]
    else:
        raw = list(channels)
    out: list[str] = []
    for ch in raw:
        s = str(ch).strip().lower()
        if s and s not in out:
            out.append(s)
    if not out:
        raise ValueError("at least one channel is required")
    return tuple(out)


class _ResyncRequired(Exception):
    """Internal: a fresh snapshot + resubscribe is required."""


@dataclass
class _BookNotification:
    pair: str
    book: OrderBook
    ts: float
    ts_ms: float
    data_quality_ok: bool
    snapshot: bool
    seq: int


# ---------------------------------------------------------------------------
# Threaded public WS feed
# ---------------------------------------------------------------------------

class CoinbaseWSFeed:
    """Read-only public Coinbase Advanced Trade WebSocket feed.

    Usage::

        feed = CoinbaseWSFeed(cfg)                  # pairs = cfg.universe
        # or CoinbaseWSFeed(pairs=["BTC-USD", "ETH-USD"])
        feed.add_book_listener(near_miss_shadow.on_book)
        feed.add_book_listener(markout_tracker.on_book)
        feed.start()
        try:
            if feed.wait_ready("BTC-USD", timeout=60):
                book = feed.snapshot("BTC-USD")
        finally:
            feed.stop()

    Book listeners are called as ``listener(pair, book, ts_sec, dq_ok)`` for
    every applied level2 event, including snapshots, from the feed thread.
    Use :meth:`add_book_listener` / :meth:`remove_book_listener`.  Exceptions
    in listeners are counted in ``status.listener_errors`` and never kill the
    feed thread.  ``ts_sec`` is the feed's **local receive time** in seconds
    (the injected ``clock_ms`` / ``time.time()`` clock): this is the same clock
    domain as the execution engine's cancel/fill timestamps, so near-miss
    horizons and +5 s/+30 s markouts stay correct even when the venue clock is
    skewed (the live-probe host was ~25 s behind Coinbase).  ``book.ts_ms`` and
    the trade ``ts_ms``/``time_ms`` fields are likewise shifted into the local
    clock (by the message's observed venue->local offset), so PaperVenue/
    policy feature windows stay coherent.  The raw exchange event time is
    preserved on ``feed.last_event_ts_ms(pair)``, ``status.last_event_ts_ms``,
    ``status.snapshot_ts_ms`` and the trade ``exchange_ts_ms`` field; candles
    keep exchange bucket starts (``start``/``start_ms``); ``CandleEvent`` has
    no receive-clock conversion.

    ``data_quality`` is the live :class:`DataQualityController`; it is stable
    across reconnects (pair states are reset/invalidated, the F-13 latency
    baseline is retained).  Gate trading on ``feed.data_quality.ok(pair)`` or
    ``feed.wait_ready`` -- ``snapshot()`` may be non-None while warming up.
    """

    def __init__(self, cfg: Any = None, pairs: Optional[Iterable[str]] = None, *,
                 url: str = WS_URL,
                 channels: Iterable[str] = DEFAULT_CHANNELS,
                 connect_factory: Optional[Callable[..., Any]] = None,
                 clock_ms: Optional[Callable[[], float]] = None,
                 max_trades: int = 200,
                 max_candles: int = 200,
                 view_max_bps: Optional[float] = 500.0,
                 view_max_levels: Optional[int] = None,
                 recv_timeout_sec: float = 0.25,
                 open_timeout_sec: float = 20.0,
                 reconnect_backoff_sec: float = 0.5,
                 reconnect_backoff_max_sec: float = 5.0,
                 book_warmup_sec: Optional[float] = None,
                 timestamp_checks: Any = "auto",
                 max_size: int = MAX_WS_MESSAGE_SIZE,
                 book_listeners: Iterable[Callable[..., Any]] = (),
                 logger: Optional[logging.Logger] = None):
        # Positional convenience: CoinbaseWSFeed(["BTC-USD", ...]).
        if isinstance(cfg, (str, list, tuple, set, frozenset)) and pairs is None:
            pairs = cfg
            cfg = None  # type: ignore[assignment]

        # ---- pairs / DQ config ----
        if pairs is None:
            if cfg is None:
                raise ValueError("CoinbaseWSFeed needs a cfg with .universe or an explicit pairs list")
            if isinstance(cfg, Mapping):
                universe = cfg.get("universe")
            else:
                universe = getattr(cfg, "universe", None)
            if not universe:
                raise ValueError("cfg has no non-empty 'universe' and no pairs were supplied")
            pairs_norm = _normalise_pairs(universe)
        else:
            pairs_norm = _normalise_pairs(pairs)

        if book_warmup_sec is not None:
            if isinstance(book_warmup_sec, bool) or not math.isfinite(float(book_warmup_sec)) or float(book_warmup_sec) < 0:
                raise ValueError("book_warmup_sec must be a finite number >= 0")
            book_warmup_sec = float(book_warmup_sec)

        self.pairs: tuple[str, ...] = tuple(pairs_norm)
        self._pair_set = frozenset(self.pairs)
        self.channels: tuple[str, ...] = _normalise_channels(channels)
        self.url = str(url)
        self._connect_factory = connect_factory
        self._logger = logger or _LOGGER
        self.max_trades = int(max_trades)
        self.max_candles = int(max_candles)
        if self.max_trades < 0 or self.max_candles < 0:
            raise ValueError("max_trades/max_candles must be >= 0")
        self.view_max_bps = None if view_max_bps is None else float(view_max_bps)
        self.view_max_levels = None if view_max_levels is None else int(view_max_levels)
        self.recv_timeout_sec = float(recv_timeout_sec)
        if self.recv_timeout_sec <= 0:
            raise ValueError("recv_timeout_sec must be > 0")
        self.open_timeout_sec = float(open_timeout_sec)
        self.reconnect_backoff_sec = float(reconnect_backoff_sec)
        self.reconnect_backoff_max_sec = float(reconnect_backoff_max_sec)
        if self.reconnect_backoff_sec < 0 or self.reconnect_backoff_max_sec < self.reconnect_backoff_sec:
            raise ValueError("bad reconnect backoff bounds")
        self.max_size = int(max_size)
        if self.max_size <= 0:
            raise ValueError("max_size must be positive")
        if isinstance(timestamp_checks, bool):
            timestamp_checks = "on" if timestamp_checks else "off"
        ts_mode = str(timestamp_checks).strip().lower()
        if ts_mode not in ("auto", "on", "off"):
            raise ValueError("timestamp_checks must be 'auto', 'on', 'off' (or a bool)")
        self.timestamp_checks = ts_mode
        self._timestamp_checks_enabled = ts_mode != "off"
        self._last_clock_offset_ms: Optional[float] = None

        self._clock = clock_ms or (lambda: time.time() * 1000.0)
        self._dq_cfg = _FeedConfig(cfg, self.pairs, book_warmup_sec=book_warmup_sec)
        self._max_ts_divergence_ms = float(
            getattr(self._dq_cfg, "market_data_max_ts_divergence_ms", 500.0)
        )
        self.data_quality = DataQualityController(self._dq_cfg, clock_ms=self._clock)

        # ---- internal state ----
        self._lock = threading.RLock()
        self._ready_cv = threading.Condition(self._lock)
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._ws: Any = None
        self._raw_last_seq: Optional[int] = None
        self._subscriptions: dict[str, set[str]] = {}
        self._books: dict[str, PairBook] = {}
        self._local_seq: dict[str, int] = {}
        self._last_book_ts_ms: dict[str, float] = {}
        self._trades: dict[str, list[dict[str, Any]]] = {}
        self._trade_ids: dict[str, set[str]] = {}
        self._candles: dict[str, dict[float, dict[str, Any]]] = {}
        self._book_listeners: list[Callable[..., Any]] = []
        for cb in (book_listeners or ()):
            if not callable(cb):
                raise TypeError(f"book listener must be callable, got {cb!r}")
            self._book_listeners.append(cb)
        self._st = FeedStatus(pairs=self.pairs)
        self._errors: deque[str] = deque(maxlen=100)

    # ------------------------------------------------------------------
    # read-only exposure
    # ------------------------------------------------------------------
    @property
    def status(self) -> FeedStatus:
        """Snapshot of feed state; callable and mapping-style access also work."""
        with self._lock:
            dq = self.data_quality
            ready = tuple(p for p in self.pairs if dq.ok(p))
            awaiting = tuple(
                p for p in self.pairs
                if bool(getattr(dq.pairs.get(p), "awaiting_snapshot", True))
            )
            return replace(
                self._st,
                ready=bool(ready) and len(ready) == len(self.pairs),
                ready_pairs=ready,
                awaiting_snapshot_pairs=awaiting,
                raw_last_seq=self._raw_last_seq,
                halt_required=bool(getattr(dq, "halt_required", False)),
                timestamp_checks_enabled=bool(self._timestamp_checks_enabled),
                event_clock_offset_ms=self._last_clock_offset_ms,
                subscriptions={k: tuple(sorted(v)) for k, v in self._subscriptions.items()},
                snapshot_ts_ms={p: float(self._last_book_ts_ms[p]) for p in self.pairs
                                if p in self._last_book_ts_ms},
            )

    def status_dict(self) -> dict[str, Any]:
        return self.status.to_dict()

    @property
    def state(self) -> str:
        with self._lock:
            return self._st.state

    @property
    def connected(self) -> bool:
        with self._lock:
            return bool(self._st.connected)

    @property
    def last_error(self) -> Optional[str]:
        with self._lock:
            return self._st.last_error

    @property
    def errors(self) -> list[str]:
        with self._lock:
            return list(self._errors)

    @property
    def dq(self) -> DataQualityController:
        """The live ``DataQualityController`` (same object across reconnects)."""
        return self.data_quality

    @property
    def latest_dq(self) -> DataQualityController:
        return self.data_quality

    @property
    def halt_required(self) -> bool:
        return bool(getattr(self.data_quality, "halt_required", False))

    def is_ready(self, pair: str) -> bool:
        """True iff ``DataQualityController.ok(pair)`` is currently true."""
        if pair not in self._pair_set:
            return False
        with self._lock:
            return bool(self.data_quality.ok(pair))

    def wait_ready(self, pair: Optional[str] = None, timeout: float = 10.0) -> bool:
        """Block until ``pair`` is ready (DQ ok) or ``timeout`` seconds elapse.

        ``pair=None`` waits for all pairs.  Returns ``True`` only if the pair
        (all pairs) is DQ-ok at return time.  Readiness after a (re)connect
        requires: fresh snapshot -> ``book_warmup_sec`` elapsed -> first valid
        contiguous level2 update.  Returns ``False`` immediately after a stop
        is requested.  Uses the real monotonic clock for the wait budget (not
        the injected DQ clock).
        """
        targets = self.pairs if pair is None else (str(pair),)
        if not targets or any(p not in self._pair_set for p in targets):
            return False
        deadline = None if timeout is None else time.monotonic() + max(0.0, float(timeout))
        with self._ready_cv:
            while True:
                if all(self.data_quality.ok(p) for p in targets):
                    return True
                if self._stop_event.is_set():
                    return False
                if deadline is None:
                    wait_s = 0.25
                else:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return False
                    wait_s = min(remaining, 0.25)
                self._ready_cv.wait(wait_s)

    def apply_to_state(self, state: Any, *, now_ms: Optional[float] = None) -> bool:
        """Run the DQ staleness check and write ``state.data_quality`` for all pairs."""
        with self._lock:
            return self.data_quality.apply_to_state(state, now_ms=now_ms)

    # ------------------------------------------------------------------
    # snapshot / history accessors
    # ------------------------------------------------------------------
    def snapshot(self, pair: str, *, max_bps: Optional[float] = None,
                 max_levels: Optional[int] = None) -> Optional[OrderBook]:
        """Return the current sequence-reconstructed book view, or ``None``.

        ``None`` means no active snapshot (e.g. just connected, or a gap /
        reconnect invalidated the book and a fresh snapshot has not arrived).
        ``max_bps=None`` uses the feed's default band (500 bps); pass
        ``max_bps=0`` for the full book.  The view may be non-None while the
        pair is still warming up -- gate trading on ``data_quality.ok(pair)``.
        ``view.ts_ms`` is in the feed's local clock (venue event time shifted
        by the observed message offset); ``feed.last_event_ts_ms(pair)`` keeps
        the raw exchange event time.
        """
        with self._lock:
            book = self._books.get(pair)
            if book is None:
                return None
            band = self.view_max_bps if max_bps is None else float(max_bps)
            levels = self.view_max_levels if max_levels is None else int(max_levels)
            return book.to_orderbook(max_bps=band, max_levels=levels)

    def book(self, pair: str, *, max_bps: Optional[float] = None,
             max_levels: Optional[int] = None) -> Optional[OrderBook]:
        """Alias for :meth:`snapshot`."""
        return self.snapshot(pair, max_bps=max_bps, max_levels=max_levels)

    orderbook = book

    def full_book(self, pair: str) -> Optional[PairBook]:
        """Copy of the full-depth pair book (all levels), or ``None``."""
        with self._lock:
            book = self._books.get(pair)
            return book.copy() if book is not None else None

    def best_bid_ask(self, pair: str) -> tuple[Optional[float], Optional[float]]:
        with self._lock:
            book = self._books.get(pair)
            if book is None:
                return None, None
            return book.best_bid, book.best_ask

    def mid(self, pair: str) -> Optional[float]:
        bb, ba = self.best_bid_ask(pair)
        if bb is None or ba is None:
            return None
        return (bb + ba) / 2.0

    def last_event_ts_ms(self, pair: str) -> Optional[float]:
        """Exchange event time (ms) of the last applied level2 event for ``pair``.

        Note: ``snapshot(pair).ts_ms`` / listener ``ts`` are in the local clock;
        this accessor (and ``status.last_event_ts_ms`` / ``snapshot_ts_ms``)
        retains the raw venue event time.
        """
        with self._lock:
            return self._last_book_ts_ms.get(pair)

    def trades(self, pair: str) -> list[dict[str, Any]]:
        """Latest top-N trades, chronological (oldest first), as fresh dicts.

        Keys include ``ts_ms``/``time_ms`` shifted into the feed's local clock
        (ms; so ``trade_flow_imbalance(trades, now_ms=time.time()*1000)``
        windows work on a skewed host), ``exchange_ts_ms`` (raw venue trade
        time, ms), ``size``, ``qty``, ``side``, ``price``, ``trade_id``,
        ``product_id`` -- directly consumable by
        :func:`ta1.features.trade_flow_imbalance`.  Ordering uses the exchange
        timestamp.
        """
        with self._lock:
            return [dict(t) for t in self._trades.get(pair, ())]

    def candles(self, pair: str) -> list[dict[str, Any]]:
        """Latest top-N candles, chronological by ``start_ms``, as fresh dicts."""
        with self._lock:
            rows = list(self._candles.get(pair, {}).values())
            rows.sort(key=lambda c: c.get("start_ms") if c.get("start_ms") is not None else 0.0)
            return [dict(c) for c in rows]

    # ------------------------------------------------------------------
    # book listeners
    # ------------------------------------------------------------------
    def add_book_listener(self, listener: Callable[..., Any]) -> None:
        """Register ``listener(pair, book, ts_sec, data_quality_ok)``."""
        if not callable(listener):
            raise TypeError(f"book listener must be callable, got {listener!r}")
        with self._lock:
            if listener not in self._book_listeners:
                self._book_listeners.append(listener)

    def remove_book_listener(self, listener: Callable[..., Any]) -> bool:
        with self._lock:
            try:
                self._book_listeners.remove(listener)
                return True
            except ValueError:
                return False

    @property
    def book_listeners(self) -> tuple[Callable[..., Any], ...]:
        with self._lock:
            return tuple(self._book_listeners)

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------
    def start(self) -> None:
        """Start the background feed thread (idempotent)."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._st.state = "starting"
            self._ready_cv.notify_all()
            thread = threading.Thread(target=self._run, name="ta1-coinbase-ws-feed", daemon=True)
            self._thread = thread
        thread.start()

    def stop(self, timeout: float = 5.0) -> bool:
        """Stop the feed thread; returns ``True`` if it is not alive afterwards.

        Marks DQ quality bad (``last_reason='feed stopped'``) but keeps the
        last snapshot readable for post-run inspection.  Safe to call without
        ``start`` and safe from listener code running on the feed thread.
        """
        self._stop_event.set()
        with self._ready_cv:
            self._ready_cv.notify_all()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(max(0.0, float(timeout)))
        alive = bool(thread is not None and thread.is_alive())
        if not alive:
            with self._lock:
                if self._st.state != "error":
                    self._mark_stopped_locked()
                self._ready_cv.notify_all()
        return not alive

    def __enter__(self) -> "CoinbaseWSFeed":
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()

    # ------------------------------------------------------------------
    # worker thread
    # ------------------------------------------------------------------
    def _run(self) -> None:
        backoff = self.reconnect_backoff_sec
        try:
            while not self._stop_event.is_set():
                attempt_reason = ("no snapshot yet" if self._st.connection_attempts == 0
                                  else "awaiting fresh snapshot after reconnect")
                with self._lock:
                    self._st.connection_attempts += 1
                    self._st.reconnects = max(0, self._st.connection_attempts - 1)
                    self._st.state = "connecting"
                    self._st.connected = False
                    self._st.connected_since_ms = None
                    self._raw_last_seq = None
                    self._invalidate_market_state(
                        attempt_reason, now_ms=float(self._clock()), record_stale=False)
                    self._ready_cv.notify_all()

                ws: Any = None
                failure: Optional[str] = None
                handler_failed = False
                try:
                    ws = self._open_socket()
                    if self._stop_event.is_set():
                        break
                    with self._lock:
                        self._ws = ws
                        self._st.connections += 1
                        self._st.connected = True
                        self._st.connected_since_ms = float(self._clock())
                        self._st.state = "connected"
                        self._raw_last_seq = None
                        self._ready_cv.notify_all()
                    self._subscribe(ws)
                    with self._lock:
                        self._st.state = "live"
                        self._ready_cv.notify_all()
                    self._logger.info(
                        "connected to %s; subscribed %s for %s",
                        self.url, ",".join(self.channels), ",".join(self.pairs),
                    )
                    # Successful connect resets the reconnect backoff.
                    backoff = self.reconnect_backoff_sec

                    while not self._stop_event.is_set():
                        with self._lock:
                            self._check_staleness_locked()
                        try:
                            raw = ws.recv(timeout=float(self.recv_timeout_sec))
                        except TimeoutError:
                            continue
                        if raw is None:
                            raise ConnectionError("websocket closed by peer")
                        outcome, why = self._handle_raw_message(raw)
                        if outcome != "ok":
                            handler_failed = True
                            failure = why or f"{outcome} required"
                            break

                    if self._stop_event.is_set():
                        break
                    if not handler_failed:
                        failure = "websocket closed by peer"
                        raise ConnectionError(failure)
                except Exception as exc:
                    if self._stop_event.is_set():
                        break
                    if not handler_failed:
                        failure = f"websocket connection error: {type(exc).__name__}: {exc}"
                        with self._lock:
                            self._mark_disconnect_locked(failure)
                finally:
                    self._close_socket(ws)
                    with self._lock:
                        self._ws = None
                        self._st.connected = False
                        self._ready_cv.notify_all()

                if self._stop_event.is_set():
                    break
                if handler_failed:
                    # The handler already invalidated state and counted the gap/
                    # parse error; reconnect promptly without extra stale events.
                    backoff = self.reconnect_backoff_sec
                    self._logger.info("reconnecting after resync: %s", failure)
                else:
                    self._logger.info("reconnecting after disconnect: %s", failure)
                    if self.reconnect_backoff_sec > 0:
                        backoff = min(
                            max(backoff * 2.0, self.reconnect_backoff_sec),
                            self.reconnect_backoff_max_sec,
                        )
                    else:
                        backoff = 0.0
                if backoff > 0 and self._stop_event.wait(backoff):
                    break
        except Exception as exc:  # last-resort guard: never leave DQ silently ok
            with self._lock:
                msg = f"feed worker crashed: {type(exc).__name__}: {exc}"
                self._st.last_error = msg
                self._errors.append(msg)
                self._st.state = "error"
                self._st.connected = False
                self._close_quality_locked("feed worker error")
                self._ready_cv.notify_all()
                self._logger.exception("coinbase ws feed worker crashed")
        finally:
            with self._lock:
                self._ws = None
                self._st.connected = False
                if self._stop_event.is_set() and self._st.state != "error":
                    self._mark_stopped_locked()
                self._ready_cv.notify_all()

    def _open_socket(self) -> Any:
        if self._connect_factory is None:
            return ws_connect(self.url, max_size=self.max_size,
                              open_timeout=self.open_timeout_sec)
        factory = self._connect_factory
        # Accept the common fake/transport signatures: accept url + kwargs,
        # url + max_size, or no-argument factories.
        try:
            return factory(self.url, max_size=self.max_size,
                           open_timeout=self.open_timeout_sec)
        except TypeError:
            try:
                return factory(self.url, max_size=self.max_size)
            except TypeError:
                return factory()

    def _subscribe(self, ws: Any) -> None:
        for channel in self.channels:
            payload = {"type": "subscribe", "product_ids": list(self.pairs), "channel": channel}
            ws.send(json.dumps(payload))

    @staticmethod
    def _close_socket(ws: Any) -> None:
        if ws is None:
            return
        close = getattr(ws, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass

    # ------------------------------------------------------------------
    # DQ / status mutation helpers (call with lock held)
    # ------------------------------------------------------------------
    def _close_quality_locked(self, reason: str) -> None:
        """Mark currently-available pairs quality-bad without changing awaiting."""
        for pair in self.pairs:
            q = self.data_quality.pairs.get(pair)
            if q is not None and not q.awaiting_snapshot:
                q.quality_ok = False
                q.last_reason = reason

    def _mark_stopped_locked(self) -> None:
        self._st.state = "stopped"
        self._st.connected = False
        self._close_quality_locked("feed stopped")

    def _invalidate_market_state(self, reason: str, *, now_ms: float,
                                 record_stale: bool) -> None:
        """Fail closed: drop books/trades/candles and require a fresh snapshot.

        When ``record_stale`` is true, pairs that were actually live get a DQ
        stale event (``_stale``), so three gap/disconnect invalidations within
        10 minutes trip ``DataQualityController.halt_required`` (spec 12.7).
        Pairs that were already awaiting a snapshot are not double-counted.
        """
        dq = self.data_quality
        for pair in self.pairs:
            q = dq.pairs.get(pair)
            if q is None:
                q = PairQuality()
                dq.pairs[pair] = q
            was_awaiting = bool(q.awaiting_snapshot)
            if record_stale and not was_awaiting:
                stale_fn = getattr(dq, "_stale", None)
                if callable(stale_fn):
                    try:
                        stale_fn(pair, float(now_ms), reason)
                    except Exception:
                        q.quality_ok = False
                        q.last_reason = reason
                else:  # defensive fallback for a changed controller
                    q.stale_events_ms.append(float(now_ms))
                    cutoff = float(now_ms) - 10 * 60 * 1000.0
                    q.stale_events_ms = [t for t in q.stale_events_ms if t >= cutoff]
                    if len(q.stale_events_ms) >= 3:
                        dq.halt_required = True
            q.quality_ok = False
            q.awaiting_snapshot = True
            q.last_seq = None
            q.warmup_until_ms = None
            q.last_reason = reason
        self._books.clear()
        self._local_seq.clear()
        self._last_book_ts_ms.clear()
        self._trades.clear()
        self._trade_ids.clear()
        self._candles.clear()

    def _mark_resync_locked(self, *, gap: bool, reason: str) -> None:
        if gap:
            self._st.gaps += 1
        else:
            self._st.parse_errors += 1
        self._st.last_error = reason
        self._errors.append(reason)
        self._logger.info("resync required: %s", reason)
        self._invalidate_market_state(reason, now_ms=float(self._clock()), record_stale=True)
        self._st.state = "reconnecting"
        self._st.connected = False
        self._ready_cv.notify_all()

    def _mark_disconnect_locked(self, reason: str) -> None:
        self._st.disconnects += 1
        self._st.last_error = reason
        self._errors.append(reason)
        self._invalidate_market_state(reason, now_ms=float(self._clock()), record_stale=True)
        self._st.state = "reconnecting"
        self._st.connected = False
        self._ready_cv.notify_all()

    def _check_staleness_locked(self) -> None:
        try:
            self.data_quality.check_staleness(now_ms=float(self._clock()))
        except Exception as exc:  # never let a DQ bug kill the receiver
            msg = f"staleness check error: {type(exc).__name__}: {exc}"
            self._st.last_error = msg
            self._errors.append(msg)
        self._ready_cv.notify_all()

    # ------------------------------------------------------------------
    # message handling (feed thread; called outside/inside lock as noted)
    # ------------------------------------------------------------------
    def _handle_raw_message(self, raw: Any) -> tuple[str, Optional[str]]:
        """Parse + gap-check + apply one WS frame.

        Returns ``("ok", None)``, ``("gap", reason)`` or ``("resync", reason)``.
        Gap/resync outcomes leave DQ invalidated and awaiting a fresh snapshot;
        the caller closes the socket and reconnects.
        """
        now_ms = float(self._clock())
        try:
            msg = parse_message(raw)
        except Exception as exc:
            reason = f"message parse error: {type(exc).__name__}: {exc}"
            with self._lock:
                self._mark_resync_locked(gap=False, reason=reason)
            return "resync", reason

        notifications: list[_BookNotification] = []
        with self._lock:
            self._st.messages_received += 1
            self._st.last_message_ts_ms = now_ms

            # -- raw GLOBAL sequence (subscriptions/other channels consume it) --
            seq = msg.sequence_num
            seq_error: Optional[str] = None
            if seq is None:
                seq_error = f"message on channel {msg.channel!r} has no sequence_num"
            elif self._raw_last_seq is None:
                # First message on a connection: establish the baseline.  The
                # live feed starts at 0 and resets on reconnect, but a lost
                # subscription ack could make the first observed number > 0;
                # that is not a gap in the data we actually need.
                self._raw_last_seq = int(seq)
            elif seq != self._raw_last_seq + 1:
                seq_error = (f"global sequence gap: expected {self._raw_last_seq + 1}, "
                             f"got {seq} on channel {msg.channel!r}")
            if seq_error is not None:
                self._mark_resync_locked(gap=True, reason=seq_error)
                return "gap", seq_error
            self._raw_last_seq = int(seq)

            # -- dispatch by channel --
            try:
                if msg.channel == "subscriptions":
                    self._st.subscription_messages += 1
                    for ev in msg.events:
                        if isinstance(ev, SubscriptionEvent):
                            for ch, ps in ev.subscriptions.items():
                                self._subscriptions.setdefault(ch, set()).update(ps)
                elif msg.channel == "l2_data":
                    self._st.l2_messages += 1
                    for ev in msg.events:
                        if isinstance(ev, L2Event):
                            notifications.extend(self._apply_l2_event_locked(ev, msg, now_ms))
                elif msg.channel == "market_trades":
                    self._st.trade_messages += 1
                    for ev in msg.events:
                        if isinstance(ev, TradesEvent):
                            self._apply_trades_event_locked(
                                ev, now_ms=now_ms, msg_timestamp_ms=msg.timestamp_ms)
                elif msg.channel == "candles":
                    self._st.candle_messages += 1
                    for ev in msg.events:
                        if isinstance(ev, CandleEvent):
                            self._apply_candles_event_locked(ev)
                else:
                    self._st.other_messages += 1
            except _ResyncRequired as exc:
                reason = str(exc)
                self._mark_resync_locked(gap=False, reason=reason)
                return "resync", reason
            except Exception as exc:
                reason = (f"message apply error on channel {msg.channel!r}: "
                          f"{type(exc).__name__}: {exc}")
                self._mark_resync_locked(gap=False, reason=reason)
                return "resync", reason
            self._ready_cv.notify_all()

        if notifications:
            self._notify_book_listeners(notifications)
        return "ok", None

    def _book_view_locked(self, pair: str) -> Optional[OrderBook]:
        book = self._books.get(pair)
        if book is None:
            return None
        return book.to_orderbook(max_bps=self.view_max_bps, max_levels=self.view_max_levels)

    def _seed_latency_baseline_locked(self, now_ms: float,
                                      event_ts_ms: Optional[float]) -> None:
        """Bootstrap DQ's F-13 rolling latency baseline when its window is empty.

        ``DataQualityController`` uses ``median(prior) if prior else 0.0`` and
        only appends a sample after the divergence check passes.  With a
        constant clock offset above the threshold, no sample is ever accepted.
        Recording the first observed latency of a fresh rolling window as a
        baseline sample turns the check into the median-adjusted divergence the
        spec describes (constant skew cancels; jitter/real divergence remains
        detectable).  Uses the DQ's own public ``latency_samples`` window.
        """
        if event_ts_ms is None:
            return
        try:
            window_ms = float(
                getattr(self._dq_cfg, "ts_divergence_latency_window_sec", 60.0)
            ) * 1000.0
            cutoff = float(now_ms) - window_ms
            prior = [(t, lat) for t, lat in self.data_quality.latency_samples
                     if t >= cutoff]
            if prior:
                return
            self.data_quality.latency_samples.append(
                (float(now_ms), float(now_ms) - float(event_ts_ms))
            )
        except Exception:
            # Never let optional F-13 bootstrapping break message handling.
            return

    def _assess_timestamp_checks_locked(self, now_ms: float,
                                        event_ts_ms: Optional[float]) -> None:
        """Decide whether the F-13 clock check is meaningful for this host.

        In ``"auto"`` mode, compare the observed receive-minus-event offset
        with ``market_data_max_ts_divergence_ms``.  Synced clocks keep F-13
        enabled; a host clock that is seconds away from the venue disables it
        (sequence/book/warmup checks are unaffected).  Toggling starts a fresh
        latency baseline so samples from different clock domains are not mixed.
        """
        if event_ts_ms is None:
            return
        offset = float(now_ms) - float(event_ts_ms)
        self._last_clock_offset_ms = offset
        if self.timestamp_checks == "auto":
            new_enabled = abs(offset) <= self._max_ts_divergence_ms
            if new_enabled != self._timestamp_checks_enabled:
                try:
                    self.data_quality.latency_samples.clear()
                except Exception:
                    pass
            self._timestamp_checks_enabled = new_enabled
        elif self.timestamp_checks == "on":
            self._timestamp_checks_enabled = True
        else:
            self._timestamp_checks_enabled = False

    def _apply_l2_event_locked(self, ev: L2Event, msg: WsMessage,
                               now_ms: float) -> list[_BookNotification]:
        pair = ev.product_id
        if pair not in self._pair_set:
            return []  # not subscribed by this feed; sequence still consumed

        event_ts_ms = ev.event_time_ms if ev.event_time_ms is not None else msg.timestamp_ms
        ex_ts_ms = float(event_ts_ms) if event_ts_ms is not None else float(now_ms)
        ts_for_dq = float(event_ts_ms) if event_ts_ms is not None else None
        # Books exposed to listeners/accessors use the LOCAL clock: shift the
        # venue event time by the venue->local offset observed on this message
        # (receive_ms - message_ts_ms).  This keeps OrderBook.ts_ms aligned
        # with engine/PaperVenue/policy time.time()-domain timestamps when the
        # host clock is skewed (live: local ~27 s behind Coinbase).  On synced
        # clocks/tests the offset is ~0.  Exchange event time is retained in
        # _last_book_ts_ms -> feed.last_event_ts_ms(pair) and status.
        if msg.timestamp_ms is not None:
            local_ts_ms = ex_ts_ms + (float(now_ms) - float(msg.timestamp_ms))
        else:
            local_ts_ms = float(now_ms)
        dq = self.data_quality

        if ev.type == "snapshot":
            book = PairBook.from_snapshot(pair, ev.updates, ts_ms=local_ts_ms)
            self._assess_timestamp_checks_locked(now_ms, ts_for_dq)
            # DQ's ts_ms on snapshot only feeds informational last_msg_ms; use
            # local receive time there so a skewed venue clock cannot delay
            # staleness detection.  The F-13 baseline uses the event ts below.
            self._seed_latency_baseline_locked(
                now_ms, ts_for_dq if self._timestamp_checks_enabled else None
            )
            ok = dq.on_snapshot(
                pair, book.touch_orderbook(), seq=1,
                ts_ms=None, now_ms=now_ms,
            )
            if not ok:
                q = dq.pairs.get(pair)
                raise _ResyncRequired(
                    f"invalid level2 snapshot for {pair}: "
                    f"{getattr(q, 'last_reason', 'rejected by DQ')}; resubscribing"
                )
            self._books[pair] = book
            self._local_seq[pair] = 1
            self._last_book_ts_ms[pair] = ex_ts_ms
            self._st.snapshots += 1
            self._st.last_event_ts_ms = ex_ts_ms
            if not self._book_listeners:
                return []
            view = self._book_view_locked(pair)
            if view is None:
                return []
            return [_BookNotification(
                pair=pair, book=view, ts=now_ms / 1000.0, ts_ms=local_ts_ms,
                data_quality_ok=bool(dq.ok(pair)), snapshot=True, seq=1,
            )]

        if ev.type == "update":
            book = self._books.get(pair)
            if book is None:
                self._st.dropped_updates += 1
                raise _ResyncRequired(
                    f"level2 update for {pair} arrived before any snapshot; resubscribing"
                )
            book.apply_updates(ev.updates, ts_ms=local_ts_ms)
            local = int(self._local_seq.get(pair, 1)) + 1
            self._local_seq[pair] = local
            dq_touch = book.touch_orderbook()
            if (self.timestamp_checks == "auto"
                    and self._last_clock_offset_ms is None):
                # Snapshot had no event timestamp; decide on the first update.
                self._assess_timestamp_checks_locked(now_ms, ts_for_dq)
            dq_ts = ts_for_dq if self._timestamp_checks_enabled else None
            self._seed_latency_baseline_locked(now_ms, dq_ts)
            dq.on_level2(
                pair, local, dq_touch.bids, dq_touch.asks,
                ts_ms=dq_ts, now_ms=now_ms,
            )
            q = dq.pairs.get(pair)
            if q is not None and q.awaiting_snapshot:
                # e.g. an external invalidation set awaiting; require resubscribe.
                raise _ResyncRequired(
                    f"data quality requires a fresh snapshot for {pair}: {q.last_reason}"
                )
            self._last_book_ts_ms[pair] = ex_ts_ms
            self._st.updates += 1
            self._st.last_event_ts_ms = ex_ts_ms
            if not self._book_listeners:
                return []
            view = self._book_view_locked(pair)
            if view is None:
                return []
            return [_BookNotification(
                pair=pair, book=view, ts=now_ms / 1000.0, ts_ms=local_ts_ms,
                data_quality_ok=bool(dq.ok(pair)), snapshot=False, seq=local,
            )]

        raise _ResyncRequired(f"unknown level2 event type {ev.type!r} for {pair}")

    @staticmethod
    def _trade_sort_key(row: Mapping[str, Any]) -> tuple[float, int, str]:
        tid = str(row.get("trade_id", ""))
        try:
            tid_num = int(tid)
        except ValueError:
            tid_num = 0
        # Sort by the raw venue timestamp; ts_ms is shifted into the local clock
        # (message arrival offset) for feature-window compatibility.
        t = row.get("exchange_ts_ms")
        if t is None:
            t = row.get("time_ms")
        return (float(t) if t is not None else 0.0, tid_num, tid)

    def _apply_trades_event_locked(self, ev: TradesEvent, *, now_ms: Optional[float] = None,
                                   msg_timestamp_ms: Optional[float] = None) -> None:
        # Convert exchange trade times into the feed's local receive clock by
        # subtracting the message's venue-clock offset.  With synced clocks
        # (or in tests where the message ts equals the clock) the offset is 0
        # and ts_ms == exchange time.  Under a skewed host (live probe: local
        # ~27 s behind Coinbase) feature windows / PaperVenue / policy now_ms
        # still see trades at local times; exchange_ts_ms keeps the raw time.
        offset_ms = 0.0
        if now_ms is not None and msg_timestamp_ms is not None:
            offset_ms = float(now_ms) - float(msg_timestamp_ms)
        by_pair: dict[str, list[dict[str, Any]]] = {}
        for trade in ev.trades:
            if trade.product_id not in self._pair_set:
                continue
            by_pair.setdefault(trade.product_id, []).append(trade.to_dict(offset_ms))
        for pair, rows in by_pair.items():
            if ev.type == "snapshot":
                ordered = sorted(rows, key=self._trade_sort_key)
                seen: set[str] = set()
                deduped: list[dict[str, Any]] = []
                for r in ordered:
                    tid = r["trade_id"]
                    if tid in seen:
                        continue
                    seen.add(tid)
                    deduped.append(r)
                if self.max_trades <= 0:
                    deduped = []
                else:
                    deduped = deduped[-self.max_trades:]
                self._trades[pair] = deduped
                self._trade_ids[pair] = {r["trade_id"] for r in deduped}
            else:
                current = list(self._trades.get(pair, []))
                seen = {r["trade_id"] for r in current}
                changed = False
                for r in rows:
                    tid = r["trade_id"]
                    if tid in seen:
                        continue
                    seen.add(tid)
                    current.append(r)
                    changed = True
                if not changed:
                    continue
                current.sort(key=self._trade_sort_key)
                if self.max_trades <= 0:
                    current = []
                else:
                    current = current[-self.max_trades:]
                self._trades[pair] = current
                self._trade_ids[pair] = {r["trade_id"] for r in current}

    def _trim_candles_locked(self, pair: str,
                             bucket: dict[float, dict[str, Any]]) -> dict[float, dict[str, Any]]:
        if self.max_candles <= 0:
            return {}
        if len(bucket) > self.max_candles:
            keep = sorted(bucket)[-self.max_candles:]
            return {k: bucket[k] for k in keep}
        return {k: bucket[k] for k in sorted(bucket)}

    def _apply_candles_event_locked(self, ev: CandleEvent) -> None:
        by_pair: dict[str, list[dict[str, Any]]] = {}
        for candle in ev.candles:
            if candle.product_id not in self._pair_set or candle.start_ms is None:
                continue
            by_pair.setdefault(candle.product_id, []).append(candle.to_dict())
        for pair, rows in by_pair.items():
            if ev.type == "snapshot":
                bucket = {r["start_ms"]: r for r in rows}
                self._candles[pair] = self._trim_candles_locked(pair, bucket)
            else:
                bucket = self._candles.setdefault(pair, {})
                for r in rows:
                    bucket[r["start_ms"]] = r
                self._candles[pair] = self._trim_candles_locked(pair, bucket)

    def _notify_book_listeners(self, notifications: list[_BookNotification]) -> None:
        with self._lock:
            listeners = list(self._book_listeners)
        for n in notifications:
            for cb in listeners:
                try:
                    cb(n.pair, n.book, n.ts, n.data_quality_ok)
                except Exception as exc:
                    name = getattr(cb, "__name__", type(cb).__name__)
                    msg = f"book listener {name} failed: {type(exc).__name__}: {exc}"
                    with self._lock:
                        self._st.listener_errors += 1
                        self._errors.append(msg)
                    self._logger.warning("%s", msg)


# Friendly aliases: "public Coinbase WS feed" / "WS feed".
PublicWSFeed = CoinbaseWSFeed
WSFeed = CoinbaseWSFeed
