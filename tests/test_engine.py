import copy
from collections import Counter

import pytest

from ta1.models import Order, OrderAck, OrderState, Position, Side
from ta1.engine import EntryResult
from ta1.operator import OperatorNotifier
from tests.conftest import make_book, make_state


def test_full_entry_stop_placement_and_client_id(cfg, make_engine):
    eng, sim, st, audit = make_engine()
    r = eng.submit_entry("BTC-USD", "BUY", 5.0, 100.0, 99.0, regime="quiet-range")
    assert r.status == "filled" and r.filled_qty == 5.0 and r.avg_fill_price == 100.0
    cid = r.client_ids[0]
    assert cid == f"{eng.run_id}-BTC-USD-BUY-1-0"
    pos = st.positions["BTC-USD"]
    assert pos.qty == 5.0 and pos.stop_price == 99.0 and pos.stop_state == "ACTIVE"
    assert pos.stop_qty == 5.0
    stop_view = sim.get_order(pos.stop_client_id)
    assert stop_view is not None and stop_view.state == OrderState.WORKING
    assert stop_view.raw["limit_price"] == pytest.approx(99.0 * (1 - 50 / 10000))  # F-33
    assert stop_view.raw["stop_price"] == 99.0
    assert stop_view.raw["side"] == "SELL"
    rows = audit.records(eng.run_id)
    orders = [x for x in rows if x["action"] == "order" and "outcome" in x]
    assert len(orders) == 1 and orders[0]["outcome"] == "full"
    assert orders[0]["client_id"] == cid
    assert orders[0]["intent"] == "entry"
    stop_rows = [x for x in rows if x["action"] == "order" and x.get("role") == "stop"]
    assert stop_rows and stop_rows[0]["intent"] == "stop"
    # F-06 / side + intent_seq + slice index in the client id
    assert "-BUY-1-0" in cid and "-0" in cid
    assert audit.verify() == (True, [])


def test_F06_sliced_entry_stop_resize_path(cfg, make_engine):
    eng, sim, st, audit = make_engine(equity=50_000.0, plan=[0.4], stop_limit_to_held=True)
    sim.set_book("BTC-USD", make_book(size=5000.0))
    r = eng.submit_entry("BTC-USD", "BUY", 25.0, 100.0, 99.0, regime="quiet-range")
    assert r.status == "filled" and r.filled_qty == pytest.approx(25.0)
    pos = st.positions["BTC-USD"]
    assert pos.qty == pytest.approx(25.0)
    assert pos.stop_state == "ACTIVE" and pos.stop_qty == pytest.approx(25.0)
    assert pos.stop_price == 99.0
    # The first child was partial (2.5), so the first stop could only cover 2.5;
    # later fills had to cancel/replace quantity only, never widen price.
    stop_views = [v for cid, v in sim.orders.items() if sim._roles.get(cid) == "stop"]
    assert len(stop_views) >= 2
    assert all(v.raw["stop_price"] == 99.0 for v in stop_views)
    assert min(v.raw["qty"] for v in stop_views) == pytest.approx(2.5)
    assert max(v.raw["qty"] for v in stop_views) == pytest.approx(25.0)
    latest = sim.get_order(pos.stop_client_id)
    assert latest.raw["qty"] == pytest.approx(25.0) and latest.state == OrderState.WORKING
    rows = [x for x in audit.records(eng.run_id) if x["action"] == "order" and "outcome" in x]
    # 5 maker attempts: partial first (2.5), then 4 full children incl. 3.75 residual.
    assert [x["outcome"] for x in rows] == ["partial", "full", "full", "full", "full"]
    assert rows[0]["client_id"].endswith("-BTC-USD-BUY-1-0")
    assert rows[-1]["client_id"].endswith("-BTC-USD-BUY-1-4")
    assert rows[0]["fill_fraction"] == pytest.approx(0.4)
    assert rows[0]["filled_qty"] == pytest.approx(2.5)


def test_partial_single_resubmits_residual_as_fresh_child(cfg, make_engine):
    eng, sim, st, audit = make_engine(equity=10_000.0, plan=[0.4])
    r = eng.submit_entry("BTC-USD", "BUY", 5.0, 100.0, 99.0, regime="quiet-range")
    assert r.status == "filled" and r.filled_qty == pytest.approx(5.0)
    rows = [x for x in audit.records(eng.run_id) if x["action"] == "order" and "outcome" in x]
    assert [x["outcome"] for x in rows] == ["partial", "full"]
    assert rows[0]["filled_qty"] == pytest.approx(2.0) and rows[1]["filled_qty"] == pytest.approx(3.0)
    assert rows[0]["client_id"].endswith("-BUY-1-0")
    assert rows[1]["client_id"].endswith("-BUY-1-1")
    assert st.positions["BTC-USD"].qty == pytest.approx(5.0)
    assert st.positions["BTC-USD"].stop_qty == pytest.approx(5.0)


def test_no_fill_cancel_logs_near_miss_and_no_position(cfg, make_engine):
    eng, sim, st, audit = make_engine(equity=10_000.0, plan=[0.0])
    sim.ioc_fill_fraction = 0.0  # disable IOC fallback for this pure no-fill test
    r = eng.submit_entry("BTC-USD", "BUY", 5.0, 100.0, 99.0, regime="quiet-range")
    assert r.status == "cancelled" and r.filled_qty == 0
    assert "BTC-USD" not in st.positions
    assert not [v for cid, v in sim.orders.items() if sim._roles.get(cid) == "stop"]
    rows = [x for x in audit.records(eng.run_id) if x["action"] == "order" and "outcome" in x]
    assert len(rows) == 1 and rows[0]["outcome"] == "cancelled"
    assert rows[0]["near_miss"] is True
    assert rows[0]["stop_state"] == "NONE"
    assert st.e_reserved() == 0


def test_ioc_fallback_after_maker_timeout(cfg, make_engine):
    eng, sim, st, audit = make_engine(equity=10_000.0, plan=[0.0])
    r = eng.submit_entry("BTC-USD", "BUY", 5.0, 100.0, 99.0, regime="quiet-range")
    assert r.status == "filled" and r.filled_qty == pytest.approx(5.0)
    assert "BTC-USD" in st.positions and st.positions["BTC-USD"].stop_qty == pytest.approx(5.0)
    rows = audit.records(eng.run_id)
    maker = [x for x in rows if x["action"] == "order" and "outcome" in x]
    ioc = [x for x in rows if x["action"] == "order" and x.get("execution") == "ioc_fallback"]
    assert len(maker) == 1 and maker[0]["outcome"] == "cancelled" and maker[0]["near_miss"] is True
    assert len(ioc) == 1 and ioc[0]["result"] == "filled" and "outcome" not in ioc[0]
    assert ioc[0]["intent"] == "entry" and ioc[0]["role"] == "entry_ioc"


def test_P2a_join_offset_applied(cfg, calib, make_engine):
    cal = copy.deepcopy(calib)
    cal.join_offset_bps = {"BTC-USD": 2.0}
    eng, sim, st, audit = make_engine(equity=10_000.0, calib_override=cal)
    r = eng.submit_entry("BTC-USD", "BUY", 5.0, 100.0, 99.0, regime="quiet-range")
    assert r.status == "filled"
    expected = round(99.99 * (1 - 2.0 / 10000.0), 10)
    assert r.avg_fill_price == pytest.approx(expected)
    assert st.positions["BTC-USD"].avg_entry == pytest.approx(expected)


def test_stop_exit_requires_fill_confirmation(cfg, make_engine):
    eng, sim, st, audit = make_engine(equity=1000.0)
    r = eng.submit_entry("BTC-USD", "BUY", 0.4, 100.0, 99.0, regime="quiet-range")
    assert r.status == "filled"
    pos = st.positions["BTC-USD"]
    assert pos.exit_confirmed is False  # triggered stop is not a close
    sim.trigger_stop("BTC-USD")
    assert eng.poll_position_exits() == 1
    assert "BTC-USD" not in st.positions
    closed = eng.closed_positions[0]
    assert closed.exit_confirmed is True
    assert closed.exit_avg_price == pytest.approx(99.0 * (1 - 50 / 10000))
    close_rows = [x for x in audit.records(eng.run_id) if x["action"] == "close"]
    assert close_rows and close_rows[-1]["exit_confirmed"] is True
    report = eng.end_session()
    assert report["trades"] == 1
    for k in ["reconciled", "reconcile_delta_usd", "halted_by", "target", "target_reached", "shortfall",
              "attribution", "gates_blocked", "max_drawdown", "win_rate"]:
        assert k in report
    assert report["reconciled"] is True
    # Synthetic public demo benchmark (10,000) versus 1,000 simulated equity.
    assert report["target_reached"] is False and report["shortfall"] == pytest.approx(9000.0)
    assert audit.verify() == (True, [])


def test_F26_no_trade_bucket_before_slicer(cfg, calib, make_engine):
    cal = copy.deepcopy(calib)
    cal.no_trade_buckets = ["BTC-USD|quiet-range|spread:2-5"]
    eng, sim, st, audit = make_engine(equity=50_000.0, calib_override=cal)
    sim.set_book("BTC-USD", make_book(size=5000.0))
    r = eng.submit_entry("BTC-USD", "BUY", 25.0, 100.0, 99.0, regime="quiet-range")
    assert r.status == "skipped" and r.reason == "no_trade_bucket"
    assert len(sim.orders) == 0
    skip = [x for x in audit.records(eng.run_id) if x["action"] == "skip"]
    assert skip and skip[0]["reason"] == "no_trade_bucket"
    assert skip[0]["intent_seq"] == 1
    assert skip[0]["equity_before"] == 50000.0 and skip[0]["equity_after"] == 50000.0  # F-36


def test_gate_block_audited_and_no_order(cfg, make_engine):
    eng, sim, st, audit = make_engine()
    sim.set_book("BTC-USD", make_book(size=10.0))  # thin -> G7
    r = eng.submit_entry("BTC-USD", "BUY", 5.0, 100.0, 99.0, regime="quiet-range")
    assert r.status == "blocked" and r.gate == "G7"
    assert len(sim.orders) == 0
    gated = [x for x in audit.records(eng.run_id) if x["action"] == "gate_check"]
    assert gated[-1]["gate"] == "G7" and gated[-1]["result"] == "blocked"
    assert "book too thin" in gated[-1]["reason"]


def test_F07_unknown_submission_blocks_resubmission(cfg, make_engine):
    eng, sim, st, audit = make_engine()
    orig = sim.place_post_only
    def boom(*a, **k):
        raise TimeoutError("simulated ambiguous 5xx/timeout")
    sim.place_post_only = boom
    r = eng.submit_entry("BTC-USD", "BUY", 5.0, 100.0, 99.0, regime="quiet-range")
    assert r.status == "unknown"
    assert len(st.pending_entries) == 1
    order = next(iter(st.pending_entries.values()))
    assert order.state == OrderState.UNKNOWN
    rows = [x for x in audit.records(eng.run_id) if x["action"] == "order"]
    assert rows and "outcome" not in rows[-1] and "unknown" in rows[-1]["reason"]
    # A second intent for the same pair/side is blocked while the mutation is unresolved.
    r2 = eng.submit_entry("BTC-USD", "BUY", 5.0, 100.0, 99.0, regime="quiet-range")
    assert r2.status == "blocked" and r2.gate == "ENGINE"
    assert len([v for v in sim.orders.values() if sim._roles.get(v.client_id) == "entry"]) == 0


def test_intent_seq_increments_and_unique_ids_for_next_intent(cfg, make_engine):
    eng, sim, st, audit = make_engine()
    r1 = eng.submit_entry("BTC-USD", "BUY", 5.0, 100.0, 99.0, regime="quiet-range")
    r2 = eng.submit_entry("ETH-USD", "BUY", 0.05, 100.0, 99.0, regime="quiet-range")
    assert r1.client_ids[0].endswith("-BTC-USD-BUY-1-0")
    assert r2.client_ids[0].endswith("-ETH-USD-BUY-2-0")
    assert r1.client_ids[0] != r2.client_ids[0]
    # Audit is still a valid chain after two intents.
    assert audit.verify() == (True, [])
    assert eng.intent_seq == 2


def test_operator_notified_on_flatten(cfg, make_engine):
    eng, sim, st, audit = make_engine(equity=1000.0)
    r = eng.submit_entry("BTC-USD", "BUY", 0.4, 100.0, 99.0, regime="quiet-range")
    assert r.status == "filled"
    sent = []
    class Notifier:
        def notify(self, reason, payload):
            sent.append((reason, payload))
            return True
    eng.notifier = Notifier()
    eng.flatten_all("unit-test halt")
    assert st.halted is True
    assert st.positions == {}
    assert sent and sent[-1][0] == "flatten_all"
    assert any(x["action"] == "halt" for x in audit.records(eng.run_id))
    assert st.api_unhealthy is False  # notifier failure is nonblocking


def test_F22_three_consecutive_api_errors_flatten_and_halt(cfg, make_engine):
    eng, sim, st, audit = make_engine(equity=1000.0)
    assert eng.note_api_error("market", "one") == 1
    assert eng.note_api_error("order", "two") == 2
    assert not st.halted
    assert eng.note_api_error("reconcile", "three") == 3
    assert st.halted is True
    rows = audit.records(eng.run_id)
    assert any(r["action"] == "halt" and "3 consecutive API errors" in (r.get("reason") or "") for r in rows)


def test_stop_triggered_without_exit_fill_escalates_after_timeout(cfg, make_engine):
    eng, sim, st, audit = make_engine(equity=1000.0)
    r = eng.submit_entry("BTC-USD", "BUY", 0.4, 100.0, 99.0, regime="quiet-range")
    pos = st.positions["BTC-USD"]
    stop_view = sim.get_order(pos.stop_client_id)
    stop_view.raw["trigger_status"] = "STOP_TRIGGERED"
    pos.stop_triggered_ts = eng.clock() - 31.0
    closed = eng.poll_position_exits()
    assert closed == 1 and "BTC-USD" not in st.positions
    rows = audit.records(eng.run_id)
    assert any(r["action"] == "alert" and "stop-limit exit not filled" in (r.get("reason") or "") for r in rows)
    assert any(r["action"] == "close" and r.get("reason") == "stop_exit_timeout" for r in rows)


def test_F17_end_session_flatten_flag(cfg, make_engine):
    eng, sim, st, audit = make_engine(equity=1000.0)
    r = eng.submit_entry("BTC-USD", "BUY", 0.4, 100.0, 99.0, regime="quiet-range")
    old = eng.cfg.flatten_at_session_end
    eng.cfg.flatten_at_session_end = True
    try:
        report = eng.end_session()
    finally:
        eng.cfg.flatten_at_session_end = old
    assert st.positions == {}
    assert report["reconciled"] is True
    assert report["trades"] == 1
    assert sim.held.get("BTC-USD", 0.0) == pytest.approx(0.0)


def test_end_session_no_flatten_keeps_position(cfg, make_engine):
    eng, sim, st, audit = make_engine(equity=1000.0)
    eng.submit_entry("BTC-USD", "BUY", 0.4, 100.0, 99.0, regime="quiet-range")
    report = eng.end_session()
    assert "BTC-USD" in st.positions
    assert report["reconciled"] is True


def test_stop_rejection_forces_emergency_close(cfg, make_engine):
    eng, sim, st, audit = make_engine(equity=1000.0)
    def reject(*a, **k):
        return OrderAck(None, OrderState.REJECTED, error="simulated stop rejection")
    sim.place_stop_limit = reject
    r = eng.submit_entry("BTC-USD", "BUY", 0.4, 100.0, 99.0, regime="quiet-range")
    assert "BTC-USD" not in st.positions
    assert len(eng.closed_positions) == 1 and eng.closed_positions[0].exit_confirmed is True
    rows = audit.records(eng.run_id)
    assert any(x["action"] == "close" and "stop_unconfirmed" in (x.get("reason") or "") for x in rows)


def test_duplicate_submission_is_idempotent(cfg, make_engine):
    eng, sim, st, audit = make_engine(equity=1000.0)
    cid = "idempotency-test-cid"
    a = sim.place_post_only("BTC-USD", Side.BUY, 0.4, 100.0, cid)
    b = sim.place_post_only("BTC-USD", Side.BUY, 0.4, 100.0, cid)
    assert a.order_id == b.order_id
    assert len(sim.orders) == 1
    sim.wait_order(cid, 1.0)
    assert sim.held["BTC-USD"] == pytest.approx(0.4)


def test_ambiguous_ack_is_unknown_and_blocks_resubmission(cfg, make_engine):
    eng, sim, st, audit = make_engine()
    orig = sim.place_post_only
    def ambiguous(*a, **k):
        return OrderAck(None, OrderState.UNKNOWN, error="simulated 503")
    sim.place_post_only = ambiguous
    r = eng.submit_entry("BTC-USD", "BUY", 5.0, 100.0, 99.0, regime="quiet-range")
    assert r.status == "unknown"
    assert len(st.pending_entries) == 1
    order = next(iter(st.pending_entries.values()))
    assert order.state == OrderState.UNKNOWN
    r2 = eng.submit_entry("BTC-USD", "BUY", 5.0, 100.0, 99.0, regime="quiet-range")
    assert r2.status == "blocked" and r2.gate == "ENGINE"
    assert not [v for v in sim.orders.values() if sim._roles.get(v.client_id) == "entry"]
    # Ambiguous UNKNOWN is never dropped/released by end_session.
    report = eng.end_session()
    assert len(st.pending_entries) == 1 and st.e_reserved() > 0
    assert report["reconciled"] is False


def test_post_ack_nonterminal_view_is_unknown_and_blocks(cfg, make_engine):
    from ta1.venue import VenueOrderView
    eng, sim, st, audit = make_engine()
    cid = "placeholder"
    def wait_working(c, timeout):
        return VenueOrderView(client_id=c, order_id="sim-working", state=OrderState.WORKING)
    orig = sim.wait_order
    sim.wait_order = wait_working
    r = eng.submit_entry("BTC-USD", "BUY", 5.0, 100.0, 99.0, regime="quiet-range")
    assert r.status == "unknown"
    assert st.api_unhealthy is True
    assert len(st.working_entries) == 1
    r2 = eng.submit_entry("BTC-USD", "BUY", 5.0, 100.0, 99.0, regime="quiet-range")
    assert r2.status == "blocked" and r2.gate == "ENGINE"
    # The working order is only released after cancellation is venue-confirmed.
    report = eng.end_session()
    assert not st.working_entries and not st.pending_entries
    assert st.e_reserved() == 0
    assert report["reconciled"] is False


def test_rejected_child_status_is_preserved(cfg, make_engine):
    eng, sim, st, audit = make_engine()
    sim.place_post_only = lambda *a, **k: OrderAck(None, OrderState.REJECTED, error="simulated 400")
    r = eng.submit_entry("BTC-USD", "BUY", 5.0, 100.0, 99.0, regime="quiet-range")
    assert r.status == "rejected"
    rows = [x for x in audit.records(eng.run_id) if x["action"] == "order"]
    assert rows and rows[-1]["outcome"] == "rejected"


def test_cancelled_stop_is_reprotected_at_same_price(cfg, make_engine):
    eng, sim, st, audit = make_engine(equity=1000.0)
    eng.submit_entry("BTC-USD", "BUY", 0.4, 100.0, 99.0, regime="quiet-range")
    pos = st.positions["BTC-USD"]
    old_cid = pos.stop_client_id
    sim.cancel_order(client_id=old_cid)
    assert sim.get_order(old_cid).state == OrderState.CANCELLED
    eng.poll_position_exits()
    assert "BTC-USD" in st.positions
    pos = st.positions["BTC-USD"]
    assert pos.stop_state == "ACTIVE"
    assert pos.stop_client_id != old_cid
    assert pos.stop_price == 99.0 and pos.stop_qty == pytest.approx(0.4)
    new_view = sim.get_order(pos.stop_client_id)
    assert new_view is not None and new_view.state == OrderState.WORKING
    assert new_view.raw["stop_price"] == 99.0
    assert any("re-placing at same price" in (r.get("reason") or "") for r in audit.records(eng.run_id))


def test_partial_stop_fill_then_timeout_cancels_stop_and_closes_only_remainder(cfg, make_engine):
    eng, sim, st, audit = make_engine(equity=1000.0)
    eng.submit_entry("BTC-USD", "BUY", 0.4, 100.0, 99.0, regime="quiet-range")
    pos = st.positions["BTC-USD"]
    stop_cid = pos.stop_client_id
    sv = sim.get_order(stop_cid)
    # Simulate 0.15 of 0.4 filled at the stop while the order remains WORKING.
    sv.filled_qty = 0.15
    sv.avg_fill_price = 99.0 * (1 - 50 / 10000)
    sv.raw["trigger_status"] = "STOP_TRIGGERED"
    sim.held["BTC-USD"] = 0.25
    eng.poll_position_exits()
    pos = st.positions["BTC-USD"]
    assert pos.qty == pytest.approx(0.25)
    assert pos.stop_state == "EXIT_SUBMITTED"
    assert pos.exit_confirmed is False
    # Force stop-exit timeout, then poll: must cancel old stop before market close.
    pos.stop_triggered_ts = eng.clock() - 31.0
    eng.poll_position_exits()
    assert "BTC-USD" not in st.positions
    assert sv.state == OrderState.CANCELLED
    assert sim.held.get("BTC-USD", 0.0) == pytest.approx(0.0)
    close_rows = [r for r in audit.records(eng.run_id) if r["action"] == "close"]
    assert [round(r["qty"], 6) for r in close_rows] == [0.15, 0.25]
    assert any("stop_exit_timeout" in (r.get("reason") or "") for r in close_rows)


def test_stop_placement_exception_does_not_leave_unhalted_naked_position(cfg, make_engine):
    eng, sim, st, audit = make_engine(equity=1000.0)
    def boom(*a, **k):
        raise TimeoutError("simulated stop submit exception")
    sim.place_stop_limit = boom
    r = eng.submit_entry("BTC-USD", "BUY", 0.4, 100.0, 99.0, regime="quiet-range")
    # No exception escapes; ambiguous stop is treated fail-closed (halted, no blind market sell).
    assert st.halted is True
    assert "BTC-USD" in st.positions
    assert sim.held["BTC-USD"] == pytest.approx(0.4)  # no oversell
    rows = audit.records(eng.run_id)
    assert any("stop placement exception" in (x.get("reason") or "") for x in rows)
    assert any("protective stop state unknown" in (x.get("reason") or "") for x in rows)


def test_unprotected_position_beyond_window_is_closed(cfg, make_engine):
    eng, sim, st, audit = make_engine(equity=1000.0)
    eng.submit_entry("BTC-USD", "BUY", 0.4, 100.0, 99.0, regime="quiet-range")
    pos = st.positions["BTC-USD"]
    # Simulate that no stop exists/remains after the entry: no live stop order.
    sim.cancel_order(client_id=pos.stop_client_id)
    pos.stop_client_id = None
    pos.stop_state = "NONE"; pos.stop_qty = 0.0
    pos.opened_ts = eng.clock() - 6.0  # > max_unprotected_sec=5
    closed = eng.poll_position_exits()
    assert closed == 1 and "BTC-USD" not in st.positions
    rows = audit.records(eng.run_id)
    assert any(r["action"] == "close" and r.get("reason") == "unprotected_exposure_breach" for r in rows)


def test_parent_G3_checked_before_slicer(cfg, make_engine):
    # Parent risk = 30 * |100-90| = $300 > $200 budget; each of 4 children = $75 <= $200.
    eng, sim, st, audit = make_engine(equity=40_000.0)
    sim.set_book("BTC-USD", make_book(size=5000.0))
    r = eng.submit_entry("BTC-USD", "BUY", 30.0, 100.0, 90.0, regime="quiet-range")
    assert r.status == "blocked" and r.gate == "G3" and r.reason == "risk per trade"
    assert len(sim.orders) == 0
    gated = [x for x in audit.records(eng.run_id) if x["action"] == "gate_check"]
    assert gated[-1]["gate"] == "G3" and "parent" in gated[-1]["reason"]


def test_agent_cancel_authority_scoped_to_entries(cfg, make_engine):
    eng, sim, st, audit = make_engine(equity=1000.0)
    eng.submit_entry("BTC-USD", "BUY", 0.4, 100.0, 99.0, regime="quiet-range")
    pos = st.positions["BTC-USD"]
    # Protective stop is not an entry; agent-facing cancel must refuse it.
    assert eng.agent_cancel_entry(pos.stop_client_id) is False
    assert sim.get_order(pos.stop_client_id).state == OrderState.WORKING
    assert eng.agent_cancel_all_entries("BTC-USD") is True
    assert sim.get_order(pos.stop_client_id).state == OrderState.WORKING
    # A normal working entry order in this run can be cancelled via the same scope.
    cid = f"{eng.run_id}-ETH-USD-BUY-9-0"
    ack = sim.place_post_only("ETH-USD", Side.BUY, 0.1, 100.0, cid)
    o = Order(client_id=cid, pair="ETH-USD", side=Side.BUY, qty=0.1, price=100.0,
              state=OrderState.WORKING, order_id=ack.order_id, role="entry", intent_seq=9)
    st.working_entries[cid] = o
    assert eng.agent_cancel_entry(cid) is True
    assert sim.get_order(cid).state == OrderState.CANCELLED
    assert cid not in st.working_entries
    assert any("cancel authority refused" in (r.get("reason") or "") for r in audit.records(eng.run_id))


def test_F20_emergency_close_retries_then_halts_with_residual(cfg, make_engine):
    eng, sim, st, audit = make_engine(equity=1000.0)
    eng.submit_entry("BTC-USD", "BUY", 0.4, 100.0, 99.0, regime="quiet-range")
    stop_cid = st.positions["BTC-USD"].stop_client_id
    sim.ioc_fill_fraction = 0.0  # market IOC never fills
    eng.flatten_all("retry-test")
    assert st.halted is True
    assert "BTC-USD" in st.positions
    assert st.positions["BTC-USD"].qty == pytest.approx(0.4)
    assert sim.held["BTC-USD"] == pytest.approx(0.4)  # stop cancelled, no oversell, no fill
    assert sim.get_order(stop_cid).state == OrderState.CANCELLED
    rows = audit.records(eng.run_id)
    attempts = [r for r in rows if "emergency close attempt" in (r.get("reason") or "")]
    assert len(attempts) == cfg.emergency_close_attempts
    assert any(r["action"] == "halt" and r.get("reason") == "unprotected_residual" for r in rows)
    report = eng.final_report()
    assert report["halted_by"] == "unprotected_residual"


def test_missing_regime_blocks_proposal(cfg, make_engine):
    eng, sim, st, audit = make_engine(equity=1000.0)
    st.regimes.pop("BTC-USD", None)
    r = eng.submit_entry("BTC-USD", "BUY", 0.4, 100.0, 99.0)
    assert r.status == "blocked" and r.gate == "DQ" and r.reason == "regime unavailable"
    assert len(sim.orders) == 0


def test_v15_delayed_acknowledgement_then_fill(cfg, make_engine):
    """Delayed ack: first view is WORKING with no fill; bounded re-read then FILLED."""
    eng, sim, st, audit = make_engine(equity=1000.0, plan=[1.0])
    orig_wait = sim.wait_order
    orig_get = sim.get_order
    delayed = {"first": False}

    def wait_working_once(cid, timeout):
        if not delayed["first"]:
            delayed["first"] = True
            return orig_get(cid)  # WORKING, without consuming the fill plan
        return orig_wait(cid, timeout)

    def get_later(cid):
        v = orig_get(cid)
        if v is not None and v.state == OrderState.WORKING and delayed["first"]:
            return orig_wait(cid, 1.0)  # fill arrives on the next read
        return v

    sim.wait_order = wait_working_once
    sim.get_order = get_later
    r = eng.submit_entry("BTC-USD", "BUY", 0.4, 100.0, 99.0, regime="quiet-range")
    assert r.status == "filled" and r.filled_qty == pytest.approx(0.4)
    assert "BTC-USD" in st.positions
