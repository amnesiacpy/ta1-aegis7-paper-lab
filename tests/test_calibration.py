import copy
from collections import defaultdict

import pytest

from ta1.buckets import base_from_timeout_key
from ta1.calibration import (
    apply_calibration_batch, build_fill_rate_table, dedup_by_client_id,
    step_timeout, wilson,
)

BASE = "BTC-USD|quiet-range|spread:0-2"
KEY = BASE + "|timeout:20"


def row(cid, outcome="full", *, ts=1000.0, fraction=None, markout=0.0, near_miss=False,
        spread=1.0, timeout=20, pair="BTC-USD", regime="quiet-range"):
    frac = fraction if fraction is not None else {"full": 1.0, "partial": 0.5, "cancelled": 0.0}.get(outcome, 0.0)
    return {
        "action": "order", "outcome": outcome, "client_id": cid,
        "intent": "entry",
        "pair": pair, "regime_at_submit": regime, "spread_bps": spread,
        "timeout_sec": timeout, "t_send": ts, "t_fill": ts + 1, "fill_fraction": frac,
        "markout_30s_bps": markout, "markout_5s_bps": markout,
        "near_miss": near_miss, "round_trip_ms": 100.0, "t_fill_sec": 1.0,
    }


def table_for(key=KEY, **overrides):
    b = {
        "n": 30, "full": 4, "partial": 0, "cancelled": 26,
        "fill_rate": 0.133, "fill_rate_ci95": [0.05, 0.30],
        "executed_fraction": 0.15, "executed_fraction_ci95_normal": [0.06, 0.24],
        "median_t_fill_sec": 2.0, "near_miss_rate": 0.1,
        "near_miss_discarded_stale": 0,
        "mean_markout_5s_bps": 0.0, "mean_markout_30s_bps": 0.0,
        "markout_missing_nofill": 0, "markout_missing_error": 0,
        "mean_round_trip_ms": 100.0, "sufficient": True,
    }
    b.update(overrides)
    return {"generated_utc": "2026-12-24T00:00:00Z", "n_attempts_total": b["n"],
            "batch_window": None, "min_n": 30, "dedup_window_sec": 120, "buckets": {key: b}}


WIN = [
    {"start": "2026-11-23T00:00:00Z", "end": "2026-11-30T00:00:00Z"},
    {"start": "2026-11-30T00:00:00Z", "end": "2026-12-07T00:00:00Z"},
    {"start": "2026-12-07T00:00:00Z", "end": "2026-12-14T00:00:00Z"},
    {"start": "2026-12-14T00:00:00Z", "end": "2026-12-21T00:00:00Z"},
]


def test_build_fill_rate_excludes_rejected_and_dedups(cfg):
    rows = [
        row("a", "full", ts=1000),
        row("a", "full", ts=1005),           # retry inside dedup window -> one attempt
        row("b", "full", ts=1010),
        row("c", "partial", ts=1020, fraction=0.5),
        row("d", "cancelled", ts=1030),
        row("e", "rejected", ts=1040),
        {"action": "gate_check", "result": "blocked", "client_id": "g"},
    ]
    t = build_fill_rate_table(rows, cfg, min_n=2)
    b = t["buckets"][KEY]
    assert b["n"] == 4
    assert (b["full"], b["partial"], b["cancelled"]) == (2, 1, 1)
    assert b["fill_rate"] == 0.5
    assert b["executed_fraction"] == 0.625  # (1 + 1 + 0.5 + 0)/4
    assert b["fill_rate_ci95"][0] < 0.5 < b["fill_rate_ci95"][1]
    assert b["executed_fraction_ci95_normal"] is not None
    assert "executed_fraction_ci95" not in b
    assert t["n_attempts_total"] == 4
    assert b["sufficient"] is True
    assert b["markout_missing_nofill"] == 1 and b["markout_missing_error"] == 0  # one cancelled = no-fill
    assert b["near_miss_discarded_stale"] == 0
    assert b["rejected_excluded"] is True


def test_F03_partial_count_and_null_markout(cfg):
    rows = [row("a", "full", ts=1000, markout=None), row("b", "full", ts=1010, markout=None),
            row("c", "full", ts=1020), row("d", "partial", ts=1030, markout=None)]
    b = build_fill_rate_table(rows, cfg, min_n=2)["buckets"][KEY]
    assert b["n"] == 4 and b["full"] == 3 and b["partial"] == 1
    assert b["fill_rate"] == 0.75
    assert b["markout_missing_error"] == 3 and b["markout_missing_nofill"] == 0
    assert b["mean_markout_30s_bps"] == 0.0  # only non-null row


def test_dedup_window_keeps_later_retry_outside_window(cfg):
    rows = [row("a", "full", ts=1000), row("a", "full", ts=2000)]
    assert len(dedup_by_client_id(rows, 120)) == 2


def test_F08_build_excludes_stop_intent_rows(cfg):
    rows = [row("entry-1", "full", ts=1000),
            {**row("stop-1", "full", ts=1010), "intent": "stop", "role": "stop"}]
    t = build_fill_rate_table(rows, cfg, min_n=2)
    b = t["buckets"][KEY]
    assert b["n"] == 1 and b["full"] == 1
    assert t["n_attempts_total"] == 1


def test_wilson_small_sample():
    lo, hi = wilson(6, 21)
    assert 0.13 < lo < 0.15 and 0.48 < hi < 0.50
    assert wilson(0, 0) == (0.0, 0.0)


def test_F11_P3_shorten(cfg, calib):
    t = table_for(fill_rate_ci95=[0.05, 0.30], executed_fraction=0.15, near_miss_rate=0.1)
    p, report, state = apply_calibration_batch(t, calib, cfg, batch="B1", batch_window=WIN[0])
    assert p.timeouts_sec[BASE] == 17
    assert report["actions"][0]["rule"] == "P3"
    assert p.generated_utc != calib.generated_utc


def test_P3_hold_when_executed_fraction_above_floor(cfg, calib):
    t = table_for(fill_rate_ci95=[0.05, 0.30], executed_fraction=0.40, near_miss_rate=0.1)
    p, report, _ = apply_calibration_batch(t, calib, cfg, batch="B1", batch_window=WIN[0])
    assert p.timeouts_sec[BASE] == 20
    assert report["actions"][0]["rule"] == "P3-hold"


def test_F14_P4_lengthen(cfg, calib):
    t = table_for(fill_rate_ci95=[0.50, 0.80], executed_fraction=0.8,
                  near_miss_rate=0.5, mean_markout_30s_bps=-0.5)
    p, report, _ = apply_calibration_batch(t, calib, cfg, batch="B1", batch_window=WIN[0])
    assert p.timeouts_sec[BASE] == 23
    assert report["actions"][0]["rule"] == "P4"


def test_P5_lengthen_on_slack_with_acceptable_markout(cfg, calib):
    t = table_for(fill_rate_ci95=[0.70, 0.95], executed_fraction=0.8,
                  near_miss_rate=0.05, mean_markout_30s_bps=-0.5)
    p, report, _ = apply_calibration_batch(t, calib, cfg, batch="B1", batch_window=WIN[0])
    assert p.timeouts_sec[BASE] == 23
    assert report["actions"][0]["rule"] == "P5"


def test_P1_insufficient_no_change(cfg, calib):
    t = table_for(n=10, sufficient=False)
    p, report, _ = apply_calibration_batch(t, calib, cfg, batch="B1", batch_window=WIN[0])
    assert p.timeouts_sec[BASE] == 20
    assert report["actions"][0]["rule"] == "P1"


def test_F11_F12_F15_P2_priority_and_P2a_widen_escalation(cfg, calib):
    t = table_for(fill_rate_ci95=[0.05, 0.30], executed_fraction=0.15,
                  mean_markout_30s_bps=-5.0, near_miss_rate=0.09)
    state = None
    # Batch 1: P2, no timeout change, no widen yet.
    p1, rep1, state = apply_calibration_batch(t, calib, cfg, state, batch="B1", batch_window=WIN[0])
    assert p1.timeouts_sec[BASE] == 20
    assert p1.join_offset_bps.get("BTC-USD", 0.0) == 0.0
    assert rep1["actions"][0]["rule"] == "P2"
    # Batch 2: second consecutive negative -> widen join by 2 bps, timeout unchanged.
    p2, rep2, state = apply_calibration_batch(t, p1, cfg, state, batch="B2", batch_window=WIN[1])
    assert p2.join_offset_bps["BTC-USD"] == 2.0
    assert p2.timeouts_sec[BASE] == 20
    assert rep2["actions"][0]["rule"] == "P2a"
    # Batches 3 and 4: two widened batches still negative -> no_trade bucket.
    p3, rep3, state = apply_calibration_batch(t, p2, cfg, state, batch="B3", batch_window=WIN[2])
    assert BASE not in p3.no_trade_buckets
    p4, rep4, state = apply_calibration_batch(t, p3, cfg, state, batch="B4", batch_window=WIN[3])
    assert BASE in p4.no_trade_buckets
    assert any(a["rule"] == "P2a-escalate" for a in rep4["actions"])
    assert rep4["alerts"]


def test_F11_circuit_breaker_two_batches(cfg, calib):
    t = table_for(mean_markout_30s_bps=-25.0, fill_rate_ci95=[0.5, 0.8], near_miss_rate=0.05)
    p1, rep1, state = apply_calibration_batch(t, calib, cfg, batch="B1", batch_window=WIN[0])
    assert BASE not in p1.no_trade_buckets
    p2, rep2, state = apply_calibration_batch(t, p1, cfg, state, batch="B2", batch_window=WIN[1])
    assert BASE in p2.no_trade_buckets
    assert rep2["new_no_trade"][0]["reason"] == "circuit_breaker"
    assert rep2["alerts"]


def test_null_markout_never_fires_P2_or_P5(cfg, calib):
    t = table_for(fill_rate_ci95=[0.70, 0.95], executed_fraction=0.8,
                  near_miss_rate=0.05, mean_markout_30s_bps=None, markout_missing_error=30)
    # P5 needs markout; with None it must not fire. No P3/P4 either.
    p, report, _ = apply_calibration_batch(t, calib, cfg, batch="B1", batch_window=WIN[0])
    assert p.timeouts_sec[BASE] == 20
    assert report["actions"][0]["rule"] is None
    assert report["operator_checklist"]["markout_missing_reported"] is True


def test_P3_at_T_min_requires_two_consecutive_batches(cfg, calib):
    cal = copy.deepcopy(calib)
    cal.timeouts_sec[BASE] = 5
    t = table_for(key=BASE + "|timeout:5", fill_rate_ci95=[0.05, 0.2], executed_fraction=0.1, near_miss_rate=0.1,
                  mean_markout_30s_bps=0.0)
    p1, rep1, state = apply_calibration_batch(t, cal, cfg, batch="B1", batch_window=WIN[0])
    assert p1.timeouts_sec[BASE] == 5
    assert BASE not in p1.no_trade_buckets
    assert rep1["actions"][0]["rule"] == "P3-at-min-pending"
    p2, rep2, state = apply_calibration_batch(t, p1, cfg, state, batch="B2", batch_window=WIN[1])
    assert p2.timeouts_sec[BASE] == 5
    assert BASE in p2.no_trade_buckets
    assert rep2["actions"][0]["rule"] == "P3"


def test_nonoverlap_aborts_on_overlap(cfg, calib):
    t = table_for()
    state = {"batch_windows": [WIN[0]]}
    with pytest.raises(ValueError, match="overlaps"):
        apply_calibration_batch(t, calib, cfg, state, batch="B2",
                                batch_window={"start": "2026-11-25T00:00:00Z", "end": "2026-12-02T00:00:00Z"})


def test_batch_window_must_be_calendar_aligned(cfg, calib):
    t = table_for()
    with pytest.raises(ValueError, match="calendar-aligned"):
        apply_calibration_batch(t, calib, cfg, batch="B1",
                                batch_window={"start": "2026-12-01T00:00:00Z", "end": "2026-12-08T00:00:00Z"})


def test_historical_timeout_cohort_skipped(cfg, calib):
    # Table bucket says timeout 30, current params says 20 -> historical cohort; no action.
    t = table_for(key=BASE + "|timeout:30", mean_markout_30s_bps=-25.0)
    p, report, _ = apply_calibration_batch(t, calib, cfg, batch="B1", batch_window=WIN[0])
    assert p.timeouts_sec[BASE] == 20
    assert report["actions"][0]["rule"] == "skip"


def test_unknown_base_key_skipped(cfg, calib):
    t = table_for(key="DOGE-USD|quiet-range|spread:0-2|timeout:20")
    p, report, _ = apply_calibration_batch(t, calib, cfg, batch="B1", batch_window=WIN[0])
    assert report["actions"][0]["rule"] == "skip"
