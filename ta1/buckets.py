"""Bucket-key helpers shared by router and calibration."""
from __future__ import annotations

DEFAULT_SPREAD_BUCKETS = [[0, 2], [2, 5], [5, 12], [12, 25]]


def spread_bucket(bps: float, cfg=None) -> str:
    buckets = getattr(cfg, "spread_buckets_bps", None) if cfg is not None else None
    if not buckets:
        buckets = DEFAULT_SPREAD_BUCKETS
    for lo, hi in buckets:
        if lo <= bps < hi:
            return f"{lo}-{hi}"
    return "above"


def base_key(pair: str, regime: str, spread_bps: float, cfg=None) -> str:
    return f"{pair}|{regime}|spread:{spread_bucket(spread_bps, cfg)}"


def timeout_key(pair: str, regime: str, spread_bps: float, timeout_sec: float, cfg=None) -> str:
    t = int(timeout_sec) if float(timeout_sec).is_integer() else float(timeout_sec)
    return f"{base_key(pair, regime, spread_bps, cfg)}|timeout:{t}"


def base_from_timeout_key(key: str) -> str:
    return key.split("|timeout:", 1)[0]


def timeout_from_key(key: str):
    if "|timeout:" not in key:
        return None
    s = key.split("|timeout:", 1)[1]
    try:
        return int(s)
    except ValueError:
        return float(s)
