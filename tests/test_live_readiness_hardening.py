import base64, hashlib, hmac, json, urllib.parse
import pytest

from ta1.kraken_private import (
    KrakenSpotPrivateReadClient, MonotonicNonce, spot_api_sign, LiveTradingDisabled
)
from ta1.kraken_futures import (
    futures_authent, FuturesEnvironment, require_futures_demo,
    KrakenFuturesDemoReadClient
)
from ta1.portfolio import block_bootstrap_mean, covariance_matrix_aligned
from ta1.portfolio_risk import tail_risk, stress_scenarios
from ta1.trade_authority import EvidencePolicy, EvidenceSnapshot, evaluate_evidence


def passing_evidence(**overrides):
    values = {
        "oos_trade_count": 264,
        "oos_fold_count": 12,
        "positive_fold_fraction": 0.75,
        "net_expectancy": 0.01,
        "bootstrap_lower_bound": 0.001,
        "worst_regime_expectancy": 0.001,
        "max_drawdown": 0.10,
        "cvar_95": 0.02,
        "natural_fills": 100,
        "venue_contract_tests_passed": True,
        "restart_reconciliation_passed": True,
        "kill_switch_drill_passed": True,
        "external_anchor_verified": True,
        "security_review_passed": True,
        "human_approval_recorded": True,
    }
    values.update(overrides)
    return EvidenceSnapshot(**values)


def test_spot_signature_matches_documented_algorithm():
    secret = base64.b64encode(b"unit-test-secret").decode()
    nonce = "123"
    body = "nonce=123&pair=XBTUSD"
    expected = base64.b64encode(hmac.new(
        b"unit-test-secret",
        b"/0/private/Balance" + hashlib.sha256((nonce + body).encode()).digest(),
        hashlib.sha512
    ).digest()).decode()
    assert spot_api_sign("/0/private/Balance", body, nonce, secret) == expected


def test_nonce_is_strictly_monotonic_even_when_clock_stalls():
    n = MonotonicNonce(lambda: 100)
    assert [n.next(), n.next(), n.next()] == ["100", "101", "102"]


def test_spot_private_read_client_only_allows_validate_order():
    calls = []
    class Response:
        def read(self): return b'{"error":[],"result":{"status":"ok"}}'
    def transport(req, timeout):
        calls.append((req.full_url, req.data.decode(), req.get_method()))
        return Response()
    secret = base64.b64encode(b"test-secret").decode()
    client = KrakenSpotPrivateReadClient("key", secret, transport=transport, nonce=MonotonicNonce(lambda: 1))
    assert client.balance() == {"status":"ok"}
    client.validate_order(pair="XBTUSD", side="buy", ordertype="limit", volume="0.001", price="50000")
    assert "validate=true" in calls[1][1]
    with pytest.raises(LiveTradingDisabled): client.submit_order(pair="XBTUSD")
    with pytest.raises(LiveTradingDisabled): client.cancel_order("order-id")


def test_futures_auth_and_production_rejected():
    secret = base64.b64encode(b"test-secret").decode()
    expected = base64.b64encode(hmac.new(
        b"test-secret",
        hashlib.sha256(b"symbol=PF_XBTUSD123/api/v3/accounts").digest(),
        hashlib.sha512
    ).digest()).decode()
    assert futures_authent("symbol=PF_XBTUSD", "123", "/api/v3/accounts", secret) == expected
    with pytest.raises(PermissionError): require_futures_demo(FuturesEnvironment.production())


def test_futures_demo_client_read_only_allowlist():
    calls=[]
    class Response:
        def read(self): return b'{"result":"success","accounts":{}}'
    def transport(req, timeout):
        calls.append(req.full_url)
        return Response()
    secret=base64.b64encode(b"test-secret").decode()
    c=KrakenFuturesDemoReadClient("key",secret,transport=transport,nonce_factory=lambda:"1")
    assert c.accounts()["result"] == "success"
    assert "demo-futures.kraken.com" in calls[0]
    with pytest.raises(ValueError): c._get("sendorder")
    with pytest.raises(PermissionError): c.submit_order()


def test_block_bootstrap_and_aligned_covariance():
    b=block_bootstrap_mean([0.01,0.02,-0.005,0.01]*20, block_length=3, resamples=300)
    assert b.observations == 80
    assert b.lower_bound <= b.mean_return <= b.upper_bound
    names, cov, ts = covariance_matrix_aligned({
        "A": {i: i/10000 for i in range(50)},
        "B": {i: i/20000 for i in range(10,60)}
    }, min_observations=30)
    assert ts[0] == 10 and ts[-1] == 49 and len(ts) == 40
    with pytest.raises(ValueError):
        covariance_matrix_aligned({"A":{1:0.1}, "B":{2:0.2}}, min_observations=1)


def test_tail_risk_and_correlation_break_stress():
    r=tail_risk([0.01, -0.02, 0.005, -0.08, 0.01])
    assert r.expected_shortfall >= r.var_loss >= 0
    shocks=stress_scenarios({"BTC":0.1,"ETH":0.1}, {
        "joint_crash":{"BTC":-0.3,"ETH":-0.5},
        "corr_break":{"BTC":-0.1,"ETH":-0.8},
    })
    assert shocks["joint_crash"] == pytest.approx(-0.08)
    assert shocks["corr_break"] == pytest.approx(-0.09)


def test_trade_authority_defaults_no_go():
    decision=evaluate_evidence(EvidenceSnapshot())
    assert not decision.allowed and decision.status == "NO_GO"
    assert "insufficient natural fills" in decision.reasons


def test_complete_valid_evidence_is_only_eligible_for_separate_review():
    decision = evaluate_evidence(passing_evidence())
    assert decision.allowed
    assert decision.status == "ELIGIBLE_FOR_SEPARATE_REVIEW"


@pytest.mark.parametrize("field", [
    "positive_fold_fraction", "net_expectancy", "bootstrap_lower_bound",
    "worst_regime_expectancy", "max_drawdown", "cvar_95",
])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_nonfinite_evidence_metric_cannot_pass_authority(field, value):
    decision = evaluate_evidence(passing_evidence(**{field: value}))
    assert not decision.allowed
    assert decision.status == "NO_GO"
    assert f"invalid evidence metric: {field}" in decision.reasons


@pytest.mark.parametrize("field,value", [
    ("positive_fold_fraction", 1.01),
    ("positive_fold_fraction", -0.01),
    ("max_drawdown", -0.01),
    ("cvar_95", -0.01),
])
def test_out_of_range_evidence_metric_cannot_pass_authority(field, value):
    decision = evaluate_evidence(passing_evidence(**{field: value}))
    assert not decision.allowed
    assert decision.status == "NO_GO"
    assert f"out-of-range evidence metric: {field}" in decision.reasons


def test_non_boolean_approval_flag_cannot_pass_authority():
    decision = evaluate_evidence(passing_evidence(external_anchor_verified="true"))
    assert not decision.allowed
    assert "invalid evidence flag: external_anchor_verified" in decision.reasons


def test_invalid_evidence_policy_cannot_grant_authority():
    decision = evaluate_evidence(
        passing_evidence(), EvidencePolicy(min_positive_fold_fraction=float("nan"))
    )
    assert not decision.allowed
    assert "invalid evidence policy metric: min_positive_fold_fraction" in decision.reasons


@pytest.mark.parametrize("evidence,policy,reason", [
    (None, EvidencePolicy(), "invalid evidence snapshot type"),
    (passing_evidence(), None, "invalid evidence policy type"),
])
def test_invalid_evidence_or_policy_object_cannot_grant_authority(evidence, policy, reason):
    decision = evaluate_evidence(evidence, policy)
    assert not decision.allowed
    assert decision.status == "NO_GO"
    assert reason in decision.reasons
