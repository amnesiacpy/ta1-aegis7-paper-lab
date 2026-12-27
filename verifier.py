"""Standalone verifier for the v0.5.2 engine's JSONL SHA-256 audit chain."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from ta1 import __version__
from ta1.audit import AuditChainError, read_records, verify_records


def verify_file(path: str | Path) -> tuple[int, dict[str, Any]]:
    target = Path(path)
    report: dict[str, Any] = {
        "tool": "ta1-aegis7-render-verifier",
        "engine_version": __version__,
        "file": str(target),
        "ok": False,
    }
    if not target.is_file():
        report["error"] = "audit file does not exist"
        return 2, report
    try:
        records = read_records(target)
        if not records:
            report.update(error="audit file contains no records", rows=0)
            return 2, report
        ok, errors = verify_records(records)
        report.update(ok=ok, rows=len(records), errors=errors)
        return (0 if ok else 1), report
    except (AuditChainError, OSError, ValueError) as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        return 2, report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audit_file", help="path to the append-only audit JSONL file")
    args = parser.parse_args()
    code, report = verify_file(args.audit_file)
    print(json.dumps(report, indent=2, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
