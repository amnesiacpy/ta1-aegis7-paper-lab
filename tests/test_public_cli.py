"""Offline-only contracts for the restored public research CLI."""
import json
from pathlib import Path

from ta1.audit import AuditLog, GENESIS
from ta1.cli import main
from ta1.config import load_risk_config
from ta1.deployment import DeploymentError, require_live_allowed

ROOT = Path(__file__).resolve().parents[1]


def test_doctor_reports_static_offline_posture(capsys):
    assert main(["doctor"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is True
    assert report["codename"] == "AEGIS-7"
    assert report["deployment_stage"] == "static"
    assert report["live_trading_allowed"] is False
    assert report["network_used"] is False
    assert report["exchange_live_order_modules_present"] == []


def test_doctor_refuses_live_stage_config(tmp_path, capsys):
    data = json.loads((ROOT / "risk_config.json").read_text(encoding="utf-8"))
    data["deployment_stage"] = "min_size_live"
    p = tmp_path / "risk_live.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    assert main(["doctor", "--risk-config", str(p)]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is False
    assert "not accepted" in report["error"]


def test_verify_audit_accepts_valid_chain_without_modifying(tmp_path, capsys):
    p = tmp_path / "audit.jsonl"
    audit = AuditLog(p)
    audit.append({"run_id": "synthetic-run", "action": "gate_check", "outcome": "ok"})
    before = p.read_bytes()
    assert main(["verify-audit", str(p)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is True and report["rows"] == 1 and report["runs"] == 1
    assert report["mutated"] is False
    assert p.read_bytes() == before


def test_verify_audit_detects_tamper(tmp_path, capsys):
    p = tmp_path / "audit.jsonl"
    audit = AuditLog(p)
    audit.append({"run_id": "synthetic-run", "action": "gate_check", "outcome": "ok"})
    p.write_text(p.read_text(encoding="utf-8").replace('"ok"', '"tampered"'), encoding="utf-8")
    assert main(["verify-audit", str(p)]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is False and report["errors"]


def test_verify_audit_missing_file_is_usage_error(tmp_path, capsys):
    assert main(["verify-audit", str(tmp_path / "missing.jsonl")]) == 2
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is False and report["mutated"] is False


def test_verify_audit_rejects_bad_anchor(tmp_path, capsys):
    assert main(["verify-audit", str(tmp_path / "x"), "--anchor", "not-hex"]) == 2
    assert json.loads(capsys.readouterr().out)["ok"] is False


def test_public_config_remains_fail_closed_to_live():
    cfg = load_risk_config(ROOT / "risk_config.json")
    assert cfg.deployment_stage == "static"
    assert not cfg.derivatives_enabled and cfg.leverage == 1.0
    try:
        require_live_allowed(cfg)
    except DeploymentError:
        pass
    else:
        raise AssertionError("static public config unexpectedly allowed live trading")


def test_packaged_default_config_matches_repository_config():
    root_cfg = json.loads((ROOT / "risk_config.json").read_text(encoding="utf-8"))
    wheel_cfg = json.loads((ROOT / "ta1" / "data" / "risk_config.json").read_text(encoding="utf-8"))
    assert wheel_cfg == root_cfg


def test_synthetic_demo_is_offline_and_auditable(tmp_path, capsys):
    target = tmp_path / "demo-run"
    assert main(["demo", "--output-dir", str(target)]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["ok"] is True
    assert summary["synthetic"] is True and summary["network_used"] is False and summary["live_trading"] is False
    assert summary["entry_status"] == "filled"
    assert summary["stop_triggered"] is True and summary["closed_positions"] == 1
    assert summary["trades"] == 1 and summary["audit_rows"] > 0 and summary["audit_valid"] is True


def test_synthetic_demo_refuses_overwrite_without_mutation(tmp_path, capsys):
    target = tmp_path / "demo-run"
    assert main(["demo", "--output-dir", str(target)]) == 0
    capsys.readouterr()
    audit_before = (target / "audit.jsonl").read_bytes()
    report_before = (target / "report.json").read_bytes()
    assert main(["demo", "--output-dir", str(target)]) == 2
    refused = json.loads(capsys.readouterr().out)
    assert refused["ok"] is False and "already exists" in refused["error"]
    assert (target / "audit.jsonl").read_bytes() == audit_before
    assert (target / "report.json").read_bytes() == report_before


def test_offline_replay_is_deterministic_read_only_and_exclusive(tmp_path, capsys):
    events = [
        {"type": "book", "pair": "BTC-USD", "ts_ms": 1000, "bids": [[99.99, 10.0]], "asks": [[100.01, 5.0]]},
        {"type": "trade", "pair": "BTC-USD", "ts_ms": 1100, "price": 100.01, "size": 1.0, "side": "BUY"},
        {"type": "candle", "pair": "BTC-USD", "ts_ms": 1200, "open": 100.0, "high": 100.3, "low": 99.9, "close": 100.2, "volume": 3.0},
    ]
    source = tmp_path / "events.jsonl"
    source.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    before = source.read_bytes()
    out1, out2 = tmp_path / "summary1.json", tmp_path / "summary2.json"
    assert main(["replay", str(source), "--output", str(out1)]) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["ok"] is True and first["events_processed"] == 3 and first["error_count"] == 0
    assert first["input_mutated"] is False and first["network_used"] is False
    saved = json.loads(out1.read_text(encoding="utf-8"))
    assert saved["schema"] == "ta1.replay.summary.v1" and saved["events_by_type"] == {"book": 1, "trade": 1, "candle": 1}
    assert saved["steps"] == [] and saved["fills"] == 0
    assert main(["replay", str(source), "--output", str(out2)]) == 0
    capsys.readouterr()
    assert out1.read_bytes() == out2.read_bytes()
    assert source.read_bytes() == before
    saved_before = out1.read_bytes()
    assert main(["replay", str(source), "--output", str(out1)]) == 2
    refused = json.loads(capsys.readouterr().out)
    assert refused["ok"] is False and "already exists" in refused["error"]
    assert out1.read_bytes() == saved_before


def test_offline_replay_reports_malformed_events_and_strict_fails_closed(tmp_path, capsys):
    events = [
        {"type": "trade", "pair": "BTC-USD", "ts_ms": 1000, "price": 0.0, "size": 1.0, "side": "SELL"},
        {"type": "trade", "pair": "BTC-USD", "ts_ms": 1100, "price": 99.0, "size": 1.0, "side": "SELL"},
    ]
    source = tmp_path / "malformed.jsonl"
    source.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    permissive = tmp_path / "permissive.json"
    assert main(["replay", str(source), "--output", str(permissive)]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["ok"] is False and result["error_count"] == 1
    summary = json.loads(permissive.read_text(encoding="utf-8"))
    assert summary["error_count"] == 1 and summary["errors"][0]["stage"] == "event"
    strict_out = tmp_path / "strict.json"
    assert main(["replay", str(source), "--output", str(strict_out), "--strict"]) == 1
    strict_result = json.loads(capsys.readouterr().out)
    assert strict_result["ok"] is False and strict_result["error"]
    assert not strict_out.exists()


def test_offline_replay_missing_input_fails_without_creating_output(tmp_path, capsys):
    target = tmp_path / "never-created.json"
    assert main(["replay", str(tmp_path / "missing.jsonl"), "--output", str(target)]) == 2
    result = json.loads(capsys.readouterr().out)
    assert result["ok"] is False and "does not exist" in result["error"]
    assert not target.exists()


def test_bundled_synthetic_replay_fixture_is_reproducible(tmp_path, capsys):
    fixture = ROOT / "examples" / "offline-events.jsonl"
    before = fixture.read_bytes()
    target = tmp_path / "fixture-summary.json"
    assert main(["replay", str(fixture), "--output", str(target)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["ok"] is True and result["events_processed"] == 5 and result["error_count"] == 0
    summary = json.loads(target.read_text(encoding="utf-8"))
    assert summary["events_by_type"] == {"book": 2, "trade": 2, "candle": 1}
    assert summary["fills"] == 0 and summary["steps"] == []
    assert fixture.read_bytes() == before
