"""Offline-only public CLI for TA-1 AEGIS-7.

This interface deliberately has no network, exchange, credential, or live
execution commands. It reports local posture and verifies local audit evidence.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

from . import __codename__, __version__
from .audit import AuditChainError, AuditLog, GENESIS, read_records, verify_records
from .book import OrderBook
from .calibration import bootstrap_params
from .config import ConfigError, load_risk_config
from .deployment import DeploymentError, live_trading_allowed, validate_stage
from .engine import ExecutionEngine
from .replay import ReplayError, run_replay
from .state import RiskState
from .venue import SimVenue


FORBIDDEN_PUBLIC_FILES = (
    "coinbase.py", "kraken.py", "kraken_live_validate.py", "live_validate.py",
    "credentials.py", "llm.py", "session.py", "policy.py",
)


def _doctor(risk_config: str | None) -> tuple[int, dict[str, Any]]:
    package_dir = Path(__file__).resolve().parent
    config_path = Path(risk_config) if risk_config else package_dir / "data" / "risk_config.json"
    report: dict[str, Any] = {
        "tool": "ta1-aegis7",
        "codename": __codename__,
        "version": __version__,
        "mode": "offline-public-research",
        "network_used": False,
        "live_trading_allowed": None,
        "exchange_private_modules_present": [name for name in FORBIDDEN_PUBLIC_FILES if (package_dir / name).exists()],
        "ok": False,
    }
    try:
        cfg = load_risk_config(config_path)
        validate_stage(cfg)
        report["deployment_stage"] = cfg.deployment_stage
        report["leverage"] = cfg.leverage
        report["derivatives_enabled"] = cfg.derivatives_enabled
        # Public research release: a live stage in a supplied config is a hard failure.
        if live_trading_allowed(cfg):
            raise DeploymentError("live deployment stages are not accepted by the public research CLI")
        if cfg.derivatives_enabled or float(cfg.leverage) != 1.0:
            raise DeploymentError("public research posture requires spot-only, leverage 1.0")
        report["live_trading_allowed"] = False
        if report["exchange_private_modules_present"]:
            raise DeploymentError("exchange-private modules must not be present in this public release")
        report["ok"] = True
        return 0, report
    except (ConfigError, DeploymentError, OSError, ValueError) as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        return 1, report


def _verify_audit(path: str, anchor: str) -> tuple[int, dict[str, Any]]:
    report: dict[str, Any] = {
        "tool": "ta1-aegis7", "version": __version__, "operation": "verify-audit",
        "file": path, "mutated": False, "ok": False,
    }
    try:
        records = read_records(path)
        if not records:
            report["error"] = "audit file missing or contains no records"
            return 2, report
        ok, errors = verify_records(records, anchor=anchor)
        report.update(ok=ok, rows=len(records), runs=len({r.get("run_id") for r in records}), errors=errors)
        return (0 if ok else 1), report
    except (AuditChainError, OSError, ValueError) as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        return 2, report


def _sim_demo(output_dir: str) -> tuple[int, dict[str, Any]]:
    """Write one labeled synthetic in-memory simulation; never contact a venue.

    Existing output paths are refused. The generated audit is a real local hash
    chain over simulated events, not evidence of live fills or profitability.
    """
    target = Path(output_dir)
    summary: dict[str, Any] = {
        "tool": "ta1-aegis7", "version": __version__, "operation": "offline-synthetic-demo",
        "synthetic": True, "live_trading": False, "network_used": False, "ok": False,
    }
    if target.exists():
        summary["error"] = "output directory already exists; refusing to overwrite or append"
        return 2, summary
    try:
        package_dir = Path(__file__).resolve().parent
        cfg = load_risk_config(package_dir / "data" / "risk_config.json")
        validate_stage(cfg)
        if live_trading_allowed(cfg):
            raise DeploymentError("demo requires the bundled static-stage public research config")
        calib = bootstrap_params(cfg, generated_utc="2026-12-26T00:00:00Z")
        target.mkdir(parents=True, exist_ok=False)
        run_id = "aegis7-offline-demo-v1"
        audit = AuditLog(target / "audit.jsonl", verify_existing=False)
        book = OrderBook([(99.99, 1000.0)], [(100.01, 1000.0)])
        state = RiskState.from_config(cfg)
        state.equity = 1000.0
        state.day_start_equity = 1000.0
        state.day_peak = 1000.0
        for pair in cfg.universe:
            state.regimes[pair] = "quiet-range"
            state.data_quality[pair] = True
            state.listing_ages[pair] = 10_000
        sim = SimVenue(cfg, {pair: book for pair in cfg.universe},
                       entry_fill_plan=[1.0], stop_limit_to_held=True)
        engine = ExecutionEngine(cfg, calib, state, audit, sim, sleep=lambda _s: None, run_id=run_id)
        entry = engine.submit_entry("BTC-USD", "BUY", 0.4, 100.0, 99.0, regime="quiet-range")
        triggered = sim.trigger_stop("BTC-USD")
        closed = engine.poll_position_exits()
        report = engine.end_session()
        valid, errors = audit.verify()
        artifact = {
            "label": "SYNTHETIC OFFLINE DEMO — NOT LIVE TRADING, NOT A PROFIT CLAIM",
            "run_id": run_id, "entry": vars(entry), "closed_positions": closed,
            "report": report,
        }
        (target / "report.json").write_text(json.dumps(artifact, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
        summary.update(
            ok=bool(valid), output_dir=str(target), entry_status=getattr(entry, "status", None),
            stop_triggered=bool(triggered), closed_positions=int(closed), trades=report.get("trades"),
            audit_rows=len(audit.records(run_id)), audit_valid=valid, audit_errors=errors,
        )
        return (0 if valid else 1), summary
    except (AuditChainError, ConfigError, DeploymentError, OSError, ValueError) as exc:
        summary["error"] = f"{type(exc).__name__}: {exc}"
        return 1, summary


def _replay_file(input_path: str, output_path: str, strict: bool = False) -> tuple[int, dict[str, Any]]:
    """Replay user-supplied recorded/synthetic events offline; never mutate input."""
    source = Path(input_path)
    target = Path(output_path)
    result: dict[str, Any] = {
        "tool": "ta1-aegis7", "version": __version__, "operation": "offline-recorded-replay",
        "live_trading": False, "network_used": False, "ok": False,
    }
    if not source.is_file():
        result["error"] = "input event file does not exist or is not a regular file"
        return 2, result
    if target.exists():
        result["error"] = "output path already exists; refusing to overwrite"
        return 2, result
    try:
        before = source.read_bytes()
        summary = run_replay(source, record_steps=False, strict=strict)
        unchanged = source.read_bytes() == before
        ok = unchanged and int(summary.get("error_count", 0)) == 0
        enriched = dict(summary)
        enriched.update(input_file=str(source), input_mutated=not unchanged, strict=strict)
        # Exclusive create prevents accidentally destroying a prior research result.
        with target.open("x", encoding="utf-8", newline="\n") as handle:
            json.dump(enriched, handle, indent=2, sort_keys=True, default=str)
            handle.write("\n")
        result.update(
            ok=ok, input_file=str(source), output_file=str(target), input_mutated=not unchanged,
            events_processed=summary.get("events_processed"), events_total=summary.get("events_total"),
            events_by_type=summary.get("events_by_type"), error_count=summary.get("error_count", 0),
            fills=summary.get("fills"), pnl_usd=summary.get("pnl_usd"), summary_schema=summary.get("schema"),
        )
        return (0 if ok else 1), result
    except (OSError, ValueError, ReplayError) as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
        return (1 if strict else 2), result


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ta1",
        description="TA-1 AEGIS-7 offline public research CLI. No trading, exchange, or network commands.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__} ({__codename__})")
    commands = parser.add_subparsers(dest="command", required=True)
    doctor = commands.add_parser("doctor", help="validate public research posture and bundled config")
    doctor.add_argument("--risk-config", default=None, help="path to a private/local risk config to validate")
    verify = commands.add_parser("verify-audit", help="read-only verification of a JSONL hash-chained audit file")
    verify.add_argument("path")
    verify.add_argument("--anchor", default=GENESIS, help="expected previous chain head (64 lowercase hex)")
    demo = commands.add_parser("demo", help="write a labeled synthetic offline simulation and audit (no network)")
    demo.add_argument("--output-dir", default="aegis7-demo-run", help="new directory to create; existing paths are refused")
    replay = commands.add_parser("replay", help="deterministically replay recorded/synthetic events offline to a new summary JSON")
    replay.add_argument("path", help="input JSONL or JSON-array event file (read-only)")
    replay.add_argument("--output", required=True, help="new summary JSON path; existing paths are refused")
    replay.add_argument("--strict", action="store_true", help="stop/raise on first malformed event")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "doctor":
        code, report = _doctor(args.risk_config)
    elif args.command == "verify-audit":
        anchor = args.anchor.lower()
        if len(anchor) != 64 or any(ch not in "0123456789abcdef" for ch in anchor):
            code, report = 2, {"ok": False, "error": "--anchor must be exactly 64 hex characters"}
        else:
            code, report = _verify_audit(args.path, anchor)
    elif args.command == "demo":
        code, report = _sim_demo(args.output_dir)
    else:
        code, report = _replay_file(args.path, args.output, strict=args.strict)
    print(json.dumps(report, indent=2, sort_keys=True))
    return code


if __name__ == "__main__":
    sys.exit(main())
