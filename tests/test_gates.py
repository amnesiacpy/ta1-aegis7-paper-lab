from pathlib import Path

import pytest

from ta1.book import OrderBook
from ta1.gates import gates
from ta1.models import Order, Position, Side
from ta1.state import RiskState
from tests.conftest import make_book, make_state


@pytest.fixture
def base(cfg, book):
    st = make_state(cfg)
    return st, book


def check(st, book, cfg, pair="BTC-USD", qty=5.0, price=100.0, stop=99.0):
    return gates(pair, qty, price, stop, cfg, st, book)


def test_baseline_passes(cfg, base):
    st, book = base
    g = check(st, book, cfg)
    assert g.ok and g.gate is None and g.reason == "all gates passed"


def test_F01_max_simultaneous_positions_checked(cfg, base):
    st, book = base
    # 3 effective positions, target bucket has < max_per_bucket: max positions must fire.
    st.positions["ETH-USD"] = Position("ETH-USD", qty=1, avg_entry=100, stop_price=99)
    st.working_entries["w1"] = Order("w1", "SOL-USD", Side.BUY, 1, price=100)
    st.working_entries["w2"] = Order("w2", "SOL-USD", Side.BUY, 1, price=100)
    assert st.n_effective() == 3
    g = check(st, book, cfg)
    assert (g.ok, g.gate, g.reason) == (False, "G6", "max positions")


def test_F01_position_count_gate_distinct_from_exposure(cfg, base):
    st, book = base
    st.positions["ETH-USD"] = Position("ETH-USD", qty=1, avg_entry=100, stop_price=99)
    st.working_entries["w1"] = Order("w1", "SOL-USD", Side.BUY, 1, price=100)
    st.working_entries["w2"] = Order("w2", "SOL-USD", Side.BUY, 1, price=100)
    # Exposure is far below the 40% cap, so only the count can block.
    assert st.e_reserved() + 500 < cfg.max_exposure_pct / 100 * st.equity
    g = check(st, book, cfg)
    assert g.gate == "G6"


def test_F04_G07_uses_usd_depth_not_base_size(cfg, base):
    st, book = base
    # Each side 300 units @ ~$100 = ~$60k depth. 1% = ~$600.
    b = make_book(size=300)
    g = check(st, b, cfg, qty=6.0)  # notional $600 <= $600 share; must pass, not compare 6 to 3 units
    assert g.ok, g


def test_F05_min_book_depth(cfg, base):
    st, _ = base
    thin = make_book(size=10)  # ~$2,000 depth
    g = check(st, thin, cfg)
    assert (g.gate, g.reason) == ("G7", "book too thin")


def test_G02_position_cap(cfg, base):
    st, book = base
    g = check(st, book, cfg, qty=11.0)  # $1,100 > 10% of $10,000
    assert (g.gate, g.reason) == ("G2", "position cap")


def test_G02_reserved_exposure_includes_working(cfg, base):
    st, book = base
    st.working_entries["w"] = Order("w", "ETH-USD", Side.BUY, 36, price=100)  # $3,600
    g = check(st, book, cfg)  # +$500 = $4,100 > $4,000
    assert (g.gate, g.reason) == ("G2", "exposure cap")


def test_G02_reserved_exposure_includes_pending(cfg, base):
    st, book = base
    st.pending_entries["p"] = Order("p", "ETH-USD", Side.BUY, 36, price=100)
    g = check(st, book, cfg)
    assert (g.gate, g.reason) == ("G2", "exposure cap")


def test_G03_stop_required(cfg, base):
    st, book = base
    g = check(st, book, cfg, stop=None)
    assert (g.gate, g.reason) == ("G3", "no stop")


def test_G03_risk_per_trade(cfg, base):
    st, book = base
    # risk budget $50; (100-80)*5 = $100
    g = check(st, book, cfg, stop=80.0)
    assert (g.gate, g.reason) == ("G3", "risk per trade")


def test_G04_derivatives_disabled(cfg, base):
    st, book = base
    st.has_derivative_position = True
    g = check(st, book, cfg)
    assert (g.gate, g.reason) == ("G4", "derivatives disabled")


def test_G05_daily_loss_cap(cfg, base):
    st, book = base
    st.equity = 9740.0  # -$260 vs cap $200
    g = check(st, book, cfg)
    assert (g.gate, g.reason) == ("G5", "daily loss cap")


def test_G05_drawdown_cap(cfg, base):
    st, book = base
    st.day_start_equity = 9600.0
    st.day_peak = 10000.0
    st.equity = 9690.0  # +$90 day, but -$310 from peak > $300
    g = check(st, book, cfg)
    assert (g.gate, g.reason) == ("G5", "drawdown cap")


def test_G05_loss_streak(cfg, base):
    st, book = base
    st.loss_streak = 3
    g = check(st, book, cfg)
    assert (g.gate, g.reason) == ("G5", "loss streak")


def test_G06_correlation_bucket(cfg, base):
    st, book = base
    st.working_entries["w1"] = Order("w1", "ETH-USD", Side.BUY, 1, price=100)
    st.working_entries["w2"] = Order("w2", "BTC-USD", Side.BUY, 1, price=100)
    g = check(st, book, cfg)
    assert (g.gate, g.reason) == ("G6", "correlation")


def test_G07_spread(cfg, base):
    st, _ = base
    wide = make_book(bid=99.5, ask=100.5, size=1000)
    g = check(st, wide, cfg)
    assert (g.gate, g.reason) == ("G7", "spread")


def test_G07_liquidity_share(cfg, base):
    st, _ = base
    b = make_book(size=300)  # $60k depth; 1% = $600
    g = check(st, b, cfg, qty=7.0)  # $700 > $600; within position cap
    assert (g.gate, g.reason) == ("G7", "liquidity")


def test_G08_rate_limit(cfg, base):
    st, book = base
    st.entries_last_hour = 6
    g = check(st, book, cfg)
    assert (g.gate, g.reason) == ("G8", "rate limit")


def test_G08_cooldown(cfg, base):
    st, book = base
    st.loss_streak = 2
    st.minutes_since_last_loss = 10
    g = check(st, book, cfg)
    assert (g.gate, g.reason) == ("G8", "cooldown")


@pytest.mark.parametrize("mutator,gate,reason", [
    (lambda st: setattr(st, "halted", True), "G9", "halted"),
    (lambda st: setattr(st, "in_window", False), "G9", "window closed"),
    (lambda st: setattr(st, "api_unhealthy", True), "G9", "api unhealthy"),
    (lambda st: st.data_quality.__setitem__("BTC-USD", False), "DQ", "data quality"),
])
def test_G09_state(cfg, base, mutator, gate, reason):
    st, book = base
    mutator(st)
    g = check(st, book, cfg)
    assert (g.gate, g.reason) == (gate, reason)


def test_G01_allowlist_and_listing_age(cfg, base):
    st, book = base
    st.data_quality["DOGE-USD"] = True  # DQ is checked before G1 (v4.1)
    g = check(st, book, cfg, pair="DOGE-USD")
    assert (g.gate, g.reason) == ("G1", "not allowlisted")
    st.listing_ages["BTC-USD"] = 10
    g = check(st, book, cfg)
    assert (g.gate, g.reason) == ("G1", "too new")
    st.listing_ages["BTC-USD"] = 10000
    st.spot_pairs.discard("BTC-USD")
    g = check(st, book, cfg)
    assert (g.gate, g.reason) == ("G1", "not spot")


def test_gate_order_first_failure(cfg, base):
    st, book = base
    st.equity = 1.0  # G2 position cap should fire before G3/G5/etc
    g = check(st, book, cfg)
    assert g.gate == "G2"


def test_gate_metadata_defaults_fail_closed(cfg, book):
    # A fresh state has no data-quality observation and no listing age: both must block.
    st = RiskState.from_config(cfg)
    st.equity = st.day_start_equity = st.day_peak = 10_000.0
    g = gates("BTC-USD", 5.0, 100.0, 99.0, cfg, st, book)
    assert g.gate == "DQ" and g.reason == "data quality"
    st.data_quality["BTC-USD"] = True
    g = gates("BTC-USD", 5.0, 100.0, 99.0, cfg, st, book)
    assert g.gate == "G1" and g.reason == "too new"
    st.listing_ages["BTC-USD"] = 10_000
    assert gates("BTC-USD", 5.0, 100.0, 99.0, cfg, st, book).ok


def test_data_quality_is_checked_before_g1(cfg, base):
    st, book = base
    st.data_quality["BTC-USD"] = False
    # even an otherwise invalid pair must fail DQ first (F-21)
    g = check(st, book, cfg, pair="DOGE-USD")
    assert (g.gate, g.reason) == ("DQ", "data quality")


def test_F03_G02_per_pair_position_cap(cfg, base):
    st, book = base
    # Existing $800 on BTC; new $300 would make $1,100 > 10% of $10,000.
    st.positions["BTC-USD"] = Position("BTC-USD", qty=8, avg_entry=100, stop_price=90)
    assert st.position_notional_on_pair("BTC-USD") == 800
    g = check(st, book, cfg, qty=3.0)
    assert (g.gate, g.reason) == ("G2", "position cap")
