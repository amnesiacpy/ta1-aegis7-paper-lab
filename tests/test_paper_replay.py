"""Offline tests for the stage-4 PaperVenue and the stage-2 replay harness.

Everything here is synthetic: no network, no live orders, no credentials.  The
tests exercise the queue/fill model (queue ahead, partial fills, book crosses,
trade-through, cancel latency, stop-limit activation/non-fill, market IOC) and a
deterministic end-to-end replay, including one replay driven by the real
ExecutionEngine through PaperVenue's wait-order advance hook.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from ta1.audit import AuditLog
from ta1.book import OrderBook
from ta1.engine import ExecutionEngine
from ta1.models import OrderState, Side
from ta1.paper import PaperFill, PaperVenue
from ta1.replay import (
    ReplayError,
    ReplayRunner,
    events_from_messages,
    load_events,
    normalize_event,
    record_events,
    run_replay,
    write_jsonl,
)
from tests.conftest import make_state

PAIR = "BTC-USD"
OTHER = "ETH-USD"
MAKER_BPS = 1.5
TAKER_BPS = 2.5


def mk_venue(**kwargs) -> PaperVenue:
    kwargs.setdefault("maker_fee_bps", MAKER_BPS)
    kwargs.setdefault("taker_fee_bps", TAKER_BPS)
    return PaperVenue(None, **kwargs)


def mk_book(bid=99.99, ask=100.01, bid_size=10.0, ask_size=10.0, *, ts_ms=None,
            extra_bids=None, extra_asks=None) -> OrderBook:
    bids = [(bid, bid_size)] + list(extra_bids or [])
    asks = [(ask, ask_size)] + list(extra_asks or [])
    return OrderBook(bids, asks, ts_ms=ts_ms)


def maker_fee(qty: float, price: float) -> float:
    return qty * price * MAKER_BPS / 10000.0


def taker_fee(qty: float, price: float) -> float:
    return qty * price * TAKER_BPS / 10000.0


# ===========================================================================
# Queue model: post-only buy
# ===========================================================================
def test_maker_buy_fills_behind_queue_ahead_partial_then_full():
    v = mk_venue()
    v.on_book(PAIR, mk_book(bid_size=10.0, ask_size=10.0, ts_ms=1000))

    ack = v.place_post_only(PAIR, Side.BUY, 5.0, 99.99, "buy-1")
    view = v.get_order("buy-1")
    assert ack.state == OrderState.WORKING and ack.order_id == view.order_id
    assert view.state == OrderState.WORKING
    assert view.raw["queue_ahead_at_entry"] == 10.0
    assert view.raw["queue_ahead"] == 10.0
    assert v.queue_ahead("buy-1") == 10.0
    assert view.raw["order_type"] == "limit_limit_gtc"

    # A buy-aggressor print at our price cannot fill a resting bid.
    assert v.on_trade(PAIR, 99.99, 100.0, "BUY", ts_ms=1050) == []
    assert view.filled_qty == 0.0 and view.state == OrderState.WORKING

    # 4 of the 10 ahead trade: still no fill, queue ahead is now 6.
    assert v.on_trade(PAIR, 99.99, 4.0, "SELL", ts_ms=1100) == []
    assert view.filled_qty == 0.0
    assert v.queue_ahead("buy-1") == 6.0

    # 6 more consumes exactly the rest of the queue ahead: still no fill.
    assert v.on_trade(PAIR, 99.99, 6.0, "SELL", ts_ms=1200) == []
    assert view.filled_qty == 0.0 and view.state == OrderState.WORKING
    assert v.queue_ahead("buy-1") == 0.0
    assert v.fills == []

    # Next sell print at our price fills only the printed size (partial).
    fills = v.on_trade(PAIR, 99.99, 2.0, "SELL", ts_ms=1300)
    assert len(fills) == 1
    fill = fills[0]
    assert isinstance(fill, PaperFill)
    assert (fill.client_id, fill.price, fill.size) == ("buy-1", 99.99, 2.0)
    assert fill.is_maker is True and fill.reason == "trade" and fill.fee_bps == MAKER_BPS
    assert fill.fee_usd == pytest.approx(maker_fee(2.0, 99.99))
    assert view.state == OrderState.PARTIAL and view.filled_qty == 2.0
    assert view.avg_fill_price == pytest.approx(99.99)
    assert view.fee_usd == pytest.approx(maker_fee(2.0, 99.99))
    assert view.t_fill == pytest.approx(1.3)
    assert v.held[PAIR] == pytest.approx(2.0)
    assert v.cash == pytest.approx(-2.0 * 99.99 - maker_fee(2.0, 99.99))
    assert v.fees_paid_usd == pytest.approx(maker_fee(2.0, 99.99))

    # A print larger than our remaining fills the rest and ignores the excess.
    fills = v.on_trade(PAIR, 99.99, 10.0, "SELL", ts_ms=1400)
    assert len(fills) == 1 and fills[0].size == 3.0 and fills[0].price == 99.99
    assert view.state == OrderState.FILLED and view.filled_qty == 5.0
    assert view.avg_fill_price == pytest.approx(99.99)
    assert view.fee_usd == pytest.approx(maker_fee(5.0, 99.99))
    assert view.raw["remaining_qty"] == 0.0
    assert v.held[PAIR] == pytest.approx(5.0)
    assert v.open_orders() == []
    assert [f.size for f in v.fills] == [2.0, 3.0]
    assert [f.seq for f in v.fills] == [1, 2]
    assert v.queue_ahead("buy-1") is None


def test_no_fill_when_only_queue_ahead_is_consumed():
    v = mk_venue()
    v.on_book(PAIR, mk_book(bid_size=8.0, ts_ms=1000))
    v.place_post_only(PAIR, Side.BUY, 3.0, 99.99, "b")
    view = v.get_order("b")

    # The print is exactly the displayed queue ahead; none of it reaches us.
    assert v.on_trade(PAIR, 99.99, 8.0, "SELL", ts_ms=1100) == []
    assert view.state == OrderState.WORKING
    assert view.filled_qty == 0.0
    assert view.avg_fill_price is None and view.fee_usd == 0.0 and view.t_fill is None
    assert v.queue_ahead("b") == 0.0
    assert v.fills == []
    assert v.held.get(PAIR, 0.0) == 0.0
    assert v.open_orders() == [view]

    # The very next share printed at our price does reach us.
    fills = v.on_trade(PAIR, 99.99, 1.0, "SELL", ts_ms=1200)
    assert len(fills) == 1 and fills[0].size == 1.0
    assert view.state == OrderState.PARTIAL and view.filled_qty == 1.0


def test_partial_fills_accumulate_to_full_and_remain_working_between_prints():
    v = mk_venue()
    v.on_book(PAIR, mk_book(bid_size=3.0, ts_ms=1000))
    v.place_post_only(PAIR, Side.BUY, 4.0, 99.99, "b")
    view = v.get_order("b")

    # 3 queue-ahead + 2 for us => PARTIAL 2.0.
    fills = v.on_trade(PAIR, 99.99, 5.0, "SELL", ts_ms=1100)
    assert [f.size for f in fills] == [2.0]
    assert view.state == OrderState.PARTIAL and view.filled_qty == 2.0
    assert view.avg_fill_price == pytest.approx(99.99)

    # Queue ahead is 0 now; a 1.5 print fills 1.5 more.
    fills = v.on_trade(PAIR, 99.99, 1.5, "SELL", ts_ms=1200)
    assert [f.size for f in fills] == [1.5]
    assert view.state == OrderState.PARTIAL and view.filled_qty == 3.5
    assert view.avg_fill_price == pytest.approx(99.99)

    # A 1.0 print only fills the 0.5 remaining; the excess is not ours.
    fills = v.on_trade(PAIR, 99.99, 1.0, "SELL", ts_ms=1300)
    assert [f.size for f in fills] == [0.5]
    assert view.state == OrderState.FILLED and view.filled_qty == 4.0
    assert view.avg_fill_price == pytest.approx(99.99)
    assert view.fee_usd == pytest.approx(maker_fee(4.0, 99.99))
    assert [f.size for f in v.fills] == [2.0, 1.5, 0.5]
    assert v.held[PAIR] == pytest.approx(4.0)
    assert v.open_orders() == []


def test_book_cross_fills_remaining_at_limit_and_mirrors_for_sells():
    # Buy side: best ask reaches our bid at 99.99 => full remainder at the limit.
    v = mk_venue()
    v.on_book(PAIR, mk_book(bid_size=50.0, ask_size=50.0, ts_ms=1000))
    v.place_post_only(PAIR, Side.BUY, 5.0, 99.99, "b1")
    assert v.queue_ahead("b1") == 50.0
    fills = v.on_book(PAIR, mk_book(bid=99.98, ask=99.99, bid_size=5.0, ask_size=3.0, ts_ms=2000))
    view = v.get_order("b1")
    assert len(fills) == 1
    assert (fills[0].size, fills[0].price, fills[0].reason) == (5.0, 99.99, "book_cross")
    assert fills[0].is_maker is True
    assert view.state == OrderState.FILLED and view.filled_qty == 5.0
    assert view.avg_fill_price == pytest.approx(99.99)

    # Sell side mirror: best bid rises to our ask at 100.05 => full remainder at limit.
    v2 = mk_venue()
    v2.on_book(PAIR, mk_book(bid=100.00, ask=100.10, bid_size=10.0, ask_size=10.0, ts_ms=1000))
    v2.held[PAIR] = 2.0
    v2.place_post_only(PAIR, Side.SELL, 2.0, 100.05, "s1")
    assert v2.get_order("s1").raw["queue_ahead_at_entry"] == 0.0  # new inside-ask level
    fills = v2.on_book(PAIR, mk_book(bid=100.06, ask=100.10, bid_size=10.0, ask_size=10.0, ts_ms=2000))
    view2 = v2.get_order("s1")
    assert len(fills) == 1
    assert (fills[0].side, fills[0].size, fills[0].price, fills[0].reason) == ("SELL", 2.0, 100.05, "book_cross")
    assert view2.state == OrderState.FILLED and view2.filled_qty == 2.0
    assert v2.held[PAIR] == pytest.approx(0.0)


def test_trade_through_clears_the_level_and_fills_at_limit_without_queue():
    v = mk_venue()
    v.on_book(PAIR, mk_book(bid_size=100.0, ts_ms=1000))
    v.place_post_only(PAIR, Side.BUY, 3.0, 99.99, "b")
    # A small print strictly below our bid is evidence the level was cleared:
    # the whole remainder fills at our limit (no price improvement), not at 99.98.
    fills = v.on_trade(PAIR, 99.98, 0.5, "SELL", ts_ms=1100)
    view = v.get_order("b")
    assert len(fills) == 1
    assert (fills[0].size, fills[0].price, fills[0].reason) == (3.0, 99.99, "trade_through")
    assert view.state == OrderState.FILLED and view.filled_qty == 3.0
    assert v.queue_ahead("b") is None


# ===========================================================================
# Queue model: post-only sell mirror, cancels, cancel latency, config
# ===========================================================================
def test_sell_side_mirror_queue_ahead_partial_and_trade_through():
    v = mk_venue()
    v.on_book(PAIR, mk_book(bid_size=10.0, ask_size=7.0, ts_ms=1000))
    v.held[PAIR] = 4.0  # isolate the sell-side queue mechanics (no entry cash flow)
    ack = v.place_post_only(PAIR, Side.SELL, 4.0, 100.01, "s1")
    view = v.get_order("s1")
    assert ack.state == OrderState.WORKING
    assert view.raw["queue_ahead_at_entry"] == 7.0
    assert v.queue_ahead("s1") == 7.0

    # A sell-aggressor print cannot fill a resting ask.
    assert v.on_trade(PAIR, 100.01, 100.0, "SELL", ts_ms=1050) == []
    assert view.filled_qty == 0.0

    # Buy print consumes exactly the 7 ahead: no fill.
    assert v.on_trade(PAIR, 100.01, 7.0, "BUY", ts_ms=1100) == []
    assert view.state == OrderState.WORKING and view.filled_qty == 0.0
    assert v.queue_ahead("s1") == 0.0

    # Buy print at our ask fills 2.
    fills = v.on_trade(PAIR, 100.01, 2.0, "BUY", ts_ms=1200)
    assert len(fills) == 1
    assert (fills[0].side, fills[0].size, fills[0].price, fills[0].reason) == ("SELL", 2.0, 100.01, "trade")
    assert view.state == OrderState.PARTIAL and view.filled_qty == 2.0
    assert view.avg_fill_price == pytest.approx(100.01)

    # Buy print strictly above our ask fills the remainder at our limit (100.01).
    fills = v.on_trade(PAIR, 100.02, 5.0, "BUY", ts_ms=1300)
    assert len(fills) == 1
    assert (fills[0].size, fills[0].price, fills[0].reason) == (2.0, 100.01, "trade_through")
    assert view.state == OrderState.FILLED and view.filled_qty == 4.0
    assert view.avg_fill_price == pytest.approx(100.01)
    assert view.fee_usd == pytest.approx(maker_fee(4.0, 100.01))
    assert v.held[PAIR] == pytest.approx(0.0)
    assert [f.side for f in v.fills] == ["SELL", "SELL"]


def test_cancel_before_fill_idempotent_client_id_and_cancel_by_order_id():
    v = mk_venue()
    v.on_book(PAIR, mk_book(bid_size=100.0, ts_ms=1000))
    ack = v.place_post_only(PAIR, Side.BUY, 3.0, 99.99, "dup")

    # Re-submitting the same client_id mirrors the existing order, creates nothing new.
    again = v.place_post_only(PAIR, Side.BUY, 3.0, 99.99, "dup")
    assert again.raw["idempotent"] is True
    assert again.order_id == ack.order_id and again.state == OrderState.WORKING
    assert len(v.orders) == 1 and len(v.open_orders()) == 1

    # Immediate cancel (default cancel_delay_ticks=0): terminal before any print.
    assert v.cancel_order(client_id="dup") is True
    view = v.get_order("dup")
    assert view.state == OrderState.CANCELLED
    assert view.filled_qty == 0.0 and view.raw["remaining_qty"] == 3.0
    assert view.raw["cancel_reason"] == "user"
    assert v.open_orders() == []

    # Cancelled orders cannot fill later and cancel is not accepted twice.
    assert v.on_trade(PAIR, 99.99, 1000.0, "SELL", ts_ms=1100) == []
    assert view.filled_qty == 0.0 and v.fills == []
    assert v.held.get(PAIR, 0.0) == 0.0
    assert v.cancel_order(client_id="dup") is False
    assert v.cancel_order(client_id="missing") is False
    assert v.cancel_order(order_id="paper-does-not-exist") is False

    # Idempotent retry after the cancel returns the terminal CANCELLED view.
    retry = v.place_post_only(PAIR, Side.BUY, 3.0, 99.99, "dup")
    assert retry.state == OrderState.CANCELLED and retry.order_id == ack.order_id
    assert retry.raw["idempotent"] is True and len(v.orders) == 1

    # cancel_order by order_id, and idempotent retry of an IOC order.
    ack2 = v.place_post_only(PAIR, Side.BUY, 1.0, 99.98, "by-order-id")
    assert v.cancel_order(order_id=ack2.order_id) is True
    assert v.get_order("by-order-id").state == OrderState.CANCELLED

    ack3 = v.place_market_ioc(PAIR, Side.BUY, 1.0, "ioc-idem")
    ack4 = v.place_market_ioc(PAIR, Side.BUY, 1.0, "ioc-idem")
    assert ack4.raw["idempotent"] is True
    assert ack4.order_id == ack3.order_id and ack4.state == ack3.state
    assert len([f for f in v.fills if f.client_id == "ioc-idem"]) == 1
    assert len(v.orders) == 3  # dup, by-order-id, ioc-idem -- no extra orders from retries


def test_cancel_delay_allows_a_fill_race_and_finalizes_after_n_ticks():
    v = mk_venue(cancel_delay_ticks=2)
    v.on_book(PAIR, mk_book(bid_size=5.0, ask_size=5.0, ts_ms=1000))

    # New level inside the spread => queue ahead 0, so a print can fill immediately.
    v.place_post_only(PAIR, Side.BUY, 2.0, 100.00, "lat-fill")
    assert v.queue_ahead("lat-fill") == 0.0
    assert v.cancel_order(client_id="lat-fill") is True
    view = v.get_order("lat-fill")
    assert view.state == OrderState.CANCEL_PENDING
    assert v.cancel_ticks_remaining("lat-fill") == 2
    assert view in v.open_orders() and v.queue_ahead("lat-fill") == 0.0

    # Tick 1 after the request: still fillable, so the trade wins the race.
    fills = v.on_trade(PAIR, 100.00, 2.0, "SELL", ts_ms=1100)
    assert len(fills) == 1 and fills[0].size == 2.0 and fills[0].price == 100.00
    assert view.state == OrderState.FILLED and view.filled_qty == 2.0
    assert view.raw.get("cancel_pending") is False
    assert v.cancel_ticks_remaining("lat-fill") == 0

    # Second order: no print, the delayed cancel becomes effective after 2 ticks.
    v.place_post_only(PAIR, Side.BUY, 1.0, 99.99, "lat-cancel")
    assert v.queue_ahead("lat-cancel") == 5.0
    assert v.cancel_order(client_id="lat-cancel") is True
    view2 = v.get_order("lat-cancel")
    assert view2.state == OrderState.CANCEL_PENDING
    assert v.cancel_ticks_remaining("lat-cancel") == 2

    v.on_book(PAIR, mk_book(bid_size=5.0, ask_size=5.0, ts_ms=1200))  # tick 1 of 2
    assert view2.state == OrderState.CANCEL_PENDING
    assert v.cancel_ticks_remaining("lat-cancel") == 1
    assert view2 in v.open_orders()

    v.on_book(PAIR, mk_book(bid_size=5.0, ask_size=5.0, ts_ms=1300))  # tick 2 of 2
    assert view2.state == OrderState.CANCELLED and view2.filled_qty == 0.0
    assert v.cancel_ticks_remaining("lat-cancel") == 0
    assert v.cancel_order(client_id="lat-cancel") is False

    # advance_ticks lets a pending cancel settle without a market event.
    v.place_post_only(PAIR, Side.BUY, 1.0, 99.99, "idle-cancel")
    assert v.cancel_order(client_id="idle-cancel") is True
    assert v.advance_ticks(1) == []
    assert v.get_order("idle-cancel").state == OrderState.CANCEL_PENDING
    assert v.advance_ticks(1) == ["idle-cancel"]
    assert v.get_order("idle-cancel").state == OrderState.CANCELLED
    assert v.finalize_pending_cancels() == []


def test_cancel_all_cancels_live_orders_for_pair_only():
    v = mk_venue()
    v.on_book(PAIR, mk_book(bid_size=10.0, ts_ms=1000))
    v.on_book(OTHER, mk_book(bid_size=10.0, ts_ms=1000))
    v.place_post_only(PAIR, Side.BUY, 1.0, 99.99, "a")
    v.place_post_only(PAIR, Side.BUY, 2.0, 99.98, "b")
    v.place_post_only(OTHER, Side.BUY, 1.0, 99.99, "c")
    v.cancel_order(client_id="a")  # already terminal: not in the returned list

    cancelled = v.cancel_all(PAIR)
    assert len(cancelled) == 1 and cancelled[0].startswith("paper-")
    assert v.get_order("b").state == OrderState.CANCELLED
    assert v.get_order("c").state == OrderState.WORKING
    assert [o.client_id for o in v.open_orders()] == ["c"]


def test_optional_config_tuning_fields_and_explicit_overrides():
    cfg = SimpleNamespace(
        maker_fee_bps_assumed=2.0,
        taker_fee_bps_assumed=3.0,
        paper_cancel_delay_ticks=3,
        paper_queue_tracks_book=True,
        paper_stop_trigger_on_book=False,
        paper_allow_short=False,
        paper_tick_size=0.5,
        paper_tick_sizes={OTHER: 0.05},
        paper_starting_cash=1000.0,
    )
    v = PaperVenue(cfg)
    assert v.live is False
    assert v.maker_fee_bps == 2.0 and v.taker_fee_bps == 3.0
    assert v.cancel_delay_ticks == 3
    assert v.queue_tracks_book is True
    assert v.stop_trigger_on_book is False
    assert v.allow_short is False
    assert v.tick_size(PAIR) == 0.5 and v.tick_size(OTHER) == 0.05
    assert v.starting_cash == 1000.0

    # Explicit kwargs win over cfg/getattr values.
    v2 = PaperVenue(cfg, maker_fee_bps=0.0, taker_fee_bps=0.0, cancel_delay_ticks=0,
                    allow_short=True, starting_cash=0.0)
    assert v2.maker_fee_bps == 0.0 and v2.taker_fee_bps == 0.0
    assert v2.cancel_delay_ticks == 0 and v2.allow_short is True and v2.starting_cash == 0.0

    # preview mirrors SimVenue: taker-fee estimate, no estimated slippage.
    pv = v.preview(PAIR, Side.BUY, 2.0, 100.0)
    assert pv.fee_bps == 3.0
    assert pv.fee_usd == pytest.approx(2.0 * 100.0 * 3.0 / 10000.0)
    assert pv.est_slippage_bps == 0.0 and pv.est_slippage_usd == 0.0
    assert pv.est_total_cost_usd == pytest.approx(pv.fee_usd)

    # allow_short=False rejects naked post-only sells and caps IOC sells.
    v3 = PaperVenue(None, allow_short=False, taker_fee_bps=TAKER_BPS)
    v3.on_book(PAIR, mk_book(bid_size=10.0, ask_size=10.0, ts_ms=1000))
    rejected = v3.place_post_only(PAIR, Side.SELL, 1.0, 100.01, "naked")
    assert rejected.state == OrderState.REJECTED and rejected.order_id is None
    assert "allow_short" in (rejected.error or "")
    assert v3.get_order("naked").state == OrderState.REJECTED
    capped = v3.place_market_ioc(PAIR, Side.SELL, 5.0, "short-ioc", reduce_only=True)
    assert capped.state == OrderState.CANCELLED
    assert v3.get_order("short-ioc").filled_qty == 0.0
    assert v3.held.get(PAIR, 0.0) == 0.0


def test_queue_tracks_book_shrinks_queue_ahead_only_when_displayed_size_falls():
    v = mk_venue(queue_tracks_book=True)
    v.on_book(PAIR, mk_book(bid_size=10.0, ts_ms=1000))
    v.place_post_only(PAIR, Side.BUY, 1.0, 99.99, "q")
    assert v.queue_ahead("q") == 10.0

    # Displayed size drops: external cancellations give us queue relief.
    v.on_book(PAIR, mk_book(bid_size=4.0, ts_ms=1100))
    assert v.queue_ahead("q") == 4.0

    # Displayed size grows: new orders join behind us, queue ahead is unchanged.
    v.on_book(PAIR, mk_book(bid_size=9.0, ts_ms=1200))
    assert v.queue_ahead("q") == 4.0

    # Default model ignores book-driven cancellation relief (stays conservative).
    v2 = mk_venue()
    v2.on_book(PAIR, mk_book(bid_size=10.0, ts_ms=1000))
    v2.place_post_only(PAIR, Side.BUY, 1.0, 99.99, "q")
    v2.on_book(PAIR, mk_book(bid_size=1.0, ts_ms=1100))
    assert v2.queue_ahead("q") == 10.0


# ===========================================================================
# Stop-limit lifecycle
# ===========================================================================
def test_stop_limit_triggers_on_trade_rests_non_filled_then_fills_as_maker():
    # Trade-only trigger here (stop_trigger_on_book=False) so the pre-existing low
    # quote does not trigger at placement; book-driven triggering is covered below.
    v = mk_venue(stop_trigger_on_book=False)
    v.on_book(PAIR, mk_book(bid=99.30, ask=99.35, bid_size=10.0, ask_size=10.0, ts_ms=1000))
    v.held[PAIR] = 5.0
    ack = v.place_stop_limit(PAIR, Side.SELL, 5.0, stop_price=99.50, limit_price=99.45, client_id="stop-1")
    view = v.get_order("stop-1")
    assert ack.state == OrderState.WORKING and ack.order_id == view.order_id
    assert view.state == OrderState.WORKING and view.filled_qty == 0.0
    assert view.raw["trigger_status"] == "NOT_TRIGGERED"
    assert view.raw["triggered"] is False
    assert view.raw["order_type"] == "stop_limit_stop_limit_gtc"
    assert (view.raw["stop_price"], view.raw["limit_price"]) == (99.50, 99.45)
    assert view.raw["role"] == "stop"
    assert v.queue_ahead("stop-1") is None  # untriggered stop is not resting yet

    # Trade above the stop: nothing happens.
    assert v.on_trade(PAIR, 99.60, 1.0, "SELL", ts_ms=1100) == []
    assert view.state == OrderState.WORKING
    assert view.raw["trigger_status"] == "NOT_TRIGGERED"

    # Trade at the stop triggers.  Limit 99.45 > best bid 99.30 => not marketable,
    # so the stop-limit rests at its limit price and stays WORKING (non-fill).
    fills = v.on_trade(PAIR, 99.50, 1.0, "SELL", ts_ms=1200)
    assert fills == []
    assert view.state == OrderState.WORKING and view.filled_qty == 0.0
    assert view.raw["trigger_status"] == "STOP_TRIGGERED"
    assert view.raw["triggered"] is True
    assert view.raw["triggered_by"] == "trade"
    assert view.raw["triggered_ts_ms"] == 1200.0
    assert view.raw["trigger_ref_price"] == 99.50
    assert view.raw["rested_after_trigger"] is True
    assert v.queue_ahead("stop-1") == 0.0
    assert [o.client_id for o in v.open_orders()] == ["stop-1"]
    assert v.held[PAIR] == pytest.approx(5.0)

    # A buy print below the limit does not fill the resting sell.
    assert v.on_trade(PAIR, 99.40, 100.0, "BUY", ts_ms=1300) == []
    assert view.state == OrderState.WORKING and view.filled_qty == 0.0

    # Buy print at the limit: maker fill, trigger status preserved, partial.
    fills = v.on_trade(PAIR, 99.45, 1.0, "BUY", ts_ms=1400)
    assert len(fills) == 1
    assert (fills[0].size, fills[0].price, fills[0].is_maker, fills[0].reason) == (1.0, 99.45, True, "trade")
    assert fills[0].trigger_status == "STOP_TRIGGERED"
    assert view.state == OrderState.PARTIAL and view.filled_qty == 1.0
    assert view.raw["trigger_status"] == "STOP_TRIGGERED"

    # Buy print through the limit clears the remainder at the limit price.
    fills = v.on_trade(PAIR, 99.46, 10.0, "BUY", ts_ms=1500)
    assert len(fills) == 1
    assert (fills[0].size, fills[0].price, fills[0].reason) == (4.0, 99.45, "trade_through")
    assert view.state == OrderState.FILLED and view.filled_qty == 5.0
    assert view.avg_fill_price == pytest.approx(99.45)
    assert view.raw["trigger_status"] == "STOP_TRIGGERED"
    assert view.fee_usd == pytest.approx(maker_fee(5.0, 99.45))
    assert all(f.is_maker for f in v.fills)
    assert v.held[PAIR] == pytest.approx(0.0)
    assert v.open_orders() == []


def test_stop_limit_marketable_on_trade_trigger_is_taker_with_price_improvement():
    v = mk_venue(stop_trigger_on_book=False)
    v.on_book(PAIR, mk_book(bid=99.48, ask=99.52, bid_size=100.0, ask_size=10.0, ts_ms=1000))
    v.held[PAIR] = 5.0
    v.place_stop_limit(PAIR, Side.SELL, 5.0, stop_price=99.50, limit_price=99.45, client_id="stop-mkt")

    # Trade at 99.45 <= stop 99.50 triggers; best bid 99.48 >= limit 99.45, so the
    # triggered limit is marketable and fills at the better bid (99.48), taker fee.
    fills = v.on_trade(PAIR, 99.45, 1.0, "SELL", ts_ms=1100)
    view = v.get_order("stop-mkt")
    assert len(fills) == 1
    assert (fills[0].size, fills[0].price, fills[0].is_maker, fills[0].reason) == (5.0, 99.48, False, "stop_marketable")
    assert fills[0].trigger_status == "STOP_TRIGGERED"
    assert view.state == OrderState.FILLED and view.filled_qty == 5.0
    assert view.avg_fill_price == pytest.approx(99.48)
    assert view.t_fill == pytest.approx(1.1)
    assert view.fee_usd == pytest.approx(taker_fee(5.0, 99.48))
    assert view.raw["trigger_status"] == "STOP_TRIGGERED"
    assert view.raw["triggered_by"] == "trade"
    assert v.held[PAIR] == pytest.approx(0.0)
    assert v.open_orders() == []


def test_stop_limit_trade_trigger_works_with_default_book_trigger_enabled():
    v = mk_venue()  # stop_trigger_on_book=True by default
    v.on_book(PAIR, mk_book(bid=99.52, ask=99.56, bid_size=100.0, ask_size=10.0, ts_ms=1000))
    v.held[PAIR] = 2.0
    v.place_stop_limit(PAIR, Side.SELL, 2.0, stop_price=99.50, limit_price=99.45, client_id="stop-trade")
    view = v.get_order("stop-trade")
    # best_bid 99.52 > stop 99.50, so placement does not trigger it.
    assert view.state == OrderState.WORKING and view.raw["trigger_status"] == "NOT_TRIGGERED"

    # A sell print at the stop triggers it; best bid 99.52 >= limit 99.45, so the
    # triggered limit executes at the better bid (99.52) with taker fee.
    fills = v.on_trade(PAIR, 99.50, 1.0, "SELL", ts_ms=1100)
    assert len(fills) == 1
    assert (fills[0].price, fills[0].size, fills[0].is_maker, fills[0].reason) == (99.52, 2.0, False, "stop_marketable")
    assert view.state == OrderState.FILLED and view.filled_qty == 2.0
    assert view.avg_fill_price == pytest.approx(99.52)
    assert view.raw["trigger_status"] == "STOP_TRIGGERED"
    assert view.raw["triggered_by"] == "trade"
    assert v.held[PAIR] == pytest.approx(0.0)


def test_apply_book_triggers_stop_limit_without_a_trade_and_it_stays_working():
    v = mk_venue()
    v.on_book(PAIR, mk_book(bid=99.60, ask=99.70, bid_size=10.0, ask_size=10.0, ts_ms=1000))
    v.held[PAIR] = 2.0
    v.place_stop_limit(PAIR, Side.SELL, 2.0, stop_price=99.50, limit_price=99.45, client_id="stop-book")
    view = v.get_order("stop-book")
    assert view.state == OrderState.WORKING and view.raw["trigger_status"] == "NOT_TRIGGERED"

    # apply_book drives the trigger: best bid 99.40 <= stop 99.50.  Limit 99.45 is
    # above the bid, so the triggered stop-limit rests and does not fill.
    fills = v.apply_book(PAIR, mk_book(bid=99.40, ask=99.48, bid_size=10.0, ask_size=10.0, ts_ms=2000))
    assert fills == []
    assert view.state == OrderState.WORKING and view.filled_qty == 0.0
    assert view.raw["trigger_status"] == "STOP_TRIGGERED"
    assert view.raw["triggered"] is True
    assert view.raw["triggered_by"] == "book"
    assert view.raw["triggered_ts_ms"] == 2000.0
    assert view.raw["rested_after_trigger"] is True
    assert v.queue_ahead("stop-book") == 0.0

    # Further quiet book updates below the limit do not cancel or fill it.
    v.on_book(PAIR, mk_book(bid=99.42, ask=99.46, bid_size=10.0, ask_size=10.0, ts_ms=3000))
    assert view.state == OrderState.WORKING and view.filled_qty == 0.0
    assert view.raw["trigger_status"] == "STOP_TRIGGERED"
    assert v.open_orders() == [view]

    # It fills later when a buy print reaches the resting limit.
    fills = v.on_trade(PAIR, 99.45, 2.0, "BUY", ts_ms=4000)
    assert len(fills) == 1 and fills[0].size == 2.0 and fills[0].price == 99.45
    assert view.state == OrderState.FILLED and view.filled_qty == 2.0
    assert view.raw["trigger_status"] == "STOP_TRIGGERED"
    assert v.held[PAIR] == pytest.approx(0.0)


def test_stop_limit_placed_after_last_trade_is_already_through_triggers_at_placement():
    v = mk_venue()
    v.on_book(PAIR, mk_book(bid=99.30, ask=99.35, bid_size=10.0, ask_size=10.0, ts_ms=1000))
    v.on_trade(PAIR, 99.40, 1.0, "SELL", ts_ms=1100)  # last trade 99.40
    v.held[PAIR] = 1.0
    ack = v.place_stop_limit(PAIR, Side.SELL, 1.0, stop_price=99.50, limit_price=99.45, client_id="stop-late")
    view = v.get_order("stop-late")
    assert ack.state == OrderState.WORKING
    assert view.raw["trigger_status"] == "STOP_TRIGGERED"
    assert view.raw["triggered_by"] == "placement"
    assert view.raw["rested_after_trigger"] is True  # best bid 99.30 < limit 99.45
    assert view.filled_qty == 0.0
    assert v.queue_ahead("stop-late") == 0.0


def test_stop_limit_book_trigger_can_be_disabled_by_cfg():
    v = PaperVenue(None, stop_trigger_on_book=False, maker_fee_bps=MAKER_BPS, taker_fee_bps=TAKER_BPS)
    v.on_book(PAIR, mk_book(bid=99.60, ask=99.70, bid_size=10.0, ask_size=10.0, ts_ms=1000))
    v.held[PAIR] = 1.0
    v.place_stop_limit(PAIR, Side.SELL, 1.0, stop_price=99.50, limit_price=99.45, client_id="s")
    view = v.get_order("s")
    v.on_book(PAIR, mk_book(bid=99.40, ask=99.48, bid_size=10.0, ask_size=10.0, ts_ms=2000))
    assert view.state == OrderState.WORKING and view.raw["trigger_status"] == "NOT_TRIGGERED"
    # A trade at/through the stop still triggers.
    v.on_trade(PAIR, 99.49, 1.0, "SELL", ts_ms=3000)
    assert view.raw["trigger_status"] == "STOP_TRIGGERED"
    assert view.raw["triggered_by"] == "trade"


# ===========================================================================
# Market IOC
# ===========================================================================
def test_market_ioc_walks_levels_at_vwap_with_taker_fee_and_reduce_only():
    v = mk_venue()
    book = OrderBook([(99.99, 2.0), (99.98, 3.0)], [(100.01, 2.0), (100.02, 4.0)], ts_ms=1000)
    v.on_book(PAIR, book)
    ack = v.place_market_ioc(PAIR, Side.BUY, 5.0, "ioc-buy")
    view = v.get_order("ioc-buy")
    assert ack.state == OrderState.FILLED and view.state == OrderState.FILLED
    assert view.filled_qty == 5.0
    buy_vwap = (2.0 * 100.01 + 3.0 * 100.02) / 5.0
    assert view.avg_fill_price == pytest.approx(buy_vwap)
    assert view.fee_usd == pytest.approx(taker_fee(5.0, buy_vwap))
    assert view.t_fill == pytest.approx(1.0)
    assert [f.size for f in v.fills] == [2.0, 3.0]
    assert [f.price for f in v.fills] == [100.01, 100.02]
    assert all((not f.is_maker) and f.reason == "ioc" and f.fee_bps == TAKER_BPS for f in v.fills)
    assert v.held[PAIR] == pytest.approx(5.0)
    buy_notional = 2.0 * 100.01 + 3.0 * 100.02
    assert v.cash == pytest.approx(-buy_notional - view.fee_usd)
    # No self-impact: the observed book is not mutated by our simulated fills.
    assert v.book(PAIR).asks == [(100.01, 2.0), (100.02, 4.0)]
    assert v.book(PAIR).bids == [(99.99, 2.0), (99.98, 3.0)]

    # Reduce-only sell walks the bid levels and flattens the position.
    ack2 = v.place_market_ioc(PAIR, Side.SELL, 5.0, "ioc-sell", reduce_only=True)
    view2 = v.get_order("ioc-sell")
    sell_vwap = (2.0 * 99.99 + 3.0 * 99.98) / 5.0
    assert ack2.state == OrderState.FILLED and view2.state == OrderState.FILLED
    assert view2.filled_qty == 5.0 and view2.avg_fill_price == pytest.approx(sell_vwap)
    assert view2.fee_usd == pytest.approx(taker_fee(5.0, sell_vwap))
    assert view2.raw["reduce_only"] is True and view2.raw["role"] == "exit"
    assert [f.price for f in v.fills[2:]] == [99.99, 99.98]
    assert v.held[PAIR] == pytest.approx(0.0)

    sell_notional = 2.0 * 99.99 + 3.0 * 99.98
    expected_pnl = sell_notional - buy_notional - view.fee_usd - view2.fee_usd
    mtm = v.mark_to_market({PAIR: 100.0})
    assert mtm["pnl_usd"] == pytest.approx(expected_pnl)
    assert mtm["realized_pnl_usd"] == pytest.approx(sell_notional - buy_notional)
    assert mtm["realized_pnl_net_usd"] == pytest.approx(sell_notional - buy_notional - view.fee_usd - view2.fee_usd)
    assert mtm["unrealized_pnl_usd"] == pytest.approx(0.0)
    assert mtm["fees_paid_usd"] == pytest.approx(view.fee_usd + view2.fee_usd)
    assert mtm["equity_usd"] == pytest.approx(expected_pnl)
    assert mtm["held"] == {}


def test_market_ioc_partial_remainder_is_cancelled_and_reduce_only_caps_at_held():
    v = mk_venue()
    v.on_book(PAIR, OrderBook([(99.99, 1.0)], [(100.01, 2.0), (100.02, 4.0)], ts_ms=1000))

    # Asks total 6; a 10-lot IOC fills 6 and cancels the remainder (terminal CANCELLED).
    ack = v.place_market_ioc(PAIR, Side.BUY, 10.0, "ioc-1")
    view = v.get_order("ioc-1")
    assert ack.state == OrderState.CANCELLED and view.state == OrderState.CANCELLED
    assert view.filled_qty == pytest.approx(6.0)
    assert view.avg_fill_price == pytest.approx((2.0 * 100.01 + 4.0 * 100.02) / 6.0)
    assert view.raw["ioc_unfilled_qty"] == pytest.approx(4.0)
    assert view.raw["cancel_reason"] == "ioc_remainder"
    assert [f.size for f in v.fills if f.client_id == "ioc-1"] == [2.0, 4.0]
    assert v.open_orders() == []
    assert v.held[PAIR] == pytest.approx(6.0)

    # Reduce-only sell is capped at held (6), then by displayed bid depth (1).
    ack2 = v.place_market_ioc(PAIR, Side.SELL, 100.0, "ioc-2", reduce_only=True)
    view2 = v.get_order("ioc-2")
    assert ack2.state == OrderState.CANCELLED and view2.state == OrderState.CANCELLED
    assert view2.raw["effective_qty"] == pytest.approx(6.0)
    assert view2.filled_qty == pytest.approx(1.0)
    assert view2.raw["ioc_unfilled_qty"] == pytest.approx(99.0)
    assert view2.avg_fill_price == pytest.approx(99.99)
    assert v.held[PAIR] == pytest.approx(5.0)

    # No liquidity on the opposite side => CANCELLED with zero fill, not a resting order.
    v2 = mk_venue()
    v2.on_book(PAIR, OrderBook([(99.99, 1.0)], [], ts_ms=1000))
    ack3 = v2.place_market_ioc(PAIR, Side.BUY, 1.0, "ioc-3")
    view3 = v2.get_order("ioc-3")
    assert ack3.state == OrderState.CANCELLED and view3.filled_qty == 0.0
    assert view3.t_fill is None and view3.fee_usd == 0.0
    assert view3.raw["cancel_reason"] == "ioc_unfilled"

    # Reduce-only with no inventory => zero fill.
    v3 = mk_venue()
    v3.on_book(PAIR, mk_book(bid_size=10.0, ask_size=10.0, ts_ms=1000))
    ack4 = v3.place_market_ioc(PAIR, Side.SELL, 1.0, "ioc-4", reduce_only=True)
    assert ack4.state == OrderState.CANCELLED
    assert v3.get_order("ioc-4").filled_qty == 0.0 and v3.held.get(PAIR, 0.0) == 0.0


def test_post_only_rejects_crossing_and_invalid_orders():
    v = mk_venue()
    v.on_book(PAIR, mk_book(bid=99.99, ask=100.01, ts_ms=1000))
    crossed_buy = v.place_post_only(PAIR, Side.BUY, 1.0, 100.01, "x-buy")
    assert crossed_buy.state == OrderState.REJECTED and crossed_buy.order_id is None
    assert "cross" in (crossed_buy.error or "")
    crossed_sell = v.place_post_only(PAIR, Side.SELL, 1.0, 99.99, "x-sell")
    assert crossed_sell.state == OrderState.REJECTED and crossed_sell.order_id is None
    # Rejected ids are remembered for idempotency and are terminal.
    retry = v.place_post_only(PAIR, Side.BUY, 1.0, 100.01, "x-buy")
    assert retry.state == OrderState.REJECTED and retry.raw["idempotent"] is True
    assert retry.error == crossed_buy.error
    assert v.open_orders() == []
    bad_qty = v.place_post_only(PAIR, Side.BUY, 0.0, 99.99, "bad-qty")
    assert bad_qty.state == OrderState.REJECTED and bad_qty.order_id is None

    # A valid post-only join inside the spread is accepted with zero queue ahead.
    inside = v.place_post_only(PAIR, Side.BUY, 1.0, 100.00, "inside")
    assert inside.state == OrderState.WORKING
    assert v.queue_ahead("inside") == 0.0


def test_second_own_order_at_same_price_queues_behind_the_first():
    v = mk_venue()
    v.on_book(PAIR, mk_book(bid_size=5.0, ts_ms=1000))
    v.place_post_only(PAIR, Side.BUY, 2.0, 99.99, "first")
    v.place_post_only(PAIR, Side.BUY, 3.0, 99.99, "second")
    assert v.queue_ahead("first") == 5.0
    assert v.queue_ahead("second") == 7.0  # 5 market + 2 of our earlier order
    assert v.get_order("second").raw["queue_ahead_at_entry"] == 7.0

    # 5 market + 2 first-order fills; second order remains untouched.
    fills = v.on_trade(PAIR, 99.99, 7.0, "SELL", ts_ms=1100)
    assert [f.client_id for f in fills] == ["first"]
    assert v.get_order("first").state == OrderState.FILLED
    assert v.get_order("second").filled_qty == 0.0
    assert v.queue_ahead("second") == 0.0

    fills = v.on_trade(PAIR, 99.99, 2.0, "SELL", ts_ms=1200)
    assert [f.client_id for f in fills] == ["second"]
    assert v.get_order("second").state == OrderState.PARTIAL
    assert v.get_order("second").filled_qty == 2.0 and v.get_order("second").avg_fill_price == pytest.approx(99.99)


# ===========================================================================
# Replay: scripted strategy end-to-end
# ===========================================================================
def scripted_events():
    return [
        {"type": "book", "pair": PAIR, "ts_ms": 1000,
         "bids": [[99.99, 10.0]], "asks": [[100.01, 10.0]]},
        {"type": "trade", "pair": PAIR, "ts_ms": 1100, "price": 99.99, "size": 8.0, "side": "SELL"},
        {"type": "trade", "pair": PAIR, "ts_ms": 1200, "price": 99.99, "size": 4.0, "side": "SELL"},
        {"type": "book", "pair": PAIR, "ts_ms": 1300,
         "bids": [[100.49, 10.0]], "asks": [[100.51, 10.0]]},
        {"type": "candle", "pair": PAIR, "ts_ms": 1400,
         "open": 100.50, "high": 100.70, "low": 100.40, "close": 100.60, "volume": 5.0},
    ]


def make_scripted_strategy(state):
    """Buy 2 @ 99.99 post-only behind a 10-lot queue, then sell IOC into the 100.49 bid."""

    def strategy(ctx):
        ev = ctx.event
        if ev["type"] == "book" and not state["bought"]:
            ack = ctx.venue.place_post_only(PAIR, Side.BUY, 2.0, 99.99, "replay-buy")
            state["bought"] = True
            return {"action": "buy", "state": ack.state.value, "order_id": ack.order_id}
        if (ev["type"] == "book" and state["bought"] and not state["sold"]
                and ctx.venue.book(PAIR).best_bid >= 100.40):
            ack = ctx.venue.place_market_ioc(PAIR, Side.SELL, 2.0, "replay-sell", reduce_only=True)
            state["sold"] = True
            sold = ctx.venue.get_order("replay-sell")
            return {"action": "sell", "state": ack.state.value, "avg_fill_price": sold.avg_fill_price}
        return None

    return strategy


def test_replay_end_to_end_with_scripted_strategy_is_deterministic():
    def run_once():
        state = {"bought": False, "sold": False}
        venue = mk_venue()
        return run_replay(scripted_events(), strategy=make_scripted_strategy(state), venue=venue)

    summary = run_once()
    assert summary["events_processed"] == 5 and summary["events_total"] == 5
    assert summary["event_steps"] == 5 and summary["strategy_steps"] == 5
    assert summary["events_by_type"] == {"book": 2, "trade": 2, "candle": 1}
    assert summary["error_count"] == 0 and summary["errors"] == []
    assert summary["fills"] == 2 and summary["maker_fills"] == 1 and summary["taker_fills"] == 1
    assert summary["orders_submitted"] == 2
    assert summary["orders_filled"] == 2
    assert summary["open_orders_at_end"] == 0
    assert summary["held"] == {}
    assert summary["marks"] == {PAIR: pytest.approx(100.60)}
    assert summary["last_ts_ms"] == 1400.0 and summary["first_ts_ms"] == 1000.0
    assert "NOT evidence of profitability" in summary["note"]

    buy_fee = maker_fee(2.0, 99.99)
    sell_fee = taker_fee(2.0, 100.49)
    expected_pnl = (100.49 - 99.99) * 2.0 - buy_fee - sell_fee
    assert summary["fees_paid_usd"] == pytest.approx(buy_fee + sell_fee)
    assert summary["pnl_usd"] == pytest.approx(expected_pnl)
    assert summary["equity_usd"] == pytest.approx(expected_pnl)
    assert summary["realized_pnl_usd"] == pytest.approx((100.49 - 99.99) * 2.0)
    assert summary["realized_pnl_net_usd"] == pytest.approx(expected_pnl)
    assert summary["unrealized_pnl_usd"] == pytest.approx(0.0)

    steps = summary["steps"]
    assert len(steps) == 5
    assert steps[0]["strategy_called"] is True
    assert steps[0]["output"]["action"] == "buy" and steps[0]["output"]["state"] == "WORKING"
    assert steps[0]["marks"][PAIR] == pytest.approx(100.00)  # book mid
    assert steps[0]["fills_added"] == 0 and steps[0]["open_orders"] == 1
    assert steps[1]["output"] is None and steps[1]["marks"][PAIR] == pytest.approx(99.99)
    assert steps[1]["held"] == {} and steps[1]["open_orders"] == 1
    # Fill happens on the second trade: 10 ahead consumed (8 + 2) then 2 for us.
    assert steps[1]["fills_added"] == 0
    assert steps[2]["fills_added"] == 1
    fill = steps[2]["fills"][0]
    assert (fill["client_id"], fill["price"], fill["size"], fill["is_maker"], fill["reason"]) == (
        "replay-buy", 99.99, 2.0, True, "trade")
    assert steps[2]["held"] == {PAIR: pytest.approx(2.0)}
    assert steps[2]["output"] is None
    # Sell IOC at the 100.49 bid on the next book; mark becomes the new mid 100.50.
    assert steps[3]["output"]["action"] == "sell"
    assert steps[3]["output"]["avg_fill_price"] == pytest.approx(100.49)
    assert steps[3]["fills_added"] == 1 and steps[3]["fills_from_event"] == 0
    sell_fill = steps[3]["fills"][0]
    assert (sell_fill["client_id"], sell_fill["price"], sell_fill["size"], sell_fill["is_maker"]) == (
        "replay-sell", 100.49, 2.0, False)
    assert steps[3]["held"] == {} and steps[3]["open_orders"] == 0
    assert steps[3]["marks"][PAIR] == pytest.approx(100.50)
    assert steps[3]["pnl_usd"] == pytest.approx(expected_pnl)
    # Candle only updates the mark; no PnL change after flat.
    assert steps[4]["marks"][PAIR] == pytest.approx(100.60)
    assert steps[4]["pnl_usd"] == pytest.approx(expected_pnl)
    assert steps[4]["fills_added"] == 0

    fill_log = summary["fills_log"]
    assert [(f["client_id"], f["reason"], f["is_maker"]) for f in fill_log] == [
        ("replay-buy", "trade", True), ("replay-sell", "ioc", False)]
    assert [o["state"] for o in summary["orders"]] == ["FILLED", "FILLED"]

    # Same inputs -> byte-for-byte identical summary (no wall clock / randomness).
    assert run_once() == summary


def test_replay_jsonl_roundtrip_with_book_deltas_and_candle_marks(tmp_path):
    events = [
        {"type": "book", "pair": PAIR, "ts_ms": 1000,
         "bids": [[99.99, 10.0]], "asks": [[100.01, 5.0]]},
        {"type": "book_delta", "pair": PAIR, "ts_ms": 1100,
         "changes": [["buy", 99.99, 0.0], ["buy", 99.98, 7.0], ["sell", 100.01, 2.0]]},
        {"type": "book_delta", "pair": PAIR, "ts_ms": 1150,
         "bids": [[99.97, 3.0]], "asks": [[100.02, 1.0]]},
        {"type": "trade", "pair": PAIR, "ts_ms": 1200, "price": 100.01, "size": 1.0, "side": "BUY"},
        {"type": "candle", "pair": PAIR, "ts_ms": 1300,
         "open": 100.00, "high": 100.30, "low": 99.90, "close": 100.20, "volume": 3.0},
    ]
    path = tmp_path / "events.jsonl"
    assert write_jsonl(path, events) == 5
    loaded = load_events(path)
    assert loaded == events

    seen = []

    def watch(ctx):
        if ctx.event["type"] in ("book", "book_delta"):
            b = ctx.book(PAIR)
            seen.append((b.best_bid, b.best_ask, b.best_bid_size, b.best_ask_size))
        return ctx.event["type"]

    summary = run_replay(path, strategy=watch)
    assert summary["events_processed"] == 5 and summary["error_count"] == 0, summary["errors"]
    assert summary["events_by_type"] == {"book": 1, "book_delta": 2, "trade": 1, "candle": 1}
    assert seen == [(99.99, 100.01, 10.0, 5.0), (99.98, 100.01, 7.0, 2.0), (99.98, 100.01, 7.0, 2.0)]
    assert summary["marks"] == {PAIR: pytest.approx(100.20)}
    assert [s["output"] for s in summary["steps"]] == ["book", "book_delta", "book_delta", "trade", "candle"]
    assert summary["held"] == {} and summary["fills"] == 0 and summary["pnl_usd"] == pytest.approx(0.0)


def test_record_events_normalizes_coinbase_ws_messages_and_inverts_maker_side(tmp_path):
    snapshot = {
        "channel": "l2_data", "timestamp": "2024-01-01T00:00:00.000Z",
        "events": [{"type": "snapshot", "product_id": PAIR, "updates": [
            {"side": "bid", "price_level": "100.00", "new_quantity": "5.0"},
            {"side": "offer", "price_level": "100.10", "new_quantity": "4.0"},
        ]}],
    }
    update = {
        "channel": "l2_data", "timestamp": "2024-01-01T00:00:00.500Z",
        "events": [{"type": "update", "product_id": PAIR, "updates": [
            {"side": "bid", "price_level": "100.00", "new_quantity": "6.0"},
            {"side": "offer", "price_level": "100.10", "new_quantity": "0.0"},
        ]}],
    }
    trades = {
        "channel": "market_trades", "timestamp": "2024-01-01T00:00:01.000Z",
        "events": [{"type": "update", "trades": [
            # Coinbase reports the maker side: maker BUY => sell aggressor, maker SELL => buy aggressor.
            {"product_id": PAIR, "price": "100.00", "size": "1.5", "side": "BUY",
             "time": "2024-01-01T00:00:01.000Z"},
            {"product_id": PAIR, "price": "100.10", "size": "2.0", "side": "SELL",
             "time": "2024-01-01T00:00:01.100Z"},
        ]}],
    }
    candles = {
        "channel": "candles", "timestamp": "2024-01-01T00:01:00.000Z",
        "events": [{"type": "update", "candles": [{
            "start": "2024-01-01T00:00:00.000Z", "open": "100.0", "high": "100.5",
            "low": "99.9", "close": "100.2", "volume": "12.0", "product_id": PAIR,
        }]}],
    }
    ignored = {"channel": "subscriptions", "events": [{"type": "update"}]}

    out_path = tmp_path / "coinbase_replay.jsonl"
    events = record_events([snapshot, update, trades, candles, ignored], out_path)
    assert [e["type"] for e in events] == ["book", "book_delta", "trade", "trade", "candle"]
    assert load_events(out_path) == events

    book_ev = events[0]
    assert book_ev["ts_ms"] == 1704067200000.0
    assert book_ev["bids"] == [[100.0, 5.0]] and book_ev["asks"] == [[100.10, 4.0]]
    delta_ev = events[1]
    assert delta_ev["changes"] == [["buy", 100.0, 6.0], ["sell", 100.10, 0.0]]
    assert delta_ev["ts_ms"] == 1704067200500.0

    # Trade side was inverted from Coinbase's maker side to our aggressor convention.
    assert [(e["price"], e["size"], e["side"]) for e in events[2:4]] == [
        (100.0, 1.5, "SELL"), (100.10, 2.0, "BUY")]
    assert events[2]["ts_ms"] == 1704067201000.0
    assert events[3]["ts_ms"] == 1704067201100.0

    candle = events[4]
    assert (candle["open"], candle["high"], candle["low"], candle["close"], candle["volume"]) == (
        100.0, 100.5, 99.9, 100.2, 12.0)
    assert candle["ts_ms"] == 1704067200000.0

    # The normalised log replays cleanly: snapshot, delta (ask removed), trades, candle.
    summary = run_replay(out_path)
    assert summary["events_processed"] == 5 and summary["error_count"] == 0, summary["errors"]
    assert summary["marks"] == {PAIR: pytest.approx(100.20)}
    assert summary["held"] == {} and summary["fills"] == 0 and summary["pnl_usd"] == pytest.approx(0.0)

    # Optional: keep the raw maker side (no inversion) when requested.
    raw_side = events_from_messages([trades], invert_coinbase_trade_side=False)
    assert [e["side"] for e in raw_side] == ["BUY", "SELL"]


def test_replay_candle_callback_mode_runs_only_on_time_steps():
    events = [
        {"type": "book", "pair": PAIR, "ts_ms": 1000, "bids": [[99.99, 1.0]], "asks": [[100.01, 1.0]]},
        {"type": "trade", "pair": PAIR, "ts_ms": 1100, "price": 100.00, "size": 1.0, "side": "BUY"},
        {"type": "candle", "pair": PAIR, "ts_ms": 1200, "open": 100.0, "high": 100.2,
         "low": 99.9, "close": 100.1, "volume": 2.0},
        {"type": "trade", "pair": PAIR, "ts_ms": 1300, "price": 100.2, "size": 1.0, "side": "BUY"},
        {"type": "candle", "pair": PAIR, "ts_ms": 1400, "open": 100.1, "high": 100.3,
         "low": 100.0, "close": 100.25, "volume": 1.5},
    ]
    calls = []

    def strategy(ctx):
        calls.append((ctx.step, ctx.event["type"]))
        return {"step": ctx.step, "close": ctx.event["close"]}

    summary = run_replay(events, strategy=strategy, callback_on="candle")
    assert calls == [(2, "candle"), (4, "candle")]
    assert summary["events_processed"] == 5 and summary["event_steps"] == 5
    assert summary["strategy_steps"] == 2
    assert [s["strategy_called"] for s in summary["steps"]] == [False, False, True, False, True]
    assert summary["steps"][2]["output"] == {"step": 2, "close": 100.1}
    assert summary["steps"][4]["output"] == {"step": 4, "close": 100.25}
    assert summary["marks"] == {PAIR: pytest.approx(100.25)}
    assert summary["error_count"] == 0


def test_replay_records_malformed_events_and_strategy_errors_without_crashing():
    events = [
        {"type": "book_delta", "pair": PAIR, "ts_ms": 1000, "changes": [["buy", 99.0, 1.0]]},
        {"type": "book", "pair": PAIR, "ts_ms": 1100, "bids": [[99.0, 1.0]], "asks": [[100.0, 1.0]]},
        {"type": "trade", "pair": PAIR, "ts_ms": 1200, "price": 0.0, "size": 1.0, "side": "SELL"},
        {"type": "trade", "pair": PAIR, "ts_ms": 1300, "price": 99.0, "size": 1.0, "side": "SELL"},
    ]
    calls = {"n": 0}

    def flaky(ctx):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("scripted strategy failure")
        return "ok"

    summary = run_replay(events, strategy=flaky)
    assert summary["events_processed"] == 4
    assert summary["error_count"] == 3
    assert [e["stage"] for e in summary["errors"]] == ["event", "event", "strategy"]
    # delta without snapshot, then a valid book, then a zero-price trade, then a valid trade
    assert [s["ok"] for s in summary["steps"]] == [False, True, False, False]
    assert summary["steps"][0]["error"] is not None
    assert summary["steps"][2]["error"] is not None
    assert calls["n"] == 2
    assert summary["events_by_type"] == {"book": 1, "trade": 1}
    assert summary["marks"] == {PAIR: pytest.approx(99.0)}

    with pytest.raises(ReplayError):
        normalize_event({"type": "not_a_type", "pair": PAIR})
    with pytest.raises(ReplayError):
        normalize_event({"type": "trade", "pair": PAIR, "price": 1.0, "size": -1.0})
    with pytest.raises(ReplayError):
        run_replay(events, strict=True)


def test_replay_runner_can_be_stepped_incrementally_and_summary_is_side_effect_free():
    runner = ReplayRunner(scripted_events(), strategy=make_scripted_strategy({"bought": False, "sold": False}),
                          venue=mk_venue())
    assert runner.summary()["events_processed"] == 0
    first = runner.step()
    assert first is not None and first["event_index"] == 0
    assert runner.cursor == 1 and runner.summary()["events_processed"] == 1
    rest = runner.run()
    assert rest["events_processed"] == 5 and rest["fills"] == 2
    assert runner.step() is None
    assert rest == runner.summary()
    assert rest == run_replay(scripted_events(),
                              strategy=make_scripted_strategy({"bought": False, "sold": False}),
                              venue=mk_venue())


# ===========================================================================
# Replay driven by the real ExecutionEngine (wait-order advance hook + auto poll)
# ===========================================================================
def test_replay_engine_drives_post_only_entry_stop_trigger_and_exit(cfg, calib, tmp_path):
    venue = PaperVenue(cfg, books={PAIR: mk_book(bid=99.99, ask=100.01, bid_size=500.0,
                                                ask_size=500.0, ts_ms=0)})
    state = make_state(cfg, equity=10_000.0, regime="quiet-range")
    audit = AuditLog(tmp_path / "audit.jsonl")
    engine = ExecutionEngine(cfg, calib, state, audit, venue, sleep=lambda _s: None,
                             run_id="replay-engine-e2e")
    events = [
        {"type": "book", "pair": PAIR, "ts_ms": 0,
         "bids": [[99.99, 500.0]], "asks": [[100.01, 500.0]]},
        # Sell print at 100.00 fills the post-only entry (placed inside the spread).
        {"type": "trade", "pair": PAIR, "ts_ms": 1000, "price": 100.00, "size": 0.5, "side": "SELL"},
        # Book drops through the protective stop (stop 99.0, limit 98.505):
        # triggered by the quote, limit is below the bid so it rests (non-fill).
        {"type": "book", "pair": PAIR, "ts_ms": 2000,
         "bids": [[98.40, 500.0]], "asks": [[98.50, 500.0]]},
        # Buy print at the resting stop limit fills it as maker.
        {"type": "trade", "pair": PAIR, "ts_ms": 2500, "price": 98.505, "size": 0.5, "side": "BUY"},
        {"type": "candle", "pair": PAIR, "ts_ms": 3000,
         "open": 98.50, "high": 98.70, "low": 98.40, "close": 98.60, "volume": 1.0},
    ]
    submitted = {"done": False}

    def strategy(ctx):
        if not submitted["done"] and ctx.event["type"] == "book":
            submitted["done"] = True
            res = ctx.engine.submit_entry(PAIR, "BUY", 0.5, 100.0, 99.0, regime="quiet-range")
            return {"status": res.status, "filled_qty": res.filled_qty,
                    "avg_fill_price": res.avg_fill_price}
        return None

    summary = run_replay(events, venue=venue, engine=engine, strategy=strategy, auto_poll_engine=True)

    assert summary["events_processed"] == 5 and summary["event_steps"] == 4  # ts=1000 consumed in wait
    assert summary["strategy_steps"] == 4
    assert summary["error_count"] == 0, summary["errors"]
    first = summary["steps"][0]
    assert first["output"] == {"status": "filled", "filled_qty": 0.5, "avg_fill_price": 100.0}
    assert [c["event_index"] for c in first["consumed_during_wait"]] == [1]
    assert first["consumed_during_wait"][0]["fills_added"] == 1
    assert first["fills_added"] == 1 and first["fills"][0]["client_id"].endswith("-BTC-USD-BUY-1-0")

    # The protective stop was triggered by the book drop, rested, then filled at 98.505.
    assert state.positions == {}
    closed = engine.closed_positions
    assert len(closed) == 1
    assert closed[0].qty == pytest.approx(0.0)  # engine decrements pos.qty as the stop fills
    assert closed[0].stop_qty == pytest.approx(0.5)
    assert closed[0].stop_filled_qty == pytest.approx(0.5)
    assert closed[0].avg_entry == pytest.approx(100.0)
    assert closed[0].exit_avg_price == pytest.approx(98.505)
    assert closed[0].exit_confirmed is True
    assert closed[0].stop_state == "CLOSED"

    fee_entry = 0.5 * 100.0 * cfg.maker_fee_bps_assumed / 10000.0
    fee_exit = 0.5 * 98.505 * cfg.maker_fee_bps_assumed / 10000.0
    expected_pnl = (98.505 - 100.0) * 0.5 - fee_entry - fee_exit
    assert summary["held"] == {}
    assert summary["fills"] == 2 and summary["taker_fills"] == 0
    assert summary["orders_filled"] == 2 and summary["open_orders_at_end"] == 0
    assert summary["fees_paid_usd"] == pytest.approx(fee_entry + fee_exit)
    assert summary["pnl_usd"] == pytest.approx(expected_pnl)
    assert summary["events_by_type"] == {"book": 2, "trade": 2, "candle": 1}

    # The stop order view kept trigger_status STOP_TRIGGERED through to the fill.
    stop_orders = [o for o in summary["orders"] if o["trigger_status"] == "STOP_TRIGGERED"]
    assert len(stop_orders) == 1 and stop_orders[0]["state"] == "FILLED"

    report = engine.end_session()
    assert report["trades"] == 1
    assert report["reconciled"] is True and report["reconcile_delta_usd"] == pytest.approx(0.0)
    assert audit.verify() == (True, [])


def test_replay_wait_order_timeout_cancels_unfilled_entry_via_engine(cfg, calib, tmp_path):
    venue = PaperVenue(cfg, books={PAIR: mk_book(bid=99.99, ask=100.01, bid_size=500.0,
                                                ask_size=500.0, ts_ms=0)})
    state = make_state(cfg, equity=10_000.0, regime="quiet-range")
    audit = AuditLog(tmp_path / "audit.jsonl")
    engine = ExecutionEngine(cfg, calib, state, audit, venue, sleep=lambda _s: None,
                             run_id="replay-engine-timeout")
    # The next event after the entry is far beyond the maker timeout: wait_order
    # must cancel the post-only entry rather than letting a later print fill it.
    events = [
        {"type": "book", "pair": PAIR, "ts_ms": 0,
         "bids": [[99.99, 500.0]], "asks": [[100.01, 500.0]]},
        {"type": "book", "pair": PAIR, "ts_ms": 10_000_000,
         "bids": [[99.99, 500.0]], "asks": [[100.01, 500.0]]},
        {"type": "trade", "pair": PAIR, "ts_ms": 10_000_000, "price": 100.00,
         "size": 0.5, "side": "SELL"},
    ]
    submitted = {"done": False}

    def strategy(ctx):
        if not submitted["done"] and ctx.event["type"] == "book":
            submitted["done"] = True
            res = ctx.engine.submit_entry(PAIR, "BUY", 0.5, 100.0, 99.0, regime="quiet-range")
            return {"status": res.status, "filled_qty": res.filled_qty, "reason": res.reason}
        return None

    summary = run_replay(events, venue=venue, engine=engine, strategy=strategy, auto_poll_engine=True)
    assert summary["events_processed"] == 3 and summary["event_steps"] == 3
    assert summary["error_count"] == 0, summary["errors"]
    first = summary["steps"][0]["output"]
    assert summary["steps"][0]["consumed_during_wait"] == []
    # The post-only entry timed out (simulated 20s < next event at 10,000s).  The
    # engine may then apply its own IOC fallback (a separate order); the cancelled
    # maker order itself must never fill, even on the later print at 100.00.
    entry = next(o for o in summary["orders"] if o["client_id"].endswith("-BTC-USD-BUY-1-0"))
    assert entry["state"] == "CANCELLED" and entry["filled_qty"] == 0.0
    assert venue.get_order(entry["client_id"]).state == OrderState.CANCELLED
    assert first["status"] != "unknown"
    assert not [f for f in venue.fills if f.client_id == entry["client_id"]]
    assert not [f for f in summary["fills_log"] if f["client_id"] == entry["client_id"]]
    assert state.working_entries == {} and state.pending_entries == {}
    assert audit.verify() == (True, [])
