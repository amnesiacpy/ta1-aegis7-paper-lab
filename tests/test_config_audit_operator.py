import hashlib
import hmac
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from ta1.audit import (
    AuditChainError, AuditLog, GENESIS, anchor_audit, compute_hash, read_records,
    verify_anchor, verify_records,
)
from ta1.calibration import bootstrap_params, step_timeout
from ta1.config import CalibrationParams, load_risk_config, validate_calibration
from ta1.deployment import DeploymentError, live_trading_allowed, require_live_allowed, shadow_mode
from ta1.engine import ExecutionEngine, RunIdCollision
from ta1.operator import OperatorNotifier
from tests.conftest import ROOT, make_state


def test_F08_config_contains_all_calibration_keys(cfg):
    for k in [
        "calib_t_min_sec", "calib_t_max_sec", "calib_fill_rate_floor", "calib_fill_rate_ceiling",
        "calib_near_miss_high", "maker_fee_bps_assumed", "taker_fee_bps_assumed",
        "calib_markout_negative_bps", "calib_step_pct", "calib_widened_join_bps",
        "max_holding_min", "vol_band_pct", "calib_dedup_window_sec",
        "toxicity_veto_pctile", "ts_divergence_latency_window_sec",
        "emergency_close_interval_sec", "emergency_close_attempts",
        "calib_p3_requires_two_batches_at_tmin", "calib_batch_calendar_aligned",
        "shadow_mode_from_stage",
    ]:
        assert hasattr(cfg, k), k
    assert cfg.calib_t_min_sec == 5
    assert cfg.calib_t_max_sec == 60
    assert cfg.calib_fill_rate_floor == 0.25
    assert cfg.calib_fill_rate_ceiling == 0.60
    assert cfg.calib_near_miss_high == 0.35
    assert cfg.maker_fee_bps_assumed == 1.5
    assert cfg.calib_markout_negative_bps == -20


def test_config_validation_rejects_derivatives(cfg):
    data = dict(cfg.data)
    data["derivatives_enabled"] = True
    with pytest.raises(ValueError):
        from ta1.config import RiskConfig
        RiskConfig(data)


def test_config_hash_is_stable(cfg):
    assert len(cfg.config_hash) == 64
    assert cfg.config_hash == load_risk_config(ROOT / "risk_config.json").config_hash


def test_F09_F14_step_timeout_math(cfg):
    assert step_timeout(20, "shorten", cfg) == 17
    assert step_timeout(20, "lengthen", cfg) == 23
    assert step_timeout(5, "shorten", cfg) == 5
    assert step_timeout(60, "lengthen", cfg) == 60
    assert cfg.calib_t_min_sec <= step_timeout(6, "shorten", cfg) <= cfg.calib_t_max_sec


def test_bootstrap_params_complete(cfg):
    p = bootstrap_params(cfg, generated_utc="2026-12-24T00:00:00Z")
    assert len(p.timeouts_sec) == len(cfg.universe) * len(cfg.regime_factors) * len(cfg.spread_buckets_bps)
    assert p.timeouts_sec["BTC-USD|quiet-trend|spread:0-2"] == 30
    assert p.timeouts_sec["BTC-USD|quiet-range|spread:0-2"] == 20
    assert p.timeouts_sec["ETH-USD|violent-range|spread:0-2"] == 16
    assert p.timeouts_sec["SOL-USD|violent-trend|spread:0-2"] == 12
    assert validate_calibration(p, cfg) == []


def test_audit_hash_chain_continuous_across_runs(tmp_path):
    log = AuditLog(tmp_path / "audit.jsonl")
    r1 = log.append({"run_id": "run-a", "step": 0, "action": "skip", "result": "blocked", "reason": "x"})
    r2 = log.append({"run_id": "run-a", "step": 1, "action": "halt", "result": "blocked", "reason": "y"})
    r3 = log.append({"run_id": "run-b", "step": 0, "action": "skip", "result": "blocked", "reason": "z"})
    assert r1["prev_hash"] == GENESIS
    assert r2["prev_hash"] == r1["hash"]
    assert r3["prev_hash"] == r2["hash"]  # v4.1 F-07: no chain reset at run boundary
    assert r1["hash"] == compute_hash({k: v for k, v in r1.items() if k != "hash"}, GENESIS)
    assert log.verify() == (True, [])
    assert log.run_exists("run-a") and not log.run_exists("run-c")
    assert log.last_hash("run-a") == r2["hash"]
    assert log.last_hash() == r3["hash"]


def test_audit_rotated_chain_anchor(tmp_path):
    log = AuditLog(tmp_path / "a.jsonl")
    a = log.append({"run_id": "r1", "action": "skip", "result": "blocked"})
    b = AuditLog(tmp_path / "b.jsonl", chain_anchor=a["hash"])
    first = b.append({"run_id": "r2", "action": "skip", "result": "blocked"})
    assert first["prev_hash"] == a["hash"]
    assert b.verify() == (True, [])


def test_external_anchor_detects_tail_truncation(tmp_path):
    ap = tmp_path / "audit.jsonl"
    anchor = tmp_path / "external" / "anchors.jsonl"
    log = AuditLog(ap)
    log.append({"run_id": "r", "action": "skip", "result": "blocked"})
    log.append({"run_id": "r", "action": "skip", "result": "blocked"})
    log.append({"run_id": "r", "action": "skip", "result": "blocked"})
    rec = anchor_audit(ap, anchor)
    assert rec["rows"] == 3
    assert verify_anchor(ap, anchor)["ok"] is True
    original = ap.read_text(encoding="utf-8")
    lines = original.splitlines()
    # Remove the tail row: the chain alone still verifies, but the anchor detects truncation.
    ap.write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")
    r = verify_anchor(ap, anchor)
    assert r["ok"] is False and "truncated" in r["reason"]
    # Restore and append a legitimate new row: the old anchor remains satisfiable.
    ap.write_text(original, encoding="utf-8")
    AuditLog(ap).append({"run_id": "r", "action": "skip", "result": "blocked"})
    r2 = verify_anchor(ap, anchor)
    assert r2["ok"] is True and r2["current_rows"] == 4 and r2["anchored_rows"] == 3
    # A fresh anchor then covers the new head.
    rec2 = anchor_audit(ap, anchor)
    assert rec2["prev_anchor_hash"] == rec["anchor_hash"]
    assert verify_anchor(ap, anchor)["ok"] is True
    # An anchor file from a different audit file must not silently validate.
    assert verify_anchor(tmp_path / "other.jsonl", anchor)["ok"] is False


def test_F16_tamper_detection(tmp_path):
    p = tmp_path / "audit.jsonl"
    log = AuditLog(p)
    log.append({"run_id": "r", "step": 0, "action": "skip", "result": "blocked", "reason": "one"})
    log.append({"run_id": "r", "step": 1, "action": "skip", "result": "blocked", "reason": "two"})
    rows = read_records(p)
    assert verify_records(rows)[0]
    rows[1]["reason"] = "tampered"
    ok, errors = verify_records(rows)
    assert not ok and any("hash mismatch" in e for e in errors)
    # A new AuditLog must refuse a corrupted existing log.
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    with pytest.raises(AuditChainError):
        AuditLog(p)


def test_operator_hmac_and_one_retry():
    calls = []
    def transport(req, timeout):
        calls.append(req)
        if len(calls) == 1:
            raise OSError("first attempt fails")
        return None
    env = {"OPERATOR_ENDPOINT_URL": "http://127.0.0.1:9/alert", "OPERATOR_HMAC_KEY": "test-key"}
    n = OperatorNotifier(SimpleNamespace(operator_endpoint_env="OPERATOR_ENDPOINT_URL",
                                         operator_hmac_env="OPERATOR_HMAC_KEY"), transport=transport, env=env)
    assert n.notify("unit", {"pair": "BTC-USD"}) is True
    assert len(calls) == 2 and len(n.failures) == 1
    body = calls[0].data
    want = hmac.new(b"test-key", body, hashlib.sha256).hexdigest()
    assert calls[0].headers["X-signature"] == want or calls[0].headers.get("X-Signature") == want
    assert json.loads(body)["reason"] == "unit"


def test_operator_without_endpoint_is_nonblocking():
    n = OperatorNotifier(SimpleNamespace(operator_endpoint_env="NO_SUCH_ENV_A",
                                         operator_hmac_env="NO_SUCH_ENV_B"), transport=lambda *a: None, env={})
    assert n.notify("x", {}) is False
    assert n.failures


def test_deployment_refuses_live_outside_live_stage(cfg, calib, tmp_path):
    assert not live_trading_allowed(cfg)
    with pytest.raises(DeploymentError):
        require_live_allowed(cfg)
    st = make_state(cfg)
    audit = AuditLog(tmp_path / "a.jsonl")
    with pytest.raises(DeploymentError):
        ExecutionEngine(cfg, calib, st, audit, SimpleNamespace(live=True))


def test_shadow_stage_is_not_live_and_cannot_order(cfg):
    data = dict(cfg.data); data["deployment_stage"] = "live_shadow"
    c = type(cfg)(data)
    assert shadow_mode(c) is True
    assert live_trading_allowed(c) is False
    with pytest.raises(DeploymentError):
        require_live_allowed(c)


def test_F07_run_id_collision_and_format(cfg, calib, tmp_path):
    st = make_state(cfg)
    audit = AuditLog(tmp_path / "a.jsonl")
    sim = SimpleNamespace(live=False)
    e1 = ExecutionEngine(cfg, calib, st, audit, sim, run_id="2026-12-24-deadbeef", sleep=lambda _: None)
    e1._append("skip", reason="x")
    with pytest.raises(RunIdCollision):
        ExecutionEngine(cfg, calib, st, audit, sim, run_id="2026-12-24-deadbeef", sleep=lambda _: None)
    e2 = ExecutionEngine(cfg, calib, st, audit, sim, sleep=lambda _: None)
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}-[0-9a-f]{8}", e2.run_id)


def test_F23_final_report_fields_present(cfg, calib, tmp_path):
    st = make_state(cfg)
    audit = AuditLog(tmp_path / "a.jsonl")
    e = ExecutionEngine(cfg, calib, st, audit, SimpleNamespace(live=False), sleep=lambda _: None)
    report = e.final_report()
    for k in ["reconciled", "reconcile_delta_usd", "halted_by", "target", "target_reached", "shortfall"]:
        assert k in report
