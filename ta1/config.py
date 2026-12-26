"""Risk/strategy/calibration config loading and strict validation."""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from .buckets import base_key


class ConfigError(ValueError):
    pass


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class RiskConfig:
    """Attribute-access wrapper around risk_config.json with strict validation."""

    REQUIRED = [
        "venue", "universe", "equity_ccy", "risk_per_trade_pct", "vol_target_pct",
        "vol_band_pct", "max_position_pct", "max_exposure_pct",
        "max_simultaneous_positions", "correlation_buckets", "max_per_bucket",
        "daily_loss_cap_pct", "daily_drawdown_cap_pct", "max_consecutive_losses",
        "cooldown_min_after_2_losses", "max_trades_per_hour", "leverage",
        "derivatives_enabled", "flatten_at_session_end", "min_listing_age_days",
        "min_book_depth_usd", "max_spread_bps", "max_book_share_pct", "max_slippage_bps",
        "slicer_threshold_usd", "slice_count", "slice_interval_sec", "max_holding_min",
        "window_hours", "starting_capital", "target_report_only", "maker_timeout_sec_base",
        "calib_min_samples", "calib_batch_days", "calib_t_min_sec", "calib_t_max_sec",
        "calib_fill_rate_floor", "calib_fill_rate_ceiling", "calib_near_miss_high",
        "calib_markout_negative_bps", "calib_step_pct", "calib_widened_join_bps",
        "calib_dedup_window_sec", "calib_require_nonoverlap_batches",
        "maker_fee_bps_assumed", "taker_fee_bps_assumed", "max_unprotected_sec",
        "stop_exit_timeout_sec", "stop_limit_buffer_bps", "stop_reconcile_min",
        "market_data_max_stale_sec", "market_data_max_ts_divergence_ms", "book_warmup_sec",
        "risk_reservation_enabled", "attribution_enabled", "deployment_stage",
        "deployment_stage_enum", "hash_alg", "operator_endpoint_env", "operator_hmac_env",
        "regime_factors", "spread_buckets_bps",
        "toxicity_veto_pctile", "ts_divergence_latency_window_sec",
        "emergency_close_interval_sec", "emergency_close_attempts",
        "calib_p3_requires_two_batches_at_tmin", "calib_batch_calendar_aligned",
        "shadow_mode_from_stage",
        "api_max_retries", "api_backoff_base_sec", "api_backoff_max_sec",
        "api_order_rate_per_sec", "api_order_burst",
    ]

    def __init__(self, data: dict[str, Any], source: Optional[Path] = None):
        self.data = dict(data)
        self.source = source
        for k, v in data.items():
            if hasattr(RiskConfig, k):
                raise ConfigError(f"config key collides with class attribute: {k}")
            setattr(self, k, v)
        self.validate()

    @property
    def config_hash(self) -> str:
        return hashlib.sha256(canonical_json(self.data).encode("utf-8")).hexdigest()

    @property
    def bucket_map(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for bucket, pairs in self.correlation_buckets.items():
            for p in pairs:
                out[p] = bucket
        return out

    def validate(self) -> None:
        missing = [k for k in self.REQUIRED if k not in self.data]
        if missing:
            raise ConfigError(f"missing config keys: {', '.join(missing)}")
        if self.hash_alg != "sha256":
            raise ConfigError("hash_alg must be sha256 in v4")
        if self.deployment_stage not in self.deployment_stage_enum:
            raise ConfigError("deployment_stage not in deployment_stage_enum")
        if self.venue != "coinbase-advanced":
            raise ConfigError("venue must be coinbase-advanced")
        if not isinstance(self.universe, list) or not self.universe or len(set(self.universe)) != len(self.universe):
            raise ConfigError("universe must be a non-empty list of unique pairs")
        if self.equity_ccy != "USD":
            raise ConfigError("equity_ccy must be USD")
        if self.leverage != 1.0:
            raise ConfigError("G4: leverage must be 1.0; derivatives are not enabled by this implementation")
        if self.derivatives_enabled:
            raise ConfigError("derivatives_enabled must be false: derivatives are out of scope")
        numeric = [
            "risk_per_trade_pct", "vol_target_pct", "max_position_pct", "max_exposure_pct",
            "max_per_bucket", "daily_loss_cap_pct", "daily_drawdown_cap_pct",
            "max_consecutive_losses", "cooldown_min_after_2_losses", "max_trades_per_hour",
            "min_listing_age_days", "min_book_depth_usd", "max_spread_bps",
            "max_book_share_pct", "max_slippage_bps", "slicer_threshold_usd",
            "slice_count", "slice_interval_sec", "max_holding_min", "window_hours",
            "starting_capital", "target_report_only", "maker_timeout_sec_base",
            "calib_min_samples", "calib_batch_days", "calib_min_samples",
            "calib_t_min_sec", "calib_t_max_sec", "calib_fill_rate_floor",
            "calib_fill_rate_ceiling", "calib_near_miss_high", "calib_markout_negative_bps",
            "calib_step_pct", "calib_widened_join_bps", "calib_dedup_window_sec",
            "maker_fee_bps_assumed", "taker_fee_bps_assumed", "max_unprotected_sec",
            "stop_exit_timeout_sec", "stop_limit_buffer_bps", "stop_reconcile_min",
            "market_data_max_stale_sec", "market_data_max_ts_divergence_ms", "book_warmup_sec",
            "max_simultaneous_positions",
            "toxicity_veto_pctile", "ts_divergence_latency_window_sec",
            "emergency_close_interval_sec", "emergency_close_attempts",
            "api_max_retries", "api_backoff_base_sec", "api_backoff_max_sec",
            "api_order_rate_per_sec", "api_order_burst",
        ]
        for k in numeric:
            v = getattr(self, k)
            if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(float(v)):
                raise ConfigError(f"{k} must be a finite number")
        if not (0 < self.risk_per_trade_pct <= 2):
            raise ConfigError("risk_per_trade_pct must be in (0, 2]%")
        if not (0 < self.max_position_pct <= self.max_exposure_pct <= 100):
            raise ConfigError("require 0 < max_position_pct <= max_exposure_pct <= 100")
        if self.max_simultaneous_positions < 1 or self.max_per_bucket < 1:
            raise ConfigError("position caps must be >= 1")
        if not (self.max_spread_bps > 0 and self.max_book_share_pct > 0):
            raise ConfigError("spread/book-share must be positive")
        if not (0 <= self.max_book_share_pct <= 100):
            raise ConfigError("max_book_share_pct must be 0..100")
        if not (0 < self.calib_t_min_sec <= self.calib_t_max_sec):
            raise ConfigError("require 0 < calib_t_min_sec <= calib_t_max_sec")
        if not (0 <= self.calib_fill_rate_floor <= self.calib_fill_rate_ceiling <= 1):
            raise ConfigError("require 0 <= fill_rate_floor <= fill_rate_ceiling <= 1")
        if self.slice_count < 1 or self.slice_interval_sec < 0:
            raise ConfigError("slice_count must be >=1 and slice_interval_sec >= 0")
        if self.max_unprotected_sec <= 0 or self.stop_exit_timeout_sec <= 0:
            raise ConfigError("stop timeouts must be positive")
        if self.emergency_close_attempts < 1 or self.emergency_close_interval_sec < 0:
            raise ConfigError("emergency close retry policy must be valid")
        if not (0 < self.toxicity_veto_pctile <= 100) or self.ts_divergence_latency_window_sec <= 0:
            raise ConfigError("bad toxicity percentile or latency window")
        if self.api_max_retries < 0 or self.api_backoff_base_sec < 0 or self.api_backoff_max_sec < self.api_backoff_base_sec:
            raise ConfigError("invalid API retry/backoff policy")
        if self.api_order_rate_per_sec <= 0 or self.api_order_burst < 1:
            raise ConfigError("invalid API order rate limiter settings")
        if len(self.vol_band_pct) != 2 or not (0 <= self.vol_band_pct[0] < self.vol_band_pct[1] <= 100):
            raise ConfigError("vol_band_pct must be [lo, hi] percentiles")
        if set(self.regime_factors) != {"quiet-trend", "quiet-range", "violent-range", "violent-trend"}:
            raise ConfigError("regime_factors must define the four regimes")
        for k, v in self.regime_factors.items():
            if not isinstance(v, (int, float)) or not (0 < v):
                raise ConfigError(f"bad regime factor for {k}")
        if not self.spread_buckets_bps or any(len(x) != 2 or x[0] >= x[1] for x in self.spread_buckets_bps):
            raise ConfigError("spread_buckets_bps malformed")
        # Every universe pair needs a correlation bucket or gets its own bucket in state.
        if not set(self.universe).issubset(set(self.correlation_buckets_pairs)):
            # Not fatal; state treats unmapped pairs as their own bucket. Keep a clear note.
            pass
        if set(self.bucket_map) - set(self.universe):
            raise ConfigError("correlation_buckets reference pairs outside universe")

    @property
    def correlation_buckets_pairs(self) -> set[str]:
        return set(self.bucket_map)


class StrategyConfig:
    def __init__(self, data: dict[str, Any], source: Optional[Path] = None):
        self.data = dict(data)
        self.source = source
        for k, v in data.items():
            setattr(self, k, v)
        self.validate()

    def validate(self) -> None:
        w = self.weights
        if set(w) != {"obi", "microprice", "trade_flow", "trend"}:
            raise ConfigError("strategy weights must contain obi, microprice, trade_flow, trend")
        if any(not isinstance(x, (int, float)) or not math.isfinite(x) for x in w.values()):
            raise ConfigError("strategy weights must be finite")
        if not (0 < self.toxicity_veto_pctile <= 100):
            raise ConfigError("toxicity_veto_pctile must be 0..100")
        if self.obi_levels < 1 or self.feature_history_min < 2 or self.zscore_window < 2:
            raise ConfigError("bad strategy window sizes")
        if self.take_profit_r <= 0:
            raise ConfigError("take_profit_r must be positive")
        if not hasattr(self, "stop_distance_bps"):
            self.stop_distance_bps = 25.0
        if not (0 < float(self.stop_distance_bps) < 5000):
            raise ConfigError("stop_distance_bps must be in (0, 5000) bps")


@dataclass
class CalibrationParams:
    timeouts_sec: dict[str, float] = field(default_factory=dict)
    no_trade_buckets: list[str] = field(default_factory=list)
    fallback_ioc_max_slippage_bps: float = 8.0
    near_miss_horizon_sec: float = 30.0
    join_offset_bps: dict[str, float] = field(default_factory=dict)
    generated_utc: Optional[str] = None
    batch: Optional[str] = None
    batch_window: Optional[dict[str, str]] = None
    raw: dict[str, Any] = field(default_factory=dict)

    def timeout(self, pair: str, regime: str, spread_bps: float, cfg: RiskConfig) -> float:
        key = base_key(pair, regime, spread_bps, cfg)
        if key in self.timeouts_sec:
            return float(self.timeouts_sec[key])
        # Bootstrap fallback only when no calibratable entry exists.
        return float(cfg.maker_timeout_sec_base) * float(cfg.regime_factors[regime])

    def is_no_trade(self, pair: str, regime: str, spread_bps: float, cfg: RiskConfig) -> bool:
        return base_key(pair, regime, spread_bps, cfg) in set(self.no_trade_buckets)

    def join_offset(self, pair: str) -> float:
        return float(self.join_offset_bps.get(pair, 0.0))

    def to_dict(self) -> dict[str, Any]:
        return {
            "generated_utc": self.generated_utc,
            "batch": self.batch,
            "batch_window": self.batch_window,
            "timeouts_sec": self.timeouts_sec,
            "no_trade_buckets": self.no_trade_buckets,
            "join_offset_bps": self.join_offset_bps,
            "fallback_ioc_max_slippage_bps": self.fallback_ioc_max_slippage_bps,
            "near_miss_horizon_sec": self.near_miss_horizon_sec,
        }


def load_risk_config(path: str | Path) -> RiskConfig:
    p = Path(path)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        raise ConfigError(f"cannot read {p}: {e}") from e
    return RiskConfig(data, source=p)


def load_strategy_config(path: str | Path) -> StrategyConfig:
    p = Path(path)
    data = json.loads(p.read_text(encoding="utf-8"))
    return StrategyConfig(data, source=p)


def load_calibration_params(path: str | Path) -> CalibrationParams:
    p = Path(path)
    data = json.loads(p.read_text(encoding="utf-8"))
    return calibration_params_from_dict(data)


def calibration_params_from_dict(data: dict[str, Any]) -> CalibrationParams:
    timeouts = data.get("timeouts_sec", {})
    if not isinstance(timeouts, dict):
        raise ConfigError("timeouts_sec must be a mapping")
    for k, v in timeouts.items():
        if not isinstance(v, (int, float)) or not math.isfinite(float(v)):
            raise ConfigError(f"bad timeout for {k}")
    ntb = data.get("no_trade_buckets", [])
    if not isinstance(ntb, list) or any(not isinstance(x, str) for x in ntb):
        raise ConfigError("no_trade_buckets must be a list of strings")
    join = data.get("join_offset_bps", {}) or {}
    if not isinstance(join, dict):
        raise ConfigError("join_offset_bps must be a mapping")
    return CalibrationParams(
        timeouts_sec=dict(timeouts), no_trade_buckets=list(ntb),
        fallback_ioc_max_slippage_bps=float(data.get("fallback_ioc_max_slippage_bps", 8.0)),
        near_miss_horizon_sec=float(data.get("near_miss_horizon_sec", 30.0)),
        join_offset_bps={k: float(v) for k, v in join.items()},
        generated_utc=data.get("generated_utc"),
        batch=data.get("batch"),
        batch_window=data.get("batch_window"),
        raw=dict(data),
    )


def save_calibration_params(path: str | Path, params: CalibrationParams) -> None:
    Path(path).write_text(json.dumps(params.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def validate_calibration(params: CalibrationParams, cfg: RiskConfig) -> list[str]:
    errors: list[str] = []
    for base, t in params.timeouts_sec.items():
        try:
            f = float(t)
        except Exception:
            errors.append(f"non-numeric timeout for {base}")
            continue
        if not (cfg.calib_t_min_sec <= f <= cfg.calib_t_max_sec):
            errors.append(f"timeout out of bounds for {base}: {t}")
    known_bases = {
        base_key(pair, reg, 10.0, cfg) for pair in cfg.universe for reg in cfg.regime_factors
    }
    for b in params.no_trade_buckets:
        if not isinstance(b, str) or b.count("|") != 2:
            errors.append(f"malformed no_trade bucket: {b!r}")
    if params.fallback_ioc_max_slippage_bps < 0 or params.near_miss_horizon_sec <= 0:
        errors.append("bad fallback slippage or near-miss horizon")
    return errors
