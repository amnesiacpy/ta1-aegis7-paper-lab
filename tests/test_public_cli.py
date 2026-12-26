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
    assert report["exchange_private_modules_present"] == []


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
