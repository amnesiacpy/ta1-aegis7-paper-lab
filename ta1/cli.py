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
from .audit import AuditChainError, GENESIS, read_records, verify_records
from .config import ConfigError, load_risk_config
from .deployment import DeploymentError, live_trading_allowed, validate_stage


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
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "doctor":
        code, report = _doctor(args.risk_config)
    else:
        anchor = args.anchor.lower()
        if len(anchor) != 64 or any(ch not in "0123456789abcdef" for ch in anchor):
            code, report = 2, {"ok": False, "error": "--anchor must be exactly 64 hex characters"}
        else:
            code, report = _verify_audit(args.path, anchor)
    print(json.dumps(report, indent=2, sort_keys=True))
    return code


if __name__ == "__main__":
    sys.exit(main())
