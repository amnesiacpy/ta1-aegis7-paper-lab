import pytest
from ta1.portfolio import bayesian_edge, covariance_matrix, allocate_portfolio
from ta1.kraken import KrakenOrderGateway, LiveTradingDisabled, FUTURES_REST, FUTURES_HISTORY, FUTURES_CHARTS

def test_bayesian_edge_is_cost_sensitive_and_conservative():
    good = bayesian_edge([.02, .01, -.005, .015, .01], fee_bps=1, slippage_bps=1)
    bad = bayesian_edge([.02, .01, -.005, .015, .01], fee_bps=100, slippage_bps=100)
    assert good.win_probability_mean > .5
    assert good.fractional_kelly >= 0
    assert bad.expected_return < good.expected_return
    assert good.fractional_kelly <= .25

def test_covariance_shrinkage_reduces_off_diagonal():
    data = {"A":[.01,.02,-.01,.03], "B":[.02,.04,-.02,.06]}
    _, raw = covariance_matrix(data, shrinkage=0)
    _, shrunk = covariance_matrix(data, shrinkage=.5)
    assert shrunk[0][1] == pytest.approx(raw[0][1]*.5)

def test_allocator_obeys_kelly_and_gross_caps():
    mu={"A":.01,"B":.008}; cov={"A":{"A":.01,"B":.005},"B":{"A":.005,"B":.01}}
    out=allocate_portfolio(mu,cov,{"A":.08,"B":.06},max_weight=.1,max_gross=.12)
    assert sum(out.weights.values()) <= .1200001
    assert out.weights["A"] <= .0800001 and out.weights["B"] <= .0600001
    assert out.status == "ALLOCATED_RESEARCH_ONLY"

def test_kraken_order_gateway_fails_closed():
    with pytest.raises(LiveTradingDisabled): KrakenOrderGateway(venue="spot").submit_order(pair="BTC/USD")

def test_futures_endpoints_are_isolated():
    assert FUTURES_REST.endswith("/derivatives/api/v3")
    assert FUTURES_HISTORY.endswith("/api/history/v2")
    assert FUTURES_CHARTS.endswith("/api/charts/v1")
