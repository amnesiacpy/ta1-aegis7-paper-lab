import copy

import pytest

from ta1.attribution import TradeAttribution, summarize_attribution
from ta1.marketdata import DataQualityController
from tests.conftest import make_book, make_state


def test_attribution_identity_and_signs():
    t = TradeAttribution(pair="BTC-USD", side="BUY", qty=2, entry_mid=100, exit_mid=101,
                         entry_price=100.1, exit_price=100.9, fee_usd=0.5,
                         entry_half_spread_usd=0.05, exit_half_spread_usd=0.05, other_usd=0.02)
    assert t.p_gross == pytest.approx(2.0)
    assert t.c_spread == pytest.approx(0.1)
    assert t.c_slippage == pytest.approx(0.4)
    assert t.p_net == pytest.approx(2.0 - 0.5 - 0.1 - 0.4 - 0.02)
    s = summarize_attribution([t])
    assert s["p_net"] == pytest.approx(t.p_net)
    assert s["identity_ok"] is True


def test_marketdata_warmup_sequence_and_g9_application(cfg):
    c = DataQualityController(cfg)
    b = make_book()
    now = 1_000_000.0
    assert not c.ok("BTC-USD")
    assert c.on_snapshot("BTC-USD", b, seq=100, now_ms=now)
    # During 30s warmup, valid level2 does not let entries through yet.
    assert c.on_level2("BTC-USD", 101, b.bids, b.asks, ts_ms=now + 1000, now_ms=now + 1000) is False
    assert not c.ok("BTC-USD")
    assert c.on_level2("BTC-USD", 102, b.bids, b.asks, ts_ms=now + 31_000, now_ms=now + 31_000) is True
    assert c.ok("BTC-USD")
    st = make_state(cfg)
    c.apply_to_state(st, now_ms=now + 31_000)
    assert st.data_quality["BTC-USD"] is True


def test_marketdata_sequence_gap_requires_snapshot(cfg):
    c = DataQualityController(cfg)
    b = make_book(); now = 0.0
    c.on_snapshot("BTC-USD", b, seq=1, now_ms=now)
    c.on_level2("BTC-USD", 2, b.bids, b.asks, now_ms=31_000)
    assert c.ok("BTC-USD")
    assert c.on_level2("BTC-USD", 4, b.bids, b.asks, now_ms=32_000) is False
    assert not c.ok("BTC-USD")
    assert c.on_level2("BTC-USD", 5, b.bids, b.asks, now_ms=33_000) is False  # must wait for snapshot
    assert c.on_snapshot("BTC-USD", b, seq=6, now_ms=34_000)
    assert c.on_level2("BTC-USD", 7, b.bids, b.asks, now_ms=65_000) is True


def test_marketdata_crossed_ts_divergence_rest_mismatch(cfg):
    c = DataQualityController(cfg)
    b = make_book(); now = 0.0
    c.on_snapshot("BTC-USD", b, seq=1, now_ms=now)
    assert c.on_level2("BTC-USD", 2, [(101, 1)], [(100, 1)], now_ms=31_000) is False  # crossed
    c.on_snapshot("BTC-USD", b, seq=3, now_ms=32_000)
    assert c.on_level2("BTC-USD", 4, b.bids, b.asks, ts_ms=100_000, now_ms=32_000) is False  # divergence
    c.on_snapshot("BTC-USD", b, seq=5, now_ms=33_000)
    assert c.on_level2("BTC-USD", 6, b.bids, b.asks, now_ms=33_000,
                       rest_best_bid=98.0, rest_best_ask=100.01) is False  # REST/WS disagreement
    c.on_snapshot("BTC-USD", b, seq=7, now_ms=40_000)
    assert c.on_level2("BTC-USD", 8, b.bids, b.asks, now_ms=70_000) is True


def test_marketdata_staleness_and_three_stale_halt(cfg):
    c = DataQualityController(cfg)
    b = make_book()
    t = 0.0
    for i in range(3):
        c.on_snapshot("BTC-USD", b, seq=100 * i + 1, now_ms=t)
        c.on_level2("BTC-USD", 100 * i + 2, b.bids, b.asks, now_ms=t + 31_000)
        assert c.ok("BTC-USD")
        c.check_staleness(now_ms=t + 42_000)  # > 10s stale; one event
        assert not c.ok("BTC-USD")
        t += 60_000.0
    assert len(c.pairs["BTC-USD"].stale_events_ms) == 3
    assert c.halt_required is True
    assert c.on_snapshot("BTC-USD", b, seq=999, now_ms=t)
    assert c.on_level2("BTC-USD", 1000, b.bids, b.asks, now_ms=t + 31_000)
    # Quality can recover, but the 3-stale halt flag remains for the operator/engine.
    assert c.ok("BTC-USD")
    assert c.halt_required is True


def test_F13_latency_adjusted_timestamp_divergence(cfg):
    c = DataQualityController(cfg)
    b = make_book()
    c.on_snapshot("BTC-USD", b, seq=1, now_ms=0)
    # First accepted message: 200 ms event age, establishes a latency baseline.
    assert c.on_level2("BTC-USD", 2, b.bids, b.asks, ts_ms=30_800, now_ms=31_000) is True
    # 800 ms event age against a ~200 ms baseline => 600 ms adjusted divergence > 500 ms.
    assert c.on_level2("BTC-USD", 3, b.bids, b.asks, ts_ms=30_200, now_ms=31_000) is False
    # A fresh ~200 ms sample is accepted again.
    assert c.on_level2("BTC-USD", 4, b.bids, b.asks, ts_ms=30_900, now_ms=31_100) is True
