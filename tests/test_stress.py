from ta1.stress import run_pickoff_stress


def test_v41_F25_pickoff_stress_harness_passes(cfg, calib):
    res = run_pickoff_stress(cfg, calib)
    assert res["passed"] is True, res["checks"]
    c = res["checks"]
    assert c["attempts"] == 60 and c["batches"] == 2 and c["attempts_per_batch"] == 30
    assert c["mean_markout_30s_bps_negative"] is True
    assert c["widened_join_applied"] is True and c["widened_join_pair"] == 2.0
    assert c["circuit_breaker_no_trade"] is True
    assert c["no_trade_buckets"]
    assert res["params_after"]["join_offset_bps"]["BTC-USD"] == 2.0
