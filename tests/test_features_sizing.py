import math

import pytest

from ta1.book import OrderBook
from ta1.features import (
    composite_score, entry_allowed, microprice_edge, obi, orderflow_toxicity,
    realized_vol, realized_vol_series, regime_label, sign_consistent, trade_flow_imbalance, trade_intensity,
    trend_tstat, zscore,
)
from ta1.sizing import size
from tests.conftest import make_book


def test_sizing_vol_scaling_never_up_and_caps(cfg):
    # risk $0.5/unit, entry 100, stop 90 => base 0.5 at equity 1000
    q25 = size(1000, 100, 90, 25.0, cfg, 10_000)
    q100 = size(1000, 100, 90, 100.0, cfg, 10_000)
    q5 = size(1000, 100, 90, 5.0, cfg, 10_000)
    assert q25 == pytest.approx(0.5)
    assert q100 == pytest.approx(0.125)  # 0.125x scaling; no artificial 50% floor
    assert q5 == pytest.approx(q25)  # k clipped at 1.0; never scales up
    # position cap: 10% of 1000 / 100 = 1.0
    assert size(1000, 100, 99.99, 25.0, cfg, 10_000) <= 1.0 + 1e-12
    # book-share cap: depth 2000 * 1% = $20 / 100 = 0.2 units
    assert size(10_000, 100, 90, 25.0, cfg, 2000) == pytest.approx(0.2)
    assert size(1000, 100, 100, 25.0, cfg, 10_000) == 0.0


def test_book_depth_usd_vs_depth_slope_distinct():
    b = OrderBook([(100, 1), (99, 2), (90, 1)], [(101, 1), (102, 2), (110, 1)])
    assert b.spread_bps() == pytest.approx((101 - 100) / 100.5 * 10000)
    # 100 bps band includes bids >=99.45 and asks <=102.01 (best ask 101 + 100 bps)
    assert b.depth_usd(100) == pytest.approx(100 * 1 + 99 * 2 + 101 * 1 + 102 * 2)
    assert b.depth_usd(0) == pytest.approx(100 * 1 + 101 * 1)
    # Levels must sit inside the 25-bps feature window for a slope to exist.
    sb = OrderBook([(100, 1), (99.9, 2), (99.8, 3)], [(100.1, 1), (100.2, 2), (100.3, 3)])
    slope = sb.depth_slope()
    assert slope > 0
    assert slope != sb.depth_usd(25)  # units differ: quantity per bp vs USD notional


def test_book_imbalance_microprice_and_validity():
    b = OrderBook([(100, 3), (99, 1)], [(101, 1), (102, 3)])
    assert b.imbalance(1) == pytest.approx(0.5)
    assert b.imbalance(2) == pytest.approx(0.0)
    assert b.microprice() == pytest.approx((100 * 1 + 101 * 3) / 4)
    assert microprice_edge(b) == pytest.approx(0.25)
    assert obi(b, 1) == 0.5
    assert b.is_valid()
    crossed = OrderBook([(101, 1)], [(100, 1)])
    assert not crossed.is_valid()
    empty = OrderBook([], [])
    assert not empty.is_valid()


def test_realized_vol_annualized():
    closes = [100.0 + (0.5 if i % 2 else 0.0) for i in range(61)]
    v = realized_vol(closes)
    assert v > 0
    assert realized_vol([100] * 10) == 0.0
    assert realized_vol([100]) == 0.0


def test_realized_vol_series_per_30m_bar():
    closes = [100.0 + (0.5 if i % 2 else 0.0) + 0.01 * i for i in range(121)]
    series = realized_vol_series(closes, 30)
    assert len(series) == 4
    assert all(v > 0 for v in series)
    assert realized_vol_series(closes[:20], 30) == []


def _uptrend(n=61):
    return [100 + 0.40 * i + 0.08 * math.sin(i) for i in range(n)]


def _flat(n=61):
    return [100 + (0.02 if i % 2 else -0.02) for i in range(n)]


def test_trend_and_regime_labels():
    up = _uptrend()
    flat = _flat()
    assert trend_tstat(up) > 2
    assert sign_consistent(up)
    assert not (abs(trend_tstat(flat)) > 2.0 and sign_consistent(flat))
    assert abs(trend_tstat(flat)) < 2
    assert regime_label(20, up) == "quiet-trend"
    assert regime_label(20, flat) == "quiet-range"
    assert regime_label(80, flat) == "violent-range"
    assert regime_label(80, up) == "violent-trend"


def test_trade_flow_intensity_and_toxicity():
    now = 100_000.0
    trades = [
        {"ts_ms": now - 1000, "side": "BUY", "size": 3},
        {"ts_ms": now - 2000, "side": "SELL", "size": 1},
        {"ts_ms": now - 500_000, "side": "BUY", "size": 100},  # outside 3-min window
    ]
    assert trade_flow_imbalance(trades, now, 180_000) == pytest.approx(0.5)
    assert trade_intensity(trades, now, 60_000) == 2
    t = orderflow_toxicity(2.0, 0.5, 30.0, 0.2)
    assert 0 <= t <= 1


def test_zscore_and_composite_score(strategy_cfg):
    assert zscore(12, [10, 11, 12]) == pytest.approx(1.0)
    assert zscore(5, []) == 0.0
    s = composite_score(1, 0.1, 0.5, 2, strategy_cfg.weights)
    # Uses the synthetic AEGIS-7 demo weights (0.10, 0.20, 0.30, 0.40).
    assert s == pytest.approx(0.10 * 1 + 0.20 * 0.1 + 0.30 * 0.5 + 0.40 * 2)


def test_entry_allowed_gate_conditions(cfg, strategy_cfg):
    ok = entry_allowed(2.0, 50, 5, cfg, strategy_cfg, 10, False)
    assert ok.allow
    assert not entry_allowed(0.5, 50, 5, cfg, strategy_cfg, 10, False).allow
    assert not entry_allowed(2.0, 90, 5, cfg, strategy_cfg, 10, False).allow  # vol above 80
    assert not entry_allowed(2.0, 50, 30, cfg, strategy_cfg, 10, False).allow  # spread
    assert not entry_allowed(2.0, 50, 5, cfg, strategy_cfg, 90, False).allow  # toxicity veto
    assert not entry_allowed(2.0, 50, 5, cfg, strategy_cfg, 10, True).allow  # no-trade bucket


def test_sizing_fails_closed_when_volatility_missing(cfg):
    assert size(1000, 100, 90, 0.0, cfg, 10_000) == 0.0
    assert size(1000, 100, 90, -1.0, cfg, 10_000) == 0.0
