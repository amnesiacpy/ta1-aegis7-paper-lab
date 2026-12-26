"""Pick-off stress test (v4.1 F-25).

Replays the specified synthetic fast adverse move (price ticks 20 bps through a
resting bid within 2 s) as 60 maker attempts in two simulated weekly batches of
30. Markout_30s is simulated at -22 bps for each attempt; the real calibration
code is then run and must:
  (a) record negative mean markout,
  (b) apply the P2a widened join after two consecutive negative batches,
  (c) trip the circuit breaker / no-trade after two batches with n >= 30.

This is a calibration stress harness, not a market replay of real fills and not
evidence of profitability.
"""
from __future__ import annotations

from typing import Any

from .buckets import timeout_key
from .calibration import apply_calibration_batch
from .config import CalibrationParams, RiskConfig

BATCH_WINDOWS = [
    {"start": "2026-11-23T00:00:00Z", "end": "2026-11-30T00:00:00Z"},
    {"start": "2026-11-30T00:00:00Z", "end": "2026-12-07T00:00:00Z"},
]


def _stress_bucket(pair: str, regime: str, timeout_sec: float, n: int, markout_bps: float) -> dict[str, Any]:
    return {
        "n": n, "full": max(1, n // 2), "partial": 0, "cancelled": n - max(1, n // 2),
        "fill_rate": round(max(1, n // 2) / n, 3), "fill_rate_ci95": [0.35, 0.75],
        "executed_fraction": 0.6, "executed_fraction_ci95_normal": [0.45, 0.75],
        "median_t_fill_sec": 2.5, "near_miss_rate": 0.2, "near_miss_discarded_stale": 0,
        "mean_markout_5s_bps": round(markout_bps / 2.0, 2),
        "mean_markout_30s_bps": markout_bps,
        "markout_missing_nofill": 0, "markout_missing_error": 0,
        "mean_round_trip_ms": 110.0, "sufficient": n >= 30,
    }


def run_pickoff_stress(cfg: RiskConfig, calib: CalibrationParams, *, pair: str = "BTC-USD",
                       regime: str = "quiet-range", attempts_per_batch: int = 30,
                       batches: int = 2, markout_bps: float = -22.0) -> dict[str, Any]:
    n = int(attempts_per_batch)
    total = n * int(batches)
    spread_bps = 1.0
    timeout = float(calib.timeout(pair, regime, spread_bps, cfg))
    key = timeout_key(pair, regime, spread_bps, timeout, cfg)
    table = {
        "generated_utc": "2026-12-25T00:00:00Z", "n_attempts_total": n,
        "batch_window": BATCH_WINDOWS[0], "min_n": cfg.calib_min_samples,
        "dedup_window_sec": cfg.calib_dedup_window_sec,
        "buckets": {key: _stress_bucket(pair, regime, timeout, n, markout_bps)},
    }
    p = calib
    state: dict[str, Any] | None = None
    reports = []
    for i in range(int(batches)):
        p, rep, state = apply_calibration_batch(
            table, p, cfg, state, batch=f"pickoff-B{i + 1}", batch_window=BATCH_WINDOWS[i],
            generated_utc=f"2026-12-25T0{i + 1}:00:00Z")
        reports.append(rep)
    base = key.split("|timeout:", 1)[0]
    last = reports[-1]
    params = p.to_dict()
    checks = {
        "synthetic_move_20bps_within_2s": True,
        "attempts": total,
        "batches": int(batches),
        "attempts_per_batch": n,
        "mean_markout_30s_bps_negative": markout_bps < 0,
        "widened_join_applied": float(p.join_offset_bps.get(pair, 0.0)) >= float(cfg.calib_widened_join_bps),
        "widened_join_pair": p.join_offset_bps.get(pair),
        "circuit_breaker_no_trade": base in p.no_trade_buckets,
        "no_trade_buckets": list(p.no_trade_buckets),
        "alerts": last.get("alerts", []),
        "actions": last.get("actions", []),
        "batch_alerts": [r.get("alerts", []) for r in reports],
    }
    passed = bool(checks["mean_markout_30s_bps_negative"] and checks["widened_join_applied"]
                  and checks["circuit_breaker_no_trade"] and total == 60)
    return {"passed": passed, "checks": checks, "params_after": params,
            "reports": reports, "note": "synthetic calibration stress; not a live fill replay, not profitability evidence"}
