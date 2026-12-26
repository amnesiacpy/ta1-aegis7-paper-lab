"""Historical replay harness (stage 2) for the stage-4 :class:`PaperVenue`.

Offline, deterministic test infrastructure: it reads a JSONL event log, feeds a
``PaperVenue``, optionally calls a strategy callback and/or polls an
``ExecutionEngine``, records per-step outputs and returns a summary.  It never
touches the network, never places live orders, and **its PnL is a simulation
artefact -- not evidence of profitability**.

Event schema (JSONL: one JSON object per line)
----------------------------------------------
Every canonical event has ``"type"`` and ``"pair"``; timestamps are optional but
strongly recommended as epoch **milliseconds** in ``"ts_ms"``.

``book`` -- full book snapshot (replaces the current book)::

    {"type": "book", "pair": "BTC-USD", "ts_ms": 1700000000000,
     "bids": [[99.99, 10.0], [99.98, 25.0]],
     "asks": [[100.01, 8.0], [100.02, 20.0]]}

``book_delta`` -- absolute-size level updates applied to the last snapshot;
size ``0`` removes the level.  Either ``changes`` (``[side, price, size]`` with
side ``"buy"``/``"bid"`` or ``"sell"``/``"ask"``/``"offer"``) or ``bids`` /
``asks`` lists may be used::

    {"type": "book_delta", "pair": "BTC-USD", "ts_ms": 1700000000100,
     "changes": [["buy", 99.99, 0.0], ["sell", 100.01, 12.0]]}
    {"type": "book_delta", "pair": "BTC-USD", "ts_ms": 1700000000200,
     "bids": [[99.98, 30.0]], "asks": [[100.03, 5.0]]}

``trade`` -- a trade print.  ``side`` is the **aggressor** (taker) side: a
``"SELL"`` print hits resting bids and can fill post-only buys / trigger sell
stops; ``"BUY"`` lifts resting asks.  If ``side`` is omitted the venue infers it
from the current book.  ``size`` may also be called ``qty``::

    {"type": "trade", "pair": "BTC-USD", "ts_ms": 1700000000300,
     "price": 99.99, "size": 4.0, "side": "SELL"}

``candle`` -- bar/time-step observation used for marks (mark = ``close``) and
for ``callback_on="candle"`` strategies.  Candles never drive queue matching or
stop triggers::

    {"type": "candle", "pair": "BTC-USD", "ts_ms": 1700000060000,
     "open": 100.0, "high": 100.5, "low": 99.8, "close": 100.3, "volume": 42.0}

Aliases accepted when normalising: ``snapshot``/``book_snapshot`` -> ``book``;
``book_update``/``l2update``/``delta`` -> ``book_delta``; ``trades``/``match`` ->
``trade``; ``candles``/``bar`` -> ``candle``; ``product_id`` -> ``pair``;
``timestamp``/``time``/``start`` -> ``ts_ms`` (ISO-8601 or epoch; numeric values
below 1e11 there are treated as seconds).  A canonical ``ts_ms`` is always ms.

Raw-feed normalisation
----------------------
:func:`record_events` / :func:`events_from_messages` convert raw Coinbase
Advanced Trade websocket messages (``channel`` = ``l2_data``, ``market_trades``,
``candles``) into canonical replay events and write them as JSONL.  Note that
Coinbase's ``market_trades`` ``side`` is the **maker's** side
(https://docs.cdp.coinbase.com/coinbase-business/advanced-trade-apis/websocket/websocket-channels),
so it is inverted by default to obtain the aggressor side used here.  Raw
messages from other sources are not inferred; normalise them yourself or pass
already-canonical events.

Driving a replay
----------------
``ReplayRunner`` processes each event in order: apply it to the venue, update
marks (book -> mid, trade -> print price, candle -> close; the most recent
observation wins), optionally poll ``engine.poll_position_exits()``, then invoke
the strategy callback.  Each top-level event produces a step record (fields:
``event_index``, ``event``, ``marks``, ``held``, ``pnl_usd``, ``fills``,
``output`` ...).  In ``callback_on="candle"`` mode the venue still sees every
event but the strategy is called only after candle (bar/time-step) events.

The callback receives a :class:`ReplayContext` (``ctx.event`` is the normalised
event, ``ctx.venue`` the ``PaperVenue``, ``ctx.engine`` optional, ``ctx.marks``,
``ctx.last_price``, ``ctx.candles``, ``ctx.runner`` ...), may call venue methods
or engine methods, and may return any value; the return value is recorded as the
step's ``"output"``.  Exceptions are captured in ``summary["errors"]`` unless
``strict=True``.

Engine-driven replay
~~~~~~~~~~~~~~~~~~~~
Construct the engine with a ``PaperVenue`` and pass it to
``ReplayRunner(..., engine=engine, auto_poll_engine=True)`` (if ``venue`` is
omitted the runner reuses ``engine.venue`` when it is a ``PaperVenue``).  The runner installs
an advance hook on the venue: the engine's synchronous
``venue.wait_order(cid, timeout)`` then consumes subsequent replay events up to
``timeout`` seconds of simulated time (event ``ts_ms``), cancels on timeout
(subject to ``PaperVenue.cancel_delay_ticks``) and returns the resulting view.
Events consumed inside such a wait are reported as ``consumed_during_wait`` on
the step whose callback triggered the wait and still count in
``events_processed``.  The runner binds ``engine.clock`` to simulated time
(``now_ms / 1000``) and replaces ``engine._sleep`` with a no-op by default
(``bind_engine=True``); pass ``bind_engine=False`` to keep custom bindings.
The runner does not call ``engine.end_session()`` -- do that yourself (for
example after ``runner.run()``).

PnL / mark-to-market
--------------------
``summary["pnl_usd"]`` is ``cash + inventory * mark - starting_cash`` (net of
fees) using the latest mark per pair.  ``realized_pnl_usd`` is average-cost
realized PnL gross of fees; ``realized_pnl_net_usd`` subtracts fees;
``unrealized_pnl_usd`` is signed inventory marked against average cost.  These
are single-path simulation numbers for test diagnostics only.
"""
from __future__ import annotations

import json
import math
import traceback
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional

from .book import OrderBook
from .models import TERMINAL_STATES, OrderState
from .paper import PaperVenue

__all__ = [
    "REPLAY_EVENT_TYPES",
    "ReplayError",
    "ReplayContext",
    "ReplayRunner",
    "run_replay",
    "record_events",
    "events_from_messages",
    "normalize_event",
    "apply_book_delta",
    "write_jsonl",
    "load_events",
    "save_summary",
]

REPLAY_EVENT_TYPES = ("book", "book_delta", "trade", "candle")

_TYPE_ALIASES = {
    "book": "book",
    "snapshot": "book",
    "book_snapshot": "book",
    "book_delta": "book_delta",
    "book_update": "book_delta",
    "l2update": "book_delta",
    "delta": "book_delta",
    "trade": "trade",
    "trades": "trade",
    "match": "trade",
    "matches": "trade",
    "candle": "candle",
    "candles": "candle",
    "bar": "candle",
}

_SIDE_ALIASES_BUY = {"buy", "bid", "b", "bids"}
_SIDE_ALIASES_SELL = {"sell", "ask", "offer", "s", "a", "asks"}


class ReplayError(ValueError):
    """Malformed replay event / JSONL log / unsupported raw message."""


# --------------------------------------------------------------------------- helpers: timestamps / numbers
def _from_iso_ms(value: Any) -> Optional[float]:
    try:
        dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp() * 1000.0


def _coerce_ts_ms(value: Any, *, numeric_is_ms: bool = True) -> Optional[float]:
    """Coerce ISO-8601 / epoch seconds / epoch ms to epoch ms.

    ``numeric_is_ms=False`` treats numbers below 1e11 as epoch seconds (used for
    raw feed fields such as ``time`` / ``start``); canonical ``ts_ms`` is always
    interpreted as milliseconds.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        v = float(value)
        if not math.isfinite(v):
            return None
        if not numeric_is_ms and abs(v) < 1e11:
            v *= 1000.0
        return v
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        try:
            v = float(s)
        except ValueError:
            return _from_iso_ms(s)
        if not math.isfinite(v):
            return None
        if not numeric_is_ms and abs(v) < 1e11:
            v *= 1000.0
        return v
    return None


def _num(value: Any, what: str) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError) as e:
        raise ReplayError(f"{what} must be numeric, got {value!r}") from e
    if not math.isfinite(v):
        raise ReplayError(f"{what} must be finite, got {value!r}")
    return v


def _side_word(value: Any, what: str = "side") -> str:
    s = str(value).strip().lower()
    if s in _SIDE_ALIASES_BUY:
        return "buy"
    if s in _SIDE_ALIASES_SELL:
        return "sell"
    raise ReplayError(f"bad {what} {value!r} (expected buy/bid or sell/ask/offer)")


def _levels(value: Any, what: str) -> list[list[float]]:
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise ReplayError(f"{what} must be a list of [price, size]")
    out: list[list[float]] = []
    for item in value:
        if isinstance(item, Mapping):
            price, size = item.get("price", item.get("price_level")), item.get("size", item.get("qty"))
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            price, size = item[0], item[1]
        else:
            raise ReplayError(f"bad {what} level {item!r}")
        px = _num(price, f"{what} price")
        sz = _num(size, f"{what} size")
        if px <= 0 or sz < 0:
            raise ReplayError(f"bad {what} level {item!r}")
        out.append([px, sz])
    return out


def _changes_from(event: Mapping[str, Any]) -> list[list[Any]]:
    changes: list[list[Any]] = []
    raw_changes = event.get("changes")
    if raw_changes is not None:
        if not isinstance(raw_changes, (list, tuple)):
            raise ReplayError("book_delta changes must be a list")
        for item in raw_changes:
            if isinstance(item, Mapping):
                side = _side_word(item.get("side"), "book_delta side")
                price = _num(item.get("price", item.get("price_level")), "book_delta price")
                size = _num(item.get("size", item.get("new_quantity", item.get("qty"))), "book_delta size")
            elif isinstance(item, (list, tuple)) and len(item) >= 3:
                side = _side_word(item[0], "book_delta side")
                price = _num(item[1], "book_delta price")
                size = _num(item[2], "book_delta size")
            else:
                raise ReplayError(f"bad book_delta change {item!r}")
            if price <= 0 or size < 0:
                raise ReplayError(f"bad book_delta change {item!r}")
            changes.append([side, price, size])
    for field_name, side in (("bids", "buy"), ("asks", "sell")):
        if event.get(field_name) is not None:
            for px, sz in _levels(event.get(field_name), field_name):
                changes.append([side, px, sz])
    return changes


def normalize_event(event: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and canonicalise one replay event; raise :class:`ReplayError` if malformed."""
    if not isinstance(event, Mapping):
        raise ReplayError("event must be a JSON object")
    raw_type = event.get("type", event.get("event_type"))
    if raw_type is None:
        raise ReplayError("event is missing 'type'")
    kind = _TYPE_ALIASES.get(str(raw_type).strip().lower())
    if kind is None:
        raise ReplayError(f"unknown event type {raw_type!r} (expected one of {REPLAY_EVENT_TYPES})")
    pair_raw = event.get("pair", event.get("product_id", event.get("symbol")))
    if pair_raw is None or str(pair_raw).strip() == "":
        raise ReplayError(f"{kind} event is missing 'pair'")
    pair = str(pair_raw)
    ts: Optional[float] = None
    if event.get("ts_ms") is not None:
        ts = _coerce_ts_ms(event["ts_ms"], numeric_is_ms=True)
    else:
        for key in ("timestamp", "time", "start", "ts"):
            if event.get(key) is not None:
                ts = _coerce_ts_ms(event[key], numeric_is_ms=False)
                if ts is not None:
                    break

    out: dict[str, Any] = {"type": kind, "pair": pair}
    if ts is not None:
        out["ts_ms"] = float(ts)

    if kind == "book":
        if "bids" not in event and "asks" not in event:
            raise ReplayError(
                "book event requires 'bids' and/or 'asks' (raw Coinbase l2_data "
                "messages must be normalised via record_events/events_from_messages)"
            )
        bids = _levels(event.get("bids", []), "bids")
        asks = _levels(event.get("asks", []), "asks")
        out["bids"] = bids
        out["asks"] = asks
    elif kind == "book_delta":
        changes = _changes_from(event)
        if not changes:
            raise ReplayError("book_delta event has no changes/bids/asks")
        out["changes"] = changes
        if event.get("seq") is not None:
            out["seq"] = event["seq"]
    elif kind == "trade":
        price = _num(event.get("price"), "trade price")
        size = _num(event.get("size", event.get("qty")), "trade size")
        if price <= 0 or size <= 0:
            raise ReplayError(f"trade price/size must be positive (price={price}, size={size})")
        out["price"] = price
        out["size"] = size
        side = event.get("side", event.get("aggressor_side"))
        if side is not None:
            out["side"] = str(side).strip().upper()
    else:  # candle
        close = _num(event.get("close"), "candle close")
        if close <= 0:
            raise ReplayError(f"candle close must be positive, got {close}")
        open_ = _num(event.get("open", close), "candle open")
        high = _num(event.get("high", max(open_, close)), "candle high")
        low = _num(event.get("low", min(open_, close)), "candle low")
        volume = _num(event.get("volume", 0.0), "candle volume")
        out.update({"open": open_, "high": high, "low": low, "close": close, "volume": volume})
    return out


# --------------------------------------------------------------------------- helpers: book deltas / marks
def apply_book_delta(base: OrderBook, delta: Any, *, ts_ms: Optional[float] = None) -> OrderBook:
    """Return a new :class:`OrderBook` with absolute-size ``book_delta`` changes applied.

    ``delta`` may be a canonical event mapping (``changes`` or ``bids``/``asks``)
    or a bare list of ``[side, price, size]`` changes.  Size ``0`` removes a
    level.  The input book is not mutated.
    """
    if isinstance(delta, Mapping):
        changes = _changes_from(delta)
        if ts_ms is None:
            ts_ms = delta.get("ts_ms")
    else:
        fake = {"changes": list(delta)}
        changes = _changes_from(fake)
    bids = {float(p): float(s) for p, s in base.bids}
    asks = {float(p): float(s) for p, s in base.asks}
    for side, price, size in changes:
        book_side = bids if side == "buy" else asks
        px = float(price)
        if float(size) <= 0:
            book_side.pop(px, None)
        else:
            book_side[px] = float(size)
    bid_levels = sorted(bids.items(), key=lambda x: -x[0])
    ask_levels = sorted(asks.items(), key=lambda x: x[0])
    ts = float(ts_ms) if ts_ms is not None else base.ts_ms
    return OrderBook(bids=bid_levels, asks=ask_levels, ts_ms=ts)


def _mark_from_book(book: OrderBook) -> Optional[float]:
    bb, ba = book.best_bid, book.best_ask
    if bb is not None and ba is not None:
        return (bb + ba) / 2.0
    if bb is not None:
        return bb
    if ba is not None:
        return ba
    return None


def _peek_event_ts_ms(raw: Any) -> Optional[float]:
    try:
        return normalize_event(raw).get("ts_ms")
    except ReplayError:
        return None


# --------------------------------------------------------------------------- raw feed -> canonical events
def _candle_from_raw(c: Any, *, pair: Optional[str] = None,
                     default_ts: Optional[float] = None) -> Optional[dict[str, Any]]:
    """Convert a Coinbase candle (mapping or REST array) to a canonical candle."""
    if isinstance(c, Mapping):
        raw_pair = c.get("product_id") or c.get("pair") or pair
        if not raw_pair:
            return None
        ts = None
        for key in ("start", "time", "ts_ms", "timestamp"):
            if c.get(key) is not None:
                ts = _coerce_ts_ms(c[key], numeric_is_ms=False)
                if ts is not None:
                    break
        if ts is None:
            ts = default_ts
        close = float(c.get("close", 0.0) or 0.0)
        return {
            "type": "candle", "pair": str(raw_pair),
            **({"ts_ms": float(ts)} if ts is not None else {}),
            "open": float(c.get("open", close) or close),
            "high": float(c.get("high", close) or close),
            "low": float(c.get("low", close) or close),
            "close": close,
            "volume": float(c.get("volume", 0.0) or 0.0),
        }
    if isinstance(c, (list, tuple)) and len(c) >= 6 and pair:
        # Coinbase REST candle: [time(sec), low, high, open, close, volume]
        ts = _coerce_ts_ms(c[0], numeric_is_ms=False)
        return {
            "type": "candle", "pair": str(pair),
            **({"ts_ms": float(ts)} if ts is not None else {}),
            "open": float(c[3]), "high": float(c[2]), "low": float(c[1]),
            "close": float(c[4]), "volume": float(c[5]),
        }
    return None


def _coinbase_messages_to_events(msg: Mapping[str, Any], *,
                                 invert_trade_side: bool = True) -> list[dict[str, Any]]:
    """Convert one raw Coinbase Advanced Trade websocket message to canonical events."""
    channel = str(msg.get("channel", "")).strip().lower()
    env_ts = _coerce_ts_ms(msg.get("timestamp"), numeric_is_ms=False)
    out: list[dict[str, Any]] = []
    events = msg.get("events") or []
    if channel == "l2_data":
        for ev in events:
            if not isinstance(ev, Mapping):
                continue
            product = ev.get("product_id") or msg.get("product_id")
            if not product:
                continue
            etype = str(ev.get("type", "")).strip().lower()
            ts = _coerce_ts_ms(ev.get("timestamp"), numeric_is_ms=False)
            if ts is None:
                ts = env_ts
            updates = ev.get("updates") or []
            if etype == "snapshot":
                bids: list[list[float]] = []
                asks: list[list[float]] = []
                for u in updates:
                    side = _side_word(u.get("side"), "l2 side")
                    px = _num(u.get("price_level", u.get("price")), "l2 price")
                    sz = _num(u.get("new_quantity", u.get("size", 0.0)), "l2 size")
                    if sz <= 0:
                        continue
                    (bids if side == "buy" else asks).append([px, sz])
                event: dict[str, Any] = {"type": "book", "pair": str(product),
                                         "bids": bids, "asks": asks}
                if ts is not None:
                    event["ts_ms"] = float(ts)
                out.append(event)
            elif etype == "update":
                changes: list[list[Any]] = []
                for u in updates:
                    side = _side_word(u.get("side"), "l2 side")
                    px = _num(u.get("price_level", u.get("price")), "l2 price")
                    sz = _num(u.get("new_quantity", u.get("size", 0.0)), "l2 size")
                    changes.append([side, px, sz])
                if changes:
                    event = {"type": "book_delta", "pair": str(product), "changes": changes}
                    if ts is not None:
                        event["ts_ms"] = float(ts)
                    out.append(event)
    elif channel == "market_trades":
        for ev in events:
            if not isinstance(ev, Mapping):
                continue
            for t in ev.get("trades") or []:
                if not isinstance(t, Mapping):
                    continue
                product = t.get("product_id") or msg.get("product_id") or ev.get("product_id")
                if not product:
                    continue
                side = str(t.get("side", "")).strip().upper()
                if invert_trade_side:
                    side = "SELL" if side == "BUY" else ("BUY" if side == "SELL" else side)
                ts = _coerce_ts_ms(t.get("time"), numeric_is_ms=False)
                if ts is None:
                    ts = env_ts
                event = {"type": "trade", "pair": str(product),
                         "price": _num(t.get("price"), "trade price"),
                         "size": _num(t.get("size"), "trade size")}
                if side:
                    event["side"] = side
                if ts is not None:
                    event["ts_ms"] = float(ts)
                out.append(event)
    elif channel == "candles":
        for ev in events:
            if not isinstance(ev, Mapping):
                continue
            product = ev.get("product_id") or msg.get("product_id")
            for c in ev.get("candles") or []:
                candle = _candle_from_raw(c, pair=product, default_ts=env_ts)
                if candle is not None:
                    out.append(candle)
    # ticker / subscriptions / heartbeats / unknown channels are not replay events
    return out


def events_from_messages(messages: Iterable[Mapping[str, Any]], *,
                         strict: bool = False,
                         invert_coinbase_trade_side: bool = True) -> list[dict[str, Any]]:
    """Turn raw feed messages or canonical events into canonical replay events.

    Supports canonical replay events plus Coinbase Advanced Trade websocket
    ``l2_data`` / ``market_trades`` / ``candles`` messages.  Other channels are
    skipped (or raise when ``strict=True``).  Trade side from Coinbase
    ``market_trades`` is the maker side and is inverted by default.
    """
    if isinstance(messages, Mapping):
        messages = [messages]
    out: list[dict[str, Any]] = []
    for idx, msg in enumerate(messages):
        if not isinstance(msg, Mapping):
            if strict:
                raise ReplayError(f"message {idx}: not a JSON object")
            continue
        try:
            if "channel" in msg:
                out.extend(_coinbase_messages_to_events(
                    msg, invert_trade_side=invert_coinbase_trade_side))
                continue
            raw_type = str(msg.get("type", "")).strip().lower()
            if raw_type in _TYPE_ALIASES:
                out.append(normalize_event(msg))
                continue
        except ReplayError:
            if strict:
                raise
            continue
        except (TypeError, ValueError, KeyError):
            if strict:
                raise ReplayError(f"message {idx}: could not normalise raw message") from None
            continue
        if strict:
            raise ReplayError(f"message {idx}: neither a replay event nor a supported raw message")
    return out


def record_events(messages: Any, path: Optional[Any] = None, *,
                  append: bool = False, strict: bool = False,
                  invert_coinbase_trade_side: bool = True) -> list[dict[str, Any]]:
    """Normalise raw feed messages (or canonical events) and optionally write JSONL.

    ``messages`` may be an iterable of mappings, a single mapping, or a path to
    a JSONL file of raw messages.  If ``path`` is given the normalised events are
    written there (``append=False`` overwrites; ``append=True`` appends) and the
    list is returned.  No network access is performed.
    """
    if isinstance(messages, (str, Path)):
        raw_messages = _read_jsonl(Path(messages))
    else:
        raw_messages = messages
    events = events_from_messages(raw_messages, strict=strict,
                                  invert_coinbase_trade_side=invert_coinbase_trade_side)
    if path is not None:
        write_jsonl(path, events, append=append)
    return events


# --------------------------------------------------------------------------- JSONL I/O
def write_jsonl(path: Any, events: Iterable[Mapping[str, Any]], *, append: bool = False) -> int:
    """Write replay events one JSON object per line.  Returns the number written."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    mode = "a" if append else "w"
    count = 0
    with p.open(mode, encoding="utf-8") as fh:
        for event in events:
            fh.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")
            count += 1
    return count


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise ReplayError(f"cannot read {path}: {e}") from e
    stripped = text.strip()
    if not stripped:
        return []
    if stripped.startswith("["):
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError as e:
            raise ReplayError(f"{path}: invalid JSON: {e}") from e
        if not isinstance(data, list):
            raise ReplayError(f"{path}: top-level JSON array expected")
        return [dict(x) for x in data if isinstance(x, Mapping)]
    out: list[dict[str, Any]] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as e:
            raise ReplayError(f"{path}:{line_no}: invalid JSON: {e}") from e
        if not isinstance(obj, Mapping):
            raise ReplayError(f"{path}:{line_no}: event line must be a JSON object")
        out.append(dict(obj))
    return out


def load_events(path: Any) -> list[dict[str, Any]]:
    """Read a JSONL (or JSON-array) file of canonical replay events."""
    return _read_jsonl(Path(path))


def save_summary(path: Any, summary: Mapping[str, Any]) -> str:
    """Write a replay summary as pretty JSON (non-JSON values stringified)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(summary, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    return str(p)


# --------------------------------------------------------------------------- replay context
@dataclass
class ReplayContext:
    """Argument passed to the strategy callback for each invoked event/step."""

    event: dict[str, Any]
    index: int
    step: int
    venue: PaperVenue
    runner: "ReplayRunner"
    engine: Any = None
    marks: dict[str, float] = field(default_factory=dict)
    last_price: dict[str, float] = field(default_factory=dict)
    now_ms: Optional[float] = None
    candles: dict[str, list[dict[str, Any]]] = field(default_factory=dict)

    def book(self, pair: str) -> OrderBook:
        return self.venue.book(pair)

    def mark(self, pair: str) -> Optional[float]:
        return self.marks.get(pair)


# --------------------------------------------------------------------------- runner
class ReplayRunner:
    """Feed replay events through a :class:`PaperVenue`, record steps, return a summary.

    See the module docstring for the event schema and engine-integration notes.
    """

    def __init__(
        self,
        events: Any = None,
        *,
        strategy: Optional[Callable[[ReplayContext], Any]] = None,
        venue: Optional[PaperVenue] = None,
        cfg: Any = None,
        engine: Any = None,
        callback_on: str = "event",
        auto_poll_engine: bool = False,
        strict: bool = False,
        record_steps: bool = True,
        install_wait_hook: bool = True,
        bind_engine: bool = True,
        initial_books: Optional[Mapping[str, Any]] = None,
        venue_kwargs: Optional[Mapping[str, Any]] = None,
        max_wait_events: int = 100_000,
    ):
        if isinstance(events, (str, Path)):
            evs = load_events(events)
        elif events is None:
            evs = []
        elif isinstance(events, Mapping):
            evs = [events]
        else:
            evs = list(events)
        self.events: list[Any] = evs
        self.cfg = cfg
        self.strategy = strategy
        self.callback_on = str(callback_on)
        if self.callback_on not in ("event", "candle"):
            raise ValueError("callback_on must be 'event' or 'candle'")
        self.strict = bool(strict)
        self.record_steps = bool(record_steps)
        self.auto_poll_engine = bool(auto_poll_engine)
        self.max_wait_events = int(max_wait_events)

        self.venue: PaperVenue
        if venue is None and engine is not None:
            # Reuse the engine's paper venue so callbacks act on the same book/orders.
            engine_venue = getattr(engine, "venue", None)
            if isinstance(engine_venue, PaperVenue):
                venue = engine_venue
        if venue is None:
            kw = dict(venue_kwargs or {})
            if initial_books is not None:
                kw.setdefault("books", initial_books)
            venue = PaperVenue(cfg, **kw)
        self.venue = venue
        self.engine: Any = None
        self.cursor: int = 0
        self.steps: list[dict[str, Any]] = []
        self.errors: list[dict[str, Any]] = []
        self.now_ms: Optional[float] = None
        self._first_ts_ms: Optional[float] = None
        self._last_ts_ms: Optional[float] = None
        self._marks: dict[str, float] = {}
        self._last_price: dict[str, float] = {}
        self._candles: dict[str, list[dict[str, Any]]] = {}
        self._events_by_type: Counter = Counter()
        self._strategy_steps: int = 0
        self._steps_ok: int = 0
        self._wait_consumed: list[dict[str, Any]] = []

        # Book state used to apply book_delta events.  Prefer the venue's loaded
        # books (PaperVenue._books) so replays may start with seeded books.
        self._books: dict[str, OrderBook] = {}
        for pair, book in dict(getattr(venue, "_books", {}) or {}).items():
            if isinstance(book, OrderBook):
                self._books[pair] = book
        for pair, book in (initial_books or {}).items():
            try:
                self._books[str(pair)] = book if isinstance(book, OrderBook) else OrderBook(
                    book.get("bids", []), book.get("asks", []),
                    ts_ms=book.get("ts_ms", book.get("timestamp")))
            except Exception:
                pass
        for pair, book in self._books.items():
            m = _mark_from_book(book)
            if m is not None:
                self._marks[pair] = m

        if engine is not None:
            self.attach_engine(engine, bind=bind_engine)
        if install_wait_hook and hasattr(venue, "set_advance_hook"):
            venue.set_advance_hook(self._advance_for_wait)

    # ---- construction helpers / engine binding
    @classmethod
    def from_jsonl(cls, path: Any, **kwargs: Any) -> "ReplayRunner":
        return cls(load_events(path), **kwargs)

    def attach_engine(self, engine: Any, *, bind: bool = True) -> None:
        """Attach an ``ExecutionEngine``; optionally bind its clock/sleep to simulated time."""
        self.engine = engine
        if engine is None or not bind:
            return
        try:
            engine.clock = self.clock
        except Exception:
            pass
        try:
            engine._sleep = lambda _seconds: None
        except Exception:
            pass

    def clock(self) -> float:
        """Simulated clock in epoch seconds (``now_ms / 1000``; 0 before the first timestamp)."""
        return float(self.now_ms) / 1000.0 if self.now_ms is not None else 0.0

    # ---- stepping
    def step(self) -> Optional[dict[str, Any]]:
        """Process the next top-level event and return its step record (None at end)."""
        if self.cursor >= len(self.events):
            return None
        index = self.cursor
        raw_event = self.events[index]
        self.cursor += 1
        self._wait_consumed = []
        return self._run_step(index, raw_event)

    def run(self) -> dict[str, Any]:
        """Process all remaining events and return the summary dict."""
        while self.cursor < len(self.events):
            self.step()
        return self.summary()

    def _run_step(self, index: int, raw_event: Any) -> dict[str, Any]:
        step_no = len(self.steps)
        step_start_fills = len(self.venue.fills)
        normalized: Optional[dict[str, Any]] = None
        kind: Optional[str] = None
        pair: Optional[str] = None
        event_ok = False
        step_error: Optional[dict[str, Any]] = None

        try:
            info = self._apply_event(raw_event)
            normalized = info["normalized"]
            kind = info["type"]
            pair = info["pair"]
            event_ok = True
        except Exception as e:  # malformed event: record and continue unless strict
            step_error = self._record_error(index, "event", e)
            if self.strict:
                raise

        fills_after_event = len(self.venue.fills)
        if event_ok:
            poll_err = self._poll_engine(index)
            if poll_err is not None:
                step_error = step_error or poll_err

        called = False
        output: Any = None
        if event_ok and self.strategy is not None and self._should_call_strategy(kind):
            called = True
            if self.engine is not None:
                try:
                    self.engine.step = index
                except Exception:
                    pass
            ctx = ReplayContext(
                event=normalized or {}, index=index, step=step_no, venue=self.venue,
                runner=self, engine=self.engine, marks=dict(self._marks),
                last_price=dict(self._last_price), now_ms=self.now_ms,
                candles=self._candles,
            )
            try:
                output = self.strategy(ctx)
                self._strategy_steps += 1
            except Exception as e:  # strategy bug: record unless strict
                err = self._record_error(index, "strategy", e)
                step_error = step_error or err
                if self.strict:
                    raise

        new_fills = list(self.venue.fills[step_start_fills:])
        mtm = self.venue.mark_to_market(self._marks)
        rec: dict[str, Any] = {
            "step": step_no,
            "event_index": index,
            "ts_ms": normalized.get("ts_ms") if normalized is not None else self.now_ms,
            "type": kind,
            "pair": pair,
            "ok": bool(event_ok and step_error is None),
            "event": normalized if normalized is not None else raw_event,
            "strategy_called": called,
            "output": output,
            "fills_added": len(new_fills),
            "fills": [f.to_dict() for f in new_fills],
            "fills_from_event": fills_after_event - step_start_fills,
            "consumed_during_wait": list(self._wait_consumed),
            "marks": dict(self._marks),
            "held": {p: float(q) for p, q in self.venue.held.items() if abs(float(q)) > 1e-12},
            "equity_usd": mtm["equity_usd"],
            "pnl_usd": mtm["pnl_usd"],
            "cash_usd": mtm["cash_usd"],
            "fees_paid_usd": mtm["fees_paid_usd"],
            "open_orders": len(self.venue.open_orders()),
            "error": step_error["error"] if step_error else None,
        }
        if step_error is not None:
            rec["errors"] = [step_error]
        self.steps.append(rec)
        if event_ok and step_error is None:
            self._steps_ok += 1
        return rec

    def _should_call_strategy(self, kind: Optional[str]) -> bool:
        if self.strategy is None or kind is None:
            return False
        if self.callback_on == "event":
            return True
        return kind == "candle"

    def _record_error(self, index: int, stage: str, exc: BaseException, *,
                      during_wait: bool = False) -> dict[str, Any]:
        err = {
            "index": index,
            "stage": stage,
            "error": f"{type(exc).__name__}: {exc}",
            "traceback": traceback.format_exc(limit=8),
        }
        if during_wait:
            err["during_wait"] = True
        self.errors.append(err)
        return err

    def _poll_engine(self, index: int) -> Optional[dict[str, Any]]:
        if self.engine is None or not self.auto_poll_engine:
            return None
        try:
            self.engine.step = index
            self.engine.poll_position_exits()
        except Exception as e:
            err = self._record_error(index, "engine", e)
            if self.strict:
                raise
            return err
        return None

    # ---- applying events
    def _apply_event(self, raw_event: Any) -> dict[str, Any]:
        ev = normalize_event(raw_event)
        kind = ev["type"]
        pair = ev["pair"]
        ts = ev.get("ts_ms")
        if ts is not None:
            ts = float(ts)
            self.now_ms = ts
            self._last_ts_ms = ts
            if self._first_ts_ms is None:
                self._first_ts_ms = ts
        book_for_mark: Optional[OrderBook] = None
        if kind == "book":
            book = OrderBook(ev["bids"], ev["asks"], ts_ms=ts)
            self._books[pair] = book
            book_for_mark = book
            self.venue.on_book(pair, book)
        elif kind == "book_delta":
            base = self._books.get(pair)
            if base is None:
                try:
                    base = self.venue.book(pair)
                except Exception:
                    base = None
            if base is None:
                raise ReplayError(f"book_delta for {pair!r} without a prior book snapshot")
            book = apply_book_delta(base, ev, ts_ms=ts)
            self._books[pair] = book
            book_for_mark = book
            self.venue.on_book(pair, book)
        elif kind == "trade":
            self.venue.on_trade(pair, ev["price"], ev["size"], ev.get("side"), ts_ms=ts)
            self._last_price[pair] = float(ev["price"])
            self._marks[pair] = float(ev["price"])
        elif kind == "candle":
            self._candles.setdefault(pair, []).append(ev)
            self._last_price[pair] = float(ev["close"])
            self._marks[pair] = float(ev["close"])

        if book_for_mark is not None:
            mark = _mark_from_book(book_for_mark)
            if mark is not None:
                self._marks[pair] = mark
        self._events_by_type[kind] += 1
        return {"normalized": ev, "type": kind, "pair": pair, "ts_ms": ts}

    # ---- wait_order hook: advance replay events on behalf of the venue/engine
    def _consume_wait_event(self) -> None:
        idx = self.cursor
        raw = self.events[idx]
        self.cursor += 1
        fills_before = len(self.venue.fills)
        try:
            info = self._apply_event(raw)
        except Exception as e:
            err = self._record_error(idx, "event", e, during_wait=True)
            if self.strict:
                raise
            self._wait_consumed.append({"event_index": idx, "ok": False, "error": err["error"]})
            return
        self._poll_engine(idx)
        self._wait_consumed.append({
            "event_index": idx, "ok": True, "type": info["type"], "pair": info["pair"],
            "ts_ms": info["ts_ms"], "fills_added": len(self.venue.fills) - fills_before,
        })

    def _request_cancel_and_settle(self, client_id: str) -> None:
        """Cancel at timeout; allow cancel latency to elapse if the venue needs ticks."""
        view = self.venue.get_order(client_id)
        if view is None or view.state in TERMINAL_STATES:
            return
        try:
            self.venue.cancel_order(client_id=client_id)
        except Exception as e:
            self._record_error(self.cursor, "cancel", e)
            if self.strict:
                raise
            return
        view = self.venue.get_order(client_id)
        if view is None or view.state in TERMINAL_STATES:
            return
        if view.state != OrderState.CANCEL_PENDING:
            return
        # Cancel latency (PaperVenue.cancel_delay_ticks): consume the events that
        # the request needs to become effective.  The order may still fill first.
        consumed = 0
        while self.cursor < len(self.events):
            view = self.venue.get_order(client_id)
            if view is None or view.state in TERMINAL_STATES:
                return
            if view.state != OrderState.CANCEL_PENDING:
                break
            remaining = 0
            get_remaining = getattr(self.venue, "cancel_ticks_remaining", None)
            if callable(get_remaining):
                remaining = int(get_remaining(client_id))
            if remaining <= 0:
                break
            if consumed >= self.max_wait_events:
                break
            self._consume_wait_event()
            consumed += 1
        view = self.venue.get_order(client_id)
        if view is not None and view.state == OrderState.CANCEL_PENDING:
            # Stream exhausted / bounded: nothing else can fill this order.
            finalize = getattr(self.venue, "finalize_pending_cancels", None)
            if callable(finalize):
                finalize()

    def _advance_for_wait(self, client_id: str, timeout_sec: Optional[float]) -> None:
        """``PaperVenue.wait_order`` advance hook: feed events up to simulated timeout.

        Events are consumed while their ``ts_ms`` is ``<= deadline`` (inclusive).
        At expiry the order is cancelled (subject to cancel latency).  If events
        have no timestamps the timeout cannot be measured, so events are consumed
        until the order is terminal or the stream ends (then it is cancelled if a
        finite timeout was requested).
        """
        view = self.venue.get_order(client_id)
        if view is None or view.state in TERMINAL_STATES:
            return
        try:
            timeout: Optional[float] = None if timeout_sec is None else float(timeout_sec)
        except (TypeError, ValueError):
            timeout = None
        if timeout is not None and not math.isfinite(timeout):
            timeout = None
        if timeout is not None and timeout <= 0:
            self._request_cancel_and_settle(client_id)
            return
        deadline: Optional[float] = None
        if timeout is not None and self.now_ms is not None:
            deadline = float(self.now_ms) + timeout * 1000.0

        guard = 0
        while True:
            view = self.venue.get_order(client_id)
            if view is None or view.state in TERMINAL_STATES:
                return
            if self.cursor >= len(self.events):
                if timeout is not None:
                    self._request_cancel_and_settle(client_id)
                return
            nxt_ts = _peek_event_ts_ms(self.events[self.cursor])
            if deadline is not None and nxt_ts is not None and nxt_ts > deadline:
                self._request_cancel_and_settle(client_id)
                return
            self._consume_wait_event()
            guard += 1
            if guard >= self.max_wait_events:
                if timeout is not None:
                    self._request_cancel_and_settle(client_id)
                return

    # ---- summary
    def summary(self) -> dict[str, Any]:
        """Return the replay summary (safe to call before/after ``run``; no side effects)."""
        venue = self.venue
        fills = list(getattr(venue, "fills", []) or [])
        orders = list(getattr(venue, "orders", {}).values())
        state_counts = Counter(v.state.value for v in orders)
        mtm = venue.mark_to_market(self._marks)
        fill_log = [f.to_dict() for f in fills]
        steps = list(self.steps) if self.record_steps else []
        return {
            "schema": "ta1.replay.summary.v1",
            "harness": "ta1.replay.ReplayRunner",
            "note": ("Offline historical replay through PaperVenue. Deterministic test "
                     "infrastructure; NOT evidence of profitability or live performance."),
            "events_processed": self.cursor,
            "events_total": len(self.events),
            "events_by_type": dict(self._events_by_type),
            "event_steps": len(self.steps),
            "steps_ok": self._steps_ok,
            "strategy_steps": self._strategy_steps,
            "callback_on": self.callback_on,
            "fills": len(fills),
            "maker_fills": sum(1 for f in fills if f.is_maker),
            "taker_fills": sum(1 for f in fills if not f.is_maker),
            "fill_volume": sum(f.size for f in fills),
            "fill_notional_usd": sum(f.price * f.size for f in fills),
            "fees_paid_usd": mtm["fees_paid_usd"],
            "orders_submitted": len(orders),
            "orders_filled": state_counts.get("FILLED", 0),
            "orders_partial": state_counts.get("PARTIAL", 0),
            "orders_cancelled": state_counts.get("CANCELLED", 0),
            "orders_rejected": state_counts.get("REJECTED", 0),
            "orders_working": state_counts.get("WORKING", 0),
            "orders_cancel_pending": state_counts.get("CANCEL_PENDING", 0),
            "open_orders_at_end": len(venue.open_orders()),
            "held": mtm["held"],
            "marks": dict(self._marks),
            "pnl_usd": mtm["pnl_usd"],
            "equity_usd": mtm["equity_usd"],
            "cash_usd": mtm["cash_usd"],
            "realized_pnl_usd": mtm["realized_pnl_usd"],
            "realized_pnl_net_usd": mtm["realized_pnl_net_usd"],
            "unrealized_pnl_usd": mtm["unrealized_pnl_usd"],
            "mark_to_market": mtm,
            "fills_log": fill_log,
            "orders": [
                {"client_id": v.client_id, "order_id": v.order_id, "state": v.state.value,
                 "filled_qty": v.filled_qty, "avg_fill_price": v.avg_fill_price,
                 "fee_usd": v.fee_usd, "t_fill": v.t_fill,
                 "trigger_status": (v.raw or {}).get("trigger_status")}
                for v in orders
            ],
            "errors": list(self.errors),
            "error_count": len(self.errors),
            "first_ts_ms": self._first_ts_ms,
            "last_ts_ms": self._last_ts_ms,
            "steps": steps,
        }


# --------------------------------------------------------------------------- convenience entry points
def run_replay(
    events: Any = None,
    *,
    strategy: Optional[Callable[[ReplayContext], Any]] = None,
    venue: Optional[PaperVenue] = None,
    cfg: Any = None,
    engine: Any = None,
    callback_on: str = "event",
    auto_poll_engine: bool = False,
    strict: bool = False,
    record_steps: bool = True,
    install_wait_hook: bool = True,
    bind_engine: bool = True,
    initial_books: Optional[Mapping[str, Any]] = None,
    venue_kwargs: Optional[Mapping[str, Any]] = None,
    max_wait_events: int = 100_000,
    summary_path: Optional[Any] = None,
) -> dict[str, Any]:
    """Run a full replay and return the summary dict.

    ``events`` is a JSONL path, a JSON-array file, or an iterable of event
    mappings.  If ``venue`` is None a :class:`PaperVenue` is created from
    ``cfg`` / ``initial_books`` / ``venue_kwargs``.  If ``summary_path`` is
    given the summary is written there as JSON.  See :class:`ReplayRunner` for
    the callback/engine semantics and the module docstring for the event schema.
    """
    runner = ReplayRunner(
        events, strategy=strategy, venue=venue, cfg=cfg, engine=engine,
        callback_on=callback_on, auto_poll_engine=auto_poll_engine, strict=strict,
        record_steps=record_steps, install_wait_hook=install_wait_hook,
        bind_engine=bind_engine, initial_books=initial_books,
        venue_kwargs=venue_kwargs, max_wait_events=max_wait_events,
    )
    summary = runner.run()
    if summary_path is not None:
        save_summary(summary_path, summary)
    return summary
