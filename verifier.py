#!/usr/bin/env python3
"""Verify a TA-1 AEGIS-7 JSONL SHA-256 audit chain without app dependencies."""
import argparse
import hashlib
import json
from pathlib import Path


def canonical(record: dict) -> bytes:
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def verify(path: Path) -> tuple[int, str]:
    previous = "0" * 64
    expected_seq = 1
    with path.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            record = json.loads(line)
            supplied_hash = record.pop("hash", None)
            if record.get("seq") != expected_seq:
                raise ValueError(f"line {line_number}: expected seq {expected_seq}, got {record.get('seq')}")
            if record.get("prev_hash") != previous:
                raise ValueError(f"line {line_number}: prev_hash mismatch")
            actual_hash = hashlib.sha256(previous.encode("ascii") + canonical(record)).hexdigest()
            if supplied_hash != actual_hash:
                raise ValueError(f"line {line_number}: hash mismatch")
            previous = supplied_hash
            expected_seq += 1
    return expected_seq - 1, previous


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path, help="path to audit.jsonl")
    args = parser.parse_args()
    try:
        count, head = verify(args.ledger)
    except Exception as exc:
        raise SystemExit(f"FAIL: {exc}")
    print(f"OK: {count} records; chain head {head}")
