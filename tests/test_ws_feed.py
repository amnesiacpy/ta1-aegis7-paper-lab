"""Deterministic tests for the public Coinbase WS feed, near-miss shadow, and markouts.

No test in this file opens a network connection: the feed runs against an
in-memory fake websocket + fake clock and ``connect`` is never called.
JSON shapes in the message builders mirror frames observed from the live
public endpoint (``wss://advanced-trade-ws.coinbase.com``) on 2026-12-25 UTC.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import queue
import time
from types import SimpleNamespace
from typing import Any, Optional

import pytest

from ta1.book import OrderBook
from ta1.models import Side
from ta1.nearmiss import (
    DEFAULT_NEAR_MISS_HORIZON_SEC,
    MARKOUT_AUDIT_FIELDS,
    NEAR_MISS_AUDIT_FIELDS,
    MarkoutTracker,
    NearMissShadow,
    NearMissTracker,
    crossing_drift_bps,
    markout_bps,
    normalise_side,
)
from ta1.ws_feed import (
    DEFAULT_CHANNELS,
    MAX_WS_MESSAGE_SIZE,
    WS_URL,
    Candle,
    CandleEvent,
    CoinbaseWSFeed,
    L2Event,
    Level2Update,
    PairBook,
    PublicWSFeed,
    Trade,
    TradesEvent,
    WsMessage,
    WsParseError,
    WSFeed,
    parse_candles_message,
    parse_iso_ms,
    parse_l2_message,
    parse_market_trades_message,
    parse_message,
    parse_subscriptions_message,
)


# ---------------------------------------------------------------------------
# Fake transport / clock / helpers
# ---------------------------------------------------------------------------

class FakeClock:
    """Millisecond clock injected into the feed and its DataQualityController."""

    def __init__(self, now_ms: float = 1_800_000_000_000.0):
        self.now_ms = float(now_ms)

    def __call__(self) -> float:
        return self.now_ms


class SecondsClock:
    def __init__(self, now: float = 0.0):
        self.now = float(now)

    def __call__(self) -> float:
        return self.now


def iso_z(ms: float) -> str:
    """Format epoch ms like the observed Coinbase timestamps (microseconds, Z)."""
    return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class FakeWebSocket:
    """In-memory stand-in for ``websockets.sync.client.ClientConnection``."""

    def __init__(self) -> None:
        self._inbound: "queue.Queue[Any]" = queue.Queue()
        self.sent: list[dict[str, Any]] = []
        self.closed = False

    def send(self, payload: str) -> None:
        assert not self.closed, "send after close"
        self.sent.append(json.loads(payload))

    def push(self, message: Any) -> None:
        if message is None or isinstance(message, str):
            self._inbound.put(message)
        else:
            self._inbound.put(json.dumps(message))

    def recv(self, timeout: Optional[float] = None) -> str:
        try:
            item = self._inbound.get(timeout=timeout)
        except queue.Empty:
            raise TimeoutError("timed out waiting for fake ws message")
        if item is None or self.closed:
            raise ConnectionError("fake websocket closed")
        return item

    def close(self) -> None:
        self.closed = True
        self._inbound.put(None)


class FakeTransport:
    """Callable websocket factory. Every call yields a fresh FakeWebSocket."""

    def __init__(self) -> None:
        self.sockets: list[FakeWebSocket] = []
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, url: str, **kwargs: Any) -> FakeWebSocket:
        self.calls.append((url, dict(kwargs)))
        ws = FakeWebSocket()
        self.sockets.append(ws)
        return ws


def wait_until(predicate, timeout: float = 3.0, interval: float = 0.005) -> bool:
    deadline = time.monotonic() + timeout
    while True:
        if predicate():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)


@contextmanager
def running_feed(*, cfg: Any = None, pairs: Optional[list[str]] = None,
                 clock: Optional[FakeClock] = None, transport: Optional[FakeTransport] = None,
                 **kwargs: Any):
    """Start a feed on a fake transport/clock, wait for its subscriptions, stop it."""
    clock = clock or FakeClock()
    transport = transport or FakeTransport()
    kwargs.setdefault("recv_timeout_sec", 0.02)
    kwargs.setdefault("reconnect_backoff_sec", 0.0)
    kwargs.setdefault("reconnect_backoff_max_sec", 0.0)
    if cfg is not None:
        feed = CoinbaseWSFeed(cfg, pairs=pairs, connect_factory=transport, clock_ms=clock, **kwargs)
    else:
        feed = CoinbaseWSFeed(pairs=pairs or ["BTC-USD"], connect_factory=transport,
                              clock_ms=clock, **kwargs)
    feed.start()
    try:
        assert wait_until(lambda: bool(transport.sockets)
                          and len(transport.sockets[0].sent) == len(feed.channels)), \
            "feed did not connect/subscribe in time"
        assert wait_until(lambda: feed.state == "live"), f"feed state is {feed.state}"
        yield feed, transport, clock
    finally:
        assert feed.stop(timeout=3.0), "feed thread did not stop"


# ---- observed-shape message builders --------------------------------------

def _l2_updates(changes, ts_ms: float) -> list[dict[str, Any]]:
    return [
        {"side": side, "price_level": str(float(price)),
         "new_quantity": str(float(size)), "event_time": iso_z(ts_ms)}
        for side, price, size in changes
    ]


def l2_snapshot(seq: int, bids, asks, ts_ms: float, pair: str = "BTC-USD") -> dict[str, Any]:
    changes = [("bid", p, s) for p, s in bids] + [("offer", p, s) for p, s in asks]
    return {
        "channel": "l2_data", "sequence_num": seq, "timestamp": iso_z(ts_ms),
        "events": [{"type": "snapshot", "product_id": pair,
                    "updates": _l2_updates(changes, ts_ms)}],
    }


def l2_update(seq: int, changes, ts_ms: float, pair: str = "BTC-USD") -> dict[str, Any]:
    return {
        "channel": "l2_data", "sequence_num": seq, "timestamp": iso_z(ts_ms),
        "events": [{"type": "update", "product_id": pair,
                    "updates": _l2_updates(changes, ts_ms)}],
    }


def trade_row(trade_id: str, price: float, size: float, ts_ms: float,
              side: str = "BUY", pair: str = "BTC-USD") -> dict[str, Any]:
    return {"product_id": pair, "trade_id": str(trade_id), "price": str(price),
            "size": str(size), "time": iso_z(ts_ms), "side": side}


def market_trades_message(seq: int, rows: list[dict[str, Any]], ts_ms: float,
                          *, kind: str = "update") -> dict[str, Any]:
    return {"channel": "market_trades", "sequence_num": seq, "timestamp": iso_z(ts_ms),
            "events": [{"type": kind, "trades": rows}]}


def candle_row(start_ms: float, o: float, h: float, low: float, c: float, v: float,
               pair: str = "BTC-USD") -> dict[str, Any]:
    return {"start": str(int(round(start_ms / 1000.0))), "high": str(h), "low": str(low),
            "open": str(o), "close": str(c), "volume": str(v), "product_id": pair}


def candles_message(seq: int, rows: list[dict[str, Any]], ts_ms: float,
                    *, kind: str = "snapshot") -> dict[str, Any]:
    return {"channel": "candles", "sequence_num": seq, "timestamp": iso_z(ts_ms),
            "events": [{"type": kind, "candles": rows}]}


def subscriptions_message(seq: int, mapping: dict[str, list[str]], ts_ms: float) -> dict[str, Any]:
    return {"channel": "subscriptions", "sequence_num": seq, "timestamp": iso_z(ts_ms),
            "events": [{"subscriptions": mapping}]}


def push_snapshot(feed: CoinbaseWSFeed, ws: FakeWebSocket, clock: FakeClock,
                  pair: str, seq: int, bids, asks) -> float:
    """Push an l2 snapshot at the current fake time and wait until it is applied."""
    ts = clock.now_ms
    ws.push(l2_snapshot(seq, bids, asks, ts, pair))
    assert wait_until(lambda: feed.last_event_ts_ms(pair) == ts), \
        f"snapshot for {pair} not applied; errors={feed.errors}"
    return ts


def push_update(feed: CoinbaseWSFeed, ws: FakeWebSocket, clock: FakeClock,
                pair: str, seq: int, changes) -> float:
    ts = clock.now_ms
    ws.push(l2_update(seq, changes, ts, pair))
    assert wait_until(lambda: feed.last_event_ts_ms(pair) == ts), \
        f"update for {pair} not applied; errors={feed.errors}"
    return ts


def warmup_pair(feed: CoinbaseWSFeed, ws: FakeWebSocket, clock: FakeClock,
                pair: str, *, t0_ms: float, seq: int, bid: float, ask: float,
                filler: bool = True, steps: int = 7, step_ms: float = 5000.0) -> int:
    """Drive one pair through ``book_warmup_sec`` (default 30 s) of live updates.

    A snapshot for ``pair`` must already have been applied at ``t0_ms``.
    Filler ``market_trades`` messages advance the *global* sequence between
    level2 updates, proving DQ's gap check only sees the local per-pair seq.
    Returns the next unused raw global sequence number.
    """
    for i in range(1, steps + 1):
        clock.now_ms = t0_ms + i * step_ms
        if filler:
            ws.push(market_trades_message(
                seq, [trade_row(f"filler-{seq}", bid, 0.01, clock.now_ms, "BUY", pair)],
                clock.now_ms))
            seq += 1
        ws.push(l2_update(seq, [("bid", bid, 5.0), ("offer", ask, 4.0)], clock.now_ms, pair))
        seq += 1
        assert wait_until(lambda: feed.last_event_ts_ms(pair) == clock.now_ms), \
            f"warmup update {i} for {pair} not applied; errors={feed.errors}"
    assert feed.wait_ready(pair, 2.0), \
        f"{pair} not ready after warmup: {feed.data_quality.pairs[pair].last_reason}"
    return seq


# ===========================================================================
# 1. Pure parser tests (observed JSON shapes)
# ===========================================================================

def test_parse_observed_l2_snapshot_and_update_shapes():
    snap = {
        "channel": "l2_data",
        "sequence_num": 0,
        "timestamp": "2026-12-25T03:00:43.849113116Z",
        "events": [{
            "type": "snapshot",
            "product_id": "BTC-USD",
            "updates": [
                {"side": "bid", "event_time": "2026-12-25T03:00:43.799674Z",
                 "price_level": "49226.73", "new_quantity": "0.00020817"},
                {"side": "offer", "event_time": "2026-12-25T03:00:43.799674Z",
                 "price_level": "49227.44", "new_quantity": "1.25"},
            ],
        }],
    }
    msg = parse_message(json.dumps(snap))
    assert isinstance(msg, WsMessage)
    assert msg.channel == "l2_data"
    assert msg.sequence_num == 0
    assert msg.timestamp_ms == pytest.approx(1798167643849.113, abs=0.01)
    assert len(msg.events) == 1
    ev = msg.events[0]
    assert isinstance(ev, L2Event)
    assert ev.type == "snapshot" and ev.product_id == "BTC-USD"
    assert ev.event_time_ms == pytest.approx(1798167643799.674, abs=0.01)
    assert ev.updates[0].side == "bid"
    assert ev.updates[0].price == 49226.73
    assert ev.updates[0].size == pytest.approx(0.00020817)
    assert ev.updates[0].event_time_ms == pytest.approx(1798167643799.674, abs=0.01)
    assert ev.updates[1].side == "offer" and ev.updates[1].price == 49227.44

    upd = {
        "channel": "l2_data",
        "sequence_num": 6,
        "timestamp": "2026-12-25T03:00:43.884586719Z",
        "events": [{
            "type": "update",
            "product_id": "BTC-USD",
            "updates": [
                {"side": "bid", "event_time": "2026-12-25T03:00:43.834906Z",
                 "price_level": "49227.43", "new_quantity": "0.08292695"},
                {"side": "bid", "event_time": "2026-12-25T03:00:43.834906Z",
                 "price_level": "49209.70", "new_quantity": "0"},
            ],
        }],
    }
    events = parse_l2_message(upd)
    assert len(events) == 1 and events[0].type == "update"
    assert events[0].updates[0].price == 49227.43
    assert events[0].updates[0].size == pytest.approx(0.08292695)
    # zero new_quantity is preserved as 0.0 (the book interprets it as a delete)
    assert events[0].updates[1].size == 0.0
    # Channel-specific helper also accepts an already-decoded dict.
    assert parse_l2_message(upd)[0].product_id == "BTC-USD"


def test_parse_observed_trades_candles_subscriptions_shapes():
    mt = {
        "channel": "market_trades",
        "sequence_num": 2,
        "timestamp": "2026-12-25T03:00:43.870358074Z",
        "events": [{
            "type": "snapshot",
            "trades": [
                {"product_id": "BTC-USD", "trade_id": "1201059818", "price": "49227.44",
                 "size": "0.0000067", "time": "2026-12-25T03:00:43.646859Z", "side": "SELL"},
                {"product_id": "BTC-USD", "trade_id": "1201059817", "price": "49225.6",
                 "size": "0.00000813", "time": "2026-12-25T03:00:43.58042Z", "side": "BUY"},
            ],
        }],
    }
    tevs = parse_market_trades_message(mt)
    assert len(tevs) == 1 and isinstance(tevs[0], TradesEvent)
    assert tevs[0].type == "snapshot"
    t = tevs[0].trades[0]
    assert isinstance(t, Trade)
    assert t.product_id == "BTC-USD" and t.trade_id == "1201059818"
    assert t.price == 49227.44 and t.size == pytest.approx(0.0000067)
    assert t.side == "SELL"
    assert t.time_ms == pytest.approx(1798167643646.859, abs=0.01)
    assert tevs[0].trades[1].side == "BUY"

    cd = {
        "channel": "candles",
        "sequence_num": 4,
        "timestamp": "2026-12-25T03:00:43.8705885Z",
        "events": [{
            "type": "snapshot",
            "candles": [{
                "start": "1798105200", "high": "48303.22", "low": "48130.85",
                "open": "48178.97", "close": "48166.61", "volume": "57.18226803",
                "product_id": "BTC-USD",
            }],
        }],
    }
    cevs = parse_candles_message(cd)
    assert len(cevs) == 1 and isinstance(cevs[0], CandleEvent)
    c = cevs[0].candles[0]
    assert isinstance(c, Candle)
    assert c.product_id == "BTC-USD"
    assert c.start_ms == 1798105200000.0
    assert c.start_sec == 1798105200.0
    assert (c.open, c.high, c.low, c.close) == (48178.97, 48303.22, 48130.85, 48166.61)
    assert c.volume == pytest.approx(57.18226803)

    sub = {
        "channel": "subscriptions",
        "sequence_num": 5,
        "timestamp": "2026-12-25T03:00:43.870629749Z",
        "events": [{"subscriptions": {
            "candles": ["BTC-USD"], "level2": ["BTC-USD"], "market_trades": ["BTC-USD"],
        }}],
    }
    sevs = parse_subscriptions_message(sub)
    assert len(sevs) == 1
    assert sevs[0].subscriptions["level2"] == ["BTC-USD"]
    assert parse_message(sub).events[0].subscriptions["candles"] == ["BTC-USD"]

    # A decoded dict and raw JSON bytes both work for the generic parser.
    assert parse_message(json.dumps(mt).encode("utf-8")).channel == "market_trades"
    assert parse_message({"channel": "ticker", "sequence_num": 7,
                          "events": [{"type": "snapshot", "price": "1"}]}).events == [
        {"type": "snapshot", "price": "1"}]


def test_parse_timestamp_variants_and_malformed_messages():
    # Nanosecond Z string (observed), microsecond Z string, plain seconds, epoch seconds str.
    assert parse_iso_ms("2026-12-25T03:00:43.849113116Z") == pytest.approx(1798167643849.113, abs=0.01)
    assert parse_iso_ms("2026-12-25T03:00:43.799674Z") == pytest.approx(1798167643799.674, abs=0.001)
    assert parse_iso_ms("2026-12-25T03:00:43Z") == pytest.approx(1798167643000.0)
    assert parse_iso_ms("1798105200") == 1798105200000.0
    assert parse_iso_ms(1798105200) == 1798105200000.0
    assert parse_iso_ms(None) is None
    assert parse_iso_ms("") is None
    with pytest.raises(WsParseError):
        parse_iso_ms("not-a-timestamp")

    with pytest.raises(WsParseError):
        parse_message("{not json")
    with pytest.raises(WsParseError):
        parse_message({"events": [], "sequence_num": 0})  # missing channel
    with pytest.raises(WsParseError):
        parse_l2_message({"events": [{"type": "snapshot", "product_id": "BTC-USD",
                                      "updates": [{"side": "middle", "price_level": "1",
                                                   "new_quantity": "1"}]}]})
    with pytest.raises(WsParseError):
        parse_l2_message({"events": [{"type": "snapshot", "product_id": "BTC-USD",
                                      "updates": [{"side": "bid", "price_level": "-1",
                                                   "new_quantity": "1"}]}]})
    with pytest.raises(WsParseError):
        parse_market_trades_message({"events": [{"type": "update", "trades": [
            {"product_id": "BTC-USD", "trade_id": "1", "price": "100",
             "size": "1", "time": "2026-12-25T03:00:43Z", "side": "SIDEWAYS"}]}]})
    with pytest.raises(WsParseError):
        parse_message({"channel": "l2_data", "sequence_num": "abc", "events": []})


# ===========================================================================
# 2. Full-depth book + OrderBook view
# ===========================================================================

def test_pair_book_snapshot_updates_deletes_and_new_levels():
    book = PairBook("BTC-USD")
    book.apply_snapshot([
        Level2Update("bid", 100.0, 2.0), Level2Update("bid", 99.9, 3.0),
        Level2Update("bid", 99.0, 4.0), Level2Update("bid", 90.0, 50.0),
        Level2Update("offer", 100.1, 1.5), Level2Update("offer", 100.2, 2.5),
        Level2Update("offer", 101.0, 5.0), Level2Update("offer", 110.0, 50.0),
    ], ts_ms=1_000.0)
    assert book.best_bid == 100.0 and book.best_ask == 100.1
    assert book.best_bid_size == 2.0 and book.best_ask_size == 1.5
    assert book.mid() == pytest.approx(100.05)
    assert book.is_valid()

    # Delete the best bid and best ask, update an existing level, insert new
    # levels on both sides; all in one level2 event batch.
    book.apply_updates([
        Level2Update("bid", 100.0, 0.0),      # delete best bid
        Level2Update("bid", 99.95, 1.0),      # new best bid
        Level2Update("bid", 99.9, 0.0),       # delete
        Level2Update("offer", 100.1, 0.0),    # delete best ask
        Level2Update("offer", 100.15, 0.5),   # new best ask
        Level2Update("offer", 100.2, 3.5),    # size update (2.5 -> 3.5)
    ], ts_ms=2_000.0)
    assert book.bids == {99.95: 1.0, 99.0: 4.0, 90.0: 50.0}
    assert book.asks == {100.15: 0.5, 100.2: 3.5, 101.0: 5.0, 110.0: 50.0}
    assert book.best_bid == 99.95 and book.best_ask == 100.15
    assert book.best_bid_size == 1.0 and book.best_ask_size == 0.5
    assert book.mid() == pytest.approx(100.05)
    assert book.ts_ms == 2_000.0
    assert book.is_valid()

    # Delete the best bid again: the cached touch must be recomputed.
    book.apply_updates([Level2Update("bid", 99.95, 0.0)], ts_ms=3_000.0)
    assert book.best_bid == 99.0 and book.best_bid_size == 4.0
    assert book.best_ask == 100.15

    view = book.to_orderbook(max_bps=500.0)
    assert isinstance(view, OrderBook)
    assert view.best_bid == 99.0 and view.best_ask == 100.15
    # 25 bps depth: bid floor 99.0*(1-0.0025)=98.7525 -> 99.0 included, 90.0 not;
    # ask ceil 100.15*1.0025=100.400375 -> 100.15 and 100.2 included, 101.0 not.
    expected = 99.0 * 4.0 + 100.15 * 0.5 + 100.2 * 3.5
    assert view.depth_usd(25) == pytest.approx(expected)
    full = book.to_orderbook(max_bps=0)
    assert view.depth_usd(25) == pytest.approx(full.depth_usd(25))


def test_pair_book_band_filter_preserves_depth_25_and_full_book():
    book = PairBook.from_snapshot("BTC-USD", [
        ("bid", 100.0, 2.0), ("bid", 99.0, 4.0), ("bid", 90.0, 50.0),
        ("offer", 100.1, 1.5), ("offer", 101.0, 5.0), ("offer", 110.0, 50.0),
    ], ts_ms=1_000.0)
    view = book.to_orderbook()  # default 500 bps band
    assert [p for p, _ in view.bids] == [100.0, 99.0]
    assert [p for p, _ in view.asks] == [100.1, 101.0]
    assert 90.0 not in dict(view.bids) and 110.0 not in dict(view.asks)
    full = book.to_orderbook(max_bps=0)
    assert len(full.bids) == 3 and len(full.asks) == 3
    assert 90.0 in dict(full.bids) and 110.0 in dict(full.asks)

    # The 500 bps view contains every level that Book.depth_usd(25) can count.
    expected = 100.0 * 2.0 + 100.1 * 1.5  # only 100.0 bid and 100.1 ask are inside 25 bps
    assert view.depth_usd(25) == pytest.approx(expected)
    assert view.depth_usd(25) == pytest.approx(full.depth_usd(25))
    # depth_usd sums both sides: specifically check it is not one side only.
    assert view.depth_usd(25) == pytest.approx(200.0 + 150.15)

    # max_levels caps each side after band filtering (documented caveat: too
    # small a cap would understate 25 bps depth; here one level per side).
    top = book.to_orderbook(max_bps=500.0, max_levels=1)
    assert top.bids == [(100.0, 2.0)] and top.asks == [(100.1, 1.5)]

    # Raw dict-style updates (price_level/new_quantity strings) work too.
    raw_book = PairBook("ETH-USD")
    raw_book.apply_snapshot([
        {"side": "bid", "price_level": "2000.0", "new_quantity": "1.5"},
        {"side": "offer", "price_level": "2001.0", "new_quantity": "2.0"},
    ])
    raw_book.apply_updates([
        {"side": "offer", "price_level": "2001.0", "new_quantity": "0"},
        {"side": "offer", "price_level": "2000.5", "new_quantity": "3.0"},
    ], ts_ms=5_000.0)
    assert raw_book.best_bid == 2000.0 and raw_book.best_ask == 2000.5
    assert raw_book.ts_ms == 5_000.0


# ===========================================================================
# 3. Feed integration: public subscribe contract
# ===========================================================================

def test_feed_subscribes_public_endpoint_channels_and_max_size(cfg):
    with running_feed(cfg=cfg) as (feed, transport, clock):
        assert feed.pairs == tuple(cfg.universe)
        assert len(transport.calls) == 1
        url, kwargs = transport.calls[0]
        assert url == WS_URL == "wss://advanced-trade-ws.coinbase.com"
        assert kwargs["max_size"] == 64_000_000 == MAX_WS_MESSAGE_SIZE
        ws = transport.sockets[0]
        assert len(ws.sent) == 3
        assert [m["channel"] for m in ws.sent] == list(DEFAULT_CHANNELS) == [
            "level2", "market_trades", "candles"]
        for payload in ws.sent:
            assert payload["type"] == "subscribe"
            assert payload["product_ids"] == list(cfg.universe)
            # Public feed: only the subscription fields, no credentials/token.
            assert set(payload) == {"type", "product_ids", "channel"}

        # Subscription confirmations consume global sequence numbers and are
        # reflected in feed status.
        channels = {"level2": list(cfg.universe), "market_trades": list(cfg.universe),
                    "candles": list(cfg.universe)}
        ws.push(subscriptions_message(0, channels, clock.now_ms))
        assert wait_until(lambda: feed.status.subscriptions.get("candles") == tuple(cfg.universe))
        status = feed.status
        assert status["state"] == "live" and status.connected
        assert status.subscription_messages == 1
        assert status.raw_last_seq == 0
        # Public feed never needs credentials in the URL either.
        assert "key" not in url.lower() and "token" not in url.lower()
        assert PublicWSFeed is CoinbaseWSFeed and WSFeed is CoinbaseWSFeed


# ===========================================================================
# 4. Feed integration: snapshot -> updates book correctness
# ===========================================================================

def test_feed_timestamp_checks_enabled_when_clocks_synced_detects_divergence():
    # Fake clock and event timestamps agree -> F-13 check is active in auto mode.
    with running_feed(pairs=["BTC-USD"], book_warmup_sec=0.0) as (feed, transport, clock):
        ws = transport.sockets[0]
        t0 = clock.now_ms
        ws.push(l2_snapshot(0, [(100.0, 1.0)], [(100.1, 1.0)], t0))
        assert wait_until(lambda: feed.last_event_ts_ms("BTC-USD") == t0)
        assert feed.status.timestamp_checks_enabled is True
        assert feed.status.event_clock_offset_ms == pytest.approx(0.0)

        # First update seeds/uses the rolling baseline: warmup is 0 here, so ready.
        clock.now_ms = t0 + 1000.0
        ws.push(l2_update(1, [("bid", 100.0, 2.0)], clock.now_ms))
        assert wait_until(lambda: feed.is_ready("BTC-USD")), feed.dq.pairs["BTC-USD"].last_reason
        q = feed.dq.pairs["BTC-USD"]
        assert q.last_reason == "ok" and q.last_seq == 2

        # A venue timestamp 5 s older than receive time is a real F-13 divergence.
        clock.now_ms = t0 + 2000.0
        ws.push(l2_update(2, [("bid", 100.0, 3.0)], clock.now_ms - 5000.0))
        assert wait_until(lambda: feed.last_event_ts_ms("BTC-USD") == clock.now_ms - 5000.0
                          and q.last_reason == "timestamp divergence")
        assert q.quality_ok is False and q.awaiting_snapshot is False
        assert feed.status.state == "live" and feed.status.gaps == 0
        assert not feed.is_ready("BTC-USD") and not feed.wait_ready("BTC-USD", 0.05)

        # Back to a normal timestamp: the next contiguous valid update recovers.
        clock.now_ms = t0 + 3000.0
        ws.push(l2_update(3, [("bid", 100.0, 4.0)], clock.now_ms))
        assert wait_until(lambda: feed.last_event_ts_ms("BTC-USD") == clock.now_ms
                          and feed.is_ready("BTC-USD"))
        assert q.last_reason == "ok" and q.last_seq == 4
        assert feed.status.gaps == 0


def test_feed_timestamp_checks_auto_disabled_for_skewed_host_clock():
    # Simulate the live-probe host: local clock is 25 s behind venue timestamps.
    skew_ms = 25_000.0
    with running_feed(pairs=["BTC-USD"], book_warmup_sec=0.0) as (feed, transport, clock):
        ws = transport.sockets[0]
        t0 = clock.now_ms
        ws.push(l2_snapshot(0, [(100.0, 1.0)], [(100.1, 1.0)], t0 + skew_ms))
        assert wait_until(lambda: feed.last_event_ts_ms("BTC-USD") == t0 + skew_ms)
        # Auto mode sees an offset far beyond 500 ms and turns the F-13 clock
        # check off; the book/sequence/warmup checks still run.
        assert feed.status.timestamp_checks_enabled is False
        assert feed.status.event_clock_offset_ms == pytest.approx(-skew_ms)
        assert feed.status.gaps == 0 and feed.status.parse_errors == 0

        clock.now_ms = t0 + 1000.0
        ws.push(l2_update(1, [("bid", 100.0, 2.0)], clock.now_ms + skew_ms))
        assert wait_until(lambda: feed.is_ready("BTC-USD")), \
            f"{feed.dq.pairs['BTC-USD'].last_reason}; {feed.errors}"
        q = feed.dq.pairs["BTC-USD"]
        assert q.last_reason == "ok" and q.last_seq == 2
        assert feed.status.timestamp_checks_enabled is False

        # A wildly skewed event timestamp no longer knocks quality out.
        clock.now_ms = t0 + 2000.0
        ws.push(l2_update(2, [("bid", 100.0, 3.0)], clock.now_ms - 5000.0))
        assert wait_until(lambda: feed.last_event_ts_ms("BTC-USD") == clock.now_ms - 5000.0)
        assert feed.is_ready("BTC-USD")
        assert q.last_reason == "ok" and q.quality_ok is True
        assert feed.status.gaps == 0 and feed.status.state == "live"


def test_feed_listener_timestamps_use_local_clock_under_exchange_skew():
    # Engine cancel/fill timestamps use the local clock.  Feed listeners must
    # receive local receive time too, or horizons break when the venue clock
    # is ahead (the live host was ~25 s behind Coinbase).
    skew_ms = 25_000.0
    shadow = NearMissShadow()
    markout = MarkoutTracker()
    seen_ts: list[float] = []

    def capture(pair, book, ts, dq_ok):
        seen_ts.append(float(ts))

    with running_feed(pairs=["BTC-USD"], book_warmup_sec=0.0,
                      book_listeners=[capture, shadow.on_book, markout.on_book]) as (
            feed, transport, clock):
        ws = transport.sockets[0]
        t0 = clock.now_ms
        # Exchange event timestamps are 25 s ahead of the local/engine clock.
        ws.push(l2_snapshot(0, [(100.0, 2.0)], [(100.1, 1.5)], t0 + skew_ms))
        assert wait_until(lambda: len(seen_ts) >= 1)
        assert seen_ts[0] == pytest.approx(t0 / 1000.0)            # local receive time
        assert feed.last_event_ts_ms("BTC-USD") == t0 + skew_ms    # exchange time preserved
        assert feed.snapshot("BTC-USD").ts_ms == pytest.approx(t0)  # book view is local too
        assert feed.status.timestamp_checks_enabled is False

        # Cancel registered on the engine's local clock: t0 seconds.
        cancel_ts = t0 / 1000.0
        shadow.register("skew-nm", "BTC-USD", "BUY", 99.9, cancel_ts=cancel_ts)
        clock.now_ms = t0 + 1000.0
        ws.push(l2_update(1, [
            ("bid", 100.0, 0), ("bid", 99.8, 1.0),
            ("offer", 100.1, 0), ("offer", 99.9, 1.0),
        ], clock.now_ms + skew_ms))
        assert wait_until(lambda: shadow.get("skew-nm").near_miss is True), \
            f"near-miss not recorded; errors={feed.errors}"
        order = shadow.get("skew-nm")
        # Local receive time is ~t0+1 s -> time from cancel ~1 s (not ~26 s).
        assert order.near_miss_event_ts == pytest.approx((t0 + 1000.0) / 1000.0)
        assert order.time_to_near_miss_sec == pytest.approx(1.0)
        assert order.near_miss_drift_bps == pytest.approx(0.0)
        assert feed.is_ready("BTC-USD")

        # Fill recorded on the local clock at t0+2 s; +5 s book at t0+7 s local.
        clock.now_ms = t0 + 2000.0
        ws.push(l2_update(2, [
            ("bid", 99.8, 0), ("bid", 99.7, 1.0),
            ("offer", 99.9, 0), ("offer", 99.8, 1.0),
        ], clock.now_ms + skew_ms))
        assert wait_until(lambda: feed.last_event_ts_ms("BTC-USD") == clock.now_ms + skew_ms)
        fill_ts = clock.now_ms / 1000.0
        assert feed.mid("BTC-USD") == pytest.approx(99.75)
        markout.on_fill("skew-fill", "BTC-USD", "BUY", 99.75,
                        mid=feed.mid("BTC-USD"), ts=fill_ts)

        clock.now_ms = t0 + 7000.0
        ws.push(l2_update(3, [
            ("bid", 99.7, 0), ("bid", 99.9, 1.0),
            ("offer", 99.8, 0), ("offer", 100.0, 1.0),
        ], clock.now_ms + skew_ms))
        assert wait_until(lambda: markout.get("skew-fill").markout_5s_bps is not None), \
            f"5 s markout not recorded; errors={feed.errors}"
        rec = markout.get("skew-fill")
        assert rec.markout_5s_bps == pytest.approx((99.95 - 99.75) / 99.75 * 10000.0)
        # Struck at local receive time t0+7 s, not exchange time t0+32 s.
        assert rec.markout_5s_ts == pytest.approx((t0 + 7000.0) / 1000.0)
        assert rec.markout_30s_bps is None
        assert feed.status.timestamp_checks_enabled is False


def test_feed_trade_timestamps_shift_to_local_clock_under_exchange_skew():
    # Policy/features compare trade ts_ms with local time.time()*1000.  Raw
    # Coinbase trade times are ~25 s ahead on this host; the feed shifts them
    # by the message's venue->local offset while preserving exchange_ts_ms.
    skew_ms = 25_000.0
    with running_feed(pairs=["BTC-USD"], book_warmup_sec=0.0) as (feed, transport, clock):
        ws = transport.sockets[0]
        t0 = clock.now_ms
        ws.push(l2_snapshot(0, [(100.0, 1.0)], [(100.1, 1.0)], t0 + skew_ms))
        assert wait_until(lambda: feed.last_event_ts_ms("BTC-USD") == t0 + skew_ms)
        ws.push(market_trades_message(1, [
            trade_row("old-sell", 100.0, 0.4, t0 + skew_ms - 2000.0, "SELL"),
            trade_row("new-buy", 100.1, 0.2, t0 + skew_ms - 1000.0, "BUY"),
        ], t0 + skew_ms, kind="snapshot"))
        assert wait_until(lambda: len(feed.trades("BTC-USD")) == 2)
        trades = feed.trades("BTC-USD")
        assert [t["trade_id"] for t in trades] == ["old-sell", "new-buy"]
        assert [t["ts_ms"] for t in trades] == [pytest.approx(t0 - 2000.0),
                                                 pytest.approx(t0 - 1000.0)]
        assert [t["time_ms"] for t in trades] == [pytest.approx(t0 - 2000.0),
                                                   pytest.approx(t0 - 1000.0)]
        # Raw venue timestamps are retained for diagnostics.
        assert [t["exchange_ts_ms"] for t in trades] == [
            pytest.approx(t0 + skew_ms - 2000.0), pytest.approx(t0 + skew_ms - 1000.0)]
        assert all(t["ts_ms"] <= t0 for t in trades)   # none appear "in the future"

        from ta1.features import trade_flow_imbalance, trade_intensity
        # SELL 0.4, BUY 0.2 -> net -0.2 / 0.6
        assert trade_flow_imbalance(trades, now_ms=t0, window_ms=60_000) == pytest.approx(-0.2 / 0.6)
        assert trade_intensity(trades, now_ms=t0, window_ms=60_000) == 2
        # A 1.5 s window only includes the newer (1 s old) trade -> +0.2 / 0.2 = 1.0.
        assert trade_flow_imbalance(trades, now_ms=t0, window_ms=1500) == pytest.approx(1.0)


def test_feed_applies_snapshot_and_updates_to_book_view_and_depth():
    with running_feed(pairs=["BTC-USD"]) as (feed, transport, clock):
        ws = transport.sockets[0]
        t0 = clock.now_ms
        # Arbitrary raw-seq baseline (the live feed starts at 0; a lost ack can
        # make the first observed number larger). No false gap should fire.
        base = 40
        ws.push(l2_snapshot(base, [(100.0, 2.0), (99.9, 3.0), (99.0, 4.0), (90.0, 50.0)],
                            [(100.1, 1.5), (100.2, 2.5), (101.0, 5.0), (110.0, 50.0)], t0))
        assert wait_until(lambda: feed.snapshot("BTC-USD") is not None)
        assert feed.status.raw_last_seq == base
        assert feed.status.gaps == 0
        assert feed.best_bid_ask("BTC-USD") == (100.0, 100.1)
        assert feed.mid("BTC-USD") == pytest.approx(100.05)

        clock.now_ms += 100.0
        t1 = push_update(feed, ws, clock, "BTC-USD", base + 1, [
            ("bid", 100.0, 0), ("bid", 99.95, 1.0), ("bid", 99.9, 0),
            ("offer", 100.1, 0), ("offer", 100.15, 0.5),
        ])
        assert feed.best_bid_ask("BTC-USD") == (99.95, 100.15)

        full = feed.full_book("BTC-USD")
        assert full is not None
        assert full.bids == {99.95: 1.0, 99.0: 4.0, 90.0: 50.0}
        assert full.asks == {100.15: 0.5, 100.2: 2.5, 101.0: 5.0, 110.0: 50.0}

        view = feed.snapshot("BTC-USD")
        assert view is not None
        assert view.best_bid == 99.95 and view.best_ask == 100.15
        assert view.best_bid_size == 1.0 and view.best_ask_size == 0.5
        assert view.ts_ms == t1
        assert feed.last_event_ts_ms("BTC-USD") == t1
        expected_depth = 99.95 * 1.0 + 100.15 * 0.5 + 100.2 * 2.5
        assert view.depth_usd(25) == pytest.approx(expected_depth)
        assert view.depth_usd(25) == pytest.approx(full.to_orderbook(max_bps=0).depth_usd(25))
        # 500 bps band: 90.0 and 110.0 are far outside; near levels are present.
        assert 90.0 not in dict(view.bids) and 110.0 not in dict(view.asks)
        assert [p for p, _ in view.bids] == [99.95, 99.0]
        assert [p for p, _ in view.asks] == [100.15, 100.2, 101.0]
        wide = feed.snapshot("BTC-USD", max_bps=0)
        assert 90.0 in dict(wide.bids) and 110.0 in dict(wide.asks)
        # `book` / `orderbook` are aliases.
        assert feed.book("BTC-USD").best_bid == 99.95
        assert feed.orderbook("BTC-USD").best_ask == 100.15

        clock.now_ms += 100.0
        t2 = push_update(feed, ws, clock, "BTC-USD", base + 2, [("bid", 99.95, 0)])
        # Deleting the best bid recomputes the cached touch; stale view is replaced.
        assert feed.best_bid_ask("BTC-USD") == (99.0, 100.15)
        assert feed.snapshot("BTC-USD").best_bid == 99.0
        assert feed.last_event_ts_ms("BTC-USD") == t2
        status = feed.status
        assert status.snapshots == 1 and status.updates == 2
        assert status.l2_messages == 3
        assert status.raw_last_seq == base + 2
        assert status.gaps == 0 and status.parse_errors == 0
        assert feed.errors == []


# ===========================================================================
# 5. Feed integration: top-N trades and candles
# ===========================================================================

def test_feed_tracks_latest_top_n_trades_and_candles():
    with running_feed(pairs=["BTC-USD"], max_trades=3, max_candles=2) as (feed, transport, clock):
        ws = transport.sockets[0]
        t0 = clock.now_ms
        ws.push(l2_snapshot(0, [(100.0, 1.0)], [(100.1, 1.0)], t0))
        assert wait_until(lambda: feed.snapshot("BTC-USD") is not None)

        # Snapshot trades arrive newest-ish; feed sorts chronologically and
        # keeps the latest max_trades=3 of 4.
        ws.push(market_trades_message(1, [
            trade_row("101", 100.0, 0.5, t0 - 4000, "SELL"),
            trade_row("103", 100.2, 0.3, t0 - 2000, "BUY"),
            trade_row("102", 100.1, 0.4, t0 - 3000, "BUY"),
            trade_row("104", 100.3, 0.6, t0 - 1000, "SELL"),
        ], t0, kind="snapshot"))
        # Snapshot candles: 3 starts -> latest max_candles=2 retained.
        ws.push(candles_message(2, [
            candle_row(t0 - 180_000, 100, 101, 99, 100.5, 10),
            candle_row(t0 - 120_000, 100.5, 102, 100, 101, 12),
            candle_row(t0 - 60_000, 101, 103, 100.5, 102, 14),
        ], t0, kind="snapshot"))
        assert wait_until(lambda: len(feed.trades("BTC-USD")) == 3
                          and len(feed.candles("BTC-USD")) == 2)

        trades = feed.trades("BTC-USD")
        assert [tr["trade_id"] for tr in trades] == ["102", "103", "104"]  # oldest -> newest
        assert trades[0]["ts_ms"] == pytest.approx(t0 - 3000.0)
        assert trades[0]["time_ms"] == trades[0]["ts_ms"]
        assert trades[0]["size"] == pytest.approx(0.4) and trades[0]["qty"] == pytest.approx(0.4)
        assert trades[0]["side"] == "BUY" and trades[2]["side"] == "SELL"
        # The dict shape is consumable by the existing feature helpers.
        from ta1.features import trade_flow_imbalance, trade_intensity
        # net = +0.4 + 0.3 - 0.6 = +0.1 over total 1.3
        assert trade_flow_imbalance(trades, now_ms=t0, window_ms=60_000) == pytest.approx(0.1 / 1.3)
        assert trade_intensity(trades, now_ms=t0, window_ms=60_000) == 3

        candles = feed.candles("BTC-USD")
        assert [c["start_ms"] for c in candles] == [t0 - 120_000.0, t0 - 60_000.0]
        assert [c["close"] for c in candles] == [101.0, 102.0]
        assert candles[0]["start"] == pytest.approx((t0 - 120_000.0) / 1000.0)
        assert candles[0]["open"] == 100.5 and candles[0]["volume"] == 12.0

        # Update: duplicate trade 104 ignored, new 105 appended -> top 3 rolls.
        clock.now_ms += 500.0
        ts = clock.now_ms
        ws.push(market_trades_message(3, [
            trade_row("104", 100.3, 0.6, t0 - 1000, "SELL"),   # duplicate
            trade_row("105", 100.4, 0.7, ts, "BUY"),
        ], ts, kind="update"))
        # Candle update: modify the current (t0-60s) candle and add a new bar.
        ws.push(candles_message(4, [
            candle_row(t0 - 60_000, 101, 104, 100.5, 103, 20),
            candle_row(t0, 102, 103, 101, 102.5, 5),
        ], ts, kind="update"))
        assert wait_until(lambda: feed.trades("BTC-USD")[-1]["trade_id"] == "105"
                          and len(feed.candles("BTC-USD")) == 2
                          and feed.candles("BTC-USD")[-1]["start_ms"] == t0)
        assert [tr["trade_id"] for tr in feed.trades("BTC-USD")] == ["103", "104", "105"]
        candles = feed.candles("BTC-USD")
        assert [c["start_ms"] for c in candles] == [t0 - 60_000.0, t0]
        assert candles[0]["close"] == 103.0 and candles[0]["high"] == 104.0
        assert candles[0]["volume"] == 20.0
        assert candles[1]["close"] == 102.5 and candles[1]["volume"] == 5.0
        status = feed.status
        assert status.trade_messages == 2 and status.candle_messages == 2
        # Returned collections are copies; mutating them does not corrupt state.
        feed.trades("BTC-USD").clear()
        feed.candles("BTC-USD").clear()
        assert len(feed.trades("BTC-USD")) == 3 and len(feed.candles("BTC-USD")) == 2
        assert feed.trades("UNKNOWN-PAIR") == [] and feed.candles("UNKNOWN-PAIR") == []
        assert feed.snapshot("UNKNOWN-PAIR") is None and feed.full_book("UNKNOWN-PAIR") is None


# ===========================================================================
# 6. Feed integration: warmup + local per-pair seq with interleaved channels
# ===========================================================================

def test_feed_waits_for_warmup_and_uses_local_per_pair_seq_not_global():
    with running_feed(pairs=["BTC-USD", "ETH-USD"]) as (feed, transport, clock):
        ws = transport.sockets[0]
        assert all(s["product_ids"] == ["BTC-USD", "ETH-USD"] for s in ws.sent)
        t0 = clock.now_ms
        # Two pairs: snapshots consume global seq 0,1; subscription ack seq 2.
        ws.push(l2_snapshot(0, [(100.0, 1.0), (99.9, 2.0)], [(100.1, 1.0), (100.2, 2.0)], t0, "BTC-USD"))
        ws.push(l2_snapshot(1, [(2000.0, 1.0)], [(2000.5, 1.0)], t0, "ETH-USD"))
        assert wait_until(lambda: feed.snapshot("BTC-USD") is not None
                          and feed.snapshot("ETH-USD") is not None)
        ws.push(subscriptions_message(2, {"level2": ["BTC-USD", "ETH-USD"]}, t0))

        q_btc = feed.dq.pairs["BTC-USD"]
        q_eth = feed.dq.pairs["ETH-USD"]
        # Snapshot arms warmup; not ready yet.
        assert q_btc.awaiting_snapshot is False and q_btc.quality_ok is False
        assert q_btc.warmup_until_ms == pytest.approx(t0 + 30_000.0)
        assert not feed.is_ready("BTC-USD") and not feed.is_ready("ETH-USD")

        seq = 3
        for i in range(1, 8):
            clock.now_ms = t0 + i * 5000.0
            # Other channel interleaved BEFORE each pair's level2 update:
            # raw global seq advances 3 per warmup step, local per-pair seq 1.
            ws.push(market_trades_message(
                seq, [trade_row(f"filler-{i}", 100.0, 0.01, clock.now_ms, "BUY", "BTC-USD")],
                clock.now_ms))
            seq += 1
            ws.push(l2_update(seq, [("bid", 100.0, 5.0), ("offer", 100.1, 4.0)],
                              clock.now_ms, "BTC-USD"))
            seq += 1
            ws.push(l2_update(seq, [("bid", 2000.0, 5.0), ("offer", 2000.5, 4.0)],
                              clock.now_ms, "ETH-USD"))
            seq += 1
            assert wait_until(lambda: feed.last_event_ts_ms("BTC-USD") == clock.now_ms
                              and feed.last_event_ts_ms("ETH-USD") == clock.now_ms), \
                f"warmup step {i} not applied; errors={feed.errors}"
            if i <= 5:  # t0+25s < warmup_until
                assert not feed.is_ready("BTC-USD") and not feed.is_ready("ETH-USD")
                assert q_btc.last_reason == "warming up"
                assert q_eth.last_reason == "warming up"
                assert not feed.wait_ready("BTC-USD", 0.02)

        # At t0+30s the warmup boundary is reached by a valid update: ready.
        assert feed.is_ready("BTC-USD") and feed.is_ready("ETH-USD")
        assert feed.wait_ready(None, 2.0)
        assert feed.status.ready and set(feed.status.ready_pairs) == {"BTC-USD", "ETH-USD"}
        # Raw global last seq = 2 + 21 = 23; local per-pair seq = 8 on both.
        assert feed.status.raw_last_seq == 23
        assert q_btc.last_seq == 8 and q_eth.last_seq == 8
        assert q_btc.last_reason == "ok" and q_eth.last_reason == "ok"
        assert feed.status.gaps == 0 and feed.status.parse_errors == 0
        assert feed.status.updates == 14 and feed.status.snapshots == 2
        assert feed.best_bid_ask("BTC-USD") == (100.0, 100.1)
        assert feed.best_bid_ask("ETH-USD") == (2000.0, 2000.5)


# ===========================================================================
# 7. Feed integration: global gap -> invalidation -> reconnect -> fresh snapshot
# ===========================================================================

def test_feed_global_sequence_gap_forces_reconnect_and_fresh_snapshot_warmup():
    with running_feed(pairs=["BTC-USD"]) as (feed, transport, clock):
        ws = transport.sockets[0]
        t0 = clock.now_ms
        ws.push(l2_snapshot(0, [(100.0, 2.0)], [(100.1, 1.5)], t0))
        assert wait_until(lambda: feed.snapshot("BTC-USD") is not None)
        ws.push(subscriptions_message(1, {"level2": ["BTC-USD"]}, t0))
        next_seq = warmup_pair(feed, ws, clock, "BTC-USD", t0_ms=t0, seq=2,
                               bid=100.0, ask=100.1)
        assert next_seq == 16  # snapshot 0, sub 1, then 7 x (filler + l2 update)
        assert feed.is_ready("BTC-USD")
        q = feed.dq.pairs["BTC-USD"]
        assert q.last_seq == 8          # local per-pair (snapshot 1 + 7 updates)
        assert feed.status.raw_last_seq == 15   # global includes fillers/sub
        assert feed.status.updates == 7 and feed.status.snapshots == 1

        # Global gap: expected raw seq 16, deliver 18 (two missing messages).
        clock.now_ms += 1000.0
        ws.push(l2_update(18, [("bid", 100.0, 9.0)], clock.now_ms))
        assert wait_until(lambda: feed.status.gaps == 1), f"errors={feed.errors}"
        # DQ must be unavailable, awaiting a fresh snapshot; old book gone.
        assert feed.snapshot("BTC-USD") is None
        assert not feed.is_ready("BTC-USD")
        q = feed.dq.pairs["BTC-USD"]
        assert q.awaiting_snapshot is True and q.quality_ok is False
        assert q.last_seq is None and q.warmup_until_ms is None
        assert "sequence gap" in (feed.last_error or "")
        assert len(q.stale_events_ms) >= 1  # a gap is a stale event (3 in 10 min -> halt)
        assert feed.halt_required is False
        # The gap message must not have been applied to any book.
        assert feed.full_book("BTC-USD") is None

        # Reconnect + resubscribe: a second socket with all three subscriptions.
        assert wait_until(lambda: len(transport.sockets) >= 2
                          and len(transport.sockets[1].sent) == 3), f"errors={feed.errors}"
        ws2 = transport.sockets[1]
        assert ws.closed is True
        assert feed.status.reconnects >= 1
        assert feed.status.connection_attempts == 2
        assert feed.status.gaps == 1
        # New connection resets the raw global sequence; a fresh snapshot begins
        # at seq 0 and is at a new price (proves old book was not reused).
        t1 = clock.now_ms
        ws2.push(l2_snapshot(0, [(200.0, 1.0), (199.9, 2.0)], [(200.1, 1.0)], t1))
        assert wait_until(lambda: feed.best_bid_ask("BTC-USD") == (200.0, 200.1))
        q = feed.dq.pairs["BTC-USD"]
        assert q.awaiting_snapshot is False and q.quality_ok is False
        assert q.last_seq == 1
        assert q.warmup_until_ms == pytest.approx(t1 + 30_000.0)
        assert q.last_reason == "warming up after snapshot"
        assert not feed.is_ready("BTC-USD")
        assert not feed.wait_ready("BTC-USD", 0.05)
        assert feed.snapshot("BTC-USD").best_bid == 200.0

        # Fresh warmup is required: after it elapses, one valid contiguous update
        # (raw seq 1, local seq 2) restores readiness.
        clock.now_ms = t1 + 31_000.0
        ws2.push(l2_update(1, [("bid", 200.0, 3.0)], clock.now_ms))
        assert wait_until(lambda: feed.is_ready("BTC-USD")), \
            f"not ready after fresh warmup: {feed.dq.pairs['BTC-USD'].last_reason}; {feed.errors}"
        q = feed.dq.pairs["BTC-USD"]
        assert q.last_seq == 2
        assert feed.status.raw_last_seq == 1
        assert feed.status.snapshots == 2
        assert feed.status.gaps == 1
        assert feed.status.state == "live" and feed.wait_ready("BTC-USD", 1.0)


def test_feed_unexpected_disconnect_reconnects_and_requires_warmup_again():
    with running_feed(pairs=["BTC-USD"]) as (feed, transport, clock):
        ws = transport.sockets[0]
        t0 = clock.now_ms
        ws.push(l2_snapshot(0, [(100.0, 2.0)], [(100.1, 1.5)], t0))
        assert wait_until(lambda: feed.snapshot("BTC-USD") is not None)
        ws.push(subscriptions_message(1, {"level2": ["BTC-USD"]}, t0))
        warmup_pair(feed, ws, clock, "BTC-USD", t0_ms=t0, seq=2, bid=100.0, ask=100.1)
        assert feed.is_ready("BTC-USD")

        clock.now_ms += 1000.0
        ws.push(None)  # peer closes the connection unexpectedly
        assert wait_until(lambda: len(transport.sockets) >= 2
                          and len(transport.sockets[1].sent) == 3), f"errors={feed.errors}"
        assert wait_until(lambda: feed.status.disconnects >= 1)
        q = feed.dq.pairs["BTC-USD"]
        assert q.awaiting_snapshot is True and q.quality_ok is False
        assert feed.snapshot("BTC-USD") is None
        assert not feed.is_ready("BTC-USD")
        assert len(q.stale_events_ms) >= 1
        assert feed.status.gaps == 0          # a clean TCP close is not a seq gap
        assert feed.status.reconnects >= 1

        ws2 = transport.sockets[1]
        t1 = clock.now_ms
        ws2.push(l2_snapshot(0, [(150.0, 1.0)], [(150.2, 1.0)], t1))
        assert wait_until(lambda: feed.best_bid_ask("BTC-USD") == (150.0, 150.2))
        q = feed.dq.pairs["BTC-USD"]
        assert q.awaiting_snapshot is False and q.quality_ok is False
        assert q.warmup_until_ms == pytest.approx(t1 + 30_000.0)
        # Warmup restarts: one update at +31 s is needed to become ready again.
        clock.now_ms = t1 + 31_000.0
        ws2.push(l2_update(1, [("bid", 150.0, 2.0)], clock.now_ms))
        assert wait_until(lambda: feed.is_ready("BTC-USD")), \
            f"not ready after reconnect warmup: {feed.dq.pairs['BTC-USD'].last_reason}; {feed.errors}"
        assert feed.status.snapshots == 2
        assert feed.status.state == "live"


# ===========================================================================
# 8. Feed integration: near-miss shadow + markout via book listeners
# ===========================================================================

def test_feed_book_listeners_drive_near_miss_and_markout():
    shadow = NearMissShadow()            # default horizon 30 s
    markout = MarkoutTracker()
    seen: list[tuple[float, bool, float, float]] = []

    def capture(pair, book, ts, dq_ok):
        seen.append((float(ts), bool(dq_ok), book.best_bid, book.best_ask))

    with running_feed(pairs=["BTC-USD"],
                      book_listeners=[capture, shadow.on_book, markout.on_book]) as (
            feed, transport, clock):
        ws = transport.sockets[0]
        t0 = clock.now_ms
        ws.push(l2_snapshot(0, [(100.0, 2.0)], [(100.1, 1.5)], t0))
        assert wait_until(lambda: len(seen) >= 1)
        ws.push(subscriptions_message(1, {"level2": ["BTC-USD"]}, t0))
        seq = warmup_pair(feed, ws, clock, "BTC-USD", t0_ms=t0, seq=2,
                          bid=100.0, ask=100.1)
        assert feed.is_ready("BTC-USD")
        # Snapshot during warmup was delivered to listeners with dq_ok=False;
        # later post-warmup updates arrive with dq_ok=True.
        assert wait_until(lambda: len(seen) >= 8 and seen[-1][1] is True)
        assert seen[0][1] is False and seen[0][0] == pytest.approx(t0 / 1000.0)
        assert any(ok for _, ok, _, _ in seen) is True
        assert seen[-1][1] is True
        assert feed.status.listener_errors == 0

        # Register a cancelled BUY maker order at limit 99.9; cancel "now".
        cancel_ms = clock.now_ms
        order = shadow.register("nm-1", "BTC-USD", Side.BUY, 99.9,
                                cancel_ts=cancel_ms / 1000.0)
        assert order.side == "BUY" and order.horizon_sec == 30.0
        assert not order.near_miss

        # +1 s: ask trades down to the limit -> near miss at +1 s, drift 0.
        # (Move the whole touch: delete the old best bid/ask levels.)
        clock.now_ms = cancel_ms + 1000.0
        push_update(feed, ws, clock, "BTC-USD", seq,
                    [("bid", 100.0, 0), ("bid", 99.8, 1.0),
                     ("offer", 100.1, 0), ("offer", 99.9, 1.0)])
        seq += 1
        assert wait_until(lambda: shadow.get("nm-1").near_miss is True), \
            f"near-miss listener not called; errors={feed.errors}"
        order = shadow.get("nm-1")
        assert order.near_miss is True
        assert order.near_miss_event_ts == pytest.approx((cancel_ms + 1000.0) / 1000.0)
        assert order.time_to_near_miss_sec == pytest.approx(1.0)
        assert order.near_miss_drift_bps == pytest.approx(0.0)
        assert order.near_miss_discarded_stale == 0

        # +2 s: ask 99.8 -> max drift (99.9-99.8)/99.9*1e4; first-crossing fields stay.
        clock.now_ms = cancel_ms + 2000.0
        push_update(feed, ws, clock, "BTC-USD", seq,
                    [("bid", 99.8, 0), ("bid", 99.7, 1.0),
                     ("offer", 99.9, 0), ("offer", 99.8, 1.0)])
        seq += 1
        expected_drift = (99.9 - 99.8) / 99.9 * 10000.0
        assert wait_until(lambda: shadow.get("nm-1").near_miss_drift_bps is not None
                          and abs(shadow.get("nm-1").near_miss_drift_bps - expected_drift) < 1e-9)
        order = shadow.get("nm-1")
        assert order.near_miss_drift_bps == pytest.approx(expected_drift)
        assert order.near_miss_event_ts == pytest.approx((cancel_ms + 1000.0) / 1000.0)
        assert order.time_to_near_miss_sec == pytest.approx(1.0)
        fields = shadow.audit_fields("nm-1")
        assert set(fields) == set(NEAR_MISS_AUDIT_FIELDS)
        assert fields["near_miss"] is True
        assert fields["near_miss_drift_bps"] == pytest.approx(expected_drift)
        assert fields["near_miss_discarded_stale"] == 0

        # Entry fill at the current mid (99.75) at cancel+2 s.
        mid_fill = feed.mid("BTC-USD")
        assert mid_fill == pytest.approx(99.75)
        fill_ts = clock.now_ms / 1000.0
        rec = markout.on_fill("fill-1", "BTC-USD", "BUY", 99.75, mid=mid_fill, ts=fill_ts)
        assert rec.markout_5s_bps is None and rec.markout_30s_bps is None

        # +5 s after fill: mid 99.95 -> 5 s markout set, 30 s still missing.
        clock.now_ms = cancel_ms + 7000.0
        push_update(feed, ws, clock, "BTC-USD", seq,
                    [("bid", 99.7, 0), ("bid", 99.9, 1.0),
                     ("offer", 99.8, 0), ("offer", 100.0, 1.0)])
        seq += 1
        assert wait_until(lambda: markout.get("fill-1").markout_5s_bps is not None)
        rec = markout.get("fill-1")
        exp5 = (99.95 - 99.75) / 99.75 * 10000.0
        assert rec.markout_5s_bps == pytest.approx(exp5)
        assert rec.markout_5s_mid == pytest.approx(99.95)
        assert rec.markout_5s_ts == pytest.approx((cancel_ms + 7000.0) / 1000.0)
        assert rec.markout_30s_bps is None

        # +31 s after fill (cancel+33 s): mid 99.55 -> 30 s markout; 5 s unchanged.
        clock.now_ms = cancel_ms + 33_000.0
        push_update(feed, ws, clock, "BTC-USD", seq,
                    [("bid", 99.9, 0), ("bid", 99.5, 1.0),
                     ("offer", 100.0, 0), ("offer", 99.6, 1.0)])
        seq += 1
        assert wait_until(lambda: markout.get("fill-1").markout_30s_bps is not None
                          and shadow.get("nm-1").resolved is True)
        rec = markout.get("fill-1")
        exp30 = (99.55 - 99.75) / 99.75 * 10000.0
        assert rec.markout_30s_bps == pytest.approx(exp30)
        assert rec.markout_5s_bps == pytest.approx(exp5)
        assert rec.markout_30s_ts == pytest.approx((cancel_ms + 33_000.0) / 1000.0)
        assert rec.complete is True
        mk_fields = markout.audit_fields("fill-1")
        assert set(mk_fields) == set(MARKOUT_AUDIT_FIELDS)
        assert mk_fields["markout_5s_bps"] == pytest.approx(exp5)
        assert mk_fields["markout_30s_bps"] == pytest.approx(exp30)

        # The near-miss shadow horizon (30 s from cancel) has elapsed: resolved,
        # and the post-horizon book did not change drift/first-crossing fields.
        order = shadow.get("nm-1")
        assert order.resolved is True
        assert order.near_miss_drift_bps == pytest.approx(expected_drift)
        assert order.near_miss_event_ts == pytest.approx((cancel_ms + 1000.0) / 1000.0)
        assert order.near_miss_discarded_stale == 0
        final_nm = shadow.audit_fields("nm-1")
        assert final_nm["near_miss"] is True
        assert final_nm["near_miss_drift_bps"] == pytest.approx(expected_drift)
        assert final_nm["time_to_near_miss_sec"] == pytest.approx(1.0)
        assert final_nm["near_miss_event_ts"] == pytest.approx((cancel_ms + 1000.0) / 1000.0)
        assert final_nm["near_miss_discarded_stale"] == 0


def test_listener_exceptions_are_counted_and_do_not_kill_the_feed():
    seen: list[tuple[str, float, float, bool]] = []

    def bad_listener(pair, book, ts, dq_ok):
        raise RuntimeError("boom")

    def good_listener(pair, book, ts, dq_ok):
        seen.append((pair, book.best_bid, book.best_ask, dq_ok))

    with running_feed(pairs=["BTC-USD"], book_listeners=[bad_listener, good_listener]) as (
            feed, transport, clock):
        ws = transport.sockets[0]
        t0 = clock.now_ms
        ws.push(l2_snapshot(0, [(100.0, 1.0)], [(100.1, 1.0)], t0))
        assert wait_until(lambda: len(seen) == 1)
        assert seen[0][0] == "BTC-USD" and seen[0][3] is False  # warming up
        assert feed.status.listener_errors == 1
        clock.now_ms += 100.0
        push_update(feed, ws, clock, "BTC-USD", 1, [("bid", 100.0, 2.0)])
        assert wait_until(lambda: len(seen) == 2)
        assert seen[1][1] == 100.0 and feed.status.listener_errors == 2
        assert feed.status.state == "live" and feed.status.updates == 1
        assert feed.best_bid_ask("BTC-USD") == (100.0, 100.1)


def test_stop_marks_quality_bad_but_keeps_last_snapshot_readable():
    with running_feed(pairs=["BTC-USD"]) as (feed, transport, clock):
        ws = transport.sockets[0]
        t0 = clock.now_ms
        ws.push(l2_snapshot(0, [(100.0, 1.0)], [(100.1, 1.0)], t0))
        assert wait_until(lambda: feed.snapshot("BTC-USD") is not None)
        assert feed.stop(timeout=3.0) is True
        assert feed.status.state == "stopped"
        assert feed.connected is False
        assert not feed.is_ready("BTC-USD")
        assert feed.dq.pairs["BTC-USD"].last_reason == "feed stopped"
        assert feed.snapshot("BTC-USD") is not None   # inspectable after stop
        assert not feed.wait_ready("BTC-USD", 0.05)
        assert feed.status.ready is False and feed.status.ready_pairs == ()


# ===========================================================================
# 9. Near-miss shadow (pure)
# ===========================================================================

def test_near_miss_buy_direction_and_max_drift():
    shadow = NearMissShadow()
    assert NearMissTracker is NearMissShadow
    order = shadow.register("buy-1", "BTC-USD", "buy", 100.0, cancel_ts=1000.0)
    assert order.side == "BUY" and order.horizon_sec == DEFAULT_NEAR_MISS_HORIZON_SEC == 30.0

    # Before cancel: ignored entirely (even though ask <= limit).
    shadow.on_touch("BTC-USD", 99.0, 99.5, ts=999.0, data_quality_ok=True)
    assert order.near_miss is False and order.last_event_ts is None

    # BUY: bid above the limit does NOT count; the ask is the approaching side.
    shadow.on_touch("BTC-USD", 100.5, 100.6, ts=1002.0, data_quality_ok=True)
    assert order.near_miss is False
    assert order.near_miss_event_ts is None and order.near_miss_drift_bps is None

    # Ask touches the limit exactly: near miss at +5 s with zero drift.
    shadow.on_touch("BTC-USD", 99.9, 100.0, ts=1005.0, data_quality_ok=True)
    assert order.near_miss is True
    assert order.near_miss_event_ts == 1005.0
    assert order.time_to_near_miss_sec == pytest.approx(5.0)
    assert order.near_miss_drift_bps == pytest.approx(0.0)

    # Ask trades through: drift is (limit-ask)/limit -> max is retained.
    shadow.on_touch("BTC-USD", 99.4, 99.5, ts=1008.0, data_quality_ok=True)
    assert order.near_miss_drift_bps == pytest.approx(50.0)
    assert order.near_miss_event_ts == 1005.0        # first crossing stays
    assert order.time_to_near_miss_sec == pytest.approx(5.0)
    # Smaller later crossing does not reduce the max drift.
    shadow.on_touch("BTC-USD", 99.7, 99.8, ts=1010.0, data_quality_ok=True)
    assert order.near_miss_drift_bps == pytest.approx(50.0)

    # After the 30 s horizon (strictly greater than cancel+horizon): resolved,
    # and no later crossing is counted.
    shadow.on_touch("BTC-USD", 98.9, 99.0, ts=1030.5, data_quality_ok=True)
    assert order.resolved is True
    assert order.near_miss_drift_bps == pytest.approx(50.0)
    assert order.near_miss_event_ts == 1005.0
    assert order.near_miss_discarded_stale == 0
    fields = shadow.audit_fields("buy-1")
    assert set(fields) == set(NEAR_MISS_AUDIT_FIELDS)
    assert fields["near_miss"] is True
    assert fields["near_miss_drift_bps"] == pytest.approx(50.0)
    assert fields["time_to_near_miss_sec"] == pytest.approx(5.0)
    assert fields["near_miss_event_ts"] == 1005.0
    assert fields["near_miss_discarded_stale"] == 0
    # Unknown client ids return safe audit defaults instead of raising.
    assert shadow.audit_fields("nope") == {
        "near_miss": False, "near_miss_drift_bps": None,
        "time_to_near_miss_sec": None, "near_miss_event_ts": None,
        "near_miss_discarded_stale": 0,
    }
    # Re-registering a client_id is an error.
    with pytest.raises(ValueError):
        shadow.register("buy-1", "BTC-USD", "BUY", 100.0, cancel_ts=1001.0)


def test_near_miss_sell_direction_and_max_drift():
    shadow = NearMissShadow()
    order = shadow.register("sell-1", "BTC-USD", Side.SELL, 100.0, cancel_ts=1000.0)
    assert order.side == "SELL"

    # SELL: ask below the limit is NOT a near miss; the bid is approaching.
    shadow.on_touch("BTC-USD", 99.5, 99.8, ts=1002.0, data_quality_ok=True)
    assert order.near_miss is False and order.near_miss_discarded_stale == 0

    # Bid still below the limit: no near miss.
    shadow.on_touch("BTC-USD", 99.9, 100.0, ts=1003.0, data_quality_ok=True)
    assert order.near_miss is False

    # Bid reaches the limit exactly: near miss at +4 s, zero drift.
    shadow.on_touch("BTC-USD", 100.0, 100.05, ts=1004.0, data_quality_ok=True)
    assert order.near_miss is True and order.near_miss_event_ts == 1004.0
    assert order.time_to_near_miss_sec == pytest.approx(4.0)
    assert order.near_miss_drift_bps == pytest.approx(0.0)

    # Bid goes through: drift = (bid-limit)/limit in bps; max retained.
    shadow.on_touch("BTC-USD", 100.2, 100.25, ts=1006.0, data_quality_ok=True)
    assert order.near_miss_drift_bps == pytest.approx(20.0)
    shadow.on_touch("BTC-USD", 100.5, 100.55, ts=1009.0, data_quality_ok=True)
    assert order.near_miss_drift_bps == pytest.approx(50.0)
    shadow.on_touch("BTC-USD", 100.1, 100.15, ts=1010.0, data_quality_ok=True)
    assert order.near_miss_drift_bps == pytest.approx(50.0)
    assert order.near_miss_event_ts == 1004.0
    assert order.time_to_near_miss_sec == pytest.approx(4.0)
    assert shadow.audit_fields("sell-1")["near_miss_drift_bps"] == pytest.approx(50.0)


def test_crossing_drift_helper_directions():
    # BUY uses the ask, drift relative to limit.
    assert crossing_drift_bps("BUY", 100.0, 100.4, 100.5) is None
    assert crossing_drift_bps("BUY", 100.0, 99.9, 100.0) == pytest.approx(0.0)
    assert crossing_drift_bps("BUY", 100.0, 99.0, 99.5) == pytest.approx(50.0)
    # SELL uses the bid.
    assert crossing_drift_bps("SELL", 100.0, 99.9, 99.5) is None
    assert crossing_drift_bps("SELL", 100.0, 100.0, 100.5) == pytest.approx(0.0)
    assert crossing_drift_bps("SELL", 100.0, 100.25, 100.3) == pytest.approx(25.0)
    assert crossing_drift_bps(Side.BUY, 100.0, 100.0, 99.0) == pytest.approx(100.0)
    assert crossing_drift_bps("BUY", 100.0, None, None) is None
    assert normalise_side("buy") == "BUY" and normalise_side("sell") == "SELL"
    assert normalise_side(Side.SELL) == "SELL"
    with pytest.raises(ValueError):
        normalise_side("sideways")


def test_near_miss_stale_events_discarded_and_counted():
    shadow = NearMissShadow()
    first = shadow.register("nm-a", "BTC-USD", "BUY", 100.0, cancel_ts=1000.0)
    second = shadow.register("nm-b", "BTC-USD", "BUY", 99.5, cancel_ts=1000.0)

    # DQ false: a crossing touch is discarded, not counted as a near miss.
    shadow.on_touch("BTC-USD", 98.9, 99.0, ts=1001.0, data_quality_ok=False)
    assert first.near_miss is False and second.near_miss is False
    assert first.near_miss_discarded_stale == 1
    assert second.near_miss_discarded_stale == 1
    shadow.on_touch("BTC-USD", 98.0, 98.5, ts=1002.0, data_quality_ok=False)
    assert first.near_miss is False and first.near_miss_discarded_stale == 2
    assert second.near_miss_discarded_stale == 2

    # Good event that does not cross: not stale, no near miss.
    shadow.on_touch("BTC-USD", 99.9, 100.05, ts=1003.0, data_quality_ok=True)
    assert first.near_miss is False and first.near_miss_discarded_stale == 2
    assert second.near_miss is False and second.near_miss_discarded_stale == 2

    # Good crossing for first only (ask 99.9 <= 100.0 but > 99.5).
    shadow.on_touch("BTC-USD", 99.8, 99.9, ts=1004.0, data_quality_ok=True)
    assert first.near_miss is True
    assert first.near_miss_event_ts == 1004.0
    assert first.time_to_near_miss_sec == pytest.approx(4.0)
    assert first.near_miss_drift_bps == pytest.approx(10.0)
    assert second.near_miss is False
    assert first.near_miss_discarded_stale == 2 and second.near_miss_discarded_stale == 2

    # Cross both: first keeps its earlier crossing timestamp and gets max drift;
    # second's first crossing is now.
    shadow.on_touch("BTC-USD", 99.3, 99.4, ts=1005.0, data_quality_ok=True)
    assert first.near_miss_event_ts == 1004.0
    assert first.time_to_near_miss_sec == pytest.approx(4.0)
    assert first.near_miss_drift_bps == pytest.approx(60.0)
    assert second.near_miss is True
    assert second.near_miss_event_ts == 1005.0
    assert second.time_to_near_miss_sec == pytest.approx(5.0)
    assert second.near_miss_drift_bps == pytest.approx((99.5 - 99.4) / 99.5 * 10000.0)

    # Stale events after a near miss still increment the discarded counter but
    # never change the recorded crossing/drift.
    shadow.on_touch("BTC-USD", 98.0, 98.5, ts=1006.0, data_quality_ok=False)
    assert first.near_miss_discarded_stale == 3 and second.near_miss_discarded_stale == 3
    assert first.near_miss_drift_bps == pytest.approx(60.0)
    assert second.near_miss_drift_bps == pytest.approx((99.5 - 99.4) / 99.5 * 10000.0)

    fields = shadow.audit_fields("nm-a")
    assert fields["near_miss_discarded_stale"] == 3
    assert fields["near_miss_event_ts"] == 1004.0
    assert fields["time_to_near_miss_sec"] == pytest.approx(4.0)
    assert fields["near_miss_drift_bps"] == pytest.approx(60.0)


def test_near_miss_rejects_crossed_or_missing_touch_as_stale():
    shadow = NearMissShadow(horizon_sec=30.0)
    order = shadow.register("nm-cross", "BTC-USD", "BUY", 100.0, cancel_ts=1000.0)
    # Crossed book with dq_ok=True is still unusable (fail closed, counted stale).
    shadow.on_touch("BTC-USD", 100.2, 100.0, ts=1001.0, data_quality_ok=True)
    assert order.near_miss is False and order.near_miss_discarded_stale == 1
    # Missing touch is unusable as well.
    shadow.on_touch("BTC-USD", None, None, ts=1002.0, data_quality_ok=True)
    assert order.near_miss is False and order.near_miss_discarded_stale == 2
    shadow.on_touch("BTC-USD", 99.8, None, ts=1003.0, data_quality_ok=True)
    assert order.near_miss is False and order.near_miss_discarded_stale == 3
    # First usable crossed quote creates the near miss.
    shadow.on_touch("BTC-USD", 99.9, 100.0, ts=1004.0, data_quality_ok=True)
    assert order.near_miss is True
    assert order.near_miss_event_ts == 1004.0
    assert order.near_miss_discarded_stale == 3
    assert order.near_miss_drift_bps == pytest.approx(0.0)


def test_near_miss_horizon_from_calib_boundary_inclusive_and_override():
    calib = SimpleNamespace(near_miss_horizon_sec=7.5)
    shadow = NearMissShadow(calib)
    assert shadow.horizon_sec == 7.5
    order = shadow.register("cal-1", "BTC-USD", "BUY", 100.0, cancel_ts=10.0)
    assert order.horizon_sec == 7.5 and order.deadline_ts == pytest.approx(17.5)
    # Exactly at the horizon boundary is within the shadow (inclusive).
    shadow.on_touch("BTC-USD", 98.9, 99.0, ts=17.5, data_quality_ok=True)
    assert order.near_miss is True
    assert order.near_miss_discarded_stale == 0
    assert order.time_to_near_miss_sec == pytest.approx(7.5)
    assert order.near_miss_event_ts == 17.5
    assert order.near_miss_drift_bps == pytest.approx(100.0)
    # Strictly after the horizon: resolved, not a near miss.
    late = shadow.register("cal-2", "BTC-USD", "BUY", 50.0, cancel_ts=100.0)
    shadow.on_touch("BTC-USD", 48.0, 49.0, ts=107.5001, data_quality_ok=True)
    assert late.near_miss is False and late.resolved is True
    assert late.near_miss_event_ts is None and late.near_miss_drift_bps is None

    # Explicit per-order horizon override beats the calib default.
    short = shadow.register("cal-3", "ETH-USD", "SELL", 2000.0, cancel_ts=0.0, horizon_sec=2.0)
    assert short.horizon_sec == 2.0
    shadow.on_touch("ETH-USD", 2000.0, 2000.1, ts=2.0, data_quality_ok=True)
    assert short.near_miss is True and short.time_to_near_miss_sec == pytest.approx(2.0)
    # Dict calib and default fallback.
    assert NearMissShadow({"near_miss_horizon_sec": 12.0}).horizon_sec == 12.0
    assert NearMissShadow(None).horizon_sec == 30.0
    with pytest.raises(ValueError):
        NearMissShadow(horizon_sec=0)


def test_near_miss_on_book_uses_book_ts_and_object_draw_down():
    shadow = NearMissShadow()
    shadow.register("bk", "BTC-USD", "BUY", 100.0, cancel_ts=1000.0)
    # ts comes from book.ts_ms (ms) when no explicit ts is given.
    book = OrderBook([(99.8, 1.0)], [(99.9, 1.0)], ts_ms=1_005_000.0)
    updated = shadow.on_book("BTC-USD", book, data_quality_ok=True)
    assert len(updated) == 1
    order = shadow.get("bk")
    assert order.near_miss is True
    assert order.near_miss_event_ts == pytest.approx(1005.0)
    assert order.time_to_near_miss_sec == pytest.approx(5.0)
    assert order.near_miss_drift_bps == pytest.approx(10.0)
    # A raw (bid, ask) tuple also works; explicit ts wins over book.ts_ms.
    shadow.register("bk2", "ETH-USD", "SELL", 100.0, cancel_ts=0.0)
    shadow.on_book("ETH-USD", (100.0, 100.2), ts=3.0, data_quality_ok=True)
    o2 = shadow.get("bk2")
    assert o2.near_miss is True and o2.near_miss_event_ts == 3.0
    assert o2.near_miss_drift_bps == pytest.approx(0.0)


def test_near_miss_register_validation_and_finalize_expired():
    clock = SecondsClock(0.0)
    shadow = NearMissShadow(clock=clock)
    with pytest.raises(ValueError):
        shadow.register("x", "BTC-USD", "BUY", 0.0)
    with pytest.raises(ValueError):
        shadow.register("x", "BTC-USD", "BOTH", 100.0)
    with pytest.raises(ValueError):
        shadow.register("", "BTC-USD", "BUY", 100.0)
    o = shadow.register("x", "BTC-USD", "BUY", 100.0)  # cancel_ts defaults to clock
    assert o.cancel_ts == 0.0
    clock.now = 31.0
    assert shadow.finalize_expired() == [o]
    assert o.resolved is True
    assert shadow.finalize_expired() == []          # idempotent
    assert shadow.active_orders() == []
    assert shadow.orders_for_pair("BTC-USD") == []
    assert shadow.orders_for_pair("BTC-USD", include_resolved=True) == [o]


# ===========================================================================
# 10. Markout tracker (pure)
# ===========================================================================

def test_markout_event_time_buy_timing_signing_and_no_overwrite():
    tracker = MarkoutTracker()
    rec = tracker.on_fill("f1", "BTC-USD", Side.BUY, 100.0, mid=100.0, ts=1000.0)
    assert rec.side == "BUY" and rec.mid_at_fill == 100.0 and rec.fill_ts == 1000.0
    assert rec.markout_5s_bps is None and rec.markout_30s_bps is None and not rec.complete

    # 4.999 s: not yet at +5 s -> nothing struck.
    assert tracker.on_book("BTC-USD", 101.0, ts=1004.999) == []
    assert tracker.get("f1").markout_5s_bps is None
    # Exactly +5 s: 5 s markout struck from that event's mid (102).
    updated = tracker.on_book("BTC-USD", 102.0, ts=1005.0)
    assert [r.client_id for r in updated] == ["f1"]
    r = tracker.get("f1")
    assert r.markout_5s_bps == pytest.approx(200.0)
    assert r.markout_5s_mid == 102.0 and r.markout_5s_ts == 1005.0
    assert r.markout_30s_bps is None

    # +29.999 s: 30 s not due yet; the 5 s mark is never overwritten.
    assert tracker.on_book("BTC-USD", 103.0, ts=1029.999) == []
    assert tracker.get("f1").markout_30s_bps is None
    assert tracker.get("f1").markout_5s_bps == pytest.approx(200.0)

    # Exactly +30 s: 30 s markout uses that event's mid (99) -> -100 bps for BUY.
    updated = tracker.on_book("BTC-USD", 99.0, ts=1030.0)
    assert [r.client_id for r in updated] == ["f1"]
    r = tracker.get("f1")
    assert r.markout_30s_bps == pytest.approx(-100.0)
    assert r.markout_30s_mid == 99.0 and r.markout_30s_ts == 1030.0
    assert r.markout_5s_bps == pytest.approx(200.0)  # unchanged
    assert r.complete is True
    # Later books never rewrite a complete record.
    assert tracker.on_book("BTC-USD", 500.0, ts=1100.0) == []
    assert tracker.get("f1").markout_30s_bps == pytest.approx(-100.0)
    audit = tracker.audit_fields("f1")
    assert audit["markout_5s_bps"] == pytest.approx(200.0)
    assert audit["markout_30s_bps"] == pytest.approx(-100.0)
    assert set(tracker.audit_fields("f1")) == set(MARKOUT_AUDIT_FIELDS)
    assert tracker.audit_fields("missing") == {"markout_5s_bps": None, "markout_30s_bps": None}
    assert tracker.get("missing") is None


def test_markout_sell_sign_and_orderbook_mid_derivation():
    tracker = MarkoutTracker()
    # Fill mid derived from an OrderBook passed at fill time.
    fill_book = OrderBook([(199.5, 1.0)], [(200.5, 1.0)], ts_ms=500_000.0)
    rec = tracker.on_fill("s1", "ETH-USD", "SELL", 199.9, book=fill_book, ts=500.0)
    assert rec.mid_at_fill == pytest.approx(200.0)

    # SELL markout = -(mid_later - mid_fill)/mid_fill * 1e4.
    # +5 s: mid 198 -> +100 bps (favourable for a short); ts derived from ts_ms.
    b5 = OrderBook([(197.0, 1.0)], [(199.0, 1.0)], ts_ms=505_000.0)
    updated = tracker.on_book("ETH-USD", b5)
    assert [r.client_id for r in updated] == ["s1"]
    r = tracker.get("s1")
    assert r.markout_5s_bps == pytest.approx(100.0)
    assert r.markout_5s_mid == pytest.approx(198.0)
    assert r.markout_5s_ts == pytest.approx(505.0)
    assert r.markout_30s_bps is None

    # +30 s: mid 200 -> 0 bps, via a numeric mid (accepted like an OrderBook).
    updated = tracker.on_book("ETH-USD", 200.0, ts=530.0)
    assert [r.client_id for r in updated] == ["s1"]
    r = tracker.get("s1")
    assert r.markout_30s_bps == pytest.approx(0.0)
    assert r.markout_30s_mid == pytest.approx(200.0)
    assert r.markout_5s_bps == pytest.approx(100.0)
    # Negative move against a SELL: mid 201 -> -50 bps. Use a second record.
    rec2 = tracker.on_fill("s2", "ETH-USD", "SELL", 200.0, mid=200.0, ts=600.0)
    tracker.on_book("ETH-USD", OrderBook([(200.0, 1.0)], [(202.0, 1.0)], ts_ms=605_000.0))
    assert tracker.get("s2").markout_5s_bps == pytest.approx(-50.0)
    tracker.on_book("ETH-USD", 201.0, ts=630.0)
    assert tracker.get("s2").markout_30s_bps == pytest.approx(-50.0)
    assert rec.markout_5s_bps == pytest.approx(100.0)


def test_markout_clock_mode_poll_and_missing_until_a_book_arrives():
    clock = SecondsClock(0.0)
    tracker = MarkoutTracker(clock=clock)
    # ts omitted -> fill recorded at clock=0.
    tracker.on_fill("c1", "BTC-USD", "BUY", 100.0, mid=100.0)
    assert tracker.get("c1").fill_ts == 0.0

    # A book at t=1 s updates the latest mid; 5 s/30 s are not due yet.
    clock.now = 1.0
    assert tracker.on_book("BTC-USD", 101.0) == []
    # Polling before +5 s does nothing.
    clock.now = 4.999
    assert tracker.poll() == []
    assert tracker.get("c1").markout_5s_bps is None

    # At +5 s, poll() uses the latest mid seen at/after the fill (101 -> +100 bps).
    clock.now = 5.0
    updated = tracker.poll()
    assert [r.client_id for r in updated] == ["c1"]
    r = tracker.get("c1")
    assert r.markout_5s_bps == pytest.approx(100.0)
    assert r.markout_5s_mid == pytest.approx(101.0)
    assert r.markout_5s_ts == pytest.approx(5.0)      # poll evaluation time
    assert r.markout_30s_bps is None

    # A newer book at +29.999 s must not strike the 30 s markout early...
    clock.now = 29.999
    assert tracker.on_book("BTC-USD", 102.0) == []
    assert tracker.get("c1").markout_30s_bps is None
    assert tracker.get("c1").markout_5s_bps == pytest.approx(100.0)
    # ...then poll() at +30 s uses the latest mid (102) for the 30 s markout.
    clock.now = 30.0
    updated = tracker.poll()
    assert [r.client_id for r in updated] == ["c1"]
    r = tracker.get("c1")
    assert r.markout_30s_bps == pytest.approx(200.0)
    assert r.markout_30s_mid == pytest.approx(102.0)
    assert r.markout_30s_ts == pytest.approx(30.0)
    assert r.markout_5s_bps == pytest.approx(100.0)   # not overwritten
    assert r.complete is True

    # No book after the fill -> markout stays missing, never a fake zero.
    lonely = MarkoutTracker(clock=clock)
    lonely.on_fill("c2", "BTC-USD", "BUY", 100.0, mid=100.0, ts=clock.now)
    clock.now += 40.0
    assert lonely.poll() == []
    assert lonely.get("c2").markout_5s_bps is None and lonely.get("c2").markout_30s_bps is None
    # First book after both targets are due strikes both with the same mid.
    clock.now = 71.0   # fill was at 30.0 -> +5 s = 35.0, +30 s = 60.0
    lonely.on_book("BTC-USD", 110.0)
    r2 = lonely.get("c2")
    assert r2.markout_5s_bps == pytest.approx(1000.0)
    assert r2.markout_30s_bps == pytest.approx(1000.0)
    assert r2.markout_5s_ts == pytest.approx(71.0) and r2.markout_30s_ts == pytest.approx(71.0)
    # A book timestamped before the fill is never used by poll().
    older = MarkoutTracker(clock=clock)
    older.on_book("BTC-USD", 100.0, ts=10.0)
    older.on_fill("c3", "BTC-USD", "BUY", 100.0, mid=100.0, ts=20.0)
    clock.now = 60.0
    assert older.poll() == []
    assert older.get("c3").markout_5s_bps is None


def test_markout_fill_mid_requirement_idempotency_and_helpers():
    tracker = MarkoutTracker()
    with pytest.raises(ValueError):
        tracker.on_fill("nope", "BTC-USD", "BUY", 100.0, ts=0.0)
    # A cached book mid can serve as mid at fill when not passed explicitly.
    tracker.on_book("BTC-USD", 100.0, ts=0.0)
    rec = tracker.on_fill("a", "BTC-USD", "BUY", 100.0, ts=0.0)
    assert rec.mid_at_fill == pytest.approx(100.0)
    # Idempotent per client_id: repeated on_fill returns the same record.
    rec_again = tracker.on_fill("a", "BTC-USD", "BUY", 100.0, mid=123.0, ts=5.0)
    assert rec_again is rec and rec.mid_at_fill == pytest.approx(100.0)
    # mid_at_fill= keyword alias works too.
    rec2 = tracker.on_fill("b", "BTC-USD", "BUY", 100.0, mid_at_fill=100.0, ts=0.0)
    assert rec2.mid_at_fill == pytest.approx(100.0)
    assert MarkoutTracker(short_horizon_sec=2.0, long_horizon_sec=10.0).short_horizon_sec == 2.0
    with pytest.raises(ValueError):
        MarkoutTracker(short_horizon_sec=10.0, long_horizon_sec=2.0)
    # Pure signed helper: BUY +1, SELL -1, positive = favourable.
    assert markout_bps("BUY", 100.0, 101.0) == pytest.approx(100.0)
    assert markout_bps("BUY", 100.0, 99.0) == pytest.approx(-100.0)
    assert markout_bps("SELL", 100.0, 99.0) == pytest.approx(100.0)
    assert markout_bps("SELL", 100.0, 101.0) == pytest.approx(-100.0)
